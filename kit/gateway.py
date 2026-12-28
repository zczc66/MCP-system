"""两种环境共用的服务端调用顺序。由 1 号维护，2 号在 MCP 回调中调用。"""
from __future__ import annotations

import re

from kit.contract import Auth, Denied, Guard, Policy, QUERY, Reply, Request, Tools, WRITE


def parse(tool: str, arguments: dict) -> Request:
    def require(condition: object) -> None:
        if not condition:
            raise Denied("BAD_REQUEST")

    require(type(tool) is str and tool in (QUERY, WRITE))
    require(type(arguments) is dict and set(arguments) == {"payload", "auth"})
    data, auth = arguments["payload"], arguments["auth"]
    fields = {"project_id"} if tool == QUERY else {"project_id", "content"}
    require(type(data) is dict and set(data) == fields)
    require(all(type(value) is str for value in data.values()))
    require(re.fullmatch(r"P[0-9]{3}", data["project_id"]))
    if tool == WRITE:
        content = data["content"]
        require(1 <= len(content) <= 1000 and content.strip())
        # 拒绝无法按组内约定编码为 UTF-8 的孤立代理码位。
        require(not re.search(r"[\ud800-\udfff]", content))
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
        if allowed(user, req.tool, req.payload["project_id"]) is not True:
            return Reply("FORBIDDEN")
        # claim 成功返回 None，重复时抛 Denied。错误接入的返回值也不能放行。
        if guard.claim(user, req) is not None:
            raise TypeError("Guard.claim 成功时应返回 None")
        return Reply("OK", tools.execute(user, req.tool, req.payload))
    except Denied as error:
        return Reply(error.code)
