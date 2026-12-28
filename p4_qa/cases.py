"""4 号在此增加独立验收用例。只通过 Lab 访问系统。"""
from kit.contract import Lab, PROJECT, QUERY, WRITE


async def run(lab: Lab, target: str = "mock") -> None:
    before = lab.count_reports(PROJECT)
    query = lab.bob.seal(QUERY, {"project_id": PROJECT})
    result = await lab.send(query)
    if result.code != "OK" or result.data != {"project_id": PROJECT, "total": 120}:
        raise AssertionError(f"查询结果不符 {result!r}")
    request = lab.bob.seal(WRITE, {"project_id": PROJECT, "content": "项目合计 120"})
    reply = await lab.send(request)
    delta = lab.count_reports(PROJECT) - before
    if reply.code != "OK" or type(reply.data.get("report_id")) is not int or delta != 1:
        raise AssertionError(f"写入结果不符 {reply!r}, 新增 {delta} 条")
    print(f"{target} 通过  正常查询和写入，报告新增 1 条")
    # TODO 4 号：添加篡改、重放、越权及回归用例。逐个核对状态码和新增记录数。
    print("当前只运行正常用例，三类安全验收由 4 号补充。")
