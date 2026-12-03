"""Tests for Sales History filtering, partial sales returns, and stock restoration."""

from __future__ import annotations

import pytest

from database.connection import DatabaseManager
from modules.billing.service import BillingCart, BillingService
from modules.categories.service import CategoryService
from modules.customers.service import CustomerInput, CustomerService
from modules.products.service import ProductInput, ProductService
from modules.sales_returns.service import (
    SalesReturnError,
    SalesReturnLineInput,
    SalesReturnService,
)


def test_sales_history_and_partial_sales_return_with_stock_restoration(
    db_manager: DatabaseManager,
    category_service: CategoryService,
    product_service: ProductService,
    billing_service: BillingService,
) -> None:
    cust_svc = CustomerService(db_manager)
    sr_svc = SalesReturnService(db_manager)
    cat = category_service.list_categories()[0]

    cust = cust_svc.create_customer(CustomerInput(name="Sana Tariq", phone="03119998877"))
    p1 = product_service.create_product(
        ProductInput(
            name="Moisturizer",
            category_id=cat.id,
            purchase_price="300",
            sale_price="500",
            quantity=10,
        )
    )
    p2 = product_service.create_product(
        ProductInput(
            name="Nail Polish Red",
            category_id=cat.id,
            purchase_price="100",
            sale_price="200",
            quantity=10,
        )
    )

    cart = BillingCart()
    cart.add_product(p1, qty=4)
    cart.add_product(p2, qty=2)
    sale = billing_service.complete_sale(
        cart=cart,
        payment_method="Card",
        discount="0",
        customer_id=cust.id,
    )
    assert product_service.get_product(p1.id).quantity == 6
    assert product_service.get_product(p2.id).quantity == 8

    # Sales history lookup
    found = billing_service.list_sales(search_query="Sana", payment_method="Card")
    assert len(found) == 1
    assert found[0].bill_number == sale.bill_number

    si1 = next(i for i in sale.items if i.product_id == p1.id)
    si2 = next(i for i in sale.items if i.product_id == p2.id)

    # Partial return: 2 units of p1 in Good condition (restore), 1 unit of p2 Damaged (do NOT restore)
    sr = sr_svc.create_sales_return(
        sale_id=sale.id,
        items=[
            SalesReturnLineInput(sale_item_id=si1.id, quantity=2, condition="Good"),
            SalesReturnLineInput(sale_item_id=si2.id, quantity=1, condition="Damaged"),
        ],
        reason="Customer exchanged items",
        refund_method="Cash",
        restore_stock=True,
    )
    assert sr.return_number.startswith("SR-")
    assert sr.total_refund_paisa == 120000  # 2*500 + 1*200 = 1200 PKR

    # Good item restored (6 + 2 = 8); Damaged item NOT restored (stays 8)
    assert product_service.get_product(p1.id).quantity == 8
    assert product_service.get_product(p2.id).quantity == 8

    # Original sale stays intact & status updated to Partially Returned
    orig = billing_service.get_sale_with_items(sale.id)
    assert orig.grand_total_paisa == 240000
    assert orig.status == "Partially Returned"

    # Cannot return more than remaining (2 left for si1)
    with pytest.raises(SalesReturnError, match="Remaining returnable quantity is 2"):
        sr_svc.create_sales_return(
            sale_id=sale.id,
            items=[SalesReturnLineInput(sale_item_id=si1.id, quantity=3)],
            reason="Exceeds sold qty",
        )
