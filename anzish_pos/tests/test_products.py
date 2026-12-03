"""Tests for product creation, editing, deletion, validation, and unique barcodes."""

from __future__ import annotations

import pytest

from modules.categories.service import CategoryService
from modules.products.service import ProductError, ProductInput, ProductService


def test_product_creation_and_auto_code(
    category_service: CategoryService,
    product_service: ProductService,
) -> None:
    cat = category_service.list_categories()[0]
    product = product_service.create_product(
        ProductInput(
            name="Matte Velvet Lipstick",
            category_id=cat.id,
            brand="Rivaj UK",
            purchase_price="250.50",
            sale_price="499.00",
            quantity=15,
            barcode="8901234567890",
            expiry_date="2028-12-31",
            description="Long lasting matte shade",
        )
    )

    assert product.id is not None
    assert product.product_code.startswith("ANZ-")
    assert product.purchase_price_paisa == 25050
    assert product.sale_price_paisa == 49900
    assert product.quantity == 15
    assert product.barcode == "8901234567890"
    assert product.qr_code == product.product_code


def test_product_editing_and_deletion(
    category_service: CategoryService,
    product_service: ProductService,
) -> None:
    cat = category_service.list_categories()[0]
    created = product_service.create_product(
        ProductInput(
            name="Rose Cream",
            category_id=cat.id,
            purchase_price="200",
            sale_price="350",
            quantity=12,
            barcode="111222333",
        )
    )

    updated = product_service.update_product(
        created.id,
        ProductInput(
            name="Rose Glow Cream",
            category_id=cat.id,
            purchase_price="220",
            sale_price="390",
            quantity=20,
            barcode="111222333",
            qr_code=created.qr_code,
        ),
    )
    assert updated.name == "Rose Glow Cream"
    assert updated.sale_price_paisa == 39000
    assert updated.quantity == 20

    product_service.delete_product(created.id)
    with pytest.raises(ProductError, match="not found"):
        product_service.get_product(created.id)


def test_duplicate_barcode_and_negative_values_rejected(
    category_service: CategoryService,
    product_service: ProductService,
) -> None:
    cat = category_service.list_categories()[0]
    product_service.create_product(
        ProductInput(
            name="SPF 50 Sunscreen",
            category_id=cat.id,
            sale_price="850",
            quantity=8,
            barcode="DUP-BC-001",
            qr_code="DUP-QR-001",
        )
    )

    with pytest.raises(ProductError, match="Barcode 'DUP-BC-001' is already assigned"):
        product_service.create_product(
            ProductInput(
                name="Another Sunscreen",
                category_id=cat.id,
                sale_price="900",
                quantity=5,
                barcode="DUP-BC-001",
            )
        )

    with pytest.raises(ProductError, match="QR Code 'DUP-QR-001' is already assigned"):
        product_service.create_product(
            ProductInput(
                name="Third Sunscreen",
                category_id=cat.id,
                sale_price="900",
                quantity=5,
                qr_code="DUP-QR-001",
            )
        )

    with pytest.raises(ProductError, match="negative"):
        product_service.create_product(
            ProductInput(
                name="Invalid Price",
                category_id=cat.id,
                sale_price="-100",
                quantity=5,
            )
        )

    with pytest.raises(ProductError, match="negative"):
        product_service.create_product(
            ProductInput(
                name="Invalid Qty",
                category_id=cat.id,
                sale_price="100",
                quantity=-3,
            )
        )
