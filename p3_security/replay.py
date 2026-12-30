"""独立 SQLite 持久化去重存储，为 (user, nonce) 提供原子登记。"""
from __future__ import annotations

import math
import sqlite3
from contextlib import closing
from pathlib import Path

from kit.contract import Denied

_DUPLICATE_KEY_CODES = frozenset({
    getattr(sqlite3, "SQLITE_CONSTRAINT_PRIMARYKEY", 1555),
    getattr(sqlite3, "SQLITE_CONSTRAINT_UNIQUE", 2067),
})

_CREATE_TABLE_SQL = """
CREATE TABLE IF NOT EXISTS used_nonces (
    user TEXT NOT NULL CHECK(length(user) > 0),
    nonce TEXT NOT NULL CHECK(length(nonce) = 32),
    ts INTEGER NOT NULL,
    claimed_at INTEGER NOT NULL,
    PRIMARY KEY (user, nonce)
) WITHOUT ROWID, STRICT
"""


class ReplayStore:
    """持久化一次性编号登记库。

    仅在 (user, nonce) 唯一约束冲突时抛出 Denied('REPLAY')；
    其他 SQLite 故障原样向外传播，确保网关失败关闭（Fail-Closed）。
    """

    def __init__(self, db_path: Path | str, *, timeout: float = 5.0) -> None:
        raw_path = str(db_path).strip()
        if not raw_path or raw_path == ":memory:":
            raise ValueError("replay_db 必须是持久化文件路径，不能使用内存数据库")
        if type(timeout) not in (int, float) or not math.isfinite(timeout) or timeout <= 0:
            raise ValueError("timeout 必须是有限正数")

        self.path = Path(db_path)
        self._timeout = float(timeout)
        with closing(self._connect()) as db:
            db.execute("BEGIN IMMEDIATE")
            try:
                db.execute(_CREATE_TABLE_SQL)
                db.execute("COMMIT")
            except BaseException:
                if db.in_transaction:
                    db.execute("ROLLBACK")
                raise

    def _connect(self) -> sqlite3.Connection:
        # sqlite3.connect(..., timeout=t) 在 C 层设置等价的 busy_timeout（毫秒）。
        return sqlite3.connect(self.path, timeout=self._timeout, isolation_level=None)

    def claim(self, user: str, nonce: str, ts: int, claimed_at: int) -> None:
        """原子登记一次性编号。成功返回 None，重复抛出 Denied('REPLAY')。"""
        with closing(self._connect()) as db:
            db.execute("BEGIN IMMEDIATE")
            try:
                db.execute(
                    "INSERT INTO used_nonces(user, nonce, ts, claimed_at) VALUES (?, ?, ?, ?)",
                    (user, nonce, ts, claimed_at),
                )
                db.execute("COMMIT")
            except sqlite3.IntegrityError as exc:
                if db.in_transaction:
                    db.execute("ROLLBACK")
                if exc.sqlite_errorcode in _DUPLICATE_KEY_CODES:
                    raise Denied("REPLAY") from None
                raise
            except BaseException:
                if db.in_transaction:
                    db.execute("ROLLBACK")
                raise

    def count(self) -> int:
        """返回已登记的去重记录总数，仅用于测试观测。"""
        with closing(self._connect()) as db:
            row = db.execute("SELECT COUNT(*) FROM used_nonces").fetchone()
            return int(row[0])
