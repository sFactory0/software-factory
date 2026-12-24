"""The one owner of factory.db connections, WAL, permissions, schema and transactions.

Every store that persists into the Factory Host database takes a ``FactoryDatabase``
instead of opening SQLite itself. The database owns the per-path reentrant lock, the
busy timeout, WAL mode, the 0600 file mode, schema registration and the
``transaction()``/``read()`` boundaries. A store keeps its own SQL and Pydantic
serialization, and registers its schema with ``register_schema``.
"""

from __future__ import annotations

from contextlib import contextmanager
import os
from pathlib import Path
import sqlite3
import threading
from typing import Callable, Iterator

DEFAULT_BUSY_TIMEOUT_MS = 15_000
DEFAULT_CONNECT_TIMEOUT = 15.0
PRIVATE_FILE_MODE = 0o600

_LOCKS_GUARD = threading.Lock()
_DB_LOCKS: dict[Path, threading.RLock] = {}
_SQLITE_SIDECARS = ("", "-wal", "-shm")


def lock_for_path(db_path: Path) -> threading.RLock:
    """The process-wide reentrant lock shared by every database on ``db_path``."""
    resolved = db_path.resolve()
    with _LOCKS_GUARD:
        lock = _DB_LOCKS.get(resolved)
        if lock is None:
            lock = threading.RLock()
            _DB_LOCKS[resolved] = lock
        return lock


class FactoryDatabase:
    """One SQLite file, one lock, one WAL mode, one permission rule, many stores."""

    def __init__(
        self,
        db_path: Path | str,
        *,
        busy_timeout_ms: int = DEFAULT_BUSY_TIMEOUT_MS,
        connect_timeout: float = DEFAULT_CONNECT_TIMEOUT,
    ) -> None:
        self.path = Path(db_path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._busy_timeout_ms = int(busy_timeout_ms)
        self._connect_timeout = float(connect_timeout)
        self._lock = lock_for_path(self.path)
        self._tx_local = threading.local()
        self._schemas: set[str] = set()
        self._prepare()

    @classmethod
    def coerce(cls, value: "FactoryDatabase | Path | str") -> "FactoryDatabase":
        """Accept a database or a path, so existing path-only callers keep working."""
        return value if isinstance(value, cls) else cls(value)

    @property
    def lock(self) -> threading.RLock:
        return self._lock

    def register_schema(
        self,
        name: str,
        sql: str,
        *,
        migrate: Callable[[sqlite3.Connection], None] | None = None,
    ) -> None:
        """Create this store's tables once, then remember the registration.

        ``migrate`` runs after the idempotent schema script for databases created by
        an older release (for example, dropping a retired column). The script and the
        migration share one transaction: any failure or interruption rolls back both.
        """
        with self._lock:
            if name in self._schemas:
                return
            conn = self._open_connection()
            try:
                # executescript commits a transaction that is already open when it starts,
                # so BEGIN IMMEDIATE is the script's first statement and stays open for the migration.
                conn.executescript(f"BEGIN IMMEDIATE;\n{sql}")
                if migrate is not None:
                    migrate(conn)
                conn.commit()
            except BaseException:
                conn.rollback()
                raise
            finally:
                conn.close()
            self.secure_files()
            self._schemas.add(name)

    @contextmanager
    def transaction(
        self,
        *,
        read_only: bool = False,
        before_commit: Callable[[], None] | None = None,
    ) -> Iterator[sqlite3.Connection]:
        """A reentrant transaction: nested calls share the outer connection and outcome."""
        with self._lock:
            state = self._tx_local
            depth = getattr(state, "depth", 0)
            if depth > 0:
                if not read_only and getattr(state, "read_only", False):
                    raise RuntimeError(
                        "Cannot start a write transaction inside a read-only transaction"
                    )
                state.depth = depth + 1
                try:
                    yield state.conn
                finally:
                    state.depth = depth
                return

            conn = self._open_connection()
            conn.execute("BEGIN" if read_only else "BEGIN IMMEDIATE")
            state.conn = conn
            state.depth = 1
            state.read_only = read_only
            try:
                yield conn
            except Exception:
                conn.rollback()
                raise
            else:
                if not read_only:
                    try:
                        if before_commit is not None:
                            before_commit()
                    except Exception:
                        conn.rollback()
                        raise
                conn.commit()
            finally:
                state.depth = 0
                state.conn = None
                state.read_only = False
                self.secure_files()
                conn.close()

    @contextmanager
    def read(self) -> Iterator[sqlite3.Connection]:
        """A consistent read transaction over one connection."""
        with self.transaction(read_only=True) as conn:
            yield conn

    def secure_files(self) -> None:
        """Keep the database and its WAL sidecars private to the host user."""
        for suffix in _SQLITE_SIDECARS:
            target = Path(str(self.path) + suffix)
            try:
                target.chmod(PRIVATE_FILE_MODE)
            except FileNotFoundError:
                pass

    def _prepare(self) -> None:
        with self._lock:
            self._create_private_file()
            conn = self._open_connection()
            try:
                mode = conn.execute("PRAGMA journal_mode").fetchone()
                if not mode or str(mode[0]).lower() != "wal":
                    conn.execute("PRAGMA journal_mode = WAL")
            finally:
                conn.close()
            self.secure_files()

    def _create_private_file(self) -> None:
        """Create the database with mode 0600 from its first moment, or narrow an existing file."""
        descriptor = os.open(self.path, os.O_WRONLY | os.O_CREAT, PRIVATE_FILE_MODE)
        os.close(descriptor)
        os.chmod(self.path, PRIVATE_FILE_MODE)

    def _open_connection(self) -> sqlite3.Connection:
        conn = sqlite3.connect(
            self.path,
            timeout=self._connect_timeout,
            isolation_level=None,
            check_same_thread=False,
        )
        conn.row_factory = sqlite3.Row
        conn.execute(f"PRAGMA busy_timeout = {self._busy_timeout_ms}")
        conn.execute("PRAGMA synchronous = NORMAL")
        conn.execute("PRAGMA foreign_keys = ON")
        return conn


__all__ = [
    "DEFAULT_BUSY_TIMEOUT_MS",
    "FactoryDatabase",
    "PRIVATE_FILE_MODE",
    "lock_for_path",
]
