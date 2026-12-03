"""Barcode and QR code scanning abstraction and product lookup service."""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass

from database.models import Product
from modules.products.service import ProductService
from utils.validators import ValidationError


class ScannerError(ValidationError):
    """Raised when a scanned code is invalid, missing, or out of stock."""


@dataclass(frozen=True)
class ScanResult:
    """Normalized result returned by a scanner backend."""

    raw_code: str
    normalized_code: str
    source: str


class ScannerBackend(ABC):
    """Abstract interface for scanner inputs (USB keyboard-wedge now, webcam in Phase 2)."""

    @property
    @abstractmethod
    def name(self) -> str:
        """Human-readable scanner source name."""

    @abstractmethod
    def normalize_input(self, raw_data: str) -> ScanResult:
        """Clean and validate raw scanner payload."""


class KeyboardScannerBackend(ScannerBackend):
    """Handles USB barcode/QR scanners operating in HID keyboard-wedge mode."""

    @property
    def name(self) -> str:
        return "usb_keyboard"

    def normalize_input(self, raw_data: str) -> ScanResult:
        cleaned = (raw_data or "").replace("\r", "").replace("\n", "").strip()
        if not cleaned:
            raise ScannerError("Please scan or enter a barcode or QR code.")
        return ScanResult(raw_code=raw_data, normalized_code=cleaned, source=self.name)


class WebcamScannerBackend(ScannerBackend):
    """Extension hook reserved for Phase 2 webcam-based QR/barcode scanning."""

    @property
    def name(self) -> str:
        return "webcam"

    def normalize_input(self, raw_data: str) -> ScanResult:
        raise NotImplementedError(
            "Webcam QR scanning is planned for Phase 2. Please use a USB scanner or manual search."
        )


class ScannerService:
    """Resolves scanned codes into inventory products and validates stock."""

    def __init__(
        self,
        product_service: ProductService,
        backend: ScannerBackend | None = None,
    ) -> None:
        self.product_service = product_service
        self.backend: ScannerBackend = backend or KeyboardScannerBackend()

    def set_backend(self, backend: ScannerBackend) -> None:
        """Swap scanner backend at runtime (e.g. USB keyboard <-> Webcam in Phase 2)."""
        self.backend = backend

    def lookup_scanned_product(
        self, raw_code: str, *, current_cart_qty: int = 0
    ) -> Product:
        """Find matching product for a scanned barcode/QR code and check stock."""
        scan = self.backend.normalize_input(raw_code)
        product = self.product_service.find_by_scan_code(scan.normalized_code)
        if product is None:
            raise ScannerError(
                f"No product found matching code '{scan.normalized_code}'."
            )

        if product.quantity <= 0:
            raise ScannerError(f"'{product.name}' is currently out of stock.")

        if current_cart_qty + 1 > product.quantity:
            raise ScannerError(
                f"Insufficient stock for '{product.name}'. "
                f"Available: {product.quantity}, already in cart: {current_cart_qty}."
            )

        return product
