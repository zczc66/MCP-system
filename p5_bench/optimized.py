"""优化版只改变本次会话的去重连接，复用 3 号的认证和登记事务。"""
import sqlite3
from contextlib import contextmanager
from threading import Lock

from p3_security.factory import HmacGuard
from p3_security.replay import ReplayStore


class _BorrowedConnection:
    """ReplayStore 每次登记后都会 close，实际连接由外层会话统一关闭。"""

    def __init__(self, db):
        self._db = db
        self.execute = db.execute

    @property
    def in_transaction(self):
        return self._db.in_transaction

    def close(self):
        pass


class SessionReplayStore(ReplayStore):
    def __init__(self, path, *, timeout=5.0):
        self._shared = None
        self._lock = Lock()
        super().__init__(path, timeout=timeout)

    def _connect(self):
        if self._shared is None:
            return super()._connect()
        return self._shared

    @contextmanager
    def optimized_session(self, *, wal=True):
        with self._lock:
            if self._shared is not None:
                raise RuntimeError("去重库会话已开启")
            db = sqlite3.connect(self.path, timeout=self._timeout, isolation_level=None,
                                 check_same_thread=False)
            try:
                if wal and db.execute("PRAGMA journal_mode=WAL").fetchone()[0] != "wal":
                    raise sqlite3.OperationalError("无法启用 WAL")
                db.execute("PRAGMA synchronous=FULL")
                if db.execute("PRAGMA synchronous").fetchone()[0] != 2:
                    raise sqlite3.OperationalError("无法启用 FULL 同步")
                self._shared = _BorrowedConnection(db)
            except BaseException:
                db.close()
                raise
        try:
            yield
        finally:
            with self._lock:
                self._shared = None
                db.close()

    def claim(self, user, nonce, ts, claimed_at):
        # 整个父类事务（含异常回滚）都在锁内，跨进程仍由 SQLite 仲裁。
        with self._lock:
            super().claim(user, nonce, ts, claimed_at)

    def count(self):
        with self._lock:
            return super().count()


@contextmanager
def optimized_guard(keys, path, *, wal=True):
    guard = HmacGuard(keys, path)
    # 当前工厂未提供存储注入参数。仅替换尚未对外提供服务的新实例。
    store = SessionReplayStore(path)
    guard._replay = store
    with store.optimized_session(wal=wal):
        yield guard
