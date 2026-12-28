"""组内接口 v1。在这里约定形状，真实实现放进各自的目录。"""
from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Awaitable, Callable, Protocol

QUERY = "query_data"
WRITE = "write_report"
PROJECT = "P001"
Payload = dict[str, str]
Data = dict[str, str | int]


@dataclass(frozen=True)
class Auth:
    v: int
    kid: str
    ts: int
    nonce: str
    tag: str


@dataclass(frozen=True)
class Request:
    tool: str
    payload: Payload
    auth: Auth

    def arguments(self) -> dict:
        """只生成 tools/call 的 arguments，工具名另传给 SDK。"""
        return {"payload": dict(self.payload), "auth": asdict(self.auth)}


@dataclass(frozen=True)
class Reply:
    code: str
    data: Data = field(default_factory=dict)


class Denied(Exception):
    """用于返回预期的拒绝码，不能含密钥、原始请求或堆栈。"""

    def __init__(self, code: str):
        super().__init__(code)
        self.code = code


class Signer(Protocol):
    def seal(self, tool: str, payload: Payload) -> Request: ...


class Guard(Protocol):
    def verify(self, req: Request) -> str:
        """返回已验证的用户名，失败抛 Denied。"""
        ...

    def claim(self, user: str, req: Request) -> None:
        """原子占用一次性编号，重复时抛 Denied('REPLAY')。"""
        ...


class Tools(Protocol):
    def execute(self, user: str, tool: str, payload: Payload) -> Data: ...
    def count_reports(self, project_id: str) -> int: ...


Policy = Callable[[str, str, str], bool]  # user, tool, project_id
Send = Callable[[Request], Awaitable[Reply]]


@dataclass(frozen=True)
class TestSecurity:
    """仅用于同进程联调。真实客户端不得持有服务端的校验器。"""
    alice: Signer
    bob: Signer
    guard: Guard


@dataclass(frozen=True)
class Lab:
    """测试夹具。两个身份仅供课程本地模拟，计数器不注册为 MCP 工具。"""
    alice: Signer
    bob: Signer
    send: Send
    count_reports: Callable[[str], int]
