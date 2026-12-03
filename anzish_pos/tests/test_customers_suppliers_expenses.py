"""Tests for Customer, Supplier, and Expense management services."""

from __future__ import annotations

from datetime import date, timedelta

import pytest

from database.connection import DatabaseManager
from modules.billing.service import BillingCart, BillingService
from modules.categories.service import CategoryService
from modules.customers.service import CustomerError, CustomerInput, CustomerService
from modules.expenses.service import ExpenseError, ExpenseInput, ExpenseService
from modules.products.service import ProductInput, ProductService
from modules.suppliers.service import SupplierInput, SupplierService


def test_customer_creation_walkin_protection_and_profile(
    db_manager: DatabaseManager,
    category_service: CategoryService,
    product_service: ProductService,
    billing_service: BillingService,
) -> None:
    cust_svc = CustomerService(db_manager)
    walk_in = cust_svc.get_walk_in_customer()
    assert walk_in is not None
    assert walk_in.name == "Walk-in Customer"

    with pytest.raises(CustomerError, match="cannot be deleted"):
        cust_svc.delete_customer(walk_in.id)

    customer = cust_svc.create_customer(
        CustomerInput(
            name="Ayesha Khan",
            phone="03001112233",
            address="Model Town, DG Khan",
            notes="Regular cosmetics buyer",
        )
    )
    assert customer.customer_code.startswith("CUS-")

    cat = category_service.list_categories()[0]
    p = product_service.create_product(
        ProductInput(name="Lipstick Matte", category_id=cat.id, sale_price="600", quantity=10)
    )
    cart = BillingCart()
    cart.add_product(p, qty=2)
    billing_service.complete_sale(
        cart=cart,
        payment_method="Cash",
        amount_received="1000",
        customer_id=customer.id,
        allow_partial_payment=True,
    )

    profile = cust_svc.get_customer_profile(customer.id)
    assert profile.summary.bill_count == 1
    assert profile.summary.total_purchased_paisa == 120000
    assert profile.summary.outstanding_balance_paisa == 20000


def test_supplier_creation_and_search(db_manager: DatabaseManager) -> None:
    sup_svc = SupplierService(db_manager)
    s = sup_svc.create_supplier(
        SupplierInput(
            name="Bilal Traders",
            company_name="Bilal Cosmetics Wholesale",
            phone="03331234567",
            email="sales@bilaltraders.pk",
            address="Shah Alam Market, Lahore",
        )
    )
    assert s.supplier_code.startswith("SUP-")

    results = sup_svc.list_suppliers("Bilal")
    assert len(results) == 1
    assert results[0].company_name == "Bilal Cosmetics Wholesale"


def test_expense_creation_and_date_category_filters(
    db_manager: DatabaseManager,
) -> None:
    exp_svc = ExpenseService(db_manager)
    today = date.today()
    last_week = today - timedelta(days=7)

    e1 = exp_svc.create_expense(
        ExpenseInput(
            title="Shop Rent",
            category="Rent",
            amount="25000",
            expense_date=today,
            payment_method="Cash",
        )
    )
    e2 = exp_svc.create_expense(
        ExpenseInput(
            title="WAPDA Bill",
            category="Electricity",
            amount="6500",
            expense_date=last_week,
            payment_method="Card",
        )
    )
    assert e1.amount_paisa == 2500000
    assert e2.amount_paisa == 650000

    with pytest.raises(ExpenseError, match="greater than zero"):
        exp_svc.create_expense(
            ExpenseInput(title="Zero", category="Other", amount="0")
        )

    rent_only = exp_svc.list_expenses(category="Rent")
    assert [e.id for e in rent_only] == [e1.id]

    today_only = exp_svc.list_expenses(start_date=today, end_date=today)
    assert [e.id for e in today_only] == [e1.id]
