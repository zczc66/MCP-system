"""服务端权限表。仅由服务端配置授权，不从请求中读取角色。"""

from kit.contract import PROJECT, QUERY, WRITE


# 每条授权都限定到一个用户、一个工具和一个项目。新增工具默认没有权限。
_GRANTS = frozenset({
    ("alice", QUERY, PROJECT),
    ("bob", QUERY, PROJECT),
    ("bob", WRITE, PROJECT),
})


def allowed(user: str, tool: str, project_id: str) -> bool:
    """精确匹配已验证的身份、实际工具及目标项目，其余组合一律拒绝。"""
    grant = (user, tool, project_id)
    return all(type(value) is str for value in grant) and grant in _GRANTS
