"""沿用团队的基础版、安全版，仅为优化版启动独立的 MCP 服务端。"""
import secrets
import sys
from contextlib import asynccontextmanager, nullcontext
from datetime import timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

from kit.contract import QUERY, WRITE
from p2_mcp.live import LocalLab, decode, open_lab as team_lab
from p2_mcp.records import record
from p2_mcp.tools import make_tools
from p3_security.factory import make_signer


def open_lab(target, *, output=None, timeout=15):
    if target == "optimized":
        return _open_optimized(output, timeout)
    return team_lab(target, output=output, timeout=timeout)


@asynccontextmanager
async def _open_optimized(output, timeout):
    keys = {name: secrets.token_bytes(32) for name in ("alice", "bob")}
    alice, bob = (make_signer(name, key) for name, key in keys.items())
    env = {"PYTHONUTF8": "1", **{"LAB_" + name: key.hex() for name, key in keys.items()}}
    storage = TemporaryDirectory(prefix="p5-") if output is None else nullcontext(output)
    with storage as folder:
        root = Path(folder).resolve()
        params = StdioServerParameters(command=sys.executable, env=env,
                                       cwd=str(Path(__file__).resolve().parents[1]),
                                       args=["-m", "p5_bench.server", str(root)])
        async with stdio_client(params) as streams:
            async with ClientSession(*streams, read_timeout_seconds=timedelta(seconds=timeout)) as session:
                await session.initialize()
                names = sorted(t.name for t in (await session.list_tools()).tools)
                if names != sorted([QUERY, WRITE]):
                    raise RuntimeError(f"工具清单异常 {names}")
                observer = make_tools(root / "reports.sqlite")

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
                            record(root, "optimized", req.tool, status, start)

                yield LocalLab(alice, bob, send, observer.count_reports, observer.read_report)
