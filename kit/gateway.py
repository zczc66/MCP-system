"""两种环境共用的服务端调用顺序。由 1 号维护，2 号在 MCP 回调中调用。"""
from __future__ import annotations

import re

from kit.contract import Auth, Denied, Guard, Policy, QUERY, Reply, Request, Tools, WRITE


def parse(tool: str, arguments: dict) -> Request:
    def require(condition: object) -> None:
        if not condition:
            raise Denied("BAD_REQUEST")

    require(tool in (QUERY, WRITE))
    require(type(arguments) is dict and set(arguments) == {"payload", "auth"})
    data, auth = arguments["payload"], arguments["auth"]
    fields = {"project_id"} if tool == QUERY else {"project_id", "content"}
    require(type(data) is dict and set(data) == fields)
    require(all(type(value) is str for value in data.values()))
    require(re.fullmatch(r"P[0-9]{3}", data["project_id"]))
    if tool == WRITE:
        require(data["content"].strip() and len(data["content"]) <= 1000)
    require(type(auth) is dict and set(auth) == {"v", "kid", "ts", "nonce", "tag"})
    require(type(auth["v"]) is int and auth["v"] == 1)
    require(type(auth["ts"]) is int and 0 < auth["ts"] < 2**63)
    for key, pattern in (("kid", r"[a-z0-9_-]{1,32}"),
                         ("nonce", r"[0-9a-f]{32}"), ("tag", r"[0-9a-f]{64}")):
        require(type(auth[key]) is str and re.fullmatch(pattern, auth[key]))
    return Request(tool, dict(data), Auth(**auth))


def handle(tool: str, arguments: dict, *, guard: Guard, allowed: Policy, tools: Tools) -> Reply:
    """只有认证、授权、一次性编号占用全部成功才会进入工具。"""
    try:
        req = parse(tool, arguments)
        user = guard.verify(req)
        if not allowed(user, req.tool, req.payload["project_id"]):
            return Reply("FORBIDDEN")
        guard.claim(user, req)
        return Reply("OK", tools.execute(user, req.tool, req.payload))
    except Denied as error:
        return Reply(error.code)
