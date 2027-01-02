"""按轮换顺序在干净的真实 MCP 会话中完成三组对比。"""
import argparse
import asyncio
from pathlib import Path

from .measure import ROUNDS, SAMPLES, WARMUP, collect, experiment
from .profile import profile, stage_summary
from .stats import TARGETS, compare, summarize


async def suite(rounds=ROUNDS, warmup=WARMUP, samples=SAMPLES, output=None, stages=False):
    from .transport import open_lab
    folder, revision = experiment(TARGETS, rounds, warmup, samples, output)
    for i in range(rounds):
        shift = i % len(TARGETS)
        for target in TARGETS[shift:] + TARGETS[:shift]:
            async with open_lab(target) as lab:
                await collect(lab, target, folder, revision, i+1, warmup, samples)
    results = summarize(folder)
    if any(r["failures"] for r in results):
        raise RuntimeError("存在失败样本，仅生成统计表，请先检查原始记录")
    compare(folder, results)
    if stages:
        for mode in ("secure", "reuse", "optimized"):
            profile(mode, folder / "profile" / f"{mode}.csv", rounds, warmup, samples)
        stage_summary(folder / "profile")
    return folder


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--rounds", type=int, default=ROUNDS)
    parser.add_argument("--warmup", type=int, default=WARMUP)
    parser.add_argument("--samples", type=int, default=SAMPLES)
    parser.add_argument("--output", type=Path, help="指定尚不存在的目录")
    parser.add_argument("--stages", action="store_true", help="另跑进程内分段计时")
    asyncio.run(suite(**vars(parser.parse_args())))
