"""验证验收脚本本身，包括会导致错误放行的反例。"""
import csv
import io
import unittest
from contextlib import redirect_stdout
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from kit.contract import PROJECT, Reply
from kit.mocks import open_mock
from . import cases, evidence


class QaTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.enterContext(patch.object(evidence, "ROOT", self.root))
        self.output = self.enterContext(redirect_stdout(io.StringIO()))

    def rows(self, target):
        path, = (self.root / target / "qa").glob("*.csv")
        with path.open(encoding="utf-8-sig", newline="") as stream:
            return list(csv.DictReader(stream))

    async def test_secure_end_to_end(self):
        from p2_mcp.live import open_lab
        async with open_lab("secure") as lab:
            await cases.run(lab, "secure")
            self.assertEqual(lab.count_reports(PROJECT), 5)
        rows = self.rows("secure")
        self.assertEqual(len(rows), 13)
        self.assertEqual({r["case_id"] for r in rows}, {f"Q{i:02}" for i in range(1, 9)})
        self.assertTrue(all(r["passed"] == "True" for r in rows))
        denied = [r for r in rows if r["actual"] != "OK"]
        self.assertEqual([r["actual"] for r in denied], [
            "AUTH_FAILED", "REPLAY", "FORBIDDEN", "FORBIDDEN", "AUTH_FAILED", "BAD_REQUEST"])
        self.assertTrue(all(r["before"] == r["after"] for r in denied))

    async def test_repeat_runs_keep_separate_files_and_use_deltas(self):
        async with open_mock() as lab:
            await cases.run(lab)
            await cases.run(lab)
            self.assertEqual(lab.count_reports(PROJECT), 10)
        self.assertEqual(len(list((self.root / "mock" / "qa").glob("*.csv"))), 2)

    async def test_replay_submits_identical_object(self):
        sent = []
        async with open_mock() as lab:
            async def capture(request):
                sent.append(request)
                return await lab.send(request)
            steps = await cases.case_replay(replace(lab, send=capture))
        self.assertIs(sent[0], sent[1])
        self.assertEqual([step.delta for step in steps], [1, 0])

    async def test_recovery_preserves_auth_and_original_payload(self):
        sent = []
        async with open_mock() as lab:
            async def capture(request):
                sent.append(request)
                return await lab.send(request)
            steps = await cases.case_recovery(replace(lab, send=capture))
        self.assertEqual(sent[0].auth, sent[1].auth)
        self.assertEqual(sent[1].payload["content"], "项目合计 120")
        self.assertNotEqual(sent[0].payload["content"], sent[1].payload["content"])
        self.assertTrue(all(step.passed for step in steps))

    async def test_correct_code_with_hidden_write_fails(self):
        async with open_mock() as lab:
            async def broken(request):
                reply = await lab.send(request)
                if reply.code == "AUTH_FAILED":
                    await lab.send(cases.write(lab.bob))
                return reply
            with self.assertRaisesRegex(RuntimeError, "Q02"):
                await cases.run(replace(lab, send=broken))
        row = next(r for r in self.rows("mock") if r["case_id"] == "Q02")
        self.assertEqual((row["actual"], row["delta"], row["passed"]), ("AUTH_FAILED", "1", "False"))

    async def test_timeout_does_not_leak_or_pass(self):
        async def timeout(request):
            raise TimeoutError("sensitive-error " + request.auth.tag)
        async with open_mock() as lab:
            with self.assertRaises(RuntimeError):
                await cases.run(replace(lab, send=timeout))
        rows = self.rows("mock")
        self.assertTrue(all(r["passed"] == "False" and r["actual"] == "ERROR" for r in rows))
        self.assertNotIn("sensitive-error", str(rows) + self.output.getvalue())

    async def test_unknown_code_and_nonempty_denial_fail(self):
        async with open_mock() as lab:
            for reply in (Reply("sensitive-code"), Reply("AUTH_FAILED", {"leak": 1}),
                          Reply("FORBIDDEN")):
                async def wrong(request):
                    return reply
                step, = await cases.case_tamper(replace(lab, send=wrong))
                self.assertFalse(step.passed)
                self.assertNotIn("sensitive-code", str(step))

    async def test_invalid_query_stops_write(self):
        async def wrong(request):
            return Reply("OK", {"project_id": PROJECT, "total": 120.0})
        async with open_mock() as lab:
            first, = await cases.case_normal(replace(lab, send=wrong))
        self.assertFalse(first.passed)

    async def test_wrong_author_fails_readback(self):
        from p2_mcp.live import LocalLab
        async with open_mock() as lab:
            broken = LocalLab(lab.alice, lab.bob, lab.send, lab.count_reports,
                              lambda _: (PROJECT, "alice", "项目合计 120"))
            first, second = await cases.case_normal(broken)
        self.assertTrue(first.passed)
        self.assertFalse(second.passed)
