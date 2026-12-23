"""SQL access for the run registry: SQLite, one file in the study folder
(`~/.gisele/registry.sqlite`).

Queries are written with `%s` placeholders and translated to SQLite's own.
"""

from __future__ import annotations

import re
import sqlite3
import threading
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal, Protocol

Dialect = Literal["sqlite"]
Row = dict[str, Any]
Statement = tuple[str, Sequence[Any]]


class DatabaseError(RuntimeError):
    """A database call failed. The message never carries the connection string."""


class Database(Protocol):
    dialect: Dialect
    transport: str

    def query(self, sql: str, params: Sequence[Any] = ()) -> list[Row]: ...

    def execute(self, sql: str, params: Sequence[Any] = ()) -> int: ...

    def transaction(self, statements: Sequence[Statement]) -> None: ...

    def close(self) -> None: ...


@dataclass
class SqliteDatabase:
    path: Path
    dialect: Dialect = "sqlite"
    transport: str = "sqlite"
    _lock: threading.RLock = field(default_factory=threading.RLock, repr=False)

    def __post_init__(self) -> None:
        self.path = Path(self.path).expanduser()
        if str(self.path) != ":memory:":
            self.path.parent.mkdir(parents=True, exist_ok=True)
        # Autocommit, with explicit BEGIN in transaction(): the module's implicit
        # transactions leave DDL outside, and migrations must be atomic.
        self._conn = sqlite3.connect(str(self.path), check_same_thread=False, isolation_level=None)
        self._conn.row_factory = sqlite3.Row
        self._conn.execute("PRAGMA journal_mode=WAL")
        self._conn.execute("PRAGMA foreign_keys=ON")

    @staticmethod
    def _sql(sql: str) -> str:
        return sql.replace("%s", "?")

    def query(self, sql: str, params: Sequence[Any] = ()) -> list[Row]:
        with self._lock:
            cur = self._conn.execute(self._sql(sql), tuple(params))
            return [dict(r) for r in cur.fetchall()]

    def execute(self, sql: str, params: Sequence[Any] = ()) -> int:
        with self._lock:
            cur = self._conn.execute(self._sql(sql), tuple(params))
            return cur.rowcount

    def transaction(self, statements: Sequence[Statement]) -> None:
        with self._lock:
            self._conn.execute("BEGIN")
            try:
                for sql, params in statements:
                    self._conn.execute(self._sql(sql), tuple(params))
            except Exception:
                self._conn.execute("ROLLBACK")
                raise
            self._conn.execute("COMMIT")

    def close(self) -> None:
        self._conn.close()


_PLACEHOLDER = re.compile(r"%s")


def connect(target: str | Path) -> Database:
    """Open the registry's SQLite file."""
    return SqliteDatabase(Path(target))


@contextmanager
def opened(target: str | Path) -> Iterator[Database]:
    db = connect(target)
    try:
        yield db
    finally:
        db.close()
