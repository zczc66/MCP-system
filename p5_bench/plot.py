"""用标准库将三组正式测量的汇总表绘制为可缩放的中文对比图。"""
import argparse
import csv
import math
from pathlib import Path

from kit.contract import QUERY, WRITE

TOOLS = {QUERY: "查询数据", WRITE: "写入报告"}
VERSIONS = {
    "baseline": ("基础版", "#64748B"),
    "secure": ("安全版", "#245BAB"),
    "optimized": ("优化版", "#007D69"),
}
PANELS = (("mean_ms", "平均时延", 286), ("p95_ms", "第 95 百分位时延（P95）", 786))


def _validate(rows):
    table = {}
    for row in rows:
        tool, target = key = row["tool"], row["target"]
        if tool not in TOOLS or target not in VERSIONS or key in table:
            raise ValueError(f"非正式组或重复分组：{key}")
        total = int(str(row["total"]))
        if total <= 0 or int(str(row["failures"])) != 0:
            raise ValueError(f"样本为空或存在失败，请先检查原始记录：{key}")
        values = {metric: float(row[metric]) for metric, _, _ in PANELS}
        if any(not math.isfinite(v) or v < 0 for v in values.values()):
            raise ValueError(f"时延必须是有限非负数：{key}")
        table[key] = dict(values, total=total)
    if len(table) != len(TOOLS) * len(VERSIONS):
        raise ValueError("需同时提供基础版、安全版和优化版各自的读写结果")
    return table


def _number(value, metric):
    if not value:
        return "0"
    digits = 4 if metric == "p95_ms" else 3
    return f"{value:.{digits}f}" if 0.001 <= value < 1000 else f"{value:.3g}"


def render(rows, path):
    """生成从零起始、两列共用同一尺度的独立 SVG 文件。"""
    table = _validate(rows)
    peak = max(row[m] for row in table.values() for m, _, _ in PANELS) or 1
    # 取整上界，避免两列的刻度和标签因各自取整而失去可比性。
    unit = 10.0 ** (math.floor(math.log10(peak)) - 1)
    limit = math.ceil(peak / unit) * unit if unit else peak
    width = 338
    svg = [
        '<svg xmlns="http://www.w3.org/2000/svg" width="1260" height="630" '
        'viewBox="0 0 1260 630" role="img" aria-labelledby="title desc">',
        '<title id="title">MCP 工具调用时延</title>',
        '<desc id="desc">比较三个版本的查询与写入时延，两列使用相同的毫秒刻度。</desc>',
        '<rect width="100%" height="100%" fill="white"/>',
        '<g font-family="Segoe UI, Microsoft YaHei, PingFang SC, Noto Sans CJK SC, sans-serif" '
        'style="font-variant-numeric:tabular-nums">',
    ]

    def label(x, y, text, size=20, weight=400, color="#162E46", anchor="start"):
        svg.append(f'<text x="{x}" y="{y}" text-anchor="{anchor}" font-size="{size}" '
                   f'font-weight="{weight}" fill="{color}">{text}</text>')

    label(36, 53, "MCP 工具调用时延", 34, 700)
    label(1224, 50, "单位为毫秒（ms），条形越短表示调用越快", 19, color="#496278", anchor="end")
    label(36, 109, "工具与版本", 21, 600)
    label(236, 109, "样本数", 21, 600, anchor="end")
    for _, title, x in PANELS:
        label(x, 109, title, 23, 600)
        for i in range(5):
            tick = x + width * i / 4
            label(tick, 147, f"{limit * (i / 4):.4g}", 17, color="#496278", anchor="middle")

    for group, (tool, title) in enumerate(TOOLS.items()):
        y = 163 + group * 227
        svg.append(f'<rect x="28" y="{y}" width="1204" height="42" fill="#EDF3F8"/>')
        label(40, y + 29, title, 21, 700)
        label(150, y + 28, tool, 18, color="#496278")
        for metric, _, x in PANELS:
            for i in range(5):
                tick = x + width * i / 4
                color = "#93A9BE" if i == 0 else "#DBE5EE"
                svg.append(f'<path d="M{tick} {y + 53}v156" stroke="{color}"/>')
            for order, (target, (name, color)) in enumerate(VERSIONS.items()):
                row = table[tool, target]
                center = y + 78 + order * 53
                if metric == "mean_ms":
                    label(40, center + 7, name, 21, 600, color)
                    label(236, center + 7, row["total"], 19, anchor="end")
                length = row[metric] / limit * width
                svg.append(f'<rect x="{x}" y="{center - 13}" width="{length:.3f}" '
                           f'height="26" fill="{color}"/>')
                label(x + 438, center + 7, _number(row[metric], metric), 20, 600, anchor="end")
    svg.append("</g></svg>")
    Path(path).write_text("\n".join(svg) + "\n", encoding="utf-8")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("summary", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    with args.summary.open(encoding="utf-8-sig", newline="") as stream:
        render(csv.DictReader(stream), args.output)
