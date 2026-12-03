"""Tests for supplier purchase invoices, stock intake, rollback, and purchase returns."""

from __future__ import annotations

import pytest
from sqlalchemy import func, select

from database.connection import DatabaseManager
from database.models import Purchase, PurchaseItem
from modules.categories.service import CategoryService
from modules.products.service import ProductInput, ProductService
from modules.purchases.service import (
    PurchaseError,
    PurchaseLineInput,
    PurchaseReturnLineInput,
    PurchaseService,
)
from modules.suppliers.service import SupplierInput, SupplierService


def test_purchase_invoice_adds_stock_and_updates_cost(
    db_manager: DatabaseManager,
    category_service: CategoryService,
    product_service: ProductService,
) -> None:
    sup_svc = SupplierService(db_manager)
    pur_svc = PurchaseService(db_manager)
    cat = category_service.list_categories()[0]

    supplier = sup_svc.create_supplier(SupplierInput(name="Al-Noor Distributors"))
    prod = product_service.create_product(
        ProductInput(
            name="Whitening Facial Kit",
            category_id=cat.id,
            purchase_price="1000",
            sale_price="1600",
            quantity=5,
        )
    )

    purchase = pur_svc.create_purchase(
        supplier_id=supplier.id,
        items=[PurchaseLineInput(product_id=prod.id, quantity=10, unit_cost="1100")],
        paid_amount="8000",
        payment_method="Cash",
        submission_token="tok-001",
    )

    assert purchase.invoice_number.startswith("PUR-")
    assert purchase.total_amount_paisa == 1100000
    assert purchase.paid_amount_paisa == 800000
    assert purchase.remaining_balance_paisa == 300000

    refreshed = product_service.get_product(prod.id)
    assert refreshed.quantity == 15
    assert refreshed.purchase_price_paisa == 110000

    # Duplicate submission blocked
    with pytest.raises(PurchaseError, match="Duplicate stock addition prevented"):
        pur_svc.create_purchase(
            supplier_id=supplier.id,
            items=[PurchaseLineInput(product_id=prod.id, quantity=10, unit_cost="1100")],
            paid_amount="8000",
            submission_token="tok-001",
        )


def test_purchase_rollback_on_failure_preserves_stock(
    db_manager: DatabaseManager,
    category_service: CategoryService,
    product_service: ProductService,
) -> None:
    sup_svc = SupplierService(db_manager)
    pur_svc = PurchaseService(db_manager)
    cat = category_service.list_categories()[0]

    supplier = sup_svc.create_supplier(SupplierInput(name="Karachi Beauty Supply"))
    prod = product_service.create_product(
        ProductInput(name="Serum", category_id=cat.id, purchase_price="500", sale_price="900", quantity=4)
    )

    def crash_hook(_session, _pur) -> None:
        raise RuntimeError("Simulated DB crash before purchase commit")

    with pytest.raises(RuntimeError, match="Simulated DB crash"):
        pur_svc.create_purchase(
            supplier_id=supplier.id,
            items=[PurchaseLineInput(product_id=prod.id, quantity=12, unit_cost="550")],
            paid_amount="6600",
            _before_commit_hook=crash_hook,
        )

    assert product_service.get_product(prod.id).quantity == 4
    with db_manager.session_scope() as session:
        assert session.scalar(select(func.count(Purchase.id))) == 0
        assert session.scalar(select(func.count(PurchaseItem.id))) == 0


def test_purchase_return_reduces_stock_and_prevents_over_return(
    db_manager: DatabaseManager,
    category_service: CategoryService,
    product_service: ProductService,
) -> None:
    sup_svc = SupplierService(db_manager)
    pur_svc = PurchaseService(db_manager)
    cat = category_service.list_categories()[0]

    supplier = sup_svc.create_supplier(SupplierInput(name="Multan Cosmetics"))
    prod = product_service.create_product(
        ProductInput(name="Eye Liner", category_id=cat.id, purchase_price="150", sale_price="300", quantity=0)
    )

    pur = pur_svc.create_purchase(
        supplier_id=supplier.id,
        items=[PurchaseLineInput(product_id=prod.id, quantity=8, unit_cost="150")],
        paid_amount="1200",
    )
    pur_item_id = pur.items[0].id
    assert product_service.get_product(prod.id).quantity == 8

    # Return 3 units
    pr = pur_svc.create_purchase_return(
        purchase_id=pur.id,
        items=[PurchaseReturnLineInput(purchase_item_id=pur_item_id, quantity=3)],
        reason="Leaking caps",
    )
    assert pr.return_number.startswith("PR-")
    assert pr.total_return_paisa == 45000
    assert product_service.get_product(prod.id).quantity == 5

    # Returning 6 more exceeds remaining returnable (5)
    with pytest.raises(PurchaseError, match="Remaining returnable quantity is 5"):
        pur_svc.create_purchase_return(
            purchase_id=pur.id,
            items=[PurchaseReturnLineInput(purchase_item_id=pur_item_id, quantity=6)],
            reason="Too many",
        )
