"""Tests for keyboard-wedge barcode and QR code scanning lookup."""

from __future__ import annotations

import pytest

from modules.categories.service import CategoryService
from modules.products.service import ProductInput, ProductService
from modules.scanner.scanner_service import ScannerError, ScannerService


def test_scanner_lookup_by_barcode_and_qr_code(
    category_service: CategoryService,
    product_service: ProductService,
    scanner_service: ScannerService,
) -> None:
    cat = category_service.list_categories()[0]
    product = product_service.create_product(
        ProductInput(
            name="Hydrating Primer",
            category_id=cat.id,
            sale_price="1200",
            quantity=2,
            barcode="690000000123",
            qr_code="QR-PRIMER-01",
        )
    )

    # Simulate USB scanner sending trailing newline
    found_bc = scanner_service.lookup_scanned_product("690000000123\r\n")
    assert found_bc.id == product.id

    found_qr = scanner_service.lookup_scanned_product("QR-PRIMER-01\n")
    assert found_qr.id == product.id

    # Exceeding available stock (2) on 3rd scan raises ScannerError
    with pytest.raises(ScannerError, match="Insufficient stock"):
        scanner_service.lookup_scanned_product("690000000123", current_cart_qty=2)

    # Unknown barcode raises clear error
    with pytest.raises(ScannerError, match="No product found"):
        scanner_service.lookup_scanned_product("NON-EXISTENT-CODE")
