"""独立定位本机各步骤的耗时。此处无 SDK，不计入端到端统计。"""
import argparse
import csv
import json
import secrets
from contextlib import nullcontext
from pathlib import Path
from statistics import mean
from tempfile import TemporaryDirectory
from time import perf_counter_ns as tick

from kit.contract import PROJECT, QUERY, WRITE
from kit.gateway import parse
from p1_policy.rules import allowed
from .stats import read_csv, write_csv
from p2_mcp.tools import make_tools
from p3_security.factory import make_guard, make_signer
from .optimized import optimized_guard

STAGES = ("seal", "arguments_parse", "verify", "allowed", "claim", "execute")


def trace(signer, guard, tools, tool):
    payload = {"project_id": PROJECT}
    if tool == WRITE:
        payload["content"] = "项目合计 120"
    t0 = tick()
    req = signer.seal(tool, payload)
    t1 = tick()
    req = parse(tool, req.arguments())
    t2 = tick()
    user = guard.verify(req)
    t3 = tick()
    permitted = allowed(user, tool, PROJECT)
    t4 = tick()
    if permitted is not True:
        raise RuntimeError("授权失败")
    claimed = guard.claim(user, req)
    t5 = tick()
    if claimed is not None:
        raise RuntimeError("去重登记异常")
    reply = tools.execute(user, tool, req.payload)
    t6 = tick()
    if (tool == QUERY and reply != {"project_id": PROJECT, "total": 120}) or (
            tool == WRITE and type(reply.get("report_id")) is not int):
        raise RuntimeError("业务返回异常")
    times = (t0, t1, t2, t3, t4, t5, t6)
    return [b - a for a, b in zip(times, times[1:])]


def profile(target, output, rounds=5, warmup=20, samples=200):
    if target not in ("secure", "reuse", "optimized") or min(samples, rounds) < 1 or warmup < 0:
        raise ValueError("无效环境或采样参数")
    output = Path(output)
    output.parent.mkdir(parents=True, exist_ok=True)
    with output.open("x", encoding="utf-8", newline="") as stream:
        writer = csv.writer(stream)
        writer.writerow(["target", "round", "tool", "sample", *(s + "_ns" for s in STAGES)])
        for r in range(1, rounds + 1):
            with TemporaryDirectory() as folder:
                root = Path(folder)
                key = secrets.token_bytes(32)
                signer = make_signer("bob", key)
                keys = {"bob": key, "alice": secrets.token_bytes(32)}
                path = root / "replay.sqlite"
                tools = make_tools(root / "reports.sqlite")
                context = (nullcontext(make_guard(keys, path)) if target == "secure"
                           else optimized_guard(keys, path, wal=target == "optimized"))
                with context as guard:
                    for tool in (QUERY, WRITE):
                        for _ in range(warmup):
                            trace(signer, guard, tools, tool)
                        rows = [trace(signer, guard, tools, tool) for _ in range(samples)]
                        if tools.count_reports(PROJECT) != (0 if tool == QUERY else samples + warmup):
                            raise RuntimeError("分段测量的写入量异常")
                        writer.writerows([target, r, tool, i, *row] for i, row in enumerate(rows, 1))
                        us = [round(mean(stage) / 1000, 2) for stage in zip(*rows)]
                        print(target, r, tool, "µs", dict(zip(STAGES, us)))


def stage_summary(folder):
    """按套件参数逐项核对分段记录，再计算各阶段平均毫秒数。"""
    folder = Path(folder)
    env = json.loads((folder.parent / "environment.json").read_text(encoding="utf-8"))
    rounds, samples = env["rounds"], env["samples"]
    if type(rounds) is not int or type(samples) is not int or min(rounds, samples) < 1:
        raise ValueError("分段轮数或采样次数无效")
    summary = []
    for mode in ("secure", "reuse", "optimized"):
        rows = read_csv(folder / f"{mode}.csv")
        if len(rows) != rounds * samples * 2:
            raise ValueError(f"{mode} 分段样本数量不符")
        seen = set()
        for row in rows:
            r, tool, i = int(row["round"]), row["tool"], int(row["sample"])
            if (row["target"] != mode or tool not in (QUERY, WRITE)
                    or not 1 <= r <= rounds or not 1 <= i <= samples or (r, tool, i) in seen
                    or any(int(row[s + "_ns"]) < 0 for s in STAGES)):
                raise ValueError(f"{mode} 第 {r} 轮 {tool} 分段样本 {i} 重复或无效")
            seen.add((r, tool, i))
        for tool in (QUERY, WRITE):
            batch = [r for r in rows if r["target"] == mode and r["tool"] == tool]
            timings = {s + "_ms": mean(int(r[s + "_ns"]) for r in batch) / 1e6
                       for s in STAGES}
            summary.append(dict(target=mode, tool=tool, total=len(batch), **timings))
    write_csv(folder / "stages.csv", summary)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("target", choices=("secure", "reuse", "optimized"))
    parser.add_argument("output", type=Path)
    parser.add_argument("--rounds", type=int, default=5)
    parser.add_argument("--warmup", type=int, default=20)
    parser.add_argument("--samples", type=int, default=200)
    profile(**vars(parser.parse_args()))
