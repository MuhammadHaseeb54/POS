"""USB backup detection, space/writability checks, copy, and verification."""

from __future__ import annotations

import ctypes
from dataclasses import dataclass
from datetime import datetime
import os
from pathlib import Path
import shutil
import string

from backup.verification import verify_backup_file


@dataclass(frozen=True)
class USBBackupResult:
    """Outcome of a USB backup attempt."""

    success: bool
    destination_path: Path | None
    file_size_bytes: int
    sha256_hash: str | None
    message: str


def detect_removable_drives() -> list[str]:
    """
    Detect connected Windows removable USB drive roots (e.g., ['E:\\', 'F:\\']).
    Returns an empty list on non-Windows systems or if detection is unavailable.
    """
    if os.name != "nt":
        return []
    drives: list[str] = []
    try:
        bitmask = ctypes.windll.kernel32.GetLogicalDrives()
        for idx, letter in enumerate(string.ascii_uppercase):
            if bitmask & (1 << idx):
                root = f"{letter}:\\"
                drive_type = ctypes.windll.kernel32.GetDriveTypeW(root)
                # 2 == DRIVE_REMOVABLE
                if drive_type == 2:
                    drives.append(root)
    except Exception:
        return []
    return drives


class USBBackupManager:
    """Safely copies verified backups onto a configured or detected USB destination."""

    @staticmethod
    def is_writable(target_dir: Path) -> bool:
        try:
            target_dir.mkdir(parents=True, exist_ok=True)
            probe = target_dir / ".anzish_usb_write_test"
            probe.write_text("ok", encoding="utf-8")
            probe.unlink(missing_ok=True)
            return True
        except Exception:
            return False

    def backup_to_usb(
        self,
        verified_local_backup: Path,
        usb_base_dir: Path | str | None,
    ) -> USBBackupResult:
        """
        Copy a verified SQLite backup to `<usb_base_dir>/Anzish_POS_Backups/USB/`,
        verify free disk space, writability, and post-copy SQLite integrity.
        """
        if not verified_local_backup.exists():
            return USBBackupResult(
                success=False,
                destination_path=None,
                file_size_bytes=0,
                sha256_hash=None,
                message="Source backup file does not exist.",
            )

        base_str = str(usb_base_dir or "").strip()
        if not base_str:
            detected = detect_removable_drives()
            if not detected:
                return USBBackupResult(
                    success=False,
                    destination_path=None,
                    file_size_bytes=0,
                    sha256_hash=None,
                    message="No USB backup location configured and no removable USB drive detected.",
                )
            base_path = Path(detected[0])
        else:
            base_path = Path(base_str)

        if not base_path.exists():
            return USBBackupResult(
                success=False,
                destination_path=None,
                file_size_bytes=0,
                sha256_hash=None,
                message=f"USB destination unavailable: {base_path}",
            )

        usb_folder = base_path / "Anzish_POS_Backups" / "USB"
        if not self.is_writable(usb_folder):
            return USBBackupResult(
                success=False,
                destination_path=None,
                file_size_bytes=0,
                sha256_hash=None,
                message=f"USB destination is not writable: {usb_folder}",
            )

        src_size = verified_local_backup.stat().st_size
        try:
            usage = shutil.disk_usage(usb_folder)
            required_bytes = max(src_size * 2, 5 * 1024 * 1024)
            if usage.free < required_bytes:
                return USBBackupResult(
                    success=False,
                    destination_path=None,
                    file_size_bytes=0,
                    sha256_hash=None,
                    message=(
                        f"Insufficient free space on USB drive ({usage.free // (1024 * 1024)} MB free)."
                    ),
                )
        except Exception as exc:
            return USBBackupResult(
                success=False,
                destination_path=None,
                file_size_bytes=0,
                sha256_hash=None,
                message=f"Could not check USB disk space: {exc}",
            )

        dest_name = f"Anzish_USB_{datetime.now():%Y-%m-%d_%H-%M-%S}.db"
        dest_path = usb_folder / dest_name
        try:
            shutil.copy2(verified_local_backup, dest_path)
            check = verify_backup_file(dest_path)
            if not check.is_valid:
                return USBBackupResult(
                    success=False,
                    destination_path=dest_path,
                    file_size_bytes=check.file_size_bytes,
                    sha256_hash=check.sha256_hash,
                    message=f"USB backup failed verification: {check.error_message}",
                )
            return USBBackupResult(
                success=True,
                destination_path=dest_path,
                file_size_bytes=check.file_size_bytes,
                sha256_hash=check.sha256_hash,
                message=f"USB backup verified: {dest_path.name}",
            )
        except Exception as exc:
            return USBBackupResult(
                success=False,
                destination_path=dest_path,
                file_size_bytes=0,
                sha256_hash=None,
                message=f"USB backup failed: {exc}",
            )
