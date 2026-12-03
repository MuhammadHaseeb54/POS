"""Entry point for ANZISH SHOPPING CENTER - Web POS (FastAPI + Uvicorn)."""

from __future__ import annotations

import argparse
from pathlib import Path
import sys
import threading
import webbrowser

# Ensure package root is on sys.path regardless of working directory
ROOT_DIR = Path(__file__).resolve().parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

import uvicorn  # noqa: E402

from audit.service import AuditService  # noqa: E402
from backup.service import BackupService  # noqa: E402
from database.seed import initialize_database  # noqa: E402
from modules.settings.service import SettingsService  # noqa: E402
from recovery.crash_handler import configure_logging  # noqa: E402


def _run_headless_backup() -> int:
    """Create a verified scheduled backup cleanly without launching the web server."""
    logger = configure_logging()
    db = initialize_database()
    try:
        settings = SettingsService(db)
        audit = AuditService(db)
        backup_svc = BackupService(db, settings, audit)
        use_usb = settings.get_bool("usb_backup_enabled", False)
        use_cloud = settings.get_bool("cloud_backup_enabled", False)
        rec, usb_res, cloud_res = backup_svc.create_backup(
            "Daily",
            skip_if_unchanged=True,
            also_usb=use_usb,
            also_cloud=use_cloud,
        )
        backup_svc.apply_retention_policy()
        if rec is not None:
            logger.info("Scheduled backup created: %s", rec.file_path)
            print(f"BACKUP_OK: {rec.file_path}")
        else:
            print("BACKUP_SKIPPED: Database unchanged since last verified backup.")
        if usb_res is not None:
            print(f"USB_BACKUP: {usb_res.message}")
        if cloud_res is not None:
            print(f"CLOUD_BACKUP: {cloud_res.message}")
        return 0
    except Exception as exc:
        logger.error("Headless scheduled backup failed: %s", exc)
        print(f"BACKUP_ERROR: {exc}", file=sys.stderr)
        return 1
    finally:
        db.safe_shutdown()


def main() -> None:
    """Launch the Anzish Shopping Center POS Uvicorn Web server or CLI backup."""
    parser = argparse.ArgumentParser(description="Anzish Shopping Center Web POS")
    parser.add_argument("--host", default="127.0.0.1", help="Bind host (default: 127.0.0.1)")
    parser.add_argument("--port", type=int, default=8000, help="Bind port (default: 8000)")
    parser.add_argument("--reload", action="store_true", help="Enable auto-reload for dev")
    parser.add_argument(
        "--no-browser",
        action="store_true",
        help="Do not automatically open the default web browser.",
    )
    parser.add_argument(
        "--backup-only",
        action="store_true",
        help="Run a verified database backup without starting the web server.",
    )
    args, _unknown = parser.parse_known_args()

    if args.backup_only:
        raise SystemExit(_run_headless_backup())

    url = f"http://{args.host}:{args.port}"
    print(f"Starting Anzish Shopping Center Web POS at {url}")
    if not args.no_browser:
        threading.Timer(1.2, lambda: webbrowser.open(url)).start()

    uvicorn.run("api.index:app", host=args.host, port=args.port, reload=args.reload)


if __name__ == "__main__":
    main()
