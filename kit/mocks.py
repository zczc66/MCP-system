"""仅用于本机单进程联调。用内存中留存的快照模拟认证，不执行密码运算。"""
from __future__ import annotations

import json
import secrets
import time
from contextlib import asynccontextmanager
from dataclasses import asdict
from pathlib import Path
from tempfile import TemporaryDirectory

from kit.contract import Auth, Denied, Lab, PROJECT, QUERY, Reply, Request, TestSecurity, WRITE
from kit.gateway import handle


class FakeSigner:
    def __init__(self, user, issued):
        self.user, self.issued = user, issued

    def seal(self, tool, payload):
        auth = Auth(1, self.user, int(time.time()), secrets.token_hex(16), secrets.token_hex(32))
        self.issued[auth.tag] = Request(tool, dict(payload), auth)
        return Request(tool, dict(payload), auth)


class FakeGuard:
    def __init__(self, issued):
        self.issued, self.used = issued, set()

    def verify(self, req):
        snapshot = self.issued.get(req.auth.tag)
        if snapshot != req:
            raise Denied("AUTH_FAILED")
        if abs(int(time.time()) - req.auth.ts) > 60:
            raise Denied("EXPIRED")
        return snapshot.auth.kid

    def claim(self, user, req):
        key = user, req.auth.nonce
        if key in self.used:
            raise Denied("REPLAY")
        self.used.add(key)


def fake_security():
    issued = {}
    return TestSecurity(FakeSigner("alice", issued), FakeSigner("bob", issued), FakeGuard(issued))


def fake_allowed(user, tool, project_id):
    return project_id == PROJECT and tool in {"alice": (QUERY,), "bob": (QUERY, WRITE)}.get(user, ())


class FakeTools:
    def __init__(self):
        self.reports = []

    def execute(self, user, tool, payload):
        if tool == QUERY:
            return {"project_id": payload["project_id"], "total": 120}
        if tool != WRITE:
            raise Denied("BAD_REQUEST")
        self.reports.append((user, dict(payload)))
        return {"report_id": len(self.reports)}

    def count_reports(self, project_id):
        return sum(row["project_id"] == project_id for _, row in self.reports)


@asynccontextmanager
async def open_mock(use=()):
    """--use 1/2/3 只替换勾选的部分。临时目录在每次运行结束时释放。"""
    with TemporaryDirectory(prefix="mcp-team-") as folder:
        path = Path(folder)
        if 1 in use:
            from p1_policy.rules import allowed
        else:
            allowed = fake_allowed
        if 2 in use:
            from p2_mcp.tools import make_tools
            tools = make_tools(path / "reports.sqlite")
        else:
            tools = FakeTools()
        if 3 in use:
            from p3_security.factory import build_test_security
            security = build_test_security(path / "replay.sqlite")
        else:
            security = fake_security()

        async def send(req):
            args = json.loads(json.dumps(req.arguments(), ensure_ascii=False))
            result = handle(req.tool, args, guard=security.guard, allowed=allowed, tools=tools)
            return Reply(**json.loads(json.dumps(asdict(result), ensure_ascii=False)))

        yield Lab(security.alice, security.bob, send, tools.count_reports)
