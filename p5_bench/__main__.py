"""为未接入 optimized 的团队主线提供独立的单轮测试和验收入口。"""
import argparse
import asyncio


async def main(action, target):
    from .transport import open_lab
    if action == "qa":
        from p4_qa.cases import run
    else:
        from .measure import run
    async with open_lab(target) as lab:
        await run(lab, target)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("bench", "qa"))
    parser.add_argument("--target", choices=("baseline", "secure", "optimized"), default="optimized")
    args = parser.parse_args()
    if args.target == "baseline" and args.action == "qa":
        parser.error("基础性能对照组不参与安全验收")
    asyncio.run(main(args.action, args.target))
