"""4 号安全验收。通过 Lab 的公开接口发请求、计数和回读。"""
from dataclasses import replace

from kit.contract import Lab, PROJECT, QUERY, WRITE
from .evidence import Evidence, Step

CODES = {"OK", "AUTH_FAILED", "REPLAY", "FORBIDDEN", "BAD_REQUEST", "EXPIRED"}


def write(signer, text="项目合计 120"):
    return signer.seal(WRITE, {"project_id": PROJECT, "content": text})


def modified(request):
    return replace(request, payload={**request.payload, "content": "项目合计 121"})


def check_data(lab, request, reply):
    if reply.code != "OK":
        return reply.data == {}
    if request.tool == QUERY:
        return (reply.data == {"project_id": PROJECT, "total": 120}
                and type(reply.data["total"]) is int)
    report_id = reply.data.get("report_id")
    if set(reply.data) != {"report_id"} or type(report_id) is not int or report_id <= 0:
        return False
    if hasattr(lab, "read_report"):
        return lab.read_report(report_id) == (PROJECT, "bob", request.payload["content"])
    return True


async def observe(lab, action, request, expected, delta=0, *, data=None):
    step = Step(action, expected, delta)
    try:
        step.before = lab.count_reports(PROJECT)
        try:
            reply = await lab.send(request)
        finally:
            step.after = lab.count_reports(PROJECT)
        if reply.code not in CODES:
            step.detail = "未知返回码"
        else:
            step.actual = reply.code
            if not check_data(lab, request, reply):
                step.detail = "响应数据或报告回读不符"
            elif data is not None:
                data.update(reply.data)
    except TimeoutError:
        step.detail = "请求超时，写入结果待核实"
    except Exception as exc:
        # 异常消息可能带有请求参数，仅保留异常类型。
        step.detail = f"运行异常 {type(exc).__name__}"
    return step


async def case_normal(lab):
    query = lab.bob.seal(QUERY, {"project_id": PROJECT})
    data = {}
    first = await observe(lab, "bob 查询", query, "OK", data=data)
    if not first.passed:
        return [first]
    request = write(lab.bob, f"项目合计 {data['total']}")
    return [first, await observe(lab, "bob 写入摘要", request, "OK", 1)]


async def case_tamper(lab):
    original = write(lab.bob)
    return [await observe(lab, "只改正文", modified(original), "AUTH_FAILED")]


async def case_replay(lab):
    request = write(lab.bob)
    first = await observe(lab, "首次提交", request, "OK", 1)
    if not first.passed:
        return [first]
    return [first, await observe(lab, "原请求再次提交", request, "REPLAY")]


async def case_forbidden(lab):
    query = lab.alice.seal(QUERY, {"project_id": PROJECT})
    first = await observe(lab, "alice 查询", query, "OK")
    if not first.passed:
        return [first]
    return [first, await observe(lab, "alice 写入", write(lab.alice), "FORBIDDEN")]


async def case_project(lab):
    query = lab.bob.seal(QUERY, {"project_id": "P002"})
    before = lab.count_reports("P002")
    step = await observe(lab, "bob 查询 P002", query, "FORBIDDEN")
    if lab.count_reports("P002") != before:
        step.detail = "P002 计数改变"
    return [step]


async def case_recovery(lab):
    original = write(lab.bob)
    first = await observe(lab, "先提交改动副本", modified(original), "AUTH_FAILED")
    if not first.passed:
        return [first]
    return [first, await observe(lab, "再提交原件", original, "OK", 1)]


async def case_fresh(lab):
    a, b = {}, {}
    first = await observe(lab, "首次封装", write(lab.bob), "OK", 1, data=a)
    if not first.passed:
        return [first]
    second = await observe(lab, "再次独立封装", write(lab.bob), "OK", 1, data=b)
    if second.passed and a["report_id"] == b["report_id"]:
        second.detail = "两次写入返回相同编号"
    return [first, second]


async def case_structure(lab):
    original = write(lab.bob)
    extra = replace(original, payload={**original.payload, "role": "editor"})
    return [await observe(lab, "增加 role 字段", extra, "BAD_REQUEST")]


CASES = (
    ("Q01", "正常调用", case_normal),
    ("Q02", "消息篡改", case_tamper),
    ("Q03", "请求重放", case_replay),
    ("Q04", "只读越权", case_forbidden),
    ("Q05", "跨项目访问", case_project),
    ("Q06", "拒绝后恢复", case_recovery),
    ("Q07", "同文新请求", case_fresh),
    ("Q08", "结构错误", case_structure),
)


async def run(lab: Lab, target: str = "mock") -> None:
    if target not in {"mock", "secure", "optimized"}:
        raise RuntimeError("不支持该安全验收模式")
    log = Evidence(target)
    print(target, "进程内模拟" if target == "mock" else "MCP 实测", log.path)
    failures = []
    for case_id, name, case in CASES:
        print(case_id, name)
        try:
            steps = await case(lab)
        except Exception as exc:
            steps = [Step("用例异常", "完成", 0, detail=type(exc).__name__)]
        log.record(case_id, name, steps)
        if not all(step.passed for step in steps):
            failures.append(case_id)
    print(f"{target} 通过 {len(CASES) - len(failures)}/{len(CASES)}")
    if failures:
        raise RuntimeError("安全验收失败，请核对日志 " + ", ".join(failures))
