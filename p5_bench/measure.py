"""每条请求从 seal 到 Reply 返回计时。启动、回读、打印和落盘均在计时区外。"""
import hashlib
import json
import os
import platform
import sqlite3
import sys
from datetime import datetime, timezone
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path
from time import perf_counter_ns

from kit.contract import Lab, PROJECT, QUERY, WRITE
from .stats import TARGETS, TOOLS, summarize, write_csv

TEXT = "项目合计 120"
WARMUP = 20
SAMPLES = 200
ROUNDS = 5


def experiment(targets, rounds, warmup, samples, folder=None):
    if (not targets or any(t not in (*TARGETS, "mock") for t in targets)
            or ("mock" in targets and len(targets) > 1)
            or min(rounds, samples) < 1 or warmup < 0):
        raise ValueError("无效目标或实验参数")
    now = datetime.now(timezone.utc)
    if folder is None:
        kind = targets[0] if len(targets) == 1 else "benchmark"
        folder = Path("results") / kind / now.strftime("%Y%m%dT%H%M%S%fZ")
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=False)
    root = Path(__file__).resolve().parents[1]
    sources = {}
    for package in ("kit", "p1_policy", "p2_mcp", "p3_security", "p5_bench"):
        for path in sorted((root / package).glob("*.py")):
            if not path.name.startswith("test_"):
                data = path.read_text(encoding="utf-8").encode()
                sources[path.relative_to(root).as_posix()] = hashlib.sha256(data).hexdigest()
    revision = hashlib.sha256(json.dumps(sources, sort_keys=True).encode()).hexdigest()[:16]
    packages = {}
    for line in (root / "requirements.txt").read_text(encoding="utf-8").splitlines():
        if "==" in line:
            name = line.split("==")[0]
            try:
                packages[name] = version(name)
            except PackageNotFoundError:
                packages[name] = None
    env = dict(start_utc=now.isoformat(), revision=revision, targets=targets,
               transport="mock" if "mock" in targets else "MCP stdio",
               rounds=rounds, warmup=warmup, samples=samples, concurrency=1,
               project=PROJECT, content_chars=len(TEXT), python=sys.version.split()[0],
               os=platform.platform(), cpu=platform.processor(), logical_cpus=os.cpu_count(),
               sqlite=sqlite3.sqlite_version, packages=packages, source_sha256=sources)
    (folder / "environment.json").write_text(json.dumps(env, indent=2), encoding="utf-8")
    print("本次输出", folder, flush=True)
    return folder, revision


async def sample(lab: Lab, tool: str):
    if tool not in TOOLS:
        raise ValueError(tool)
    payload = {"project_id": PROJECT}
    if tool == WRITE:
        payload["content"] = TEXT
    start = perf_counter_ns()
    try:
        req = lab.bob.seal(tool, payload)
        reply = await lab.send(req)
    except Exception as exc:
        # 无法确认结果时不重发。只记录异常类型，避免日志包含凭据。
        return dict(elapsed_ns=perf_counter_ns()-start, code="ERROR_" + type(exc).__name__, success=0)
    elapsed = perf_counter_ns() - start
    code = reply.code
    if code == "OK":
        if tool == QUERY:
            valid = reply.data == {"project_id": PROJECT, "total": 120} and type(reply.data["total"]) is int
        else:
            rid = reply.data.get("report_id")
            valid = type(rid) is int and rid > 0
        if not valid:
            code = "INVALID_REPLY"
    return dict(elapsed_ns=elapsed, code=code, success=int(code == "OK"))


async def measure_round(lab: Lab, tool: str, n: int, warmup: int = WARMUP):
    if n < 1 or warmup < 0:
        raise ValueError("无效采样次数")
    before = lab.count_reports(PROJECT)
    for _ in range(warmup):
        warm = await sample(lab, tool)
        if not warm["success"]:
            raise RuntimeError(f"{tool} 预热失败 {warm['code']}")
    start = lab.count_reports(PROJECT)
    rows = [await sample(lab, tool) for _ in range(n)]
    after = lab.count_reports(PROJECT)
    valid = sum(r["success"] for r in rows)
    check = dict(before=before, after_warmup=start, after=after,
                 warmup_expected=warmup if tool == WRITE else 0,
                 measured_expected=valid if tool == WRITE else 0)
    check["passed"] = (start-before == check["warmup_expected"]
                       and after-start == check["measured_expected"])
    return rows, check


async def collect(lab, target, folder, revision, index, warmup, samples):
    if lab.count_reports(PROJECT) != 0:
        raise RuntimeError("本轮必须使用空报告库")
    rows, checks = [], []
    path = folder / target
    path.mkdir(exist_ok=True)
    for tool in TOOLS:
        batch, check = await measure_round(lab, tool, samples, warmup)
        rows.extend(dict(target=target, revision=revision, round=index, tool=tool,
                         sample=i, **record) for i, record in enumerate(batch, 1))
        checks.append(dict(target=target, round=index, tool=tool, **check))
    write_csv(path / f"round-{index:02}.csv", rows)
    write_csv(path / f"counts-{index:02}.csv", checks)
    if not all(c["passed"] for c in checks):
        raise RuntimeError(f"{target} 第 {index} 轮写入量不符，已保留原始记录")
    print(f"{target} 第 {index} 轮，正式调用 {len(rows)}，失败 "
          f"{sum(not row['success'] for row in rows)}，写入增量核对通过", flush=True)


async def run(lab: Lab, target: str) -> None:
    """兼容团队 run.py，在已打开的会话内采一轮。完整实验用 suite。"""
    folder, rev = experiment([target], 1, WARMUP, SAMPLES)
    await collect(lab, target, folder, rev, 1, WARMUP, SAMPLES)
    results = summarize(folder)
    for row in results:
        print(row)
    if any(row["failures"] for row in results):
        raise RuntimeError("存在失败样本，请检查本轮 CSV")
