"""Database corruption detection, diagnostic preservation, and safe verified restoration."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
import logging
from pathlib import Path
import shutil
import sqlite3
from typing import Optional

from audit.service import AuditService
from backup.verification import verify_backup_file
from config.settings import DEFAULT_BACKUP_DIR, LOGS_DIR
from database.connection import DatabaseManager
from database.migrations import apply_phase2_migrations
from database.models import User
from modules.settings.service import SettingsService
from utils.validators import ValidationError


class RecoveryError(ValidationError):
    """Raised when database restoration or recovery fails."""


@dataclass(frozen=True)
class LiveDatabaseDiagnostic:
    """Outcome of live database health & corruption inspection."""

    is_healthy: bool
    message: str
    diagnostic_copy_path: Path | None = None
    recommended_action: str | None = None


@dataclass(frozen=True)
class RestoreResult:
    """Outcome of a verified database restore operation."""

    success: bool
    restored_from: Path
    safety_backup_path: Path | None
    message: str


class IntegrityMonitor:
    """Detects live SQLite corruption or missing tables and preserves diagnostic copies."""

    def __init__(self, db: DatabaseManager, logs_dir: Path | None = None) -> None:
        self.db = db
        self.logs_dir = logs_dir or LOGS_DIR
        self.logger = logging.getLogger("anzish_pos.recovery")

    def diagnose_live_database(self) -> LiveDatabaseDiagnostic:
        res = self.db.check_integrity()
        if res.is_healthy:
            return LiveDatabaseDiagnostic(
                is_healthy=True,
                message="Database integrity check passed (PRAGMA integrity_check = ok).",
            )

        db_path = self.db.db_file_path
        diag_copy: Path | None = None
        if db_path is not None and db_path.exists():
            try:
                self.logs_dir.mkdir(parents=True, exist_ok=True)
                diag_copy = (
                    self.logs_dir
                    / f"diagnostic_corrupted_{datetime.now():%Y-%m-%d_%H-%M-%S}.db"
                )
                shutil.copy2(db_path, diag_copy)
            except Exception as copy_exc:
                self.logger.error("Failed to create diagnostic DB copy: %s", copy_exc)

        err_msg = res.error_message or "Unknown database integrity failure."
        self.logger.error("Database integrity failure detected: %s", err_msg)
        return LiveDatabaseDiagnostic(
            is_healthy=False,
            message=err_msg,
            diagnostic_copy_path=diag_copy,
            recommended_action=(
                "Stop write operations and restore from the latest verified backup "
                "in Backup & Recovery."
            ),
        )


class RestoreService:
    """Safely restores a verified backup into the live SQLite database with automatic rollback."""

    def __init__(
        self,
        db: DatabaseManager,
        settings_service: SettingsService,
        audit_service: AuditService | None = None,
        logs_dir: Path | None = None,
    ) -> None:
        self.db = db
        self.settings_service = settings_service
        self.audit_service = audit_service
        self.logs_dir = logs_dir or LOGS_DIR
        self.logger = logging.getLogger("anzish_pos.restore")

    def _log_recovery_event(self, message: str) -> None:
        self.logs_dir.mkdir(parents=True, exist_ok=True)
        rec_log = self.logs_dir / "recovery.log"
        stamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        with rec_log.open("a", encoding="utf-8") as fh:
            fh.write(f"[{stamp}] {message}\n")
        self.logger.info(message)

    def _create_before_restore_safety_copy(self, live_db: Path) -> Path | None:
        raw_root = self.settings_service.get(
            "local_backup_dir", str(DEFAULT_BACKUP_DIR)
        ).strip()
        root = Path(raw_root) if raw_root else DEFAULT_BACKUP_DIR
        safety_dir = root / "Before_Restore"
        safety_dir.mkdir(parents=True, exist_ok=True)
        safety_path = (
            safety_dir / f"Anzish_Before_Restore_{datetime.now():%Y-%m-%d_%H-%M-%S}.db"
        )
        if not live_db.exists():
            return None
        try:
            self.db.sqlite_backup_to(safety_path)
            return safety_path
        except Exception:
            # If the live DB is damaged, preserve a raw file copy before replacing
            shutil.copy2(live_db, safety_path)
            return safety_path

    @staticmethod
    def _remove_wal_sidecars(live_db: Path) -> None:
        for suffix in ("-wal", "-shm", "-journal"):
            sidecar = Path(f"{live_db}{suffix}")
            if sidecar.exists():
                sidecar.unlink(missing_ok=True)

    def restore_from_backup(
        self,
        backup_path: Path,
        *,
        actor: Optional[User] = None,
    ) -> RestoreResult:
        """
        Verify selected backup, create Before_Restore safety copy, suspend DB engine,
        restore via SQLite backup API, reinitialize engine, and verify restored DB.
        Rolls back to the safety copy if post-restore verification fails.
        """
        live_db = self.db.db_file_path
        if live_db is None:
            raise RecoveryError("Restore is only supported for file-backed SQLite databases.")

        # 1. Strictly verify candidate backup BEFORE touching live DB
        check = verify_backup_file(backup_path)
        if not check.is_valid:
            msg = f"Restore aborted: selected backup is invalid ({check.error_message})."
            self._log_recovery_event(msg)
            raise RecoveryError(msg)

        # 2. Create safety backup of current live DB
        safety_path = self._create_before_restore_safety_copy(live_db)
        self._log_recovery_event(
            f"Safety copy created prior to restore: {safety_path}"
        )

        # 3. Safely suspend DB connections & flush WAL
        self.db.safe_shutdown()
        self._remove_wal_sidecars(live_db)

        try:
            # 4. Copy verified backup cleanly using sqlite3.Connection.backup()
            src_conn = sqlite3.connect(
                f"file:{backup_path.resolve().as_posix()}?mode=ro",
                uri=True,
                timeout=15.0,
            )
            dst_conn = sqlite3.connect(str(live_db), timeout=15.0)
            try:
                with dst_conn:
                    src_conn.backup(dst_conn)
            finally:
                dst_conn.close()
                src_conn.close()

            # 5. Reinitialize SQLAlchemy engine & run idempotent schema migrations
            self.db.reinitialize_engine()
            apply_phase2_migrations(self.db)

            # 6. Verify restored live database
            post_check = self.db.check_integrity()
            if not post_check.is_healthy:
                raise RecoveryError(
                    f"Restored database failed post-restore integrity check: {post_check.error_message}"
                )
        except Exception as exc:
            # Roll back from safety backup if anything failed
            self.db.safe_shutdown()
            self._remove_wal_sidecars(live_db)
            if safety_path is not None and safety_path.exists():
                shutil.copy2(safety_path, live_db)
            self.db.reinitialize_engine()
            err_msg = f"Restore failed and rolled back to safety backup: {exc}"
            self._log_recovery_event(err_msg)
            raise RecoveryError(err_msg) from exc

        ok_msg = f"Database restored and verified successfully from '{backup_path.name}'."
        self._log_recovery_event(ok_msg)
        if self.audit_service:
            self.audit_service.log_action(
                user=actor,
                action="DATABASE_RESTORED",
                module="Recovery",
                description=ok_msg,
            )
        return RestoreResult(
            success=True,
            restored_from=backup_path,
            safety_backup_path=safety_path,
            message=ok_msg,
        )
