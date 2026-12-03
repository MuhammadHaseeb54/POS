"""SQLite backup verification: existence, header, integrity_check, and table checks."""

from __future__ import annotations

from dataclasses import dataclass
import hashlib
from pathlib import Path
import sqlite3

from database.connection import REQUIRED_CORE_TABLES


@dataclass(frozen=True)
class BackupVerificationResult:
    """Detailed verification outcome for a SQLite backup file."""

    is_valid: bool
    file_size_bytes: int
    sha256_hash: str | None
    integrity_messages: list[str]
    missing_tables: list[str]
    error_message: str | None = None


def compute_sha256(file_path: Path) -> str:
    digest = hashlib.sha256()
    with file_path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            digest.update(chunk)
    return digest.hexdigest()


def verify_backup_file(
    backup_path: Path,
    *,
    required_tables: tuple[str, ...] = REQUIRED_CORE_TABLES,
) -> BackupVerificationResult:
    """
    Verify that `backup_path` is a complete, readable, uncorrupted SQLite database
    containing all required POS tables.
    """
    if not backup_path.exists() or not backup_path.is_file():
        return BackupVerificationResult(
            is_valid=False,
            file_size_bytes=0,
            sha256_hash=None,
            integrity_messages=[],
            missing_tables=list(required_tables),
            error_message=f"Backup file does not exist: {backup_path}",
        )

    size = backup_path.stat().st_size
    if size < 4096:
        return BackupVerificationResult(
            is_valid=False,
            file_size_bytes=size,
            sha256_hash=None,
            integrity_messages=[],
            missing_tables=list(required_tables),
            error_message=f"Backup file size ({size} bytes) is too small to be a valid database.",
        )

    try:
        with backup_path.open("rb") as fh:
            header = fh.read(16)
        if header != b"SQLite format 3\x00":
            return BackupVerificationResult(
                is_valid=False,
                file_size_bytes=size,
                sha256_hash=None,
                integrity_messages=[],
                missing_tables=list(required_tables),
                error_message="File is not a valid SQLite 3 database header.",
            )

        sha256 = compute_sha256(backup_path)
        uri = f"file:{backup_path.resolve().as_posix()}?mode=ro"
        conn = sqlite3.connect(uri, uri=True, timeout=10.0)
        try:
            int_rows = conn.execute("PRAGMA integrity_check;").fetchall()
            messages = [str(r[0]) for r in int_rows]
            tbl_rows = conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table'"
            ).fetchall()
            present_tables = {str(r[0]) for r in tbl_rows}
            missing = [t for t in required_tables if t not in present_tables]

            # Confirm core tables are actually readable
            if not missing:
                conn.execute("SELECT COUNT(*) FROM products;").fetchone()
                conn.execute("SELECT COUNT(*) FROM sales;").fetchone()
        finally:
            conn.close()

        is_ok = messages == ["ok"] and not missing
        err = None
        if not is_ok:
            parts = []
            if messages != ["ok"]:
                parts.append(f"SQLite integrity check failed: {', '.join(messages)}")
            if missing:
                parts.append(f"Missing required tables: {', '.join(missing)}")
            err = "; ".join(parts)

        return BackupVerificationResult(
            is_valid=is_ok,
            file_size_bytes=size,
            sha256_hash=sha256,
            integrity_messages=messages,
            missing_tables=missing,
            error_message=err,
        )
    except Exception as exc:
        return BackupVerificationResult(
            is_valid=False,
            file_size_bytes=size,
            sha256_hash=None,
            integrity_messages=[],
            missing_tables=[],
            error_message=f"Failed to verify SQLite backup: {exc}",
        )
