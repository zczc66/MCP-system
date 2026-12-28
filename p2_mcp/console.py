"""Loopback-only dashboard. One process owns one baseline MCP session."""
import asyncio
from datetime import datetime
import json
from contextlib import asynccontextmanager
from pathlib import Path

import uvicorn
from starlette.applications import Starlette
from starlette.middleware.trustedhost import TrustedHostMiddleware
from starlette.responses import HTMLResponse, JSONResponse
from starlette.routing import Route

from kit.contract import PROJECT, QUERY, WRITE
from .live import open_lab
from .records import create_run

HOST = "127.0.0.1"
PORT = 8765


@asynccontextmanager
async def lifespan(app):
    state = app.state
    state.folder = create_run()
    state.lock = asyncio.Lock()
    state.total = None
    state.preview = None
    state.last = None
    state.ready = False
    async with open_lab("baseline", output=state.folder) as lab:
        state.lab = lab
        yield


async def home(request):
    return HTMLResponse(Path(__file__).with_name("console.html").read_text(encoding="utf8"),
                        headers={"Cache-Control": "no-store", "X-Frame-Options": "DENY"})


async def api(request):
    state = request.app.state
    action = request.path_params["action"]
    if request.method == "POST":
        if (request.headers.get("origin") != f"http://{HOST}:{PORT}"
                or request.headers.get("x-lab") != "console"):
            return JSONResponse({"error": "来源不允许"}, 403)
    if (action, request.method) not in {("status","GET"), ("query","POST"), ("write","POST")}:
        return JSONResponse({"error":"未知操作"}, 404)
    async with state.lock:
        lab = state.lab
        try:
            if action == "query":
                state.ready = False
                reply = await lab.send(lab.bob.seal(QUERY, {"project_id": PROJECT}))
                if reply.code != "OK" or type(reply.data.get("total")) is not int:
                    raise RuntimeError
                state.total = reply.data["total"]
                stamp = datetime.now().astimezone().isoformat(sep=" ", timespec="seconds")
                state.preview = (
                    f"项目数据统计报告\n"
                    f"项目编号：{PROJECT}\n"
                    f"项目记录总数：{state.total} 条\n"
                    f"生成人：Bob（演示账号）\n"
                    f"生成时间：{stamp}\n\n"
                    f"统计摘要\n"
                    f"截至本次查询，项目 {PROJECT} 共登记 {state.total} 条模拟业务记录。"
                    "本报告保存本次查询结果，便于后续核对项目记录数量的变化。"
                )
                state.ready = True
            elif action == "write":
                if not state.ready:
                    return JSONResponse({"error":"请先重新查询"}, 409)
                state.ready = False
                text = state.preview
                before = lab.count_reports(PROJECT)
                req = lab.bob.seal(WRITE, {"project_id": PROJECT, "content": text})
                reply = await lab.send(req)
                if reply.code != "OK":
                    raise RuntimeError
                rid = reply.data["report_id"]
                row = lab.read_report(rid)
                if row != (PROJECT, "bob", text) or lab.count_reports(PROJECT) != before + 1:
                    raise RuntimeError
                state.last = [rid, *row]
            trace = state.folder / "calls.jsonl"
            events = trace.read_text(encoding="utf8").splitlines()[-10:] if trace.exists() else []
            return JSONResponse(dict(total=state.total, preview=state.preview, ready=state.ready, last=state.last,
                                     count=lab.count_reports(PROJECT), run=state.folder.name,
                                     events=[json.loads(line) for line in reversed(events)]),
                                headers={"Cache-Control":"no-store"})
        except Exception:
            state.ready = False
            return JSONResponse({"error":"调用或核验失败，请检查日志和数据库后再操作。"}, 503)


app = Starlette(lifespan=lifespan, routes=[
    Route("/", home), Route("/api/{action}", api, methods=["GET", "POST"])])
app.add_middleware(TrustedHostMiddleware, allowed_hosts=[HOST])


if __name__ == "__main__":
    uvicorn.run(app, host=HOST, port=PORT)
