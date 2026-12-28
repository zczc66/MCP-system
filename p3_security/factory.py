"""3 号入口。完成后运行 python run.py demo --use 3。"""
from pathlib import Path
from typing import Mapping

from kit.contract import Guard, Signer, TestSecurity


def make_signer(kid: str, key: bytes) -> Signer:
    """客户端只持有当前测试身份自己的密钥。"""
    raise NotImplementedError("3 号请实现 make_signer")


def make_guard(keys: Mapping[str, bytes], replay_db: Path) -> Guard:
    """服务端从可信配置读取身份与密钥映射。"""
    raise NotImplementedError("3 号请实现 make_guard")


def build_test_security(replay_db: Path) -> TestSecurity:
    """联调夹具生成独立临时密钥，便于 3 号单独验证两个身份。"""
    from secrets import token_bytes

    keys = {user: token_bytes(32) for user in ("alice", "bob")}
    return TestSecurity(make_signer("alice", keys["alice"]), make_signer("bob", keys["bob"]),
                        make_guard(keys, replay_db))
