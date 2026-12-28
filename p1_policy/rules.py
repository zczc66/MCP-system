"""1 号入口。实现后运行 python run.py demo --use 1。"""


def allowed(user: str, tool: str, project_id: str) -> bool:
    """只接受已验证的身份。未知身份、工具或项目默认拒绝。"""
    raise NotImplementedError("1 号请实现 p1_policy/rules.py 的 allowed")
