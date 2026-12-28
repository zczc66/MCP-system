import asyncio
import sqlite3
import unittest
from contextlib import closing
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory

from kit.contract import PROJECT, QUERY, WRITE, Reply
from p2_mcp.live import open_lab
from p2_mcp.tools import make_tools
from run import demo

DATA = {"project_id": PROJECT}


class Storage(unittest.TestCase):
    def test_reopen(self):
        with TemporaryDirectory() as folder:
            path = Path(folder) / "db.sqlite"
            tools = make_tools(path)
            self.assertEqual(tools.count_reports(PROJECT), 0)
            tools.execute("bob", WRITE, dict(DATA, content="中文 ' ?"))
            reopened = make_tools(path)
            self.assertEqual(reopened.read_report(1), (PROJECT, "bob", "中文 ' ?"))
            self.assertEqual(reopened.count_reports(PROJECT), 1)
            self.assertEqual(reopened.count_reports("P002"), 0)


class Transport(unittest.IsolatedAsyncioTestCase):
    async def test_two_sessions(self):
        for total in (120, 315):
            async with open_lab("baseline") as lab:
                self.assertEqual(lab.count_reports(PROJECT), 0)
                tools = lab.read_report.__self__
                path = tools.path
                self.assertEqual(await lab.send(lab.bob.seal(QUERY, DATA)), Reply("OK", dict(DATA, total=120)))
                if total != 120:
                    with closing(sqlite3.connect(path)) as db, db:
                        db.execute("UPDATE projects SET total=?", (total,))
                await demo(lab)
                self.assertEqual(lab.read_report(1), (PROJECT, "bob", f"项目合计 {total}"))
            self.assertFalse(path.parent.exists())

    async def test_boundaries(self):
        async with open_lab("baseline") as lab:
            req = lab.bob.seal(WRITE, dict(DATA, content="正文"))
            for value in (" ", "", "a"*1001, 123, True):
                bad = replace(req, payload=dict(DATA, content=value))
                self.assertEqual(await lab.send(bad), Reply("BAD_REQUEST"))
            for bad in (replace(req, auth=replace(req.auth, ts=True)),
                        replace(req, payload=dict(req.payload, role="editor"))):
                self.assertEqual(await lab.send(bad), Reply("BAD_REQUEST"))
            with self.assertRaises(ValueError):
                await lab.send(replace(req, tool="count_reports"))
            self.assertEqual(lab.count_reports(PROJECT), 0)
            valid = replace(req, payload=dict(DATA, content="文"*1000))
            self.assertEqual((await lab.send(valid)).code, "OK")
            self.assertEqual(lab.read_report(1)[2], "文"*1000)

    async def test_concurrent(self):
        async with open_lab("baseline") as lab:
            requests = [lab.bob.seal(WRITE, dict(DATA, content=str(i))) for i in range(10)]
            replies = await asyncio.gather(*(lab.send(req) for req in requests))
            self.assertEqual(lab.count_reports(PROJECT), 10)
            for i, reply in enumerate(replies):
                self.assertEqual(lab.read_report(reply.data["report_id"])[2], str(i))

    async def test_no_fallback(self):
        with self.assertRaises(NotImplementedError):
            async with open_lab("unknown"):
                self.fail("unexpected fallback")
