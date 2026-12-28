"""统一入口。启动真实目标前必须完成对应实现，不会将模拟结果当作实测。"""
import argparse
import asyncio
import sqlite3


def explain(exc):
    if isinstance(exc, BaseExceptionGroup):
        return explain(exc.exceptions[0])
    if isinstance(exc, sqlite3.Error):
        return "数据库异常，请检查文件锁、磁盘和权限"
    if isinstance(exc, TimeoutError) or getattr(getattr(exc, "error", None), "code", None) == 408:
        return "MCP 请求超时，写入结果未知，请先核对数据库"
    if isinstance(exc, RuntimeError):
        return str(exc)
    return f"MCP 会话中断或运行失败（{type(exc).__name__}），请检查服务端和依赖"

from kit.contract import PROJECT, QUERY, WRITE


async def demo(lab):
    answer = await lab.send(lab.bob.seal(QUERY, {"project_id": PROJECT}))
    if answer.code != "OK" or answer.data.get("project_id") != PROJECT or type(answer.data.get("total")) is not int:
        raise AssertionError(f"查询异常 {answer!r}")
    print("查询", answer)
    before = lab.count_reports(PROJECT)
    text = f"项目合计 {answer.data['total']}"
    written = await lab.send(lab.bob.seal(WRITE, {"project_id": PROJECT, "content": text}))
    if written.code != "OK" or lab.count_reports(PROJECT) != before + 1:
        raise AssertionError(f"写入异常 {written!r}")
    print("写入", written)
    if hasattr(lab, "read_report"):
        row = lab.read_report(written.data["report_id"])
        if row != (PROJECT, "bob", text):
            raise AssertionError("报告回读不一致")
        print("数据库核对通过", *row, "新增 1 条")


async def main(args):
    if args.target == "mock":
        from kit.mocks import open_mock
        print("本地模拟，未经过 MCP 传输。替换的模块编号", args.use or "无")
        open_environment = open_mock(args.use)
    else:
        from p2_mcp.live import open_lab
        print("请求启动 MCP 环境", args.target)
        from p2_mcp.records import create_run
        output = create_run() if args.action == "demo" and args.target == "baseline" else None
        open_environment = open_lab(args.target, output=output)
    async with open_environment as lab:
        if args.action == "qa":
            from p4_qa.cases import run
            await run(lab, args.target)
        elif args.action == "bench":
            from p5_bench.measure import run
            await run(lab, args.target)
        else:
            await demo(lab)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="MCP 五人并行开发入口")
    parser.add_argument("action", choices=["demo", "qa", "bench"])
    parser.add_argument("--use", nargs="+", type=int, choices=[1, 2, 3], default=[],
                        help="在模拟环境只接入选中的本组模块，例如 --use 1 3")
    parser.add_argument("--target", choices=["mock", "baseline", "secure", "optimized"], default="mock")
    args = parser.parse_args()
    if args.target != "mock" and args.use:
        parser.error("--use 只适用于 mock 环境")
    if args.target == "baseline" and args.action == "qa":
        parser.error("基础性能对照组不参与安全验收")
    try:
        asyncio.run(main(args))
    except NotImplementedError as exc:
        parser.exit(2, f"该接口尚未实现。{exc}\n")
    except Exception as exc:
        parser.exit(1, explain(exc) + "\n")
