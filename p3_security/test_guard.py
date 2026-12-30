"""3 号安全模块单元测试：python -m unittest -v p3_security.test_guard。"""
from __future__ import annotations

import importlib.util
import json
import multiprocessing
import secrets
import sqlite3
import threading
import time
import unittest
from contextlib import closing
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock

from kit.contract import Auth, Denied, PROJECT, QUERY, Reply, Request, WRITE
from kit.gateway import handle
from p1_policy.rules import allowed
from p2_mcp.tools import make_tools
from p3_security.factory import MIN_KEY_BYTES, make_guard, make_signer
from p3_security.message import DOMAIN, encode_for_mac
from p3_security.replay import ReplayStore

_HAS_MCP = importlib.util.find_spec("mcp") is not None


def _mp_claim_worker(db_path: str, user: str, nonce: str, ts: int, start_at: float) -> str:
    """跨进程并发去重子进程入口（Windows spawn 需要顶层函数）。"""
    store = ReplayStore(db_path)
    delay = start_at - time.monotonic()
    if delay > 0:
        time.sleep(delay)
    try:
        store.claim(user, nonce, ts, ts)
        return "OK"
    except Denied as err:
        return err.code


class FakeClock:
    def __init__(self, now: int = 1_800_000_000) -> None:
        self.now = now

    def __call__(self) -> int:
        return self.now


class EncodeForMacTests(unittest.TestCase):
    def test_canonical_bytes_match_protocol_spec(self) -> None:
        auth = Auth(1, "bob", 1_800_000_000, "a" * 32, "f" * 64)
        req1 = Request(WRITE, {"project_id": PROJECT, "content": "项目合计 120"}, auth)
        req2 = Request(WRITE, {"content": "项目合计 120", "project_id": PROJECT}, replace(auth, tag="0" * 64))

        raw1 = encode_for_mac(req1)
        raw2 = encode_for_mac(req2)
        self.assertEqual(raw1, raw2)

        expected = json.dumps(
            {
                "domain": DOMAIN,
                "kid": "bob",
                "nonce": "a" * 32,
                "payload": {"content": "项目合计 120", "project_id": PROJECT},
                "tool": WRITE,
                "ts": 1_800_000_000,
                "v": 1,
            },
            ensure_ascii=False,
            sort_keys=True,
            separators=(",", ":"),
            allow_nan=False,
        ).encode("utf-8")
        self.assertEqual(raw1, expected)
        self.assertNotIn(b"tag", raw1)
        self.assertIn("项目合计 120".encode("utf-8"), raw1)

    def test_rejects_invalid_types_and_surrogates(self) -> None:
        valid_auth = Auth(1, "bob", 1_800_000_000, "a" * 32, "0" * 64)
        for bad_req in (
            Request(WRITE, {"project_id": PROJECT, "content": "\ud800"}, valid_auth),
            Request(WRITE, {"project_id": PROJECT, "content": 123}, valid_auth),  # type: ignore[dict-item]
            Request(WRITE, {"project_id": PROJECT}, replace(valid_auth, v=True)),  # type: ignore[arg-type]
            Request(WRITE, {"project_id": PROJECT}, replace(valid_auth, ts=True)),  # type: ignore[arg-type]
        ):
            with self.subTest(bad_req=bad_req):
                with self.assertRaises((TypeError, ValueError)):
                    encode_for_mac(bad_req)


class GuardSecurityTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = TemporaryDirectory(prefix="p3-test-")
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.replay_db = self.root / "replay.sqlite"
        self.clock = FakeClock()
        self.keys = {
            "alice": secrets.token_bytes(MIN_KEY_BYTES),
            "bob": secrets.token_bytes(MIN_KEY_BYTES),
        }
        self.alice = make_signer("alice", self.keys["alice"], clock=self.clock)
        self.bob = make_signer("bob", self.keys["bob"], clock=self.clock)
        self.guard = make_guard(self.keys, self.replay_db, clock=self.clock)

    def test_key_and_config_validation_and_secret_redaction(self) -> None:
        with self.assertRaises(TypeError):
            make_signer("bob", "not-bytes")  # type: ignore[arg-type]
        with self.assertRaises(ValueError):
            make_signer("bob", b"short-key" * 2)
        with self.assertRaises(ValueError):
            make_signer("Bob!", secrets.token_bytes(MIN_KEY_BYTES))
        with self.assertRaises(ValueError):
            make_guard({}, self.replay_db)
        with self.assertRaises(ValueError):
            make_guard({"bob": b"x" * (MIN_KEY_BYTES - 1)}, self.replay_db)

        # 外部修改 keys 字典不能影响已初始化的 guard
        mutable = dict(self.keys)
        isolated = make_guard(mutable, self.root / "isolated.sqlite", clock=self.clock)
        mutable["bob"] = secrets.token_bytes(MIN_KEY_BYTES)
        req = self.bob.seal(QUERY, {"project_id": PROJECT})
        self.assertEqual(isolated.verify(req), "bob")

        # repr 不得泄露任何密钥材料
        for secret in self.keys.values():
            self.assertNotIn(secret.hex(), repr(self.bob))
            self.assertNotIn(secret.hex(), repr(self.guard))
            self.assertNotIn(repr(secret), repr(self.bob))
            self.assertNotIn(repr(secret), repr(self.guard))

    def test_seal_copies_payload_and_generates_fresh_nonces(self) -> None:
        payload = {"project_id": PROJECT, "content": "原始正文"}
        first = self.bob.seal(WRITE, payload)
        payload["content"] = "调用方事后篡改"
        second = self.bob.seal(WRITE, {"project_id": PROJECT, "content": "原始正文"})

        self.assertEqual(first.payload["content"], "原始正文")
        self.assertEqual(self.guard.verify(first), "bob")
        self.assertNotEqual(first.auth.nonce, second.auth.nonce)
        self.assertNotEqual(first.auth.tag, second.auth.tag)

    def test_unknown_identity_and_wrong_key_return_auth_failed(self) -> None:
        eve = make_signer("eve", secrets.token_bytes(MIN_KEY_BYTES), clock=self.clock)
        with self.assertRaises(Denied) as err:
            self.guard.verify(eve.seal(QUERY, {"project_id": PROJECT}))
        self.assertEqual(err.exception.code, "AUTH_FAILED")

        wrong_bob = make_signer("bob", secrets.token_bytes(MIN_KEY_BYTES), clock=self.clock)
        with self.assertRaises(Denied) as err:
            self.guard.verify(wrong_bob.seal(QUERY, {"project_id": PROJECT}))
        self.assertEqual(err.exception.code, "AUTH_FAILED")

        # alice 密钥签发的请求改成 kid=bob
        alice_req = self.alice.seal(WRITE, {"project_id": PROJECT, "content": "冒充写入"})
        forged_kid = replace(alice_req, auth=replace(alice_req.auth, kid="bob"))
        with self.assertRaises(Denied) as err:
            self.guard.verify(forged_kid)
        self.assertEqual(err.exception.code, "AUTH_FAILED")

    def test_tampering_any_protected_field_fails_auth(self) -> None:
        req = self.bob.seal(WRITE, {"project_id": PROJECT, "content": "项目合计 120"})
        flipped_tag = ("0" if req.auth.tag[0] != "0" else "1") + req.auth.tag[1:]
        flipped_nonce = ("0" if req.auth.nonce[0] != "0" else "1") + req.auth.nonce[1:]

        mutations = {
            "content": replace(req, payload={**req.payload, "content": "项目合计 999"}),
            "project_id": replace(req, payload={**req.payload, "project_id": "P002"}),
            "tool": replace(req, tool=QUERY),
            "kid": replace(req, auth=replace(req.auth, kid="alice")),
            "ts": replace(req, auth=replace(req.auth, ts=req.auth.ts + 1)),
            "nonce": replace(req, auth=replace(req.auth, nonce=flipped_nonce)),
            "tag": replace(req, auth=replace(req.auth, tag=flipped_tag)),
        }
        for name, tampered in mutations.items():
            with self.subTest(field=name):
                with self.assertRaises(Denied) as err:
                    self.guard.verify(tampered)
                self.assertEqual(err.exception.code, "AUTH_FAILED")

    def test_time_window_boundaries_and_mac_before_time_order(self) -> None:
        req = self.bob.seal(QUERY, {"project_id": PROJECT})
        origin = self.clock.now

        # 含边界 ±60 秒通过
        for offset in (0, 60, -60):
            with self.subTest(accepted_offset=offset):
                self.clock.now = origin + offset
                self.assertEqual(self.guard.verify(req), "bob")

        # 超窗 ±61 秒拒绝为 EXPIRED
        for offset in (61, -61):
            with self.subTest(expired_offset=offset):
                self.clock.now = origin + offset
                with self.assertRaises(Denied) as err:
                    self.guard.verify(req)
                self.assertEqual(err.exception.code, "EXPIRED")

        # 校验顺序：既超窗又篡改 / 未知身份，必须优先返回 AUTH_FAILED
        self.clock.now = origin + 120
        tampered = replace(req, payload={"project_id": "P002"})
        with self.assertRaises(Denied) as err:
            self.guard.verify(tampered)
        self.assertEqual(err.exception.code, "AUTH_FAILED")

        eve = make_signer("eve", secrets.token_bytes(MIN_KEY_BYTES), clock=lambda: origin)
        with self.assertRaises(Denied) as err:
            self.guard.verify(eve.seal(QUERY, {"project_id": PROJECT}))
        self.assertEqual(err.exception.code, "AUTH_FAILED")

    def test_replay_claim_isolation_by_user_and_persistence_after_reopen(self) -> None:
        req = self.bob.seal(WRITE, {"project_id": PROJECT, "content": "持久化测试"})
        self.assertEqual(self.guard.verify(req), "bob")
        self.assertIsNone(self.guard.claim("bob", req))

        # 同一 (bob, nonce) 再次登记被拒
        with self.assertRaises(Denied) as err:
            self.guard.claim("bob", req)
        self.assertEqual(err.exception.code, "REPLAY")

        # 不同用户使用相同 nonce 不冲突（联合主键为 (user, nonce)）
        self.assertIsNone(self.guard.claim("alice", req))

        # 关闭并重新打开同一个去重库后，重放依然被拦截
        reopened = make_guard(self.keys, self.replay_db, clock=self.clock)
        self.assertEqual(reopened.verify(req), "bob")
        with self.assertRaises(Denied) as err:
            reopened.claim("bob", req)
        self.assertEqual(err.exception.code, "REPLAY")

    def test_concurrent_duplicate_claims_allow_at_most_one(self) -> None:
        workers = 16
        barrier = threading.Barrier(workers)
        req = self.bob.seal(WRITE, {"project_id": PROJECT, "content": "并发重放"})
        tools = make_tools(self.root / "reports.sqlite")
        replies: list[Reply] = []
        errors: list[BaseException] = []
        lock = threading.Lock()

        def worker() -> None:
            try:
                barrier.wait(timeout=5)
                reply = handle(
                    req.tool,
                    req.arguments(),
                    guard=self.guard,
                    allowed=allowed,
                    tools=tools,
                )
                with lock:
                    replies.append(reply)
            except BaseException as exc:  # pragma: no cover - 仅失败诊断
                with lock:
                    errors.append(exc)

        threads = [threading.Thread(target=worker) for _ in range(workers)]
        for t in threads:
            t.start()
        for t in threads:
            t.join(timeout=10)

        self.assertEqual(errors, [])
        self.assertEqual(len(replies), workers)
        self.assertEqual(sum(r.code == "OK" for r in replies), 1)
        self.assertEqual(sum(r.code == "REPLAY" for r in replies), workers - 1)
        self.assertEqual(tools.count_reports(PROJECT), 1)
        self.assertEqual(ReplayStore(self.replay_db).count(), 1)

    def test_failed_auth_or_policy_never_consumes_nonce(self) -> None:
        tools = Mock()
        tools.execute.return_value = {"report_id": 1}

        # 1) 认证失败不消耗 nonce
        bob_req = self.bob.seal(WRITE, {"project_id": PROJECT, "content": "原正文"})
        tampered = replace(bob_req, payload={**bob_req.payload, "content": "改正文"})
        self.assertEqual(
            handle(tampered.tool, tampered.arguments(), guard=self.guard, allowed=allowed, tools=tools),
            Reply("AUTH_FAILED"),
        )
        self.assertEqual(ReplayStore(self.replay_db).count(), 0)
        self.assertEqual(
            handle(bob_req.tool, bob_req.arguments(), guard=self.guard, allowed=allowed, tools=tools),
            Reply("OK", {"report_id": 1}),
        )
        self.assertEqual(ReplayStore(self.replay_db).count(), 1)

        # 2) 授权失败不消耗 nonce
        alice_write = self.alice.seal(WRITE, {"project_id": PROJECT, "content": "越权写入"})
        self.assertEqual(
            handle(alice_write.tool, alice_write.arguments(), guard=self.guard, allowed=allowed, tools=tools),
            Reply("FORBIDDEN"),
        )
        self.assertEqual(ReplayStore(self.replay_db).count(), 1)

        # 3) 时间超窗不消耗 nonce
        expired_req = self.bob.seal(WRITE, {"project_id": PROJECT, "content": "超窗测试"})
        self.clock.now += 61
        self.assertEqual(
            handle(expired_req.tool, expired_req.arguments(), guard=self.guard, allowed=allowed, tools=tools),
            Reply("EXPIRED"),
        )
        self.assertEqual(ReplayStore(self.replay_db).count(), 1)

    def test_storage_failure_is_not_replay_and_stops_execution(self) -> None:
        tools = Mock()
        tools.execute.return_value = {"report_id": 1}
        req = self.bob.seal(WRITE, {"project_id": PROJECT, "content": "存储故障测试"})

        # 删除去重表模拟数据库异常
        with closing(sqlite3.connect(self.replay_db)) as db, db:
            db.execute("DROP TABLE used_nonces")

        with self.assertRaises(sqlite3.Error):
            handle(req.tool, req.arguments(), guard=self.guard, allowed=allowed, tools=tools)
        tools.execute.assert_not_called()

        # 传入目录作为数据库文件路径，初始化直接报 sqlite3.Error
        with self.assertRaises(sqlite3.Error):
            make_guard(self.keys, self.root)

        # 损坏的数据库文件必须报 sqlite3.DatabaseError，不能放行也不能伪装为 REPLAY
        corrupt_db = self.root / "corrupt.sqlite"
        corrupt_guard = make_guard(self.keys, corrupt_db, clock=self.clock)
        corrupt_db.write_bytes(b"not-a-valid-sqlite-database-file")
        with self.assertRaises(sqlite3.DatabaseError):
            handle(req.tool, req.arguments(), guard=corrupt_guard, allowed=allowed, tools=tools)
        tools.execute.assert_not_called()

    def test_non_duplicate_integrity_errors_and_store_config_checks(self) -> None:
        # 拒绝内存数据库与非法 timeout
        for bad_path in ("", "   ", ":memory:"):
            with self.subTest(bad_path=bad_path):
                with self.assertRaises(ValueError):
                    ReplayStore(bad_path)
        for bad_timeout in (0, -1, float("nan"), float("inf"), True):
            with self.subTest(bad_timeout=bad_timeout):
                with self.assertRaises(ValueError):
                    ReplayStore(self.root / "bad_timeout.sqlite", timeout=bad_timeout)  # type: ignore[arg-type]

        # CHECK / STRICT 类型约束冲突不得误判为 REPLAY
        store = ReplayStore(self.replay_db)
        for args in (
            ("", "a" * 32, 1_800_000_000, 1_800_000_000),
            ("bob", "short", 1_800_000_000, 1_800_000_000),
            ("bob", "b" * 32, "not-an-int", 1_800_000_000),
        ):
            with self.subTest(args=args):
                with self.assertRaises(sqlite3.IntegrityError):
                    store.claim(*args)  # type: ignore[arg-type]

        # 直接调用 guard.verify / guard.claim 时对非法结构返回 BAD_REQUEST
        req = self.bob.seal(QUERY, {"project_id": PROJECT})
        for bad_req in (
            replace(req, auth=replace(req.auth, v=2)),
            replace(req, auth=replace(req.auth, tag=req.auth.tag.upper())),
            replace(req, auth=replace(req.auth, ts=2**63)),
        ):
            with self.subTest(bad_req=bad_req):
                with self.assertRaises(Denied) as err:
                    self.guard.verify(bad_req)
                self.assertEqual(err.exception.code, "BAD_REQUEST")

        with self.assertRaises(Denied) as err:
            self.guard.claim("bob", replace(req, auth=replace(req.auth, ts=2**63)))
        self.assertEqual(err.exception.code, "BAD_REQUEST")

    def test_multiprocess_concurrent_claims_allow_at_most_one(self) -> None:
        workers = 4
        nonce = secrets.token_hex(16)
        ts = self.clock.now
        # 提前建库，多进程在统一时刻抢占同一 (user, nonce)
        ReplayStore(self.replay_db)
        start_at = time.monotonic() + 0.6
        ctx = multiprocessing.get_context("spawn")
        with ctx.Pool(processes=workers) as pool:
            outcomes = pool.starmap(
                _mp_claim_worker,
                [(str(self.replay_db), "bob", nonce, ts, start_at)] * workers,
            )
        self.assertEqual(outcomes.count("OK"), 1)
        self.assertEqual(outcomes.count("REPLAY"), workers - 1)
        self.assertEqual(ReplayStore(self.replay_db).count(), 1)

    def test_multiple_guard_instances_share_persistent_replay_db(self) -> None:
        workers = 8
        barrier = threading.Barrier(workers)
        req = self.bob.seal(WRITE, {"project_id": PROJECT, "content": "多实例并发重放"})
        guards = [make_guard(self.keys, self.replay_db, clock=self.clock) for _ in range(workers)]
        outcomes: list[str] = []
        lock = threading.Lock()

        def worker(instance) -> None:
            barrier.wait(timeout=5)
            try:
                user = instance.verify(req)
                instance.claim(user, req)
                result = "OK"
            except Denied as err:
                result = err.code
            with lock:
                outcomes.append(result)

        threads = [threading.Thread(target=worker, args=(g,)) for g in guards]
        for t in threads:
            t.start()
        for t in threads:
            t.join(timeout=10)

        self.assertEqual(outcomes.count("OK"), 1)
        self.assertEqual(outcomes.count("REPLAY"), workers - 1)
        self.assertEqual(ReplayStore(self.replay_db).count(), 1)


@unittest.skipUnless(_HAS_MCP, "当前 Python 环境未安装 mcp，跳过真实 MCP stdio 联调测试")
class SecureMcpIntegrationTests(unittest.IsolatedAsyncioTestCase):
    async def test_secure_mcp_end_to_end_and_attacks(self) -> None:
        from p2_mcp.live import open_lab

        async with open_lab("secure") as lab:
            # 1) 正常查询与写入
            q = await lab.send(lab.bob.seal(QUERY, {"project_id": PROJECT}))
            self.assertEqual(q, Reply("OK", {"project_id": PROJECT, "total": 120}))
            self.assertEqual(lab.count_reports(PROJECT), 0)

            # 2) 内容篡改 -> AUTH_FAILED 且不消耗 nonce，原请求仍可成功
            write_req = lab.bob.seal(WRITE, {"project_id": PROJECT, "content": "项目合计 120"})
            tampered = replace(write_req, payload={**write_req.payload, "content": "篡改正文"})
            self.assertEqual(await lab.send(tampered), Reply("AUTH_FAILED"))
            self.assertEqual(lab.count_reports(PROJECT), 0)

            first = await lab.send(write_req)
            self.assertEqual(first, Reply("OK", {"report_id": 1}))
            self.assertEqual(lab.count_reports(PROJECT), 1)
            self.assertEqual(lab.read_report(1), (PROJECT, "bob", "项目合计 120"))

            # 3) 重放 -> REPLAY 且报告数不变
            self.assertEqual(await lab.send(write_req), Reply("REPLAY"))
            self.assertEqual(lab.count_reports(PROJECT), 1)

            # 4) 越权写入与跨项目 -> FORBIDDEN
            self.assertEqual(
                await lab.send(lab.alice.seal(WRITE, {"project_id": PROJECT, "content": "只读越权"})),
                Reply("FORBIDDEN"),
            )
            self.assertEqual(
                await lab.send(lab.bob.seal(QUERY, {"project_id": "P002"})),
                Reply("FORBIDDEN"),
            )
            self.assertEqual(lab.count_reports(PROJECT), 1)

            # 5) 去重库故障 -> STORAGE_ERROR（RuntimeError），不写入业务表
            replay_path = lab.read_report.__self__.path.with_name("replay.sqlite")
            with closing(sqlite3.connect(replay_path)) as db, db:
                db.execute("DROP TABLE used_nonces")
            fresh_req = lab.bob.seal(WRITE, {"project_id": PROJECT, "content": "故障后请求"})
            with self.assertRaisesRegex(RuntimeError, "数据库"):
                await lab.send(fresh_req)
            self.assertEqual(lab.count_reports(PROJECT), 1)


if __name__ == "__main__":
    unittest.main()
