"""Background in-app backup scheduler with lock protection and clean shutdown."""

from __future__ import annotations

from datetime import datetime, timedelta
import threading
from typing import Callable, Optional

from backup.service import BackupError, BackupService


SCHEDULE_INTERVALS: dict[str, timedelta] = {
    "Every 15 minutes": timedelta(minutes=15),
    "Every 30 minutes": timedelta(minutes=30),
    "Every hour": timedelta(hours=1),
    "Every 6 hours": timedelta(hours=6),
    "Daily": timedelta(days=1),
    "Weekly": timedelta(weeks=1),
}


class BackupScheduler:
    """
    Runs periodic Daily/Weekly/Monthly and interval backups safely in a background thread
    while the application is open, using a mutex to avoid duplicate/overlapping runs.
    """

    def __init__(
        self,
        backup_service: BackupService,
        *,
        poll_seconds: float = 30.0,
        on_event: Optional[Callable[[str, str], None]] = None,
    ) -> None:
        self.backup_service = backup_service
        self.poll_seconds = poll_seconds
        self.on_event = on_event

        self._stop_event = threading.Event()
        self._job_lock = threading.Lock()
        self._thread: threading.Thread | None = None

    @property
    def is_running(self) -> bool:
        return self._thread is not None and self._thread.is_alive()

    def start(self) -> None:
        if self.is_running:
            return
        self._stop_event.clear()
        self._thread = threading.Thread(
            target=self._run_loop, name="AnzishBackupScheduler", daemon=True
        )
        self._thread.start()

    def stop(self, timeout: float = 3.0) -> None:
        self._stop_event.set()
        if self._thread is not None and self._thread.is_alive():
            self._thread.join(timeout=timeout)

    def _emit(self, level: str, message: str) -> None:
        if self.on_event is not None:
            try:
                self.on_event(level, message)
            except Exception:
                pass

    def _run_loop(self) -> None:
        # Short initial delay so startup UI appears immediately, then check overdue backups
        if self._stop_event.wait(2.0):
            return
        while not self._stop_event.is_set():
            try:
                self.run_due_backups()
            except Exception as exc:
                self._emit("error", f"Scheduled backup error: {exc}")
            if self._stop_event.wait(self.poll_seconds):
                break

    def run_due_backups(self) -> list[str]:
        """
        Check Daily, Weekly, Monthly, and configured interval schedules; run any due jobs
        without creating duplicates if another job is already running.
        """
        if not self.backup_service.settings_service.get_bool("backup_enabled", True):
            return []

        if not self._job_lock.acquire(blocking=False):
            return []

        executed: list[str] = []
        try:
            now = datetime.now()
            use_usb = self.backup_service.settings_service.get_bool(
                "usb_backup_enabled", False
            )
            use_cloud = self.backup_service.settings_service.get_bool(
                "cloud_backup_enabled", False
            )

            # 1. Daily backup check (due if none today)
            last_daily = self.backup_service.get_last_verified_backup(
                storage_target="Local", backup_type="Daily"
            )
            if last_daily is None or last_daily.backup_date < now.date():
                rec, usb_res, cloud_res = self._safe_backup(
                    "Daily",
                    skip_if_unchanged=(last_daily is not None),
                    also_usb=use_usb,
                    also_cloud=use_cloud,
                )
                if rec is not None:
                    executed.append("Daily")
                    self._notify_mirrors(rec.filename, usb_res, cloud_res)

            # 2. Weekly backup check (due if none in past 7 days)
            last_weekly = self.backup_service.get_last_verified_backup(
                storage_target="Local", backup_type="Weekly"
            )
            if last_weekly is None or (now - last_weekly.created_at) >= timedelta(days=7):
                rec, _, _ = self._safe_backup(
                    "Weekly", skip_if_unchanged=(last_weekly is not None)
                )
                if rec is not None:
                    executed.append("Weekly")

            # 3. Monthly backup check (due if none in current month)
            last_monthly = self.backup_service.get_last_verified_backup(
                storage_target="Local", backup_type="Monthly"
            )
            if (
                last_monthly is None
                or (last_monthly.backup_date.year, last_monthly.backup_date.month)
                != (now.year, now.month)
            ):
                rec, _, _ = self._safe_backup(
                    "Monthly", skip_if_unchanged=(last_monthly is not None)
                )
                if rec is not None:
                    executed.append("Monthly")

            # 4. Configured interval check (15m / 30m / 1h / 6h)
            sched_name = self.backup_service.settings_service.get(
                "backup_schedule", "Every hour"
            )
            interval = SCHEDULE_INTERVALS.get(sched_name, timedelta(hours=1))
            if interval < timedelta(days=1):
                last_any = self.backup_service.get_last_verified_backup(
                    storage_target="Local"
                )
                if last_any is None or (now - last_any.created_at) >= interval:
                    rec, usb_res, cloud_res = self._safe_backup(
                        "Daily",
                        skip_if_unchanged=True,
                        also_usb=use_usb,
                        also_cloud=use_cloud,
                    )
                    if rec is not None:
                        executed.append(sched_name)
                        self._notify_mirrors(rec.filename, usb_res, cloud_res)

            if executed:
                self.backup_service.apply_retention_policy()
        finally:
            self._job_lock.release()

        return executed

    def _safe_backup(
        self,
        backup_type: str,
        *,
        skip_if_unchanged: bool,
        also_usb: bool = False,
        also_cloud: bool = False,
    ):
        try:
            return self.backup_service.create_backup(
                backup_type,
                skip_if_unchanged=skip_if_unchanged,
                also_usb=also_usb,
                also_cloud=also_cloud,
            )
        except BackupError as exc:
            self._emit("error", str(exc))
            return None, None, None

    def _notify_mirrors(self, filename: str, usb_res, cloud_res) -> None:
        self._emit("info", f"Automatic backup verified: {filename}")
        if usb_res is not None and not usb_res.success:
            self._emit("warning", f"USB backup unavailable: {usb_res.message}")
        if cloud_res is not None and not cloud_res.success:
            self._emit("warning", f"Cloud backup error: {cloud_res.message}")
