"""Persistent operational settings service backed by SQLite app_settings table."""

from __future__ import annotations

from config.settings import (
    BACKUP_SCHEDULES,
    CLOUD_PROVIDERS,
    DEFAULT_APP_SETTINGS,
    RECEIPT_LAYOUTS,
)
from database.connection import DatabaseManager
from database.models import AppSetting
from utils.validators import ValidationError, parse_non_negative_int, require_non_empty


class SettingsError(ValidationError):
    """Raised when an invalid configuration setting is supplied."""


class SettingsService:
    """Reads and updates store operational preferences safely."""

    def __init__(self, db: DatabaseManager) -> None:
        self.db = db

    def get_all(self) -> dict[str, str]:
        """Return all settings merged with defaults."""
        merged = dict(DEFAULT_APP_SETTINGS)
        with self.db.session_scope() as session:
            for row in session.query(AppSetting).all():
                merged[row.key] = row.value
        return merged

    def get(self, key: str, default: str | None = None) -> str:
        with self.db.session_scope() as session:
            row = session.get(AppSetting, key)
            if row is not None:
                return row.value
        if default is not None:
            return default
        return DEFAULT_APP_SETTINGS.get(key, "")

    def get_bool(self, key: str, default: bool = False) -> bool:
        val = self.get(key, "true" if default else "false").strip().lower()
        return val in ("1", "true", "yes", "on")

    def get_int(self, key: str, default: int = 0) -> int:
        raw = self.get(key, str(default))
        try:
            return int(raw)
        except ValueError:
            return default

    def get_expired_product_policy(self) -> str:
        """Return 'warn' or 'block' for expired products scanned/added to POS cart."""
        val = self.get("expired_product_policy", "warn").strip().lower()
        return val if val in ("warn", "block") else "warn"

    def update_settings(self, updates: dict[str, str]) -> dict[str, str]:
        """Validate and persist one or more application settings."""
        validated: dict[str, str] = {}
        for key, raw_value in updates.items():
            val = str(raw_value).strip()
            if key == "expired_product_policy":
                if val.lower() not in ("warn", "block"):
                    raise SettingsError("Expired product policy must be 'warn' or 'block'.")
                val = val.lower()
            elif key in (
                "default_min_stock_level",
                "expiry_alert_days",
                "retention_daily_days",
                "retention_weekly_weeks",
                "retention_monthly_months",
                "backup_warning_hours",
            ):
                parsed = parse_non_negative_int(val, key.replace("_", " ").title())
                val = str(parsed)
            elif key in (
                "allow_customer_credit",
                "allow_supplier_credit",
                "backup_enabled",
                "usb_backup_enabled",
                "cloud_backup_enabled",
            ):
                if val.lower() not in ("true", "false"):
                    raise SettingsError(f"Setting '{key}' must be 'true' or 'false'.")
                val = val.lower()
            elif key == "default_receipt_layout":
                matched = next(
                    (l for l in RECEIPT_LAYOUTS if l.lower() == val.lower()), None
                )
                if matched is None:
                    raise SettingsError(
                        f"Default receipt layout must be one of {', '.join(RECEIPT_LAYOUTS)}."
                    )
                val = matched
            elif key == "backup_schedule":
                if val not in BACKUP_SCHEDULES:
                    raise SettingsError(
                        f"Backup schedule must be one of {', '.join(BACKUP_SCHEDULES)}."
                    )
            elif key == "cloud_provider":
                if val not in CLOUD_PROVIDERS:
                    raise SettingsError(
                        f"Cloud provider must be one of {', '.join(CLOUD_PROVIDERS)}."
                    )
            elif key in ("shop_name", "shop_address", "shop_contact", "currency_code"):
                val = require_non_empty(val, key.replace("_", " ").title())
            validated[key] = val

        with self.db.session_scope() as session:
            for key, val in validated.items():
                existing = session.get(AppSetting, key)
                if existing is None:
                    session.add(AppSetting(key=key, value=val))
                else:
                    existing.value = val

        return self.get_all()
