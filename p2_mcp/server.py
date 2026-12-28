"""Local stdio server. Only the launcher selects the configuration."""
import asyncio
import json
import os
import sys
import sqlite3
from dataclasses import asdict
from pathlib import Path

from mcp import types
from mcp.server import Server
from mcp.server.stdio import stdio_server

from kit.contract import QUERY, WRITE
from kit.gateway import handle
from .tools import make_tools


def schema(fields):
    return dict(type="object", properties=fields, required=list(fields), additionalProperties=False)


def describe(name, description):
    fields = {"project_id": {"type": "string", "pattern": "^P[0-9]{3}$"}}
    if name == WRITE:
        fields["content"] = dict(type="string", minLength=1, maxLength=1000)
    auth = schema({key: {"type": "integer" if key in ("v", "ts") else "string"}
                   for key in ("v", "kid", "ts", "nonce", "tag")})
    return types.Tool(name=name, description=description,
                      inputSchema=schema({"payload": schema(fields), "auth": auth}))


async def serve(target, folder):
    if target == "baseline":
        from .baseline import FixedAccount, allowed
        guard = FixedAccount()
    elif target == "secure":
        from p1_policy.rules import allowed
        from p3_security.factory import make_guard
        keys = {user: bytes.fromhex(os.environ.pop("LAB_" + user)) for user in ("alice", "bob")}
        guard = make_guard(keys, folder / "replay.sqlite")
    else:
        raise ValueError(target)
    tools = make_tools(folder / "reports.sqlite")
    server = Server("project-reports")

    @server.list_tools()
    async def available():
        return [describe(QUERY, "查询项目合计"), describe(WRITE, "写入项目报告")]

    # Preserve original JSON types and let the shared parser return BAD_REQUEST.
    @server.call_tool(validate_input=False)
    async def dispatch(name, arguments):
        if name not in (QUERY, WRITE):
            raise ValueError("Unknown tool")
        try:
            reply = handle(name, arguments, guard=guard, allowed=allowed, tools=tools)
        except sqlite3.Error:
            error = types.TextContent(type="text", text="STORAGE_ERROR")
            return types.CallToolResult(content=[error], isError=True)
        content = types.TextContent(type="text", text=json.dumps(asdict(reply), ensure_ascii=False))
        return types.CallToolResult(content=[content], isError=reply.code != "OK")

    async with stdio_server() as streams:
        await server.run(*streams, server.create_initialization_options())


if __name__ == "__main__":
    asyncio.run(serve(sys.argv[1], Path(sys.argv[2])))
