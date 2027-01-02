"""优化版回归测试，覆盖连接复用、持久化和真实 MCP 调用。"""
import importlib.util
import secrets
import sqlite3
import unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Barrier

from kit.contract import Denied, PROJECT, QUERY, Reply, WRITE
from p3_security.factory import make_guard, make_signer
from p5_bench.optimized import SessionReplayStore, optimized_guard


class OptimizedStoreTests(unittest.TestCase):
    def setUp(self):
        self.path = Path(self.enterContext(TemporaryDirectory())) / "replay.sqlite"
        self.claim = ("bob", "a" * 32, 1_800_000_000, 1_800_000_000)

    def test_persistence_after_reopen(self):
        store = SessionReplayStore(self.path)
        with store.optimized_session():
            store.claim(*self.claim)
        reopened = SessionReplayStore(self.path)
        with reopened.optimized_session():
            with self.assertRaises(Denied) as err:
                reopened.claim(*self.claim)
            self.assertEqual(err.exception.code, "REPLAY")
            reopened.claim("alice", *self.claim[1:])
            self.assertEqual(reopened.count(), 2)

    def test_rollback_allows_next_claim(self):
        store = SessionReplayStore(self.path)
        with store.optimized_session():
            with self.assertRaises(sqlite3.IntegrityError):
                store.claim("bob", "short", *self.claim[2:])
            self.assertEqual(store.count(), 0)
            self.assertIsNone(store.claim(*self.claim))
            self.assertEqual(store.count(), 1)

    def test_guard_instances_keep_separate_databases_and_journal_modes(self):
        keys = {"bob": secrets.token_bytes(32)}
        req = make_signer("bob", keys["bob"]).seal(QUERY, {"project_id": PROJECT})
        secure_path = self.path.with_name("secure.sqlite")
        reuse_path = self.path.with_name("reuse.sqlite")
        with optimized_guard(keys, self.path) as optimized, optimized_guard(keys, reuse_path, wal=False) as reuse:
            secure = make_guard(keys, secure_path)
            for guard, path, wal in ((optimized, self.path, True), (reuse, reuse_path, False),
                                     (secure, secure_path, False)):
                with self.subTest(database=path.name):
                    guard.claim(guard.verify(req), req)
                    with closing(sqlite3.connect(path)) as db:
                        mode = db.execute("PRAGMA journal_mode").fetchone()[0]
                        self.assertEqual(mode == "wal", wal)
                        self.assertEqual(db.execute("SELECT COUNT(*) FROM used_nonces").fetchone(), (1,))
        with self.assertRaises(Denied) as err:
            secure.claim(secure.verify(req), req)
        self.assertEqual(err.exception.code, "REPLAY")

    def test_claims_survive_switching_between_short_and_reused_connections(self):
        store = SessionReplayStore(self.path)
        store.claim(*self.claim)
        with store.optimized_session():
            with self.assertRaises(Denied) as err:
                store.claim(*self.claim)
            self.assertEqual(err.exception.code, "REPLAY")
            store.claim("alice", *self.claim[1:])
        with self.assertRaises(Denied) as err:
            store.claim("alice", *self.claim[1:])
        self.assertEqual(err.exception.code, "REPLAY")
        self.assertEqual(store.count(), 2)

    def _race(self, instances):
        workers = 8
        stores = [SessionReplayStore(self.path) for _ in range(instances)]
        for store in stores:
            self.enterContext(store.optimized_session())
        barrier = Barrier(workers)

        def claim(index):
            barrier.wait(timeout=5)
            try:
                stores[index % instances].claim(*self.claim)
                return "OK"
            except Denied as err:
                return err.code

        with ThreadPoolExecutor(max_workers=workers) as pool:
            outcomes = list(pool.map(claim, range(workers)))
        self.assertCountEqual(outcomes, ["OK"] + ["REPLAY"] * (workers - 1))
        self.assertEqual(stores[0].count(), 1)

    def test_threads_share_one_connection(self):
        self._race(1)

    def test_threads_across_instances(self):
        self._race(4)


@unittest.skipUnless(importlib.util.find_spec("mcp"), "真实 stdio 测试需要 MCP SDK")
class OptimizedMcpTests(unittest.IsolatedAsyncioTestCase):
    async def test_authorization_replay_and_storage_failure(self):
        from p5_bench.transport import open_lab

        folder = Path(self.enterContext(TemporaryDirectory()))
        async with open_lab("optimized", output=folder) as lab:
            project = {"project_id": PROJECT}
            report = dict(project, content="项目合计 120")
            for signer in (lab.bob, lab.alice):
                query = await lab.send(signer.seal(QUERY, project))
                self.assertEqual(query, Reply("OK", dict(project, total=120)))
            self.assertEqual(lab.count_reports(PROJECT), 0)

            original = lab.bob.seal(WRITE, report)
            tampered = replace(original, payload=dict(report, content="改动后的正文"))
            self.assertEqual(await lab.send(tampered), Reply("AUTH_FAILED"))
            self.assertEqual(lab.count_reports(PROJECT), 0)
            self.assertEqual(await lab.send(original), Reply("OK", {"report_id": 1}))
            self.assertEqual(lab.count_reports(PROJECT), 1)
            self.assertEqual(lab.read_report(1), (PROJECT, "bob", report["content"]))

            for request, code in (
                (original, "REPLAY"),
                (lab.alice.seal(WRITE, report), "FORBIDDEN"),
                (lab.bob.seal(QUERY, {"project_id": "P002"}), "FORBIDDEN"),
            ):
                with self.subTest(tool=request.tool, expected=code):
                    self.assertEqual(await lab.send(request), Reply(code))
                    self.assertEqual(lab.count_reports(PROJECT), 1)

            # 仅两次查询和一次写入成功登记，随后模拟去重存储失效。
            with closing(sqlite3.connect(folder / "replay.sqlite")) as db, db:
                self.assertEqual(db.execute("SELECT COUNT(*) FROM used_nonces").fetchone(), (3,))
                db.execute("DROP TABLE used_nonces")
            with self.assertRaisesRegex(RuntimeError, "数据库"):
                await lab.send(lab.bob.seal(WRITE, report))
            self.assertEqual(lab.count_reports(PROJECT), 1)
            self.assertEqual(lab.read_report(1), (PROJECT, "bob", report["content"]))
