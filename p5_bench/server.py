"""优化版 stdio 进程。工具定义、入口校验、策略和业务沿用团队实现。"""
import asyncio
import json
import os
import sqlite3
import sys
from dataclasses import asdict
from pathlib import Path

from mcp import types
from mcp.server import Server
from mcp.server.stdio import stdio_server

from kit.contract import QUERY, WRITE
from kit.gateway import handle
from p1_policy.rules import allowed
from p2_mcp.server import describe
from p2_mcp.tools import make_tools
from .optimized import optimized_guard


async def serve(folder):
    keys = {user: bytes.fromhex(os.environ.pop("LAB_" + user)) for user in ("alice", "bob")}
    tools = make_tools(folder / "reports.sqlite")
    server = Server("project-reports")

    @server.list_tools()
    async def available():
        return [describe(QUERY, "查询项目合计"), describe(WRITE, "写入项目报告")]

    @server.call_tool(validate_input=False)
    async def dispatch(name, arguments):
        if name not in (QUERY, WRITE):
            raise ValueError("未知工具")
        try:
            reply = handle(name, arguments, guard=guard, allowed=allowed, tools=tools)
        except sqlite3.Error:
            error = types.TextContent(type="text", text="STORAGE_ERROR")
            return types.CallToolResult(content=[error], isError=True)
        content = types.TextContent(type="text", text=json.dumps(asdict(reply), ensure_ascii=False))
        return types.CallToolResult(content=[content], isError=reply.code != "OK")

    with optimized_guard(keys, folder / "replay.sqlite") as guard:
        async with stdio_server() as streams:
            await server.run(*streams, server.create_initialization_options())


if __name__ == "__main__":
    asyncio.run(serve(Path(sys.argv[1])))
