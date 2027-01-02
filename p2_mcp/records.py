"""Per-demo files. No request payloads or authentication fields in traces."""
import csv
import json
import sqlite3
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path
from time import perf_counter
from uuid import uuid4

ROOT = Path(__file__).resolve().parents[1] / "results"


def create_run():
    name = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ-") + uuid4().hex[:8]
    path = ROOT / name
    path.mkdir(parents=True)
    print("实验目录", path)
    return path


def record(folder, target, tool, status, start):
    event = dict(utc=datetime.now(timezone.utc).isoformat(), target=target,
                 tool=tool, status=status, elapsed_ms=round((perf_counter()-start)*1000, 3))
    with (folder / "calls.jsonl").open("a", encoding="utf8") as stream:
        print(json.dumps(event), file=stream)


def inspect_run(name=None, export=False):
    runs = sorted(p for p in ROOT.glob("*") if p.is_dir() and not p.is_symlink()
                  and (p / "reports.sqlite").is_file()
                  and (name is None or p.name == name))
    if not runs:
        raise FileNotFoundError("未找到实验，请先运行 demo")
    folder = runs[-1]
    print("实验目录", folder)
    uri = (folder / "reports.sqlite").as_uri() + "?mode=ro"
    with closing(sqlite3.connect(uri, uri=True)) as db:
        rows = db.execute("SELECT id,project_id,author,content FROM reports ORDER BY id").fetchall()
    for row in rows:
        print(*row)
    print("报告数", len(rows))
    if export:
        dest = folder / "reports.csv"
        with dest.open("w", newline="", encoding="utf-8-sig") as stream:
            writer = csv.writer(stream)
            writer.writerow(["id", "project_id", "author", "content"])
            for row in rows:
                writer.writerow(["'" + v if isinstance(v, str) and v.lstrip().startswith(("=", "+", "-", "@"))
                                 else v for v in row])
        print("已导出", dest)


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser()
    parser.add_argument("--run")
    parser.add_argument("--export", action="store_true")
    args = parser.parse_args()
    try:
        inspect_run(args.run, args.export)
    except (OSError, sqlite3.Error) as exc:
        parser.exit(1, f"读取或导出失败 {exc}\n")
