"""运行 python test_contract.py 或 python test_contract.py 1 3。
在本地进程里检查模块协作，不能替代真实 MCP 安全测试。
"""
import argparse
import unittest
from dataclasses import replace

from kit.contract import Denied, PROJECT, QUERY, Reply, WRITE
from kit.gateway import parse
from kit.mocks import open_mock

USE = ()


class ContractTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.lab = await self.enterAsyncContext(open_mock(USE))

    def write(self, actor=None):
        return (actor or self.lab.bob).seal(WRITE, {"project_id": PROJECT, "content": "课程报告"})

    async def test_wire_round_trip(self):
        req = self.write()
        self.assertEqual(parse(req.tool, req.arguments()), req)

    async def test_query(self):
        for signer in (self.lab.alice, self.lab.bob):
            req = signer.seal(QUERY, {"project_id": PROJECT})
            result = await self.lab.send(req)
            self.assertEqual(result, Reply("OK", {"project_id": PROJECT, "total": 120}))
        self.assertEqual(self.lab.count_reports(PROJECT), 0)

    async def test_two_fresh_writes(self):
        first, second = self.write(), self.write()
        self.assertNotEqual(first.auth.nonce, second.auth.nonce)
        a, b = await self.lab.send(first), await self.lab.send(second)
        self.assertEqual((a.code, b.code), ("OK", "OK"))
        self.assertIs(type(a.data["report_id"]), int)
        self.assertNotEqual(a.data["report_id"], b.data["report_id"])
        self.assertEqual(self.lab.count_reports(PROJECT), 2)

    async def test_unauthorized_write(self):
        self.assertEqual(await self.lab.send(self.write(self.lab.alice)), Reply("FORBIDDEN"))
        self.assertEqual(self.lab.count_reports(PROJECT), 0)

    async def test_wrong_project(self):
        req = self.lab.bob.seal(QUERY, {"project_id": "P002"})
        self.assertEqual(await self.lab.send(req), Reply("FORBIDDEN"))

    async def test_invalid_payload_stops_before_write(self):
        req = self.write()
        for change in ({"role": "admin"}, {"content": "\ud800"}):
            with self.subTest(field=next(iter(change))):
                invalid = replace(req, payload={**req.payload, **change})
                self.assertEqual(await self.lab.send(invalid), Reply("BAD_REQUEST"))
                self.assertEqual(self.lab.count_reports(PROJECT), 0)

    async def test_changed_content_does_not_consume_nonce(self):
        req = self.write()
        changed = replace(req, payload={**req.payload, "content": "另一份报告"})
        self.assertEqual(await self.lab.send(changed), Reply("AUTH_FAILED"))
        self.assertEqual(self.lab.count_reports(PROJECT), 0)
        self.assertEqual((await self.lab.send(req)).code, "OK")

    async def test_same_request_only_writes_once(self):
        req = self.write()
        self.assertEqual((await self.lab.send(req)).code, "OK")
        self.assertEqual(await self.lab.send(req), Reply("REPLAY"))
        self.assertEqual(self.lab.count_reports(PROJECT), 1)

    async def test_bad_timestamp_type(self):
        req = self.write()
        args = req.arguments()
        args["auth"]["ts"] = True
        with self.assertRaises(Denied) as error:
            parse(req.tool, args)
        self.assertEqual(error.exception.code, "BAD_REQUEST")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("members", type=int, nargs="*", help="要接入的模块编号，空表示全模拟")
    args = parser.parse_args()
    if not set(args.members).issubset({1, 2, 3}):
        parser.error("只支持 1、2、3 号模块")
    USE = tuple(args.members)
    print("本地接口测试，接入模块", USE or "全模拟")
    unittest.main(argv=["test_contract.py"], verbosity=2)
