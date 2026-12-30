"""3 号入口：基于 HMAC-SHA256 与持久化去重库的认证与防重放实现。"""
from __future__ import annotations

import hashlib
import hmac
import re
import secrets
import time
from collections.abc import Callable, Mapping
from pathlib import Path

from kit.contract import Auth, Denied, Guard, Payload, Request, Signer, TestSecurity
from p3_security.message import PROTOCOL_VERSION, encode_for_mac
from p3_security.replay import ReplayStore

MIN_KEY_BYTES = 32
DEFAULT_MAX_SKEW_SECONDS = 60

_KID_RE = re.compile(r"[a-z0-9_-]{1,32}")
_NONCE_RE = re.compile(r"[0-9a-f]{32}")
_TAG_RE = re.compile(r"[0-9a-f]{64}")

Clock = Callable[[], float | int]


def _validate_kid(kid: object) -> str:
    if type(kid) is not str or not _KID_RE.fullmatch(kid):
        raise ValueError("kid 必须是 1~32 位小写字母、数字、下划线或短横线")
    return kid


def _validate_key(key: object, owner: str) -> bytes:
    if type(key) is not bytes:
        raise TypeError(f"{owner} 的密钥必须是 bytes")
    if len(key) < MIN_KEY_BYTES:
        raise ValueError(f"{owner} 的密钥长度不能少于 {MIN_KEY_BYTES} 字节")
    return key


def _validate_clock(clock: object) -> Clock:
    if not callable(clock):
        raise TypeError("clock 必须是可调用对象")
    return clock


def _compute_digest(key: bytes, raw: bytes) -> bytes:
    return hmac.new(key, raw, hashlib.sha256).digest()


class HmacSigner:
    """客户端请求封装器。仅持有当前身份自身的共享密钥。"""

    def __init__(self, kid: str, key: bytes, *, clock: Clock = time.time) -> None:
        self._kid = _validate_kid(kid)
        self._key = _validate_key(key, self._kid)
        self._clock = _validate_clock(clock)

    def __repr__(self) -> str:
        return f"HmacSigner(kid={self._kid!r})"

    def seal(self, tool: str, payload: Payload) -> Request:
        if type(payload) is not dict:
            raise TypeError("payload 必须是 dict")
        copied_payload = dict(payload)
        ts = int(self._clock())
        if not (0 < ts < 2**63):
            raise ValueError("时间戳超出有效范围")
        nonce = secrets.token_hex(16)
        draft = Request(tool, copied_payload, Auth(PROTOCOL_VERSION, self._kid, ts, nonce, ""))
        raw = encode_for_mac(draft)
        tag = _compute_digest(self._key, raw).hex()
        return Request(tool, copied_payload, Auth(PROTOCOL_VERSION, self._kid, ts, nonce, tag))


class HmacGuard:
    """服务端校验器：核验身份与消息完整性、时间窗口，并持久化登记 nonce。"""

    def __init__(
        self,
        keys: Mapping[str, bytes],
        replay_db: Path | str,
        *,
        clock: Clock = time.time,
        max_skew: int = DEFAULT_MAX_SKEW_SECONDS,
    ) -> None:
        if not isinstance(keys, Mapping) or not keys:
            raise ValueError("keys 必须是非空映射")
        if type(max_skew) is not int or max_skew < 0:
            raise ValueError("max_skew 必须是非负整数")

        validated: dict[str, bytes] = {}
        for kid, key in keys.items():
            clean_kid = _validate_kid(kid)
            validated[clean_kid] = _validate_key(key, clean_kid)

        self._keys = validated
        self._dummy_key = secrets.token_bytes(MIN_KEY_BYTES)
        self._clock = _validate_clock(clock)
        self._max_skew = max_skew
        self._replay = ReplayStore(replay_db)

    def __repr__(self) -> str:
        return (
            f"HmacGuard(kids={sorted(self._keys)!r}, "
            f"replay_db={str(self._replay.path)!r}, max_skew={self._max_skew})"
        )

    def verify(self, req: Request) -> str:
        """先验证身份与消息完整性，再检查时间窗口，成功返回已验证用户名。"""
        if not isinstance(req, Request) or not isinstance(req.auth, Auth):
            raise Denied("BAD_REQUEST")
        auth = req.auth
        if (
            type(auth.v) is not int
            or auth.v != PROTOCOL_VERSION
            or type(auth.ts) is not int
            or not (0 < auth.ts < 2**63)
            or type(auth.kid) is not str
            or not _KID_RE.fullmatch(auth.kid)
            or type(auth.nonce) is not str
            or not _NONCE_RE.fullmatch(auth.nonce)
            or type(auth.tag) is not str
            or not _TAG_RE.fullmatch(auth.tag)
        ):
            raise Denied("BAD_REQUEST")

        try:
            raw = encode_for_mac(req)
        except (TypeError, ValueError):
            raise Denied("BAD_REQUEST") from None

        key = self._keys.get(auth.kid)
        expected = _compute_digest(key if key is not None else self._dummy_key, raw)
        matched = hmac.compare_digest(expected, bytes.fromhex(auth.tag))
        if key is None or not matched:
            raise Denied("AUTH_FAILED")

        now = int(self._clock())
        if abs(now - auth.ts) > self._max_skew:
            raise Denied("EXPIRED")

        return auth.kid

    def claim(self, user: str, req: Request) -> None:
        """在认证与授权均通过后原子占用 (user, nonce)，重复时抛 Denied('REPLAY')。"""
        if (
            type(user) is not str
            or not _KID_RE.fullmatch(user)
            or not isinstance(req, Request)
            or not isinstance(req.auth, Auth)
            or type(req.auth.nonce) is not str
            or not _NONCE_RE.fullmatch(req.auth.nonce)
            or type(req.auth.ts) is not int
            or not (0 < req.auth.ts < 2**63)
        ):
            raise Denied("BAD_REQUEST")
        self._replay.claim(user, req.auth.nonce, req.auth.ts, int(self._clock()))
        return None


def make_signer(kid: str, key: bytes, *, clock: Clock = time.time) -> Signer:
    """客户端只持有当前测试身份自己的密钥。"""
    return HmacSigner(kid, key, clock=clock)


def make_guard(
    keys: Mapping[str, bytes],
    replay_db: Path,
    *,
    clock: Clock = time.time,
    max_skew: int = DEFAULT_MAX_SKEW_SECONDS,
) -> Guard:
    """服务端从可信配置读取身份与密钥映射，并使用独立去重库。"""
    return HmacGuard(keys, replay_db, clock=clock, max_skew=max_skew)


def build_test_security(replay_db: Path) -> TestSecurity:
    """联调夹具生成独立临时密钥，便于 3 号单独验证两个身份。"""
    from secrets import token_bytes

    keys = {user: token_bytes(MIN_KEY_BYTES) for user in ("alice", "bob")}
    return TestSecurity(
        make_signer("alice", keys["alice"]),
        make_signer("bob", keys["bob"]),
        make_guard(keys, replay_db),
    )
