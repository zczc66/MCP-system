"""规范化消息编码。客户端封装与服务端校验复用同一实现。"""
from __future__ import annotations

import json
import re

from kit.contract import Auth, Request

DOMAIN = "course-mcp-report-v1"
PROTOCOL_VERSION = 1
_SURROGATE_RE = re.compile(r"[\ud800-\udfff]")


def _validate_str(value: object, name: str, *, allow_empty: bool = False) -> str:
    if type(value) is not str:
        raise TypeError(f"{name} 必须是 str")
    if not allow_empty and not value:
        raise ValueError(f"{name} 不能为空")
    if _SURROGATE_RE.search(value):
        raise ValueError(f"{name} 包含非法 UTF-8 代理码位")
    return value


def _validate_payload(payload: object) -> dict[str, str]:
    if type(payload) is not dict:
        raise TypeError("payload 必须是 dict")
    checked: dict[str, str] = {}
    for key, value in payload.items():
        k = _validate_str(key, "payload 键")
        v = _validate_str(value, f"payload[{k!r}]", allow_empty=True)
        checked[k] = v
    return checked


def encode_for_mac(req: Request) -> bytes:
    """按组内接口约定将请求受保护字段编码为确定性 UTF-8 字节序列。

    包含 domain、实际工具名 tool、payload、v、kid、ts、nonce；不包含 tag。
    """
    if not isinstance(req, Request):
        raise TypeError("req 必须是 Request")
    if not isinstance(req.auth, Auth):
        raise TypeError("req.auth 必须是 Auth")

    tool = _validate_str(req.tool, "req.tool")
    payload = _validate_payload(req.payload)

    auth = req.auth
    if type(auth.v) is not int:
        raise TypeError("auth.v 必须是 int")
    if type(auth.ts) is not int:
        raise TypeError("auth.ts 必须是 int")
    kid = _validate_str(auth.kid, "auth.kid")
    nonce = _validate_str(auth.nonce, "auth.nonce")

    body = {
        "domain": DOMAIN,
        "tool": tool,
        "payload": payload,
        "v": auth.v,
        "kid": kid,
        "ts": auth.ts,
        "nonce": nonce,
    }
    return json.dumps(
        body,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
        allow_nan=False,
    ).encode("utf-8")
