"""Exact money handling utilities using Decimal and integer paisa (1 PKR = 100 paisa)."""

from __future__ import annotations

from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from typing import Union

MoneyInput = Union[int, str, Decimal]
PAISA_MULTIPLIER = Decimal("100")


class MoneyValidationError(ValueError):
    """Raised when a monetary input cannot be parsed as a valid PKR amount."""


def parse_decimal_amount(value: MoneyInput) -> Decimal:
    """Parse a PKR value from string, int, or Decimal without using float arithmetic."""
    if isinstance(value, bool):
        raise MoneyValidationError("Invalid monetary value.")
    if isinstance(value, float):
        # Convert float safely via str only if passed programmatically
        raw = str(value)
    elif isinstance(value, Decimal):
        return value
    elif isinstance(value, int):
        return Decimal(value)
    elif isinstance(value, str):
        raw = value.strip().replace(",", "")
        if raw.upper().startswith("PKR"):
            raw = raw[3:].strip()
        if not raw:
            raise MoneyValidationError("Amount cannot be empty.")
    else:
        raise MoneyValidationError(f"Unsupported monetary type: {type(value).__name__}")

    try:
        dec = Decimal(raw)
    except InvalidOperation as exc:
        raise MoneyValidationError(f"Invalid amount '{value}'.") from exc

    if not dec.is_finite():
        raise MoneyValidationError("Amount must be a finite number.")
    return dec


def pkr_to_paisa(value: MoneyInput, *, allow_zero: bool = True) -> int:
    """Convert a PKR amount to integer paisa, rounding half-up to nearest paisa."""
    dec = parse_decimal_amount(value)
    if dec < 0:
        raise MoneyValidationError("Amount cannot be negative.")
    if not allow_zero and dec == 0:
        raise MoneyValidationError("Amount must be greater than zero.")
    paisa = (dec * PAISA_MULTIPLIER).quantize(Decimal("1"), rounding=ROUND_HALF_UP)
    return int(paisa)


def paisa_to_pkr(paisa: int) -> Decimal:
    """Convert integer paisa to exact Decimal PKR value."""
    return (Decimal(int(paisa)) / PAISA_MULTIPLIER).quantize(
        Decimal("0.01"), rounding=ROUND_HALF_UP
    )


def format_pkr(paisa: int, *, include_currency: bool = True) -> str:
    """Format integer paisa as readable PKR string, e.g. 'PKR 1,250.00'."""
    amount = paisa_to_pkr(paisa)
    formatted = f"{amount:,.2f}"
    return f"PKR {formatted}" if include_currency else formatted


def format_pkr_compact(paisa: int) -> str:
    """Format integer paisa cleanly for editable input fields (e.g. '1250' or '1250.50')."""
    amount = paisa_to_pkr(paisa)
    if amount == amount.to_integral_value():
        return str(int(amount))
    return f"{amount:.2f}"
