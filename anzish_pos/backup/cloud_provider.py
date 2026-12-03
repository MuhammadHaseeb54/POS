"""Optional cloud backup provider abstraction, OneDrive/Drive sync folder, and API hook."""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass
from datetime import datetime
import json
from pathlib import Path
import shutil
from typing import Callable, Optional

from backup.verification import compute_sha256, verify_backup_file


@dataclass(frozen=True)
class CloudUploadResult:
    """Outcome of a cloud backup upload attempt."""

    success: bool
    provider_name: str
    remote_path_or_id: str | None
    file_size_bytes: int
    sha256_hash: str | None
    message: str


@dataclass(frozen=True)
class CloudBackupItem:
    """Represents a backup stored in a connected cloud provider."""

    name: str
    remote_ref: str
    size_bytes: int
    modified_at: datetime


class CloudBackupProvider(ABC):
    """Pluggable interface for cloud backup providers."""

    @property
    @abstractmethod
    def provider_name(self) -> str:
        """Display name of the cloud provider."""

    @abstractmethod
    def is_configured(self) -> bool:
        """Return True only when real credentials/destination are configured."""

    @abstractmethod
    def test_connection(self) -> tuple[bool, str]:
        """Validate connectivity/configuration without leaking credentials."""

    @abstractmethod
    def upload_file(
        self,
        local_path: Path,
        progress_cb: Optional[Callable[[int], None]] = None,
    ) -> CloudUploadResult:
        """Upload a verified backup file and return status."""

    @abstractmethod
    def list_backups(self) -> list[CloudBackupItem]:
        """List available cloud backups."""


class UnconfiguredCloudProvider(CloudBackupProvider):
    """Explicitly reports unconfigured state rather than pretending cloud backup works."""

    @property
    def provider_name(self) -> str:
        return "Not Configured"

    def is_configured(self) -> bool:
        return False

    def test_connection(self) -> tuple[bool, str]:
        return (
            False,
            "No cloud backup provider is connected. Configure OneDrive / Google Drive Sync Folder or Google Drive OAuth.",
        )

    def upload_file(
        self,
        local_path: Path,
        progress_cb: Optional[Callable[[int], None]] = None,
    ) -> CloudUploadResult:
        return CloudUploadResult(
            success=False,
            provider_name=self.provider_name,
            remote_path_or_id=None,
            file_size_bytes=0,
            sha256_hash=None,
            message="Cloud backup is not connected. Select and configure a cloud provider first.",
        )

    def list_backups(self) -> list[CloudBackupItem]:
        return []


class OneDriveSyncFolderProvider(CloudBackupProvider):
    """
    Cloud backup via a local OneDrive / Google Drive Desktop synced folder.
    Works offline-first: backups are written & verified locally and synced by the desktop client.
    """

    def __init__(self, sync_folder: str | Path | None) -> None:
        raw = str(sync_folder or "").strip()
        self.sync_folder: Path | None = Path(raw) if raw else None

    @property
    def provider_name(self) -> str:
        return "OneDrive / Google Drive Sync Folder"

    def is_configured(self) -> bool:
        return self.sync_folder is not None and self.sync_folder.exists()

    def test_connection(self) -> tuple[bool, str]:
        if self.sync_folder is None:
            return False, "Cloud sync folder path is empty."
        if not self.sync_folder.exists():
            return False, f"Cloud sync folder does not exist: {self.sync_folder}"
        target_dir = self.sync_folder / "Anzish_POS_Backups" / "Cloud"
        try:
            target_dir.mkdir(parents=True, exist_ok=True)
            probe = target_dir / ".cloud_probe"
            probe.write_text("ok", encoding="utf-8")
            probe.unlink(missing_ok=True)
            return True, f"Cloud sync folder ready: {target_dir}"
        except Exception as exc:
            return False, f"Cloud sync folder is not writable: {exc}"

    def upload_file(
        self,
        local_path: Path,
        progress_cb: Optional[Callable[[int], None]] = None,
    ) -> CloudUploadResult:
        ok, msg = self.test_connection()
        if not ok or self.sync_folder is None:
            return CloudUploadResult(
                success=False,
                provider_name=self.provider_name,
                remote_path_or_id=None,
                file_size_bytes=0,
                sha256_hash=None,
                message=msg,
            )

        check = verify_backup_file(local_path)
        if not check.is_valid:
            return CloudUploadResult(
                success=False,
                provider_name=self.provider_name,
                remote_path_or_id=None,
                file_size_bytes=0,
                sha256_hash=None,
                message=f"Refused to upload unverified backup: {check.error_message}",
            )

        dest_dir = self.sync_folder / "Anzish_POS_Backups" / "Cloud"
        dest_dir.mkdir(parents=True, exist_ok=True)
        dest_file = dest_dir / local_path.name

        try:
            if progress_cb:
                progress_cb(25)
            shutil.copy2(local_path, dest_file)
            if progress_cb:
                progress_cb(75)
            dest_sha = compute_sha256(dest_file)
            if dest_sha != check.sha256_hash:
                return CloudUploadResult(
                    success=False,
                    provider_name=self.provider_name,
                    remote_path_or_id=str(dest_file),
                    file_size_bytes=dest_file.stat().st_size,
                    sha256_hash=dest_sha,
                    message="Cloud copy checksum mismatch after transfer.",
                )
            if progress_cb:
                progress_cb(100)
            return CloudUploadResult(
                success=True,
                provider_name=self.provider_name,
                remote_path_or_id=str(dest_file),
                file_size_bytes=dest_file.stat().st_size,
                sha256_hash=dest_sha,
                message=f"Synced to cloud folder: {dest_file.name}",
            )
        except Exception as exc:
            return CloudUploadResult(
                success=False,
                provider_name=self.provider_name,
                remote_path_or_id=None,
                file_size_bytes=0,
                sha256_hash=None,
                message=f"Cloud folder upload failed: {exc}",
            )

    def list_backups(self) -> list[CloudBackupItem]:
        if not self.is_configured() or self.sync_folder is None:
            return []
        dest_dir = self.sync_folder / "Anzish_POS_Backups" / "Cloud"
        if not dest_dir.exists():
            return []
        items: list[CloudBackupItem] = []
        for f in sorted(dest_dir.glob("*.db"), reverse=True):
            st = f.stat()
            items.append(
                CloudBackupItem(
                    name=f.name,
                    remote_ref=str(f),
                    size_bytes=st.st_size,
                    modified_at=datetime.fromtimestamp(st.st_mtime),
                )
            )
        return items


class GoogleDriveAPIProvider(CloudBackupProvider):
    """
    Extensible Google Drive API provider interface.
    Requires a valid Google OAuth client_secrets / service account JSON and google-api-python-client.
    Never exposes credential contents in logs and never fakes a successful upload.
    """

    def __init__(self, credentials_path: str | Path | None) -> None:
        raw = str(credentials_path or "").strip()
        self.credentials_path: Path | None = Path(raw) if raw else None

    @property
    def provider_name(self) -> str:
        return "Google Drive API (OAuth)"

    def is_configured(self) -> bool:
        return (
            self.credentials_path is not None
            and self.credentials_path.exists()
            and self.credentials_path.is_file()
        )

    def test_connection(self) -> tuple[bool, str]:
        if not self.is_configured() or self.credentials_path is None:
            return (
                False,
                "Google Drive API credentials JSON file is not configured.",
            )
        try:
            data = json.loads(self.credentials_path.read_text(encoding="utf-8"))
            if not isinstance(data, dict):
                return False, "Invalid Google Drive credentials JSON structure."
        except Exception:
            return False, "Could not parse Google Drive credentials file."

        try:
            import googleapiclient.discovery  # type: ignore  # noqa: F401
        except ImportError:
            return (
                False,
                "Google Drive API packages (google-api-python-client, google-auth-oauthlib) are not installed.",
            )
        return True, "Google Drive API credentials file validated."

    def upload_file(
        self,
        local_path: Path,
        progress_cb: Optional[Callable[[int], None]] = None,
    ) -> CloudUploadResult:
        ok, msg = self.test_connection()
        return CloudUploadResult(
            success=False,
            provider_name=self.provider_name,
            remote_path_or_id=None,
            file_size_bytes=0,
            sha256_hash=None,
            message=msg if not ok else "Interactive OAuth token authorization required before first Drive upload.",
        )

    def list_backups(self) -> list[CloudBackupItem]:
        return []


class CloudBackupManager:
    """Coordinates configured cloud backup provider, verified uploads, and retry queue."""

    def __init__(self) -> None:
        self._pending_retries: list[Path] = []
        self.last_success_at: datetime | None = None
        self.last_error: str | None = None

    @staticmethod
    def build_provider(
        provider_name: str,
        *,
        sync_folder: str = "",
        credentials_path: str = "",
    ) -> CloudBackupProvider:
        if provider_name == "OneDrive / Google Drive Sync Folder":
            return OneDriveSyncFolderProvider(sync_folder)
        if provider_name == "Google Drive API (OAuth)":
            return GoogleDriveAPIProvider(credentials_path)
        return UnconfiguredCloudProvider()

    def upload_verified_backup(
        self,
        local_backup: Path,
        provider: CloudBackupProvider,
        *,
        progress_cb: Optional[Callable[[int], None]] = None,
    ) -> CloudUploadResult:
        check = verify_backup_file(local_backup)
        if not check.is_valid:
            msg = f"Upload blocked: backup failed verification ({check.error_message})."
            self.last_error = msg
            return CloudUploadResult(
                success=False,
                provider_name=provider.provider_name,
                remote_path_or_id=None,
                file_size_bytes=0,
                sha256_hash=None,
                message=msg,
            )

        res = provider.upload_file(local_backup, progress_cb=progress_cb)
        if res.success:
            self.last_success_at = datetime.now()
            self.last_error = None
            if local_backup in self._pending_retries:
                self._pending_retries.remove(local_backup)
        else:
            self.last_error = res.message
            if local_backup not in self._pending_retries:
                self._pending_retries.append(local_backup)
        return res

    @property
    def pending_retry_count(self) -> int:
        return len(self._pending_retries)

    def retry_failed_uploads(
        self, provider: CloudBackupProvider
    ) -> list[CloudUploadResult]:
        results: list[CloudUploadResult] = []
        for path in list(self._pending_retries):
            if path.exists():
                results.append(self.upload_verified_backup(path, provider))
            else:
                self._pending_retries.remove(path)
        return results
