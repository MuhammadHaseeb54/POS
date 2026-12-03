"""Input validation helpers for products, categories, dates, and integers."""

from __future__ import annotations

from datetime import date, datetime


class ValidationError(ValueError):
    """Domain validation error surfaced cleanly to callers and UI."""


def require_non_empty(value: str | None, field_name: str) -> str:
    """Ensure string field is present and non-whitespace."""
    cleaned = (value or "").strip()
    if not cleaned:
        raise ValidationError(f"{field_name} is required.")
    return cleaned


def optional_clean_str(value: str | None) -> str | None:
    """Normalize optional string input; empty strings become None."""
    if value is None:
        return None
    cleaned = value.strip()
    return cleaned if cleaned else None


def parse_non_negative_int(value: int | str, field_name: str, *, allow_zero: bool = True) -> int:
    """Parse an integer input and ensure it is >= 0 (or > 0 when allow_zero=False)."""
    if isinstance(value, bool):
        raise ValidationError(f"{field_name} must be a whole number.")
    if isinstance(value, int):
        parsed = value
    elif isinstance(value, str):
        raw = value.strip()
        if not raw:
            raise ValidationError(f"{field_name} is required.")
        try:
            parsed = int(raw)
        except ValueError as exc:
            raise ValidationError(f"{field_name} must be a whole number.") from exc
    else:
        raise ValidationError(f"{field_name} must be a whole number.")

    if parsed < 0:
        raise ValidationError(f"{field_name} cannot be negative.")
    if not allow_zero and parsed == 0:
        raise ValidationError(f"{field_name} must be greater than zero.")
    return parsed


def parse_optional_date(value: date | str | None, field_name: str = "Expiry Date") -> date | None:
    """Parse an optional YYYY-MM-DD date string or date instance."""
    if value is None:
        return None
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    if isinstance(value, str):
        raw = value.strip()
        if not raw:
            return None
        for fmt in ("%Y-%m-%d", "%d-%m-%Y", "%d/%m/%Y"):
            try:
                return datetime.strptime(raw, fmt).date()
            except ValueError:
                continue
        raise ValidationError(f"{field_name} must be in YYYY-MM-DD format.")
    raise ValidationError(f"Invalid {field_name}.")
