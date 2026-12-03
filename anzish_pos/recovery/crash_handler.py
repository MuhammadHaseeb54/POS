"""Application logging, sensitive-data redaction, crash protection, and unclean shutdown guard."""

from __future__ import annotations

from datetime import datetime
import json
import logging
from logging.handlers import RotatingFileHandler
import os
from pathlib import Path
import re
import sys
import threading
import traceback
from typing import Callable, Optional

from config.settings import LOGS_DIR, SESSION_LOCK_PATH

SENSITIVE_RE = re.compile(
    r"(password|passwd|secret|token|api_key|credential)\s*([=:])\s*([^\s,;]+)",
    re.IGNORECASE,
)


class RedactingFilter(logging.Filter):
    """Scrubs potential credential or password values from diagnostic log records."""

    def filter(self, record: logging.LogRecord) -> bool:
        if isinstance(record.msg, str):
            record.msg = SENSITIVE_RE.sub(r"\1\2[REDACTED]", record.msg)
        if record.args:
            cleaned_args = []
            for arg in record.args if isinstance(record.args, tuple) else (record.args,):
                if isinstance(arg, str):
                    cleaned_args.append(SENSITIVE_RE.sub(r"\1\2[REDACTED]", arg))
                else:
                    cleaned_args.append(arg)
            record.args = tuple(cleaned_args)
        return True


def configure_logging(logs_dir: Path | None = None) -> logging.Logger:
    """Configure rotating application and diagnostic crash logs safely."""
    target_dir = logs_dir or LOGS_DIR
    target_dir.mkdir(parents=True, exist_ok=True)

    logger = logging.getLogger("anzish_pos")
    if logger.handlers:
        return logger

    logger.setLevel(logging.INFO)
    fmt = logging.Formatter(
        "%(asctime)s [%(levelname)s] %(name)s (%(threadName)s): %(message)s"
    )
    redactor = RedactingFilter()

    app_handler = RotatingFileHandler(
        target_dir / "anzish_pos.log",
        maxBytes=2 * 1024 * 1024,
        backupCount=5,
        encoding="utf-8",
    )
    app_handler.setLevel(logging.INFO)
    app_handler.setFormatter(fmt)
    app_handler.addFilter(redactor)

    crash_handler = RotatingFileHandler(
        target_dir / "diagnostic_crash.log",
        maxBytes=2 * 1024 * 1024,
        backupCount=5,
        encoding="utf-8",
    )
    crash_handler.setLevel(logging.ERROR)
    crash_handler.setFormatter(fmt)
    crash_handler.addFilter(redactor)

    logger.addHandler(app_handler)
    logger.addHandler(crash_handler)
    return logger


class SessionShutdownGuard:
    """Detects unclean shutdowns (power loss / force kill / crash) across runs."""

    def __init__(self, lock_path: Path | None = None) -> None:
        self.lock_path = lock_path or SESSION_LOCK_PATH
        self.previous_unclean_info: dict | None = None

    def mark_session_start(self) -> dict | None:
        """
        Check if the previous session left an active lock file (unclean shutdown),
        then record the current session marker. Returns previous unclean metadata if found.
        """
        self.lock_path.parent.mkdir(parents=True, exist_ok=True)
        unclean: dict | None = None
        if self.lock_path.exists():
            try:
                data = json.loads(self.lock_path.read_text(encoding="utf-8"))
                if isinstance(data, dict) and data.get("pid") != os.getpid():
                    unclean = data
            except Exception:
                unclean = {"started_at": "Unknown", "note": "Corrupted session marker"}

        self.previous_unclean_info = unclean
        current = {
            "pid": os.getpid(),
            "started_at": datetime.now().isoformat(timespec="seconds"),
        }
        self.lock_path.write_text(json.dumps(current, indent=2), encoding="utf-8")
        return unclean

    def mark_session_clean_exit(self) -> None:
        """Remove session lock file on clean application shutdown."""
        try:
            if self.lock_path.exists():
                self.lock_path.unlink(missing_ok=True)
        except Exception:
            pass


def install_global_exception_handlers(
    logger: logging.Logger,
    *,
    tk_root=None,
    on_ui_error: Optional[Callable[[str, str], None]] = None,
) -> None:
    """Install sys, threading, and Tkinter global exception handlers."""

    def _format_exc(exc_type, exc_value, exc_tb) -> str:
        return "".join(traceback.format_exception(exc_type, exc_value, exc_tb))

    def _sys_hook(exc_type, exc_value, exc_tb) -> None:
        if issubclass(exc_type, KeyboardInterrupt):
            sys.__excepthook__(exc_type, exc_value, exc_tb)
            return
        details = _format_exc(exc_type, exc_value, exc_tb)
        logger.error("Unhandled application exception:\n%s", details)
        if on_ui_error:
            try:
                on_ui_error(
                    "Unexpected Application Error",
                    f"An unexpected error occurred and was logged safely:\n{exc_value}",
                )
            except Exception:
                pass

    def _thread_hook(args: threading.ExceptHookArgs) -> None:
        details = _format_exc(args.exc_type, args.exc_value, args.exc_traceback)
        logger.error(
            "Unhandled thread exception (%s):\n%s",
            args.thread.name if args.thread else "unknown",
            details,
        )

    sys.excepthook = _sys_hook
    threading.excepthook = _thread_hook

    if tk_root is not None:

        def _tk_callback_error(exc_type, exc_value, exc_tb) -> None:
            details = _format_exc(exc_type, exc_value, exc_tb)
            logger.error("Tkinter UI callback exception:\n%s", details)
            if on_ui_error:
                try:
                    on_ui_error(
                        "Application Error",
                        f"An error occurred while performing that action:\n{exc_value}\n\n"
                        "Details have been saved to the diagnostic log.",
                    )
                except Exception:
                    pass

        tk_root.report_callback_exception = _tk_callback_error
