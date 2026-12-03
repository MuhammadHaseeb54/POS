"""Backup, verification, retention, USB, cloud, and scheduling module."""

from backup.cloud_provider import (
    CloudBackupManager,
    CloudBackupProvider,
    CloudUploadResult,
    GoogleDriveAPIProvider,
    OneDriveSyncFolderProvider,
)
from backup.scheduler import BackupScheduler
from backup.service import BackupError, BackupHealthStatus, BackupService
from backup.usb_backup import USBBackupManager, USBBackupResult, detect_removable_drives
from backup.verification import BackupVerificationResult, verify_backup_file

__all__ = [
    "BackupError",
    "BackupHealthStatus",
    "BackupScheduler",
    "BackupService",
    "BackupVerificationResult",
    "CloudBackupManager",
    "CloudBackupProvider",
    "CloudUploadResult",
    "GoogleDriveAPIProvider",
    "OneDriveSyncFolderProvider",
    "USBBackupManager",
    "USBBackupResult",
    "detect_removable_drives",
    "verify_backup_file",
]
