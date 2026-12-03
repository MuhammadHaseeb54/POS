"""Crash protection, unclean shutdown recovery, integrity monitoring, and restore module."""

from recovery.crash_handler import (
    SessionShutdownGuard,
    configure_logging,
    install_global_exception_handlers,
)
from recovery.service import (
    IntegrityMonitor,
    LiveDatabaseDiagnostic,
    RecoveryError,
    RestoreResult,
    RestoreService,
)

__all__ = [
    "IntegrityMonitor",
    "LiveDatabaseDiagnostic",
    "RecoveryError",
    "RestoreResult",
    "RestoreService",
    "SessionShutdownGuard",
    "configure_logging",
    "install_global_exception_handlers",
]
