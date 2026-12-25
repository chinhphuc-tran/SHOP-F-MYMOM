"""Lớp lưu trữ: giao diện Database trừu tượng và bản SQLite.

Muốn dùng PostgreSQL: viết thêm một lớp con của Database (đổi '?' thành '%s',
dùng RETURNING id, chuyển DDL trong schema.py). Một phần SQL nằm trong services nên cũng phải rà lại.
"""
import sqlite3
import threading
from abc import ABC, abstractmethod
from contextlib import contextmanager
from pathlib import Path

from .schema import SCHEMA, SCHEMA_VERSION


class Database(ABC):
    @abstractmethod
    def query(self, sql: str, params=()) -> list[dict]: ...

    @abstractmethod
    def execute(self, sql: str, params=()) -> int:
        """Chạy lệnh ghi, trả về id vừa chèn."""

    @abstractmethod
    def transaction(self):
        """Context manager: COMMIT khi thành công, ROLLBACK khi có lỗi."""

    def one(self, sql: str, params=()) -> dict | None:
        rows = self.query(sql, params)
        return rows[0] if rows else None

    def scalar(self, sql: str, params=()):
        row = self.one(sql, params)
        return next(iter(row.values())) if row else None


class SqliteDatabase(Database):
    def __init__(self, path: Path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._depth = 0
        self._conn = sqlite3.connect(self.path, isolation_level=None, check_same_thread=False, timeout=5)
        self._conn.row_factory = sqlite3.Row
        self._conn.execute("PRAGMA foreign_keys = ON")
        self._conn.execute("PRAGMA journal_mode = WAL")
        self._conn.execute("PRAGMA busy_timeout = 5000")
        self.init_schema()

    def init_schema(self) -> None:
        with self._lock:
            self._conn.executescript(SCHEMA)
            self._conn.execute(f"PRAGMA user_version = {SCHEMA_VERSION}")

    def query(self, sql, params=()):
        with self._lock:
            return [dict(r) for r in self._conn.execute(sql, params).fetchall()]

    def execute(self, sql, params=()):
        with self._lock:
            return self._conn.execute(sql, params).lastrowid

    @contextmanager
    def transaction(self):
        with self._lock:
            outermost = self._depth == 0
            if outermost:
                self._conn.execute("BEGIN IMMEDIATE")
            self._depth += 1
            try:
                yield self
                if outermost:
                    self._conn.execute("COMMIT")
            except BaseException:
                if outermost and self._conn.in_transaction:
                    self._conn.execute("ROLLBACK")
                raise
            finally:
                self._depth -= 1

    def backup_to(self, target: Path) -> None:
        with self._lock:
            dest = sqlite3.connect(target)
            try:
                self._conn.backup(dest)
            finally:
                dest.close()

    def restore_from(self, source: Path) -> None:
        with self._lock:
            src = sqlite3.connect(source)
            try:
                src.backup(self._conn)
            finally:
                src.close()
            self._conn.execute("PRAGMA foreign_keys = ON")
            self._conn.execute("PRAGMA journal_mode = WAL")

    def close(self) -> None:
        self._conn.close()
