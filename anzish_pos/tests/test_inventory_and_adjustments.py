"""Tests for Phase 2 advanced inventory, stock status, expiry buckets, and adjustments."""

from __future__ import annotations

from datetime import date, timedelta

import pytest

from database.connection import DatabaseManager
from modules.categories.service import CategoryService
from modules.inventory.adjustment_service import (
    StockAdjustmentError,
    StockAdjustmentService,
)
from modules.inventory.service import InventoryService
from modules.products.service import ProductInput, ProductService


def test_inventory_update_low_stock_and_expiry_alerts(
    db_manager: DatabaseManager,
    category_service: CategoryService,
    product_service: ProductService,
) -> None:
    inv_svc = InventoryService(db_manager)
    cat = category_service.list_categories()[0]
    today = date.today()

    p_low = product_service.create_product(
        ProductInput(
            name="Night Cream",
            category_id=cat.id,
            purchase_price="400",
            sale_price="650",
            quantity=5,
            min_stock_level=5,
        )
    )
    p_expired = product_service.create_product(
        ProductInput(
            name="Old Lip Balm",
            category_id=cat.id,
            sale_price="200",
            quantity=4,
            expiry_date=today - timedelta(days=5),
        )
    )
    p_30 = product_service.create_product(
        ProductInput(
            name="Sunblock SPF50",
            category_id=cat.id,
            sale_price="900",
            quantity=10,
            expiry_date=today + timedelta(days=20),
        )
    )
    p_60 = product_service.create_product(
        ProductInput(
            name="Cleanser Milk",
            category_id=cat.id,
            sale_price="500",
            quantity=10,
            expiry_date=today + timedelta(days=45),
        )
    )
    p_90 = product_service.create_product(
        ProductInput(
            name="Hair Mist",
            category_id=cat.id,
            sale_price="750",
            quantity=10,
            expiry_date=today + timedelta(days=80),
        )
    )

    # Low stock detection using per-product threshold
    low_list = product_service.list_low_stock()
    low_ids = {p.id for p in low_list}
    assert p_low.id in low_ids

    # Expiry buckets
    buckets = inv_svc.get_expiry_buckets(today=today)
    assert {p.id for p in buckets["expired"]} == {p_expired.id}
    assert {p.id for p in buckets["within_30"]} == {p_30.id}
    assert {p.id for p in buckets["within_60"]} == {p_30.id, p_60.id}
    assert {p.id for p in buckets["within_90"]} == {p_30.id, p_60.id, p_90.id}

    # Quick inventory update logs adjustment and updates prices/min_stock
    updated = inv_svc.quick_update_inventory(
        p_low.id,
        quantity=12,
        purchase_price="420",
        sale_price="700",
        min_stock_level=6,
        reason="Restock count correction",
    )
    assert updated.quantity == 12
    assert updated.purchase_price_paisa == 42000
    assert updated.sale_price_paisa == 70000
    assert updated.min_stock_level == 6

    history = inv_svc.get_product_stock_history(p_low.id)
    assert len(history) == 1
    assert history[0].qty_change == 7


def test_stock_adjustments_and_validation(
    db_manager: DatabaseManager,
    category_service: CategoryService,
    product_service: ProductService,
) -> None:
    adj_svc = StockAdjustmentService(db_manager)
    cat = category_service.list_categories()[0]
    product = product_service.create_product(
        ProductInput(name="Foundation", category_id=cat.id, sale_price="1200", quantity=10)
    )

    # Reason is mandatory
    with pytest.raises(StockAdjustmentError, match="Reason is required"):
        adj_svc.record_adjustment(
            product_id=product.id,
            adjustment_type="Damaged Products",
            quantity=2,
            reason="   ",
        )

    # Deduct damaged stock
    adj1 = adj_svc.record_adjustment(
        product_id=product.id,
        adjustment_type="Damaged Products",
        quantity=3,
        reason="Broken bottle in display",
    )
    assert adj1.previous_stock == 10
    assert adj1.adjustment_qty == -3
    assert adj1.new_stock == 7
    assert product_service.get_product(product.id).quantity == 7

    # Increase stock
    adj2 = adj_svc.record_adjustment(
        product_id=product.id,
        adjustment_type="Stock Increase",
        quantity=5,
        reason="Found extra box in storage",
    )
    assert adj2.new_stock == 12

    # Never allow stock to become negative
    with pytest.raises(StockAdjustmentError, match="cannot become negative"):
        adj_svc.record_adjustment(
            product_id=product.id,
            adjustment_type="Lost Products",
            quantity=20,
            reason="Too high deduction",
        )
    assert product_service.get_product(product.id).quantity == 12
