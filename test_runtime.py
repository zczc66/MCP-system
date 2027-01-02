import csv
import json
import sqlite3
import unittest
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from mcp import StdioServerParameters
from p2_mcp import records
from p2_mcp.live import open_lab
from run import demo, explain


class RuntimeTests(unittest.IsolatedAsyncioTestCase):
    async def test_trace_and_export(self):
        with TemporaryDirectory() as tmp, patch.object(records, "ROOT", Path(tmp)):
            path = records.create_run()
            async with open_lab("baseline", output=path) as lab:
                await demo(lab)
            rows = [json.loads(s) for s in (path / "calls.jsonl").read_text().splitlines()]
            self.assertEqual([r["tool"] for r in rows], ["query_data", "write_report"])
            for row in rows:
                self.assertEqual(set(row), {"utc", "tool", "target", "status", "elapsed_ms"})
                self.assertEqual(row["status"], "OK")
                self.assertGreaterEqual(row["elapsed_ms"], 0)
            (Path(tmp) / "secure" / "qa").mkdir(parents=True)
            records.inspect_run(export=True)
            with (path / "reports.csv").open(encoding="utf-8-sig") as data:
                self.assertEqual(list(csv.reader(data))[1], ["1", "P001", "bob", "项目合计 120"])
            with self.assertRaises(FileNotFoundError):
                records.inspect_run("../")

    async def test_database_failure(self):
        with TemporaryDirectory() as tmp:
            async with open_lab("baseline", output=Path(tmp)) as lab:
                with closing(sqlite3.connect(Path(tmp) / "reports.sqlite")) as db:
                    db.execute("DROP TABLE reports")
                req = lab.bob.seal("write_report", {"project_id":"P001", "content":"text"})
                with self.assertRaisesRegex(RuntimeError, "数据库"):
                    await lab.send(req)
            self.assertIn("ERROR", (Path(tmp) / "calls.jsonl").read_text())

    async def broken_child(self, code, timeout):
        def command(**opts):
            opts["args"] = ["-c", code]
            return StdioServerParameters(**opts)
        with patch("p2_mcp.live.StdioServerParameters", side_effect=command):
            with self.assertRaises(Exception) as error:
                async with open_lab("baseline", timeout=timeout):
                    self.fail("unexpected connection")
        return explain(error.exception)

    async def test_server_exit(self):
        self.assertIn("中断", await self.broken_child("raise SystemExit(7)", 4))

    async def test_timeout(self):
        self.assertIn("超时", await self.broken_child("import time; time.sleep(2)", 0.2))
