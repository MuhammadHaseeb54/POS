"""Core SQLite backup service, organization, verification, retention, and health checks."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta
import hashlib
from pathlib import Path
import shutil
from typing import Optional

from sqlalchemy import desc, func, select, text

from audit.service import AuditService
from backup.cloud_provider import CloudBackupManager, CloudUploadResult
from backup.usb_backup import USBBackupManager, USBBackupResult
from backup.verification import verify_backup_file
from config.settings import BACKUP_SUBFOLDERS, DEFAULT_BACKUP_DIR
from database.connection import DatabaseManager
from database.models import BackupRecord, User
from modules.settings.service import SettingsService
from utils.validators import ValidationError


class BackupError(ValidationError):
    """Raised when backup creation, verification, or deletion fails."""


@dataclass(frozen=True)
class BackupHealthStatus:
    """Snapshot used for Dashboard warnings and Backup screen indicators."""

    last_verified_backup: BackupRecord | None
    local_status: str
    usb_status: str
    cloud_status: str
    schedule_label: str
    free_disk_mb: int
    warnings: list[str]


class BackupService:
    """Coordinates SQLite-safe local, USB, and cloud backups with retention and verification."""

    def __init__(
        self,
        db: DatabaseManager,
        settings_service: SettingsService,
        audit_service: AuditService | None = None,
        cloud_manager: CloudBackupManager | None = None,
    ) -> None:
        self.db = db
        self.settings_service = settings_service
        self.audit_service = audit_service
        self.usb_manager = USBBackupManager()
        self.cloud_manager = cloud_manager or CloudBackupManager()

    def get_backup_root(self) -> Path:
        raw = self.settings_service.get("local_backup_dir", str(DEFAULT_BACKUP_DIR)).strip()
        root = Path(raw) if raw else DEFAULT_BACKUP_DIR
        self.ensure_backup_folders(root)
        return root

    @staticmethod
    def ensure_backup_folders(root: Path) -> None:
        root.mkdir(parents=True, exist_ok=True)
        for sub in BACKUP_SUBFOLDERS:
            (root / sub).mkdir(parents=True, exist_ok=True)

    @staticmethod
    def _normalize_backup_type(backup_type: str) -> str:
        mapping = {
            "daily": "Daily",
            "weekly": "Weekly",
            "monthly": "Monthly",
            "manual": "Manual",
            "before_update": "Before_Update",
            "before_restore": "Before_Restore",
        }
        cleaned = (backup_type or "Manual").strip()
        return mapping.get(cleaned.lower(), cleaned if cleaned in BACKUP_SUBFOLDERS else "Manual")

    def _record_history(
        self,
        *,
        backup_type: str,
        filename: str,
        file_path: Path,
        storage_target: str,
        file_size_bytes: int,
        sha256_hash: str | None,
        verification_status: str,
        result: str,
        is_protected: bool = False,
        error_message: str | None = None,
        now: datetime | None = None,
    ) -> BackupRecord:
        ts = now or datetime.now()
        code = f"BKP-{storage_target.upper()}-{ts:%Y%m%d-%H%M%S}-{ts.microsecond:06d}"
        rec = BackupRecord(
            backup_code=code,
            backup_type=backup_type,
            filename=filename,
            file_path=str(file_path),
            storage_target=storage_target,
            backup_date=ts.date(),
            backup_time=ts.strftime("%H:%M:%S"),
            file_size_bytes=file_size_bytes,
            db_hash_sha256=sha256_hash,
            verification_status=verification_status,
            result=result,
            is_protected=is_protected,
            error_message=error_message,
            created_at=ts,
        )
        with self.db.session_scope() as session:
            session.add(rec)
            session.flush()
            session.refresh(rec)
            return rec

    def get_last_verified_backup(
        self, *, storage_target: str | None = None, backup_type: str | None = None
    ) -> BackupRecord | None:
        with self.db.session_scope() as session:
            stmt = (
                select(BackupRecord)
                .where(
                    BackupRecord.verification_status == "Verified",
                    BackupRecord.result == "Success",
                )
                .order_by(desc(BackupRecord.created_at), desc(BackupRecord.id))
            )
            if storage_target:
                stmt = stmt.where(BackupRecord.storage_target == storage_target)
            if backup_type:
                stmt = stmt.where(BackupRecord.backup_type == backup_type)
            return session.scalars(stmt).first()

    def _compute_business_fingerprint(self) -> str:
        """Compute deterministic hash of business tables (excluding backup/audit metadata)."""
        digest = hashlib.sha256()
        tables = (
            "users",
            "categories",
            "products",
            "customers",
            "suppliers",
            "sales",
            "sale_items",
            "sales_returns",
            "sales_return_items",
            "purchases",
            "purchase_items",
            "purchase_returns",
            "purchase_return_items",
            "expenses",
            "stock_adjustments",
        )
        with self.db.session_scope() as session:
            for tbl in tables:
                rows = session.execute(text(f"SELECT * FROM {tbl} ORDER BY id ASC")).all()
                digest.update(f"{tbl}:{len(rows)}|".encode("utf-8"))
                for r in rows:
                    digest.update(repr(tuple(r)).encode("utf-8"))
            cfg_rows = session.execute(
                text(
                    "SELECT key, value FROM app_settings "
                    "WHERE key != 'last_backup_fingerprint' ORDER BY key ASC"
                )
            ).all()
            for k, v in cfg_rows:
                digest.update(f"{k}={v}|".encode("utf-8"))
        return digest.hexdigest()

    def create_backup(
        self,
        backup_type: str = "Manual",
        *,
        skip_if_unchanged: bool = False,
        is_protected: bool | None = None,
        actor: Optional[User] = None,
        also_usb: bool = False,
        also_cloud: bool = False,
        custom_output_path: Path | None = None,
    ) -> tuple[BackupRecord | None, USBBackupResult | None, CloudUploadResult | None]:
        """
        Create a SQLite-safe backup using sqlite3.Connection.backup(), verify its
        integrity and tables, record metadata, and optionally mirror to USB/Cloud.
        """
        norm_type = self._normalize_backup_type(backup_type)
        protected_flag = (
            is_protected if is_protected is not None else (norm_type == "Manual")
        )
        now = datetime.now()

        current_fp = self._compute_business_fingerprint()
        if skip_if_unchanged:
            last_local = self.get_last_verified_backup(storage_target="Local")
            last_fp = self.settings_service.get("last_backup_fingerprint", "")
            if (
                last_local is not None
                and last_fp == current_fp
                and Path(last_local.file_path).exists()
            ):
                return None, None, None

        if custom_output_path is not None:
            dest_path = custom_output_path
            dest_path.parent.mkdir(parents=True, exist_ok=True)
        else:
            root = self.get_backup_root()
            folder = root / norm_type
            folder.mkdir(parents=True, exist_ok=True)
            filename = f"Anzish_{norm_type}_{now:%Y-%m-%d_%H-%M-%S}.db"
            dest_path = folder / filename
            if dest_path.exists():
                filename = f"Anzish_{norm_type}_{now:%Y-%m-%d_%H-%M-%S}_{now.microsecond:06d}.db"
                dest_path = folder / filename

        # Use SQLite online backup API to safely capture WAL + main DB consistently
        try:
            self.db.sqlite_backup_to(dest_path)
        except Exception as exc:
            rec = self._record_history(
                backup_type=norm_type,
                filename=dest_path.name,
                file_path=dest_path,
                storage_target="Local",
                file_size_bytes=0,
                sha256_hash=None,
                verification_status="Failed",
                result="Failed",
                is_protected=False,
                error_message=str(exc),
                now=now,
            )
            raise BackupError(f"Backup failed: {exc}") from exc

        check = verify_backup_file(dest_path)
        if not check.is_valid:
            rec = self._record_history(
                backup_type=norm_type,
                filename=dest_path.name,
                file_path=dest_path,
                storage_target="Local",
                file_size_bytes=check.file_size_bytes,
                sha256_hash=check.sha256_hash,
                verification_status="Failed",
                result="Failed",
                is_protected=False,
                error_message=check.error_message,
                now=now,
            )
            raise BackupError(f"Backup verification failed: {check.error_message}")

        rec = self._record_history(
            backup_type=norm_type,
            filename=dest_path.name,
            file_path=dest_path,
            storage_target="Local",
            file_size_bytes=check.file_size_bytes,
            sha256_hash=check.sha256_hash,
            verification_status="Verified",
            result="Success",
            is_protected=protected_flag,
            now=now,
        )
        self.settings_service.update_settings({"last_backup_fingerprint": current_fp})

        if self.audit_service:
            self.audit_service.log_action(
                user=actor,
                action="BACKUP_CREATED",
                module="Backup",
                description=f"Created verified {norm_type} backup '{dest_path.name}' ({check.file_size_bytes} bytes).",
            )

        usb_res: USBBackupResult | None = None
        if also_usb:
            usb_dir = self.settings_service.get("usb_backup_dir", "")
            usb_res = self.usb_manager.backup_to_usb(dest_path, usb_dir)
            self._record_history(
                backup_type="USB",
                filename=usb_res.destination_path.name
                if usb_res.destination_path
                else dest_path.name,
                file_path=usb_res.destination_path or Path(usb_dir or "USB"),
                storage_target="USB",
                file_size_bytes=usb_res.file_size_bytes,
                sha256_hash=usb_res.sha256_hash,
                verification_status="Verified" if usb_res.success else "Failed",
                result="Success" if usb_res.success else "Failed",
                is_protected=False,
                error_message=None if usb_res.success else usb_res.message,
            )

        cloud_res: CloudUploadResult | None = None
        if also_cloud:
            provider = self.cloud_manager.build_provider(
                self.settings_service.get("cloud_provider", "Not Configured"),
                sync_folder=self.settings_service.get("cloud_sync_folder", ""),
                credentials_path=self.settings_service.get(
                    "cloud_credentials_path", ""
                ),
            )
            cloud_res = self.cloud_manager.upload_verified_backup(dest_path, provider)
            self._record_history(
                backup_type="Cloud",
                filename=dest_path.name,
                file_path=Path(cloud_res.remote_path_or_id or provider.provider_name),
                storage_target="Cloud",
                file_size_bytes=cloud_res.file_size_bytes,
                sha256_hash=cloud_res.sha256_hash,
                verification_status="Verified" if cloud_res.success else "Failed",
                result="Success" if cloud_res.success else "Failed",
                is_protected=False,
                error_message=None if cloud_res.success else cloud_res.message,
            )

        return rec, usb_res, cloud_res

    def verify_existing_backup(self, backup_path: Path) -> tuple[bool, str]:
        """Verify an arbitrary backup file and update matching history record if tracked."""
        check = verify_backup_file(backup_path)
        with self.db.session_scope() as session:
            rec = session.scalar(
                select(BackupRecord).where(BackupRecord.file_path == str(backup_path))
            )
            if rec is not None:
                rec.verification_status = "Verified" if check.is_valid else "Failed"
                rec.result = "Success" if check.is_valid else "Failed"
                rec.file_size_bytes = check.file_size_bytes
                rec.db_hash_sha256 = check.sha256_hash
                rec.error_message = check.error_message
        if check.is_valid:
            return (
                True,
                f"Verified valid SQLite backup ({check.file_size_bytes:,} bytes).",
            )
        return False, check.error_message or "Backup verification failed."

    def apply_retention_policy(self) -> int:
        """
        Safely prune expired Daily/Weekly/Monthly backups while guaranteeing:
        - Protected manual backups & Before_Restore backups are never deleted
        - Live DB is never touched
        - At least one newer verified backup exists before removing any old backup
        """
        daily_days = max(1, self.settings_service.get_int("retention_daily_days", 30))
        weekly_weeks = max(1, self.settings_service.get_int("retention_weekly_weeks", 12))
        monthly_months = max(
            1, self.settings_service.get_int("retention_monthly_months", 12)
        )

        now = datetime.now()
        cutoffs = {
            "Daily": now - timedelta(days=daily_days),
            "Weekly": now - timedelta(weeks=weekly_weeks),
            "Monthly": now - timedelta(days=monthly_months * 30),
        }

        deleted_count = 0
        live_db_resolved = (
            self.db.db_file_path.resolve() if self.db.db_file_path else None
        )

        with self.db.session_scope() as session:
            all_verified_local = list(
                session.scalars(
                    select(BackupRecord)
                    .where(
                        BackupRecord.storage_target == "Local",
                        BackupRecord.verification_status == "Verified",
                        BackupRecord.result == "Success",
                    )
                    .order_by(desc(BackupRecord.created_at))
                ).all()
            )
            existing_verified = [
                r for r in all_verified_local if Path(r.file_path).exists()
            ]
            if len(existing_verified) <= 1:
                return 0

            for b_type, cutoff in cutoffs.items():
                typed_verified = [
                    r for r in existing_verified if r.backup_type == b_type
                ]
                if len(typed_verified) <= 1:
                    continue
                newest_for_type = typed_verified[0]

                for rec in typed_verified[1:]:
                    if rec.is_protected:
                        continue
                    if rec.created_at >= cutoff:
                        continue
                    if rec.created_at >= newest_for_type.created_at:
                        continue
                    if len(existing_verified) <= 1:
                        break

                    path = Path(rec.file_path)
                    if live_db_resolved and path.exists() and path.resolve() == live_db_resolved:
                        continue
                    if path.exists():
                        path.unlink(missing_ok=True)
                    session.delete(rec)
                    existing_verified.remove(rec)
                    deleted_count += 1

        return deleted_count

    def delete_backup_record(
        self, record_id: int, *, actor: Optional[User] = None
    ) -> None:
        """Delete a single backup manually while refusing to delete the last verified backup."""
        with self.db.session_scope() as session:
            rec = session.get(BackupRecord, record_id)
            if rec is None:
                raise BackupError("Selected backup record not found.")

            if rec.verification_status == "Verified" and rec.storage_target == "Local":
                other_verified = (
                    session.scalar(
                        select(func.count(BackupRecord.id)).where(
                            BackupRecord.id != record_id,
                            BackupRecord.storage_target == "Local",
                            BackupRecord.verification_status == "Verified",
                        )
                    )
                    or 0
                )
                if other_verified == 0:
                    raise BackupError(
                        "Cannot delete the only verified local backup."
                    )

            path = Path(rec.file_path)
            live_db = self.db.db_file_path
            if live_db and path.exists() and path.resolve() == live_db.resolve():
                raise BackupError("Safety guard blocked deleting the live database.")

            filename = rec.filename
            if path.exists() and path.is_file():
                path.unlink(missing_ok=True)
            session.delete(rec)

        if self.audit_service:
            self.audit_service.log_action(
                user=actor,
                action="BACKUP_DELETED",
                module="Backup",
                description=f"Deleted backup '{filename}'.",
            )

    def list_history(
        self,
        *,
        backup_type: str = "All",
        storage_target: str = "All",
        limit: int = 200,
    ) -> list[BackupRecord]:
        with self.db.session_scope() as session:
            stmt = (
                select(BackupRecord)
                .order_by(desc(BackupRecord.created_at), desc(BackupRecord.id))
                .limit(limit)
            )
            if backup_type and backup_type != "All":
                stmt = stmt.where(BackupRecord.backup_type == backup_type)
            if storage_target and storage_target != "All":
                stmt = stmt.where(BackupRecord.storage_target == storage_target)
            return list(session.scalars(stmt).all())

    def get_health_status(self) -> BackupHealthStatus:
        """Evaluate local, USB, cloud, schedule, disk space, and overdue warnings."""
        root = self.get_backup_root()
        last_local = self.get_last_verified_backup(storage_target="Local")
        last_usb = self.get_last_verified_backup(storage_target="USB")
        last_cloud = self.get_last_verified_backup(storage_target="Cloud")

        schedule = self.settings_service.get("backup_schedule", "Every hour")
        enabled = self.settings_service.get_bool("backup_enabled", True)
        warn_hours = max(1, self.settings_service.get_int("backup_warning_hours", 24))
        warnings: list[str] = []

        if last_local is None:
            local_status = "No Verified Backup"
            warnings.append("No verified local backup exists yet. Click 'Backup Now'.")
        else:
            age_hours = (datetime.now() - last_local.created_at).total_seconds() / 3600
            local_status = (
                f"Verified ({last_local.backup_date:%Y-%m-%d} {last_local.backup_time})"
            )
            if age_hours > warn_hours:
                warnings.append(
                    f"Last verified backup is {int(age_hours)} hour(s) old (threshold: {warn_hours}h)."
                )

        usb_enabled = self.settings_service.get_bool("usb_backup_enabled", False)
        usb_dir = self.settings_service.get("usb_backup_dir", "")
        if not usb_enabled and not usb_dir:
            usb_status = "Not Configured"
        elif last_usb is not None:
            usb_status = f"Last OK: {last_usb.backup_date:%Y-%m-%d} {last_usb.backup_time}"
        else:
            usb_status = "Configured (Pending)"

        cloud_enabled = self.settings_service.get_bool("cloud_backup_enabled", False)
        cloud_provider = self.settings_service.get("cloud_provider", "Not Configured")
        if not cloud_enabled or cloud_provider == "Not Configured":
            cloud_status = "Not Connected"
        elif last_cloud is not None:
            cloud_status = f"{cloud_provider} ({last_cloud.backup_date:%Y-%m-%d})"
        else:
            cloud_status = f"{cloud_provider} (No uploads yet)"

        try:
            free_mb = int(shutil.disk_usage(root).free // (1024 * 1024))
        except Exception:
            free_mb = 0
        if 0 < free_mb < 100:
            warnings.append(f"Low backup disk space: only {free_mb} MB free at {root}.")

        sched_label = f"{schedule} ({'Active' if enabled else 'Paused'})"
        return BackupHealthStatus(
            last_verified_backup=last_local,
            local_status=local_status,
            usb_status=usb_status,
            cloud_status=cloud_status,
            schedule_label=sched_label,
            free_disk_mb=free_mb,
            warnings=warnings,
        )
