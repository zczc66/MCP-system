"""5 号入口，示例只检查计时接口。正式实验见任务清单。"""
from time import perf_counter_ns

from kit.contract import Lab, PROJECT, QUERY


async def run(lab: Lab, target: str) -> None:
    start = perf_counter_ns()
    req = lab.bob.seal(QUERY, {"project_id": PROJECT})
    result = await lab.send(req)
    elapsed_ns = perf_counter_ns() - start
    if result.code != "OK" or result.data.get("total") != 120:
        raise AssertionError(f"无效样本 {result!r}")
    print(f"{target} 计时接口可用，单次 {elapsed_ns} ns。此单次读数不能作为实验结果。")
    # TODO 5 号：增加预热、重复采样、原始 CSV、分位数、失败数和对比图。
