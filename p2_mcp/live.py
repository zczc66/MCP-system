"""Local test fixture for the real MCP transport."""
import json
from time import perf_counter
from contextlib import nullcontext
from .records import record
import secrets
import sys
from contextlib import asynccontextmanager
from dataclasses import dataclass
from datetime import timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Callable

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

from kit.contract import Lab, QUERY, WRITE, Reply
from .tools import make_tools


@dataclass(frozen=True)
class LocalLab(Lab):
    read_report: Callable[[int], tuple | None]


def decode(result):
    if len(result.content) != 1 or result.content[0].type != "text":
        raise RuntimeError("MCP 结果格式异常")
    if result.isError and result.content[0].text == "STORAGE_ERROR":
        raise RuntimeError("数据库操作失败，请检查文件锁和写权限")
    try:
        obj = json.loads(result.content[0].text)
        if (type(obj) is not dict or set(obj) != {"code", "data"}
                or type(obj["data"]) is not dict or type(obj["code"]) is not str
                or result.isError != (obj["code"] != "OK")):
            raise ValueError
        return Reply(**obj)
    except ValueError as exc:
        raise RuntimeError("MCP 返回异常，不能计为安全拒绝") from exc


@asynccontextmanager
async def open_lab(target, *, output=None, timeout=15):
    env = {"PYTHONUTF8": "1"}
    if target == "baseline":
        from .baseline import Placeholder
        alice = bob = Placeholder()  # Fixed test account for both fixture slots.
    elif target == "secure":
        from p3_security.factory import make_signer
        keys = {user: secrets.token_bytes(32) for user in ("alice", "bob")}
        alice, bob = (make_signer(user, key) for user, key in keys.items())
        env.update({"LAB_" + user: key.hex() for user, key in keys.items()})
    else:
        raise NotImplementedError(f"未接入目标 {target}")

    storage = TemporaryDirectory(prefix="p2-") if output is None else nullcontext(str(output))
    with storage as folder:
        params = StdioServerParameters(command=sys.executable, env=env,
                                       cwd=str(Path(__file__).resolve().parents[1]),
                                       args=["-m", "p2_mcp.server", target, folder])
        async with stdio_client(params) as streams:
            async with ClientSession(*streams, read_timeout_seconds=timedelta(seconds=timeout)) as session:
                await session.initialize()
                names = sorted(t.name for t in (await session.list_tools()).tools)
                if names != sorted([QUERY, WRITE]):
                    raise RuntimeError(f"工具清单异常 {names}")
                observer = make_tools(Path(folder) / "reports.sqlite")

                async def send(req):
                    if req.tool not in names:
                        raise ValueError(f"未知工具 {req.tool}")
                    start = perf_counter()
                    status = "TRANSPORT_ERROR"
                    try:
                        reply = decode(await session.call_tool(req.tool, req.arguments()))
                        status = reply.code
                        return reply
                    except RuntimeError as exc:
                        status = "STORAGE_ERROR" if "数据库" in str(exc) else "PROTOCOL_ERROR"
                        raise
                    finally:
                        if output is not None:
                            record(output, target, req.tool, status, start)

                yield LocalLab(alice, bob, send, observer.count_reports, observer.read_report)
