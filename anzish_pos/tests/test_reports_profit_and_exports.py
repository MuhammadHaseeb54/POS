"""Tests for Daily/Weekly/Monthly reports, historical cost profit math, and PDF/Excel exports."""

from __future__ import annotations

from datetime import date, timedelta
from pathlib import Path

from openpyxl import load_workbook
import pytest

from database.connection import DatabaseManager
from modules.billing.service import BillingCart, BillingService
from modules.categories.service import CategoryService
from modules.expenses.service import ExpenseInput, ExpenseService
from modules.products.service import ProductInput, ProductService
from modules.purchases.service import PurchaseLineInput, PurchaseService
from modules.reports.export_service import ExportService, REPORT_TYPES
from modules.reports.service import ReportsError, ReportsService
from modules.sales_returns.service import SalesReturnLineInput, SalesReturnService
from modules.suppliers.service import SupplierInput, SupplierService


def test_historical_cost_profit_and_period_reports(
    db_manager: DatabaseManager,
    category_service: CategoryService,
    product_service: ProductService,
    billing_service: BillingService,
) -> None:
    exp_svc = ExpenseService(db_manager)
    sup_svc = SupplierService(db_manager)
    pur_svc = PurchaseService(db_manager)
    sr_svc = SalesReturnService(db_manager)
    rep_svc = ReportsService(db_manager)

    cat = category_service.list_categories()[0]
    prod = product_service.create_product(
        ProductInput(
            name="Face Serum",
            category_id=cat.id,
            purchase_price="400",
            sale_price="700",
            quantity=10,
        )
    )

    # Sale of 3 units @ 700 (cost snapshot = 400). Subtotal = 2100, Discount = 100 -> Net = 2000
    cart = BillingCart()
    cart.add_product(prod, qty=3)
    sale = billing_service.complete_sale(
        cart=cart, payment_method="Cash", discount="100", amount_received="2000"
    )

    # Now buy new stock at a HIGHER purchase cost (600 PKR) — must NOT alter past sale's COGS!
    sup = sup_svc.create_supplier(SupplierInput(name="Cosmo Wholesale"))
    pur_svc.create_purchase(
        supplier_id=sup.id,
        items=[PurchaseLineInput(product_id=prod.id, quantity=5, unit_cost="600")],
        paid_amount="3000",
    )
    assert product_service.get_product(prod.id).purchase_price_paisa == 60000

    # Record operating expense of 250 PKR
    exp_svc.create_expense(
        ExpenseInput(title="Tea & Bags", category="Packaging", amount="250")
    )

    today = date.today()
    daily = rep_svc.get_daily_report(today)
    # Net sales = 2000 PKR (200000 paisa)
    # Historical COGS = 3 * 400 = 1200 PKR (120000 paisa) — NOT 3 * 600!
    # Gross Profit = 2000 - 1200 = 800 PKR (80000 paisa)
    # Net Profit = 800 - 250 = 550 PKR (55000 paisa) — Purchases (3000) NOT counted as expense!
    assert daily.net_sales_paisa == 200000
    assert daily.cost_of_sold_products_paisa == 120000
    assert daily.gross_profit_paisa == 80000
    assert daily.expenses_paisa == 25000
    assert daily.net_profit_paisa == 55000
    assert daily.purchase_totals_paisa == 300000

    # Return 1 unit from sale -> proportional refund = (700 * 2000) // 2100 = 666.66 (66666 paisa)
    sr_svc.create_sales_return(
        sale_id=sale.id,
        items=[SalesReturnLineInput(sale_item_id=sale.items[0].id, quantity=1)],
        reason="Changed mind",
    )
    daily_after_return = rep_svc.get_daily_report(today)
    assert daily_after_return.total_items_sold == 2
    assert daily_after_return.cost_of_sold_products_paisa == 80000  # 2 * 400 historical cost!

    # Weekly & Monthly reports include today's totals
    weekly = rep_svc.get_weekly_report(today)
    monthly = rep_svc.get_monthly_report(today.year, today.month)
    assert weekly.number_of_bills == 1
    assert monthly.number_of_bills == 1

    # Invalid date range rejected
    with pytest.raises(ReportsError, match="earlier than start date"):
        rep_svc.get_period_report(today, today - timedelta(days=1))


def test_all_pdf_and_excel_exports(
    tmp_path: Path,
    db_manager: DatabaseManager,
    category_service: CategoryService,
    product_service: ProductService,
    billing_service: BillingService,
) -> None:
    exp_svc = ExpenseService(db_manager)
    exp_svc.create_expense(ExpenseInput(title="Cleaning", category="Cleaning", amount="500"))

    cat = category_service.list_categories()[0]
    prod = product_service.create_product(
        ProductInput(
            name="Export Test Cream",
            category_id=cat.id,
            purchase_price="200",
            sale_price="350",
            quantity=3,
            min_stock_level=5,
            expiry_date=date.today() + timedelta(days=15),
        )
    )
    cart = BillingCart()
    cart.add_product(prod, qty=1)
    billing_service.complete_sale(cart=cart, payment_method="Cash", amount_received="500")

    exporter = ExportService(db_manager, output_dir=tmp_path / "exports")

    for rep_type in REPORT_TYPES:
        pdf_file = exporter.export_report(rep_type, "pdf")
        assert pdf_file.exists()
        assert pdf_file.read_bytes().startswith(b"%PDF")

        xlsx_file = exporter.export_report(rep_type, "excel")
        assert xlsx_file.exists()
        wb = load_workbook(xlsx_file)
        assert len(wb.sheetnames) == 1
        assert wb.active["A1"].value == "ANZISH SHOPPING CENTER"
