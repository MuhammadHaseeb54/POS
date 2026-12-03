"""Application configuration, persistent Windows paths, and business constants."""

from __future__ import annotations

from dataclasses import dataclass
import os
from pathlib import Path
import sys
import tempfile

IS_FROZEN: bool = bool(getattr(sys, "frozen", False))
IS_VERCEL: bool = bool(os.environ.get("VERCEL") or os.environ.get("VERCEL_ENV"))

# Read-only bundled resources (assets, icons, templates)
if IS_FROZEN and hasattr(sys, "_MEIPASS"):
    RESOURCE_DIR = Path(sys._MEIPASS)  # type: ignore[attr-defined]
else:
    RESOURCE_DIR = Path(__file__).resolve().parent.parent

# Writable persistent root (outside executable directory when packaged on Windows)
_env_data_dir = os.environ.get("ANZISH_POS_DATA_DIR", "").strip()
if _env_data_dir:
    PERSISTENT_DIR = Path(_env_data_dir)
elif IS_VERCEL:
    PERSISTENT_DIR = Path(tempfile.gettempdir()) / "anzish_pos"
elif IS_FROZEN:
    _local_appdata = Path(
        os.environ.get("LOCALAPPDATA") or (Path.home() / "AppData" / "Local")
    )
    PERSISTENT_DIR = _local_appdata / "AnzishShoppingCenterPOS"
else:
    PERSISTENT_DIR = Path(__file__).resolve().parent.parent

BASE_DIR = RESOURCE_DIR
DATA_DIR = PERSISTENT_DIR / "data"
LOGS_DIR = PERSISTENT_DIR / "logs"
REPORTS_DIR = PERSISTENT_DIR / "reports"
RECEIPTS_DIR = REPORTS_DIR / "receipts"
LABELS_DIR = REPORTS_DIR / "labels"
EXPORTS_DIR = REPORTS_DIR / "exports"

if IS_FROZEN:
    DEFAULT_BACKUP_DIR = Path.home() / "Documents" / "Anzish_POS_Backups"
else:
    DEFAULT_BACKUP_DIR = PERSISTENT_DIR / "Anzish_POS_Backups"

ASSETS_DIR = RESOURCE_DIR / "assets"
IMAGES_DIR = ASSETS_DIR / "images"
ICONS_DIR = ASSETS_DIR / "icons"

DB_PATH = DATA_DIR / "anzish_pos.db"
DATABASE_URL = os.environ.get("DATABASE_URL", "").strip() or f"sqlite:///{DB_PATH.as_posix()}"
SESSION_LOCK_PATH = DATA_DIR / ".session_active.json"


@dataclass(frozen=True)
class BusinessInfo:
    """Static fallback business details printed on UI headers and receipts."""

    app_title: str = "ANZISH SHOPPING CENTER - POS"
    shop_name: str = "Anzish Shopping Center"
    receipt_header_name: str = "ANZISH SHOPPING CENTER"
    address_line_1: str = "Block 57, Nizamabad,"
    address_line_2: str = "Norang Shah Road, Dera Ghazi Khan"
    country: str = "Pakistan"
    full_address: str = (
        "Block 57, Nizamabad, Norang Shah Road, Dera Ghazi Khan, Pakistan"
    )
    contact: str = "03377907400"
    currency_code: str = "PKR"
    currency_name: str = "Pakistani Rupees (PKR)"
    language: str = "English"


BUSINESS = BusinessInfo()

DEFAULT_CATEGORIES: tuple[str, ...] = (
    "Face Wash",
    "Facial Kits",
    "Makeup",
    "Lipstick",
    "Nail Polish",
    "Foundation",
    "Face Cream",
    "Shampoo",
    "Sunscreen",
    "Beauty Products",
    "General Items",
    "Other",
)

PAYMENT_METHODS: tuple[str, ...] = ("Cash", "Card", "Other")
RECEIPT_LAYOUTS: tuple[str, ...] = ("80mm", "58mm", "A4")

EXPENSE_CATEGORIES: tuple[str, ...] = (
    "Rent",
    "Electricity",
    "Salaries",
    "Transport",
    "Packaging",
    "Cleaning",
    "Shop Maintenance",
    "Other",
)

STOCK_ADJUSTMENT_TYPES: tuple[str, ...] = (
    "Stock Increase",
    "Stock Decrease",
    "Damaged Products",
    "Expired Products",
    "Lost Products",
    "Manual Correction",
    "Returned Products",
)

RETURN_CONDITIONS: tuple[str, ...] = ("Good", "Damaged", "Expired")

BACKUP_SCHEDULES: tuple[str, ...] = (
    "Every 15 minutes",
    "Every 30 minutes",
    "Every hour",
    "Every 6 hours",
    "Daily",
    "Weekly",
)

BACKUP_SUBFOLDERS: tuple[str, ...] = (
    "Daily",
    "Weekly",
    "Monthly",
    "Manual",
    "Before_Update",
    "Before_Restore",
)

CLOUD_PROVIDERS: tuple[str, ...] = (
    "Not Configured",
    "OneDrive / Google Drive Sync Folder",
    "Google Drive API (OAuth)",
)

USER_ROLES: tuple[str, ...] = ("Admin", "Cashier")

LOW_STOCK_THRESHOLD: int = 5
DEFAULT_EXPIRY_ALERT_DAYS: int = 30
DEFAULT_RECEIPT_LAYOUT: str = "80mm"
PRODUCT_CODE_PREFIX: str = "ANZ"
BILL_NUMBER_PREFIX: str = "ANZ"
PURCHASE_INVOICE_PREFIX: str = "PUR"
SALES_RETURN_PREFIX: str = "SR"
PURCHASE_RETURN_PREFIX: str = "PR"
CUSTOMER_CODE_PREFIX: str = "CUS"
SUPPLIER_CODE_PREFIX: str = "SUP"

DEFAULT_APP_SETTINGS: dict[str, str] = {
    "shop_name": BUSINESS.shop_name,
    "shop_address": BUSINESS.full_address,
    "shop_contact": BUSINESS.contact,
    "currency_code": BUSINESS.currency_code,
    "expired_product_policy": "warn",
    "default_min_stock_level": "5",
    "expiry_alert_days": "30",
    "allow_customer_credit": "false",
    "allow_supplier_credit": "true",
    "default_receipt_layout": "80mm",
    "receipt_printer_name": "Default ESC/POS Spool",
    # Phase 3 Backup & Retention Settings
    "backup_enabled": "true",
    "backup_schedule": "Every hour",
    "local_backup_dir": str(DEFAULT_BACKUP_DIR),
    "usb_backup_enabled": "false",
    "usb_backup_dir": "",
    "retention_daily_days": "30",
    "retention_weekly_weeks": "12",
    "retention_monthly_months": "12",
    "backup_warning_hours": "24",
    # Phase 3 Cloud Backup Settings
    "cloud_backup_enabled": "false",
    "cloud_provider": "Not Configured",
    "cloud_sync_folder": "",
    "cloud_credentials_path": "",
}

ESCPOS_CONFIG = {
    "mode": "file",  # "usb", "network", "serial", or "file"
    "usb_vendor_id": 0x04B8,
    "usb_product_id": 0x0202,
    "network_host": "192.168.1.100",
    "network_port": 9100,
    "serial_port": "COM1",
    "serial_baudrate": 9600,
    "spool_file": str(RECEIPTS_DIR / "last_escpos_print.bin"),
}


def ensure_directories() -> None:
    """Create required writable runtime directories safely if they do not exist."""
    for directory in (
        DATA_DIR,
        LOGS_DIR,
        REPORTS_DIR,
        RECEIPTS_DIR,
        LABELS_DIR,
        EXPORTS_DIR,
        DEFAULT_BACKUP_DIR,
    ):
        directory.mkdir(parents=True, exist_ok=True)
    if not IS_FROZEN and not IS_VERCEL:
        ASSETS_DIR.mkdir(parents=True, exist_ok=True)
        IMAGES_DIR.mkdir(parents=True, exist_ok=True)
        ICONS_DIR.mkdir(parents=True, exist_ok=True)
