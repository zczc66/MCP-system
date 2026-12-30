"""3 号个人贡献演示脚本：python -X utf8 -m p3_security.demo。

使用真实 3 号认证与持久化去重、1 号权限表、公共网关和 2 号 SQLite 业务库，
在独立临时目录中依次演示正常流程与各类安全拦截（不含真实 MCP stdio 传输）。
"""
from __future__ import annotations

import secrets
import sqlite3
import threading
import unicodedata
from contextlib import closing
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory

from kit.contract import PROJECT, QUERY, WRITE
from kit.gateway import handle
from p1_policy.rules import allowed
from p2_mcp.tools import make_tools
from p3_security.factory import MIN_KEY_BYTES, make_guard, make_signer
from p3_security.replay import ReplayStore


class DemoClock:
    def __init__(self, now: int = 1_800_000_000) -> None:
        self.now = now

    def __call__(self) -> int:
        return self.now


def main() -> None:
    print("3 号安全模块本地演示（真实 HMAC-SHA256、SQLite 去重库、1 号权限表、2 号业务库）")
    print("-" * 76)

    with TemporaryDirectory(prefix="p3-demo-") as folder:
        root = Path(folder)
        replay_db = root / "replay.sqlite"
        reports_db = root / "reports.sqlite"
        clock = DemoClock()

        keys = {
            "alice": secrets.token_bytes(MIN_KEY_BYTES),
            "bob": secrets.token_bytes(MIN_KEY_BYTES),
        }
        alice = make_signer("alice", keys["alice"], clock=clock)
        bob = make_signer("bob", keys["bob"], clock=clock)
        eve = make_signer("eve", secrets.token_bytes(MIN_KEY_BYTES), clock=clock)
        guard = make_guard(keys, replay_db, clock=clock)
        tools = make_tools(reports_db)
        store = ReplayStore(replay_db)

        def send(req, active_guard=None):
            return handle(
                req.tool,
                req.arguments(),
                guard=active_guard or guard,
                allowed=allowed,
                tools=tools,
            )

        def pad(text: str, width: int) -> str:
            display = sum(2 if unicodedata.east_asian_width(ch) in ("W", "F") else 1 for ch in text)
            return text + " " * max(0, width - display)

        def show(label: str, code: str, delta_reports: int, delta_nonces: int) -> None:
            print(f"{pad(label, 24)} | 返回 {code:<16} | 报告 +{delta_reports} | 去重表 +{delta_nonces}")

        # 1. 正常查询与写入
        r0, n0 = tools.count_reports(PROJECT), store.count()
        q_reply = send(bob.seal(QUERY, {"project_id": PROJECT}))
        show("1. bob 正常查询", q_reply.code, tools.count_reports(PROJECT) - r0, store.count() - n0)

        r0, n0 = tools.count_reports(PROJECT), store.count()
        w1 = bob.seal(WRITE, {"project_id": PROJECT, "content": f"项目合计 {q_reply.data['total']}"})
        w1_reply = send(w1)
        show("2. bob 正常写入", w1_reply.code, tools.count_reports(PROJECT) - r0, store.count() - n0)

        # 2. 内容篡改拦截，且不消耗合法 nonce
        r0, n0 = tools.count_reports(PROJECT), store.count()
        w2 = bob.seal(WRITE, {"project_id": PROJECT, "content": "原始合规报告"})
        tampered = replace(w2, payload={**w2.payload, "content": "被篡改的正文"})
        t_reply = send(tampered)
        show("3. 正文被篡改", t_reply.code, tools.count_reports(PROJECT) - r0, store.count() - n0)

        r0, n0 = tools.count_reports(PROJECT), store.count()
        w2_reply = send(w2)
        show("   原请求仍可执行", w2_reply.code, tools.count_reports(PROJECT) - r0, store.count() - n0)

        # 3. 跨工具替换与未知身份
        r0, n0 = tools.count_reports(PROJECT), store.count()
        q_for_swap = bob.seal(QUERY, {"project_id": PROJECT})
        swapped = replace(q_for_swap, tool=WRITE, payload={"project_id": PROJECT, "content": "跨工具"})
        s_reply = send(swapped)
        show("4. 跨工具替换", s_reply.code, tools.count_reports(PROJECT) - r0, store.count() - n0)

        r0, n0 = tools.count_reports(PROJECT), store.count()
        e_reply = send(eve.seal(QUERY, {"project_id": PROJECT}))
        show("5. 未知身份 eve", e_reply.code, tools.count_reports(PROJECT) - r0, store.count() - n0)

        # 4. 越权写入不占号
        r0, n0 = tools.count_reports(PROJECT), store.count()
        a_reply = send(alice.seal(WRITE, {"project_id": PROJECT, "content": "只读用户尝试写入"}))
        show("6. alice 越权写入", a_reply.code, tools.count_reports(PROJECT) - r0, store.count() - n0)

        # 5. 时间窗口边界（可控时钟）
        origin = clock.now
        timed_req = bob.seal(QUERY, {"project_id": PROJECT})
        clock.now = origin + 60
        r0, n0 = tools.count_reports(PROJECT), store.count()
        ok60 = send(timed_req)
        show("7. 时间边界 +60s", ok60.code, tools.count_reports(PROJECT) - r0, store.count() - n0)

        expired_req = bob.seal(WRITE, {"project_id": PROJECT, "content": "超窗写请求"})
        clock.now = origin + 121  # 相对签发时间 (origin+60) 偏移 +61s
        r0, n0 = tools.count_reports(PROJECT), store.count()
        exp_reply = send(expired_req)
        show("8. 时间超窗 +61s", exp_reply.code, tools.count_reports(PROJECT) - r0, store.count() - n0)
        clock.now = origin

        # 6. 单次重放与 16 线程并发重放
        r0, n0 = tools.count_reports(PROJECT), store.count()
        rep_reply = send(w1)
        show("9. 单次重复提交", rep_reply.code, tools.count_reports(PROJECT) - r0, store.count() - n0)

        workers = 16
        barrier = threading.Barrier(workers)
        concurrent_req = bob.seal(WRITE, {"project_id": PROJECT, "content": "16 线程并发重放"})
        codes: list[str] = []
        lock = threading.Lock()

        def worker() -> None:
            barrier.wait(timeout=5)
            reply = send(concurrent_req)
            with lock:
                codes.append(reply.code)

        r0, n0 = tools.count_reports(PROJECT), store.count()
        threads = [threading.Thread(target=worker) for _ in range(workers)]
        for t in threads:
            t.start()
        for t in threads:
            t.join(timeout=10)
        summary = f"OK={codes.count('OK')},REPLAY={codes.count('REPLAY')}"
        show("10. 16 线程并发重放", summary, tools.count_reports(PROJECT) - r0, store.count() - n0)

        # 7. 重启校验器实例（重开同一 replay.sqlite）后重放仍被拦截
        reopened_guard = make_guard(keys, replay_db, clock=clock)
        r0, n0 = tools.count_reports(PROJECT), store.count()
        reopen_reply = send(concurrent_req, active_guard=reopened_guard)
        show("11. 重开去重库重放", reopen_reply.code, tools.count_reports(PROJECT) - r0, store.count() - n0)

        # 8. 去重库故障（失败关闭，绝不写入业务表）
        r0 = tools.count_reports(PROJECT)
        with closing(sqlite3.connect(replay_db)) as db, db:
            db.execute("DROP TABLE used_nonces")
        fault_req = bob.seal(WRITE, {"project_id": PROJECT, "content": "故障时不得写入"})
        try:
            send(fault_req, active_guard=reopened_guard)
            fault_status = "UNEXPECTED_OK"
        except sqlite3.Error as exc:
            fault_status = type(exc).__name__
        print(f"{pad('12. 去重库故障阻断', 24)} | 异常 {fault_status:<16} | 报告 +{tools.count_reports(PROJECT) - r0} | 业务已阻断")

        print("-" * 76)
        print(
            f"演示汇总：报告总数 = {tools.count_reports(PROJECT)} 条（预期 3 条：w1、w2、并发首条），"
            "真实 MCP 端到端请运行 python run.py demo --target secure"
        )


if __name__ == "__main__":
    main()
