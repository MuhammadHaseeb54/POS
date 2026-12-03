"""Tests for cart math, discounts, stock validation, billing, and atomic rollback."""

from __future__ import annotations

import pytest
from sqlalchemy import func, select

from database.connection import DatabaseManager
from database.models import Sale, SaleItem
from modules.billing.service import BillingCart, BillingError, BillingService
from modules.categories.service import CategoryService
from modules.products.service import ProductInput, ProductService


def test_cart_calculations_discounts_and_stock_validation(
    category_service: CategoryService,
    product_service: ProductService,
) -> None:
    cat = category_service.list_categories()[0]
    p1 = product_service.create_product(
        ProductInput(name="Lip Gloss", category_id=cat.id, sale_price="350.50", quantity=3)
    )
    p2 = product_service.create_product(
        ProductInput(name="Compact Powder", category_id=cat.id, sale_price="800", quantity=5)
    )

    cart = BillingCart()
    cart.add_product(p1, qty=2)  # 701.00
    cart.add_product(p2, qty=1)  # 800.00 -> Subtotal = 1501.00

    assert cart.subtotal_paisa == 150100

    # Stock validation when adding beyond available stock (3)
    with pytest.raises(BillingError, match="Available stock is 3"):
        cart.add_product(p1, qty=2)

    summary = cart.calculate_summary(discount="101.00", amount_received="2000")
    assert summary.subtotal_paisa == 150100
    assert summary.discount_paisa == 10100
    assert summary.grand_total_paisa == 140000
    assert summary.change_return_paisa == 60000

    # Discount exceeding subtotal rejected
    with pytest.raises(BillingError, match="exceed"):
        cart.calculate_summary(discount="2000", amount_received="2000")


def test_complete_sale_reduces_stock_and_saves_bill(
    db_manager: DatabaseManager,
    category_service: CategoryService,
    product_service: ProductService,
    billing_service: BillingService,
) -> None:
    cat = category_service.list_categories()[0]
    product = product_service.create_product(
        ProductInput(
            name="Charcoal Face Wash",
            category_id=cat.id,
            sale_price="550",
            quantity=10,
            barcode="FW-1001",
        )
    )

    cart = BillingCart()
    cart.add_product(product, qty=3)

    sale = billing_service.complete_sale(
        cart=cart,
        payment_method="Cash",
        discount="50",
        amount_received="2000",
    )

    assert sale.id is not None
    assert sale.bill_number.startswith("ANZ-")
    assert sale.subtotal_paisa == 165000
    assert sale.discount_paisa == 5000
    assert sale.grand_total_paisa == 160000
    assert sale.change_return_paisa == 40000
    assert len(sale.items) == 1
    assert sale.items[0].quantity == 3
    assert cart.is_empty

    # Verify stock decreased exactly once from 10 -> 7
    refreshed = product_service.get_product(product.id)
    assert refreshed.quantity == 7

    # Prevent duplicate checkout on already-cleared cart
    with pytest.raises(BillingError, match="empty cart"):
        billing_service.complete_sale(cart=cart, payment_method="Cash", amount_received="0")


def test_transaction_rollback_on_failure_preserves_stock_and_no_bill_saved(
    db_manager: DatabaseManager,
    category_service: CategoryService,
    product_service: ProductService,
    billing_service: BillingService,
) -> None:
    cat = category_service.list_categories()[0]
    product = product_service.create_product(
        ProductInput(
            name="Gold Facial Kit",
            category_id=cat.id,
            sale_price="2500",
            quantity=6,
        )
    )

    cart = BillingCart()
    cart.add_product(product, qty=2)

    def simulate_crash(_session, _sale) -> None:
        raise RuntimeError("Simulated database/hardware failure before commit")

    with pytest.raises(RuntimeError, match="Simulated database"):
        billing_service.complete_sale(
            cart=cart,
            payment_method="Cash",
            discount="0",
            amount_received="5000",
            _before_commit_hook=simulate_crash,
        )

    # Stock MUST remain 6, cart MUST remain intact, and zero sales saved
    refreshed = product_service.get_product(product.id)
    assert refreshed.quantity == 6
    assert not cart.is_empty

    with db_manager.session_scope() as session:
        sales_count = session.scalar(select(func.count(Sale.id)))
        items_count = session.scalar(select(func.count(SaleItem.id)))
        assert sales_count == 0
        assert items_count == 0
