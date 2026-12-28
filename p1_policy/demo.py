"""展示 1 号权限决策与报告增量。运行 python -m p1_policy.demo。"""
import asyncio

from kit.contract import PROJECT, QUERY, WRITE
from kit.mocks import open_mock


async def main() -> None:
    print("本地权限演示（真实权限表和网关，模拟身份、传输、去重与存储）")
    async with open_mock(use=(1,)) as lab:
        for user, signer in (("alice", lab.alice), ("bob", lab.bob)):
            for project in (PROJECT, "P002"):
                for tool in (QUERY, WRITE):
                    payload = {"project_id": project}
                    if tool == WRITE:
                        payload["content"] = "权限演示报告"
                    before = lab.count_reports(project)
                    result = await lab.send(signer.seal(tool, payload))
                    delta = lab.count_reports(project) - before
                    print(f"{user:5}  {project}  {tool:12}  {result.code:9}  新增 {delta} 条")
        print(f"报告总数  P001 = {lab.count_reports(PROJECT)}  P002 = {lab.count_reports('P002')}")


if __name__ == "__main__":
    asyncio.run(main())
