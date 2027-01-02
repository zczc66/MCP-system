"""从原始 CSV 重算成功样本的均值和最近秩 P95，并保留全部失败。"""
import argparse
import csv
import hashlib
import json
import re
import warnings
from itertools import product
from pathlib import Path
from statistics import mean
from tempfile import mkdtemp

from kit.contract import QUERY, WRITE

TARGETS = ("baseline", "secure", "optimized")
TOOLS = (QUERY, WRITE)
PACKAGES = ("kit", "p1_policy", "p2_mcp", "p3_security", "p5_bench")
ARCHIVED = ("p5_bench/stats.py", "p5_bench/profile.py", "p5_bench/plot.py")


def verify_sources(folder, env):
    """按采样端的换行归一化规则复核文件。清单中的字符串不作为文件路径打开。"""
    sources = env.get("source_sha256")
    if not isinstance(sources, dict) or not sources or any(
            name.partition("/")[0] not in PACKAGES or not re.fullmatch(r"\w+/\w+\.py", name)
            or not isinstance(digest, str) or not re.fullmatch("[0-9a-f]{64}", digest)
            for name, digest in sources.items()):
        raise ValueError("无效源码清单")
    revision = hashlib.sha256(json.dumps(sources, sort_keys=True).encode()).hexdigest()[:16]
    if revision != env.get("revision"):
        raise ValueError("源码清单与 revision 不符")
    root = Path(__file__).resolve().parents[1]
    files = {p.relative_to(root).as_posix(): p for package in PACKAGES
             for p in (root / package).glob("*.py") if not p.name.startswith("test_")}
    archive = folder.resolve() / "recorded-source"
    for name in ARCHIVED:
        saved = archive / name
        if saved.resolve() != saved:
            raise ValueError(f"归档源码路径异常 {name}")
        if saved.is_file():
            files[name] = saved
    changes = set(sources) ^ set(files)
    for name, path in files.items():
        if path.resolve() != path:
            raise ValueError(f"源码路径异常 {name}")
        digest = hashlib.sha256(path.read_text(encoding="utf-8").encode()).hexdigest()
        if digest != sources.get(name):
            if path.is_relative_to(archive):
                raise ValueError(f"归档源码与清单不符 {name}")
            changes.add(name)
    if changes:
        warnings.warn("当前源码与采样版本不同，请勿当作同一版本：" + "、".join(sorted(changes)))


def write_csv(path, rows):
    with Path(path).open("w", encoding="utf-8-sig", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)


def read_csv(path):
    with Path(path).open(encoding="utf-8-sig", newline="") as stream:
        return list(csv.DictReader(stream))


def metrics(rows):
    if not rows:
        raise ValueError("没有样本")
    times = sorted(int(r["elapsed_ns"]) for r in rows if int(r["success"]) == 1)
    n = len(times)
    failures = len(rows) - n
    return dict(total=len(rows), failures=failures, failure_rate=failures / len(rows),
                mean_ms=mean(times) / 1e6 if n else None,
                p95_ms=times[(95*n + 99)//100 - 1] / 1e6 if n else None)


def summarize(folder):
    folder = Path(folder)
    env = json.loads((folder / "environment.json").read_text(encoding="utf-8"))
    verify_sources(folder, env)
    if any(type(env[k]) is not int or env[k] < minimum
           for k, minimum in (("rounds", 1), ("samples", 1), ("warmup", 0))):
        raise ValueError("实验轮数、采样或预热次数无效")
    groups = env["targets"]
    if groups != list(TARGETS) and not (len(groups) == 1 and groups[0] in (*TARGETS, "mock")):
        raise ValueError("仅接受单组，或三个正式版本的完整对比")
    summary, rounds = [], []
    for target in groups:
        parts = {tool: [] for tool in TOOLS}
        for index in range(1, env["rounds"] + 1):
            path = folder / target / f"round-{index:02}.csv"
            batch = read_csv(path)
            if len(batch) != len(TOOLS) * env["samples"]:
                raise ValueError(f"{path} 样本数量不符")
            expected = set(product(TOOLS, range(1, env["samples"] + 1)))
            for row in batch:
                key = row["tool"], int(row["sample"])
                if (key not in expected or row["target"] != target or int(row["round"]) != index
                        or row["revision"] != env["revision"] or int(row["elapsed_ns"]) < 0
                        or row["success"] not in ("0", "1")
                        or (row["success"] == "1") != (row["code"] == "OK")):
                    raise ValueError(f"{path} 样本重复、无效或版本不一致")
                expected.remove(key)
            if expected:
                raise ValueError(f"{path} 样本不全")
            counts = read_csv(path.with_name(f"counts-{index:02}.csv"))
            if len(counts) != 2:
                raise ValueError(f"{path} 缺少写入量核对记录")
            for tool, check in zip(TOOLS, counts):
                subset = [r for r in batch if r["tool"] == tool]
                warmup = env["warmup"] if tool == WRITE else 0
                expected_writes = sum(int(r["success"]) for r in subset) if tool == WRITE else 0
                if (check["target"] != target or check["tool"] != tool or int(check["round"]) != index
                        or check["passed"] != "True" or int(check["before"]) != 0
                        or int(check["warmup_expected"]) != warmup
                        or int(check["measured_expected"]) != expected_writes
                        or int(check["after_warmup"]) != warmup
                        or int(check["after"]) != warmup + expected_writes):
                    raise ValueError(f"{path} 写入量与成功记录不一致")
                parts[tool].extend(subset)
                rounds.append(dict(target=target, round=index, tool=tool, **metrics(subset)))
        for tool in TOOLS:
            summary.append(dict(target=target, tool=tool, **metrics(parts[tool])))
    write_csv(folder / "rounds.csv", rounds)
    write_csv(folder / "summary.csv", summary)
    return summary


def compare(folder, summary):
    from .plot import render
    table = {(s["target"], s["tool"]): s["mean_ms"] for s in summary}
    render(summary, folder / "latency.svg")
    changes = []
    for tool in TOOLS:
        b, s, o = (table[t, tool] for t in TARGETS)
        changes.append(dict(tool=tool, overhead_ms=s-b, overhead_pct=100*(s-b)/b,
                            saved_ms=s-o, reduction_pct=100*(s-o)/s))
    write_csv(folder / "comparison.csv", changes)
    for row in changes:
        print("{tool}  安全开销 {overhead_pct:+.2f}%  优化降幅 {reduction_pct:.2f}%".format(**row))


def recompute(folder):
    """复算失败时隔离过期派生文件，保留原始记录和已通过核验的统计表。"""
    folder = Path(folder).resolve()
    if not (folder / "environment.json").is_file():
        raise ValueError("请指定包含 environment.json 的实验目录")
    outputs = [folder / n for n in ("rounds.csv", "summary.csv", "profile/stages.csv",
                                    "comparison.csv", "latency.svg")]
    if any(p.resolve() != p for p in outputs):
        raise ValueError("派生文件路径异常，请核对目录链接")
    try:
        result = summarize(folder)
        outputs = outputs[2:]
        if any(row["failures"] for row in result):
            raise ValueError("存在失败样本，仅生成统计表，请先检查原始记录")
        if (folder / "profile").exists():
            from .profile import stage_summary
            stage_summary(folder / "profile")
        if len(result) == 6:
            compare(folder, result)
        else:
            print(*result, sep="\n")
    except Exception:
        stale = [p for p in outputs if p.is_file()]
        if stale:
            backup = Path(mkdtemp(prefix="previous-", dir=folder))
            for path in stale:
                path.rename(backup / path.name)
            print("复算未完成，旧表和图已移至", backup)
        raise


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    recompute(parser.parse_args().folder)
