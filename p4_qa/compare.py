"""对照从空报告表启动的 secure 和 optimized 两份 QA 记录。"""
import argparse
import csv
from pathlib import Path

# 固定验收基准，避免两份文件同时缺步或同时出现同一种错误却判为一致。
EXPECTED = {
    "Q01": [("OK", 0), ("OK", 1)],
    "Q02": [("AUTH_FAILED", 0)],
    "Q03": [("OK", 1), ("REPLAY", 0)],
    "Q04": [("OK", 0), ("FORBIDDEN", 0)],
    "Q05": [("FORBIDDEN", 0)],
    "Q06": [("AUTH_FAILED", 0), ("OK", 1)],
    "Q07": [("OK", 1), ("OK", 1)],
    "Q08": [("BAD_REQUEST", 0)],
}


def check(path: Path, target: str):
    with path.open(encoding="utf-8-sig", newline="") as stream:
        rows = list(csv.DictReader(stream))
    if len(rows) != sum(map(len, EXPECTED.values())):
        raise ValueError(f"{target} 步数错误，实有 {len(rows)} 步")
    count = 0
    for row, (case, step, code, delta) in zip(rows, (
        (case, i, code, delta) for case, steps in EXPECTED.items()
        for i, (code, delta) in enumerate(steps, 1)
    ), strict=True):
        required = dict(target=target, case_id=case, step=str(step), expected=code,
                        actual=code, expected_delta=str(delta), delta=str(delta),
                        before=str(count), after=str(count + delta), passed="True", detail="")
        for key, value in required.items():
            if row.get(key) != value:
                raise ValueError(f"{target} {case} 第 {step} 步，字段 {key} 不符合验收基准")
        count += delta
    print(f"{target} 通过 {len(EXPECTED)} 个用例、{len(rows)} 步，最终 {count} 条报告")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("secure", type=Path)
    parser.add_argument("optimized", type=Path)
    args = parser.parse_args()
    try:
        check(args.secure, "secure")
        check(args.optimized, "optimized")
    except (OSError, csv.Error, ValueError) as exc:
        parser.exit(1, f"对照失败：{exc}\n")
    print("两版逐步返回码与写入计数均符合相同预期")
