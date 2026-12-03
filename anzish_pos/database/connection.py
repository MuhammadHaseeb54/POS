"""SQLite connection management with WAL mode, FULL sync, busy timeout, and safe locking."""

from __future__ import annotations

from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
import sqlite3
import threading
from typing import Iterator

from sqlalchemy import Engine, create_engine, event
from sqlalchemy.engine import make_url
from sqlalchemy.orm import Session, sessionmaker

from config.settings import DATABASE_URL, ensure_directories
from database.models import Base

REQUIRED_CORE_TABLES: tuple[str, ...] = (
    "users",
    "categories",
    "products",
    "sales",
    "sale_items",
    "customers",
    "suppliers",
    "purchases",
    "expenses",
    "app_settings",
)


@dataclass(frozen=True)
class DatabaseIntegrityResult:
    """Result of SQLite integrity and table presence diagnostics."""

    is_healthy: bool
    integrity_messages: list[str]
    missing_tables: list[str]
    error_message: str | None = None


def _configure_sqlite_connection(dbapi_connection, _connection_record) -> None:
    """Configure SQLite durability, foreign keys, WAL mode, and busy timeout."""
    cursor = dbapi_connection.cursor()
    cursor.execute("PRAGMA foreign_keys=ON;")
    cursor.execute("PRAGMA busy_timeout=10000;")
    cursor.execute("PRAGMA temp_store=MEMORY;")
    # Enable WAL and synchronous=FULL for file-backed databases
    db_list = cursor.execute("PRAGMA database_list;").fetchall()
    is_memory = any((row[2] or "") == "" for row in db_list)
    if not is_memory:
        cursor.execute("PRAGMA journal_mode=WAL;")
        cursor.execute("PRAGMA synchronous=FULL;")
    cursor.close()


class DatabaseManager:
    """Thread-safe SQLAlchemy Engine and SessionLocal lifecycle manager."""

    def __init__(self, database_url: str = DATABASE_URL, *, echo: bool = False) -> None:
        self.database_url = database_url
        self.echo = echo
        self._lock = threading.RLock()
        self.engine: Engine = self._build_engine()
        self.SessionLocal = sessionmaker(
            bind=self.engine,
            autoflush=False,
            autocommit=False,
            expire_on_commit=False,
            class_=Session,
        )

    def _build_engine(self) -> Engine:
        engine = create_engine(
            self.database_url,
            echo=self.echo,
            future=True,
            connect_args={"check_same_thread": False, "timeout": 15.0}
            if self.database_url.startswith("sqlite")
            else {},
        )
        if self.database_url.startswith("sqlite"):
            event.listen(engine, "connect", _configure_sqlite_connection)
        return engine

    @property
    def db_file_path(self) -> Path | None:
        """Return the underlying SQLite file Path, or None for in-memory DBs."""
        if not self.database_url.startswith("sqlite"):
            return None
        url = make_url(self.database_url)
        db = url.database
        if not db or db == ":memory:":
            return None
        return Path(db)

    def create_tables(self) -> None:
        """Safely create any missing tables without modifying existing data."""
        with self._lock:
            Base.metadata.create_all(bind=self.engine)

    @contextmanager
    def session_scope(self) -> Iterator[Session]:
        """Provide a transactional scope around a series of operations."""
        session = self.SessionLocal()
        try:
            yield session
            session.commit()
        except Exception:
            session.rollback()
            raise
        finally:
            session.close()

    def checkpoint_wal(self, mode: str = "TRUNCATE") -> None:
        """Flush WAL frames cleanly back into the main SQLite database file."""
        db_path = self.db_file_path
        if db_path is None or not db_path.exists():
            return
        with self._lock:
            with self.engine.connect() as conn:
                conn.exec_driver_sql(f"PRAGMA wal_checkpoint({mode});")

    def check_integrity(self) -> DatabaseIntegrityResult:
        """Run PRAGMA integrity_check and confirm core business tables exist."""
        db_path = self.db_file_path
        if db_path is not None and not db_path.exists():
            return DatabaseIntegrityResult(
                is_healthy=False,
                integrity_messages=[],
                missing_tables=list(REQUIRED_CORE_TABLES),
                error_message=f"Database file is missing: {db_path}",
            )
        try:
            with self._lock:
                with self.engine.connect() as conn:
                    rows = conn.exec_driver_sql("PRAGMA integrity_check;").fetchall()
                    messages = [str(r[0]) for r in rows]
                    table_rows = conn.exec_driver_sql(
                        "SELECT name FROM sqlite_master WHERE type='table'"
                    ).fetchall()
                    existing_tables = {str(r[0]) for r in table_rows}
            missing = [t for t in REQUIRED_CORE_TABLES if t not in existing_tables]
            ok = messages == ["ok"] and not missing
            err = None
            if not ok:
                err_parts = []
                if messages != ["ok"]:
                    err_parts.append(f"Integrity check: {', '.join(messages)}")
                if missing:
                    err_parts.append(f"Missing tables: {', '.join(missing)}")
                err = "; ".join(err_parts)
            return DatabaseIntegrityResult(
                is_healthy=ok,
                integrity_messages=messages,
                missing_tables=missing,
                error_message=err,
            )
        except Exception as exc:
            return DatabaseIntegrityResult(
                is_healthy=False,
                integrity_messages=[],
                missing_tables=[],
                error_message=str(exc),
            )

    def safe_shutdown(self) -> None:
        """Checkpoint WAL and dispose all SQLAlchemy connection pool handles."""
        with self._lock:
            try:
                self.checkpoint_wal("TRUNCATE")
            except Exception:
                pass
            self.engine.dispose()

    def reinitialize_engine(self) -> None:
        """Recreate SQLAlchemy engine & SessionLocal (e.g., right after DB restore)."""
        with self._lock:
            try:
                self.engine.dispose()
            except Exception:
                pass
            self.engine = self._build_engine()
            self.SessionLocal.configure(bind=self.engine)

    def sqlite_backup_to(self, destination_path: Path) -> None:
        """Create a consistent SQLite backup using Python's sqlite3.Connection.backup() API."""
        destination_path.parent.mkdir(parents=True, exist_ok=True)
        src_path = self.db_file_path
        if src_path is None:
            raise RuntimeError("Cannot use file backup API on an in-memory database.")

        with self._lock:
            self.checkpoint_wal("PASSIVE")
            src_conn = sqlite3.connect(str(src_path), timeout=15.0)
            dst_conn = sqlite3.connect(str(destination_path), timeout=15.0)
            try:
                with dst_conn:
                    src_conn.backup(dst_conn)
            finally:
                dst_conn.close()
                src_conn.close()


_default_manager: DatabaseManager | None = None


def get_db_manager() -> DatabaseManager:
    """Return the singleton DatabaseManager for the desktop application."""
    global _default_manager
    if _default_manager is None:
        ensure_directories()
        _default_manager = DatabaseManager(DATABASE_URL)
    return _default_manager


def get_session() -> Session:
    """Create a new SQLAlchemy Session from the default DatabaseManager."""
    return get_db_manager().SessionLocal()
