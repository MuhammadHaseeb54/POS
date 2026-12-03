"""Branded PDF (ReportLab) and formatted Excel (.xlsx, openpyxl) report exporters."""

from __future__ import annotations

import csv
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any, Sequence

from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.units import mm
from reportlab.pdfgen import canvas as pdf_canvas

from config.settings import BUSINESS, EXPORTS_DIR, ensure_directories
from database.connection import DatabaseManager
from modules.billing.service import BillingService
from modules.customers.service import CustomerService
from modules.expenses.service import ExpenseService
from modules.inventory.adjustment_service import StockAdjustmentService
from modules.inventory.service import InventoryService
from modules.purchases.service import PurchaseService
from modules.reports.service import ReportsService
from modules.sales_returns.service import SalesReturnService
from modules.suppliers.service import SupplierService
from utils.money import format_pkr, paisa_to_pkr


class ExportError(RuntimeError):
    """Raised when generating a PDF, Excel, or CSV report fails."""


REPORT_TYPES: tuple[str, ...] = (
    "Sales Report",
    "Sale Items Export",
    "Inventory Report",
    "Low-Stock Report",
    "Purchase Report",
    "Purchase Items Export",
    "Returns Report",
    "Expense Report",
    "Profit Report",
    "Customer Report",
    "Supplier Report",
    "Stock Adjustment Report",
    "Expiry Report",
)


class ExportService:
    """Exports all 10 store management reports to branded PDF and Excel (.xlsx)."""

    def __init__(self, db: DatabaseManager, output_dir: Path | None = None) -> None:
        ensure_directories()
        self.db = db
        self.output_dir = output_dir or EXPORTS_DIR
        self.output_dir.mkdir(parents=True, exist_ok=True)

        self.reports_service = ReportsService(db)
        self.billing_service = BillingService(db)
        self.inventory_service = InventoryService(db)
        self.adjustment_service = StockAdjustmentService(db)
        self.purchase_service = PurchaseService(db)
        self.sales_return_service = SalesReturnService(db)
        self.expense_service = ExpenseService(db)
        self.customer_service = CustomerService(db)
        self.supplier_service = SupplierService(db)

    def export_report(
        self,
        report_type: str,
        fmt: str,
        *,
        start_date: date | None = None,
        end_date: date | None = None,
        output_path: Path | None = None,
    ) -> Path:
        """Unified dispatcher exporting reports to 'pdf', 'excel' (.xlsx), or 'csv'."""
        if report_type not in REPORT_TYPES:
            raise ExportError(f"Unknown report type '{report_type}'.")

        fmt_clean = fmt.strip().lower()
        if fmt_clean not in ("pdf", "excel", "xlsx", "csv"):
            raise ExportError(f"Unsupported export format '{fmt}'.")

        s_date = start_date or date.today().replace(day=1)
        e_date = end_date or date.today()
        date_range_str = f"{s_date:%Y-%m-%d} to {e_date:%Y-%m-%d}"

        headers, rows, summary_rows, money_cols, date_cols = self._build_dataset(
            report_type, s_date, e_date
        )

        safe_slug = report_type.lower().replace(" ", "_").replace("-", "_")
        ext = "pdf" if fmt_clean == "pdf" else ("csv" if fmt_clean == "csv" else "xlsx")
        target = output_path or (
            self.output_dir / f"{safe_slug}_{datetime.now():%Y%m%d_%H%M%S}.{ext}"
        )
        target.parent.mkdir(parents=True, exist_ok=True)

        if ext == "pdf":
            self._write_pdf_report(
                target,
                title=report_type,
                date_range=date_range_str,
                headers=headers,
                rows=rows,
                summary_rows=summary_rows,
                money_cols=money_cols,
            )
        elif ext == "csv":
            self._write_csv_report(
                target,
                headers=headers,
                rows=rows,
                money_cols=money_cols,
                date_cols=date_cols,
            )
        else:
            self._write_excel_report(
                target,
                title=report_type,
                date_range=date_range_str,
                headers=headers,
                rows=rows,
                summary_rows=summary_rows,
                money_cols=money_cols,
                date_cols=date_cols,
            )
        return target

    def _build_dataset(
        self, report_type: str, start_date: date, end_date: date
    ) -> tuple[
        list[str],
        list[list[Any]],
        list[tuple[str, str]],
        set[int],
        set[int],
    ]:
        if report_type == "Sales Report":
            sales = self.billing_service.list_sales(
                start_date=start_date, end_date=end_date
            )
            headers = [
                "Bill #",
                "Date",
                "Customer",
                "Items",
                "Subtotal (PKR)",
                "Discount (PKR)",
                "Grand Total (PKR)",
                "Payment",
                "Status",
            ]
            rows = [
                [
                    s.bill_number,
                    s.created_at.date(),
                    s.customer.name if s.customer else "Walk-in Customer",
                    sum(i.quantity for i in s.items),
                    paisa_to_pkr(s.subtotal_paisa),
                    paisa_to_pkr(s.discount_paisa),
                    paisa_to_pkr(s.grand_total_paisa),
                    s.payment_method,
                    s.status,
                ]
                for s in sales
            ]
            total_rev = sum(s.grand_total_paisa for s in sales)
            total_disc = sum(s.discount_paisa for s in sales)
            summary = [
                ("Total Bills", str(len(sales))),
                ("Total Discounts", format_pkr(total_disc)),
                ("Total Sales Revenue", format_pkr(total_rev)),
            ]
            return headers, rows, summary, {4, 5, 6}, {1}

        if report_type == "Inventory Report":
            items = self.inventory_service.list_inventory()
            headers = [
                "Code",
                "Product Name",
                "Category",
                "Brand",
                "Cost (PKR)",
                "Sale Price (PKR)",
                "Stock",
                "Min Level",
                "Expiry Date",
                "Status",
            ]
            rows = [
                [
                    i.product.product_code,
                    i.product.name,
                    i.product.category.name if i.product.category else "-",
                    i.product.brand or "-",
                    paisa_to_pkr(i.product.purchase_price_paisa),
                    paisa_to_pkr(i.product.sale_price_paisa),
                    i.product.quantity,
                    i.product.min_stock_level,
                    i.product.expiry_date,
                    i.stock_status,
                ]
                for i in items
            ]
            stock_val = sum(i.product.stock_value_paisa for i in items)
            summary = [
                ("Total Products", str(len(items))),
                ("Total Stock Value (Cost)", format_pkr(stock_val)),
            ]
            return headers, rows, summary, {4, 5}, {8}

        if report_type == "Low-Stock Report":
            items = [
                i
                for i in self.inventory_service.list_inventory()
                if i.product.quantity <= i.product.min_stock_level
            ]
            headers = [
                "Code",
                "Product Name",
                "Category",
                "Current Stock",
                "Min Stock Level",
                "Cost (PKR)",
                "Status",
            ]
            rows = [
                [
                    i.product.product_code,
                    i.product.name,
                    i.product.category.name if i.product.category else "-",
                    i.product.quantity,
                    i.product.min_stock_level,
                    paisa_to_pkr(i.product.purchase_price_paisa),
                    i.stock_status,
                ]
                for i in items
            ]
            summary = [("Low / Out of Stock Products", str(len(items)))]
            return headers, rows, summary, {5}, set()

        if report_type == "Purchase Report":
            purchases = self.purchase_service.list_purchases(
                start_date=start_date, end_date=end_date
            )
            headers = [
                "Invoice #",
                "Date",
                "Supplier",
                "Items Qty",
                "Total (PKR)",
                "Paid (PKR)",
                "Remaining (PKR)",
                "Payment",
            ]
            rows = [
                [
                    p.invoice_number,
                    p.purchase_date.date(),
                    p.supplier.name if p.supplier else "-",
                    sum(i.quantity for i in p.items),
                    paisa_to_pkr(p.total_amount_paisa),
                    paisa_to_pkr(p.paid_amount_paisa),
                    paisa_to_pkr(p.remaining_balance_paisa),
                    p.payment_method,
                ]
                for p in purchases
            ]
            tot = sum(p.total_amount_paisa for p in purchases)
            paid = sum(p.paid_amount_paisa for p in purchases)
            rem = sum(p.remaining_balance_paisa for p in purchases)
            summary = [
                ("Total Invoices", str(len(purchases))),
                ("Total Purchases", format_pkr(tot)),
                ("Total Paid", format_pkr(paid)),
                ("Outstanding Payables", format_pkr(rem)),
            ]
            return headers, rows, summary, {4, 5, 6}, {1}

        if report_type == "Expense Report":
            expenses = self.expense_service.list_expenses(
                start_date=start_date, end_date=end_date
            )
            headers = [
                "ID",
                "Date",
                "Title",
                "Category",
                "Amount (PKR)",
                "Payment",
                "Description",
            ]
            rows = [
                [
                    e.id,
                    e.expense_date,
                    e.title,
                    e.category,
                    paisa_to_pkr(e.amount_paisa),
                    e.payment_method,
                    e.description or "-",
                ]
                for e in expenses
            ]
            tot_exp = sum(e.amount_paisa for e in expenses)
            summary = [
                ("Expense Entries", str(len(expenses))),
                ("Total Expenses", format_pkr(tot_exp)),
            ]
            return headers, rows, summary, {4}, {1}

        if report_type == "Profit Report":
            rep = self.reports_service.get_period_report(start_date, end_date)
            headers = ["Financial Metric", "Amount / Value"]
            rows = [
                ["Number of Bills", rep.number_of_bills],
                ["Total Items Sold (Net)", rep.total_items_sold],
                ["Gross Sales Revenue (PKR)", paisa_to_pkr(rep.gross_revenue_paisa)],
                ["Discounts (PKR)", paisa_to_pkr(rep.discounts_paisa)],
                ["Sales Returns (PKR)", paisa_to_pkr(rep.returns_paisa)],
                ["Net Sales (PKR)", paisa_to_pkr(rep.net_sales_paisa)],
                [
                    "Cost of Sold Products - COGS (PKR)",
                    paisa_to_pkr(rep.cost_of_sold_products_paisa),
                ],
                ["Gross Profit (PKR)", paisa_to_pkr(rep.gross_profit_paisa)],
                ["Operating Expenses (PKR)", paisa_to_pkr(rep.expenses_paisa)],
                ["Net Profit (PKR)", paisa_to_pkr(rep.net_profit_paisa)],
                ["Inventory Purchases (Separate, PKR)", paisa_to_pkr(rep.purchase_totals_paisa)],
                ["Supplier Payments (PKR)", paisa_to_pkr(rep.supplier_payments_paisa)],
            ]
            summary = [
                ("Gross Profit", format_pkr(rep.gross_profit_paisa)),
                ("Operating Expenses", format_pkr(rep.expenses_paisa)),
                ("Net Profit", format_pkr(rep.net_profit_paisa)),
            ]
            return headers, rows, summary, {1}, set()

        if report_type == "Customer Report":
            customers = self.customer_service.list_customers()
            headers = [
                "Code",
                "Customer Name",
                "Phone",
                "Address",
                "Bills",
                "Total Purchased (PKR)",
                "Balance Due (PKR)",
                "Date Added",
            ]
            rows = [
                [
                    c.customer_code,
                    c.name,
                    c.phone or "-",
                    c.address or "-",
                    c.bill_count,
                    paisa_to_pkr(c.total_purchased_paisa),
                    paisa_to_pkr(c.outstanding_balance_paisa),
                    c.date_added.date(),
                ]
                for c in customers
            ]
            tot_p = sum(c.total_purchased_paisa for c in customers)
            summary = [
                ("Total Customers", str(len(customers))),
                ("Cumulative Customer Sales", format_pkr(tot_p)),
            ]
            return headers, rows, summary, {5, 6}, {7}

        if report_type == "Supplier Report":
            suppliers = self.supplier_service.list_suppliers()
            headers = [
                "Code",
                "Supplier Name",
                "Company",
                "Phone",
                "Invoices",
                "Total Purchases (PKR)",
                "Paid (PKR)",
                "Balance Due (PKR)",
            ]
            rows = [
                [
                    s.supplier_code,
                    s.name,
                    s.company_name or "-",
                    s.phone or "-",
                    s.purchase_count,
                    paisa_to_pkr(s.total_purchases_paisa),
                    paisa_to_pkr(s.total_paid_paisa),
                    paisa_to_pkr(s.outstanding_balance_paisa),
                ]
                for s in suppliers
            ]
            tot_pur = sum(s.total_purchases_paisa for s in suppliers)
            tot_bal = sum(s.outstanding_balance_paisa for s in suppliers)
            summary = [
                ("Total Suppliers", str(len(suppliers))),
                ("Total Purchases", format_pkr(tot_pur)),
                ("Total Supplier Balance Due", format_pkr(tot_bal)),
            ]
            return headers, rows, summary, {5, 6, 7}, set()

        if report_type == "Stock Adjustment Report":
            adjs = self.adjustment_service.list_adjustments(
                start_date=start_date, end_date=end_date
            )
            headers = [
                "Date",
                "Code",
                "Product",
                "Type",
                "Prev Stock",
                "Change",
                "New Stock",
                "Reason",
            ]
            rows = [
                [
                    a.created_at.date(),
                    a.product.product_code if a.product else "-",
                    a.product.name if a.product else "-",
                    a.adjustment_type,
                    a.previous_stock,
                    a.adjustment_qty,
                    a.new_stock,
                    a.reason,
                ]
                for a in adjs
            ]
            summary = [("Total Stock Adjustments", str(len(adjs)))]
            return headers, rows, summary, set(), {0}

        if report_type == "Sale Items Export":
            sales = self.billing_service.list_sales(
                start_date=start_date, end_date=end_date
            )
            headers = [
                "Bill #",
                "Date",
                "Product Code",
                "Product Name",
                "Qty",
                "Unit Price (PKR)",
                "Cost Snapshot (PKR)",
                "Line Total (PKR)",
            ]
            rows = []
            tot_line = 0
            for s in sales:
                for si in s.items:
                    tot_line += si.line_total_paisa
                    rows.append(
                        [
                            s.bill_number,
                            s.created_at.date(),
                            si.product_code,
                            si.product_name,
                            si.quantity,
                            paisa_to_pkr(si.unit_price_paisa),
                            paisa_to_pkr(si.cost_price_paisa),
                            paisa_to_pkr(si.line_total_paisa),
                        ]
                    )
            summary = [
                ("Total Line Items", str(len(rows))),
                ("Gross Line Total", format_pkr(tot_line)),
            ]
            return headers, rows, summary, {5, 6, 7}, {1}

        if report_type == "Purchase Items Export":
            purchases = self.purchase_service.list_purchases(
                start_date=start_date, end_date=end_date
            )
            headers = [
                "Invoice #",
                "Date",
                "Supplier",
                "Product Code",
                "Product Name",
                "Qty",
                "Unit Cost (PKR)",
                "Subtotal (PKR)",
            ]
            rows = []
            tot_sub = 0
            for p in purchases:
                sup_name = p.supplier.name if p.supplier else "-"
                for pi in p.items:
                    tot_sub += pi.subtotal_paisa
                    rows.append(
                        [
                            p.invoice_number,
                            p.purchase_date.date(),
                            sup_name,
                            pi.product_code,
                            pi.product_name,
                            pi.quantity,
                            paisa_to_pkr(pi.unit_cost_paisa),
                            paisa_to_pkr(pi.subtotal_paisa),
                        ]
                    )
            summary = [
                ("Total Purchase Lines", str(len(rows))),
                ("Total Cost", format_pkr(tot_sub)),
            ]
            return headers, rows, summary, {6, 7}, {1}

        if report_type == "Returns Report":
            sales_rets = [
                r
                for r in self.sales_return_service.list_sales_returns()
                if start_date <= r.created_at.date() <= end_date
            ]
            pur_rets = [
                r
                for r in self.purchase_service.list_purchase_returns()
                if start_date <= r.created_at.date() <= end_date
            ]
            headers = [
                "Return Type",
                "Return #",
                "Date",
                "Reference #",
                "Amount (PKR)",
                "Reason",
            ]
            rows = [
                [
                    "Sales Return",
                    sr.return_number,
                    sr.created_at.date(),
                    sr.sale.bill_number if sr.sale else "-",
                    paisa_to_pkr(sr.total_refund_paisa),
                    sr.reason,
                ]
                for sr in sales_rets
            ] + [
                [
                    "Purchase Return",
                    pr.return_number,
                    pr.created_at.date(),
                    pr.purchase.invoice_number if pr.purchase else "-",
                    paisa_to_pkr(pr.total_return_paisa),
                    pr.reason,
                ]
                for pr in pur_rets
            ]
            sr_tot = sum(r.total_refund_paisa for r in sales_rets)
            pr_tot = sum(r.total_return_paisa for r in pur_rets)
            summary = [
                ("Sales Returns Total", format_pkr(sr_tot)),
                ("Purchase Returns Total", format_pkr(pr_tot)),
            ]
            return headers, rows, summary, {4}, {2}

        # Expiry Report
        exp_items = [
            i
            for i in self.inventory_service.list_inventory(sort_by="Expiry (Soonest)")
            if i.product.expiry_date is not None
        ]
        headers = [
            "Code",
            "Product Name",
            "Category",
            "Stock",
            "Expiry Date",
            "Days Left",
            "Status",
        ]
        rows = [
            [
                i.product.product_code,
                i.product.name,
                i.product.category.name if i.product.category else "-",
                i.product.quantity,
                i.product.expiry_date,
                i.days_to_expiry if i.days_to_expiry is not None else "-",
                i.stock_status,
            ]
            for i in exp_items
        ]
        expired_cnt = sum(1 for i in exp_items if i.is_expired)
        soon_cnt = sum(1 for i in exp_items if i.is_expiring_soon)
        summary = [
            ("Tracked Expiring Products", str(len(exp_items))),
            ("Already Expired", str(expired_cnt)),
            ("Expiring Within 30 Days", str(soon_cnt)),
        ]
        return headers, rows, summary, set(), {4}

    def _write_pdf_report(
        self,
        target: Path,
        *,
        title: str,
        date_range: str,
        headers: list[str],
        rows: list[list[Any]],
        summary_rows: list[tuple[str, str]],
        money_cols: set[int],
    ) -> None:
        pagesize = landscape(A4) if len(headers) >= 6 else A4
        page_w, page_h = pagesize
        margin = 14 * mm
        usable_w = page_w - 2 * margin
        c = pdf_canvas.Canvas(str(target), pagesize=pagesize)

        def draw_header() -> float:
            c.setFillColor(colors.HexColor("#FCE4EC"))
            c.rect(0, page_h - 32 * mm, page_w, 32 * mm, fill=1, stroke=0)

            c.setFillColor(colors.HexColor("#AD1457"))
            c.setFont("Helvetica-Bold", 15)
            c.drawString(margin, page_h - 12 * mm, BUSINESS.receipt_header_name)

            c.setFillColor(colors.HexColor("#2D2A32"))
            c.setFont("Helvetica", 8.5)
            c.drawString(
                margin,
                page_h - 18 * mm,
                f"Address: {BUSINESS.address_line_1} {BUSINESS.address_line_2}",
            )
            c.drawString(margin, page_h - 23 * mm, f"Contact: {BUSINESS.contact}")

            c.setFont("Helvetica-Bold", 12)
            c.drawRightString(page_w - margin, page_h - 12 * mm, title)
            c.setFont("Helvetica", 9)
            c.drawRightString(
                page_w - margin, page_h - 18 * mm, f"Date Range: {date_range}"
            )
            c.drawRightString(
                page_w - margin,
                page_h - 23 * mm,
                f"Generated: {datetime.now():%Y-%m-%d %I:%M %p}",
            )
            return page_h - 40 * mm

        def draw_table_header(y_pos: float, col_w: float) -> float:
            c.setFillColor(colors.HexColor("#D81B60"))
            c.rect(margin, y_pos - 2 * mm, usable_w, 7 * mm, fill=1, stroke=0)
            c.setFillColor(colors.white)
            c.setFont("Helvetica-Bold", 8)
            for idx, h in enumerate(headers):
                x = margin + idx * col_w + 2 * mm
                c.drawString(x, y_pos, str(h)[:20])
            return y_pos - 7.5 * mm

        y = draw_header()
        col_w = usable_w / max(1, len(headers))
        y = draw_table_header(y, col_w)

        c.setFont("Helvetica", 8)
        if not rows:
            c.setFillColor(colors.HexColor("#6E6573"))
            c.drawString(margin + 2 * mm, y, "No records found for the selected criteria.")
            y -= 8 * mm
        else:
            for r_idx, row in enumerate(rows):
                if y < 28 * mm:
                    c.showPage()
                    y = draw_header()
                    y = draw_table_header(y, col_w)
                    c.setFont("Helvetica", 8)

                if r_idx % 2 == 1:
                    c.setFillColor(colors.HexColor("#FFF5F8"))
                    c.rect(margin, y - 1.8 * mm, usable_w, 6 * mm, fill=1, stroke=0)

                c.setFillColor(colors.HexColor("#2D2A32"))
                for c_idx, val in enumerate(row):
                    x = margin + c_idx * col_w + 2 * mm
                    if c_idx in money_cols and isinstance(val, (Decimal, int, float)):
                        txt = f"{val:,.2f}"
                    elif isinstance(val, date):
                        txt = val.strftime("%Y-%m-%d")
                    elif val is None:
                        txt = "-"
                    else:
                        txt = str(val)
                    max_chars = max(8, int(col_w / 4.4))
                    c.drawString(x, y, txt[:max_chars])
                y -= 6 * mm

        # Summary Block
        if y < 28 * mm + len(summary_rows) * 6 * mm:
            c.showPage()
            y = draw_header()

        y -= 4 * mm
        c.setStrokeColor(colors.HexColor("#F8BBD0"))
        c.line(margin, y, page_w - margin, y)
        y -= 7 * mm
        c.setFont("Helvetica-Bold", 9.5)
        c.setFillColor(colors.HexColor("#AD1457"))
        c.drawString(margin, y, "Summary")
        y -= 6 * mm

        c.setFillColor(colors.HexColor("#2D2A32"))
        c.setFont("Helvetica-Bold", 9)
        for label, val in summary_rows:
            c.drawString(margin + 2 * mm, y, f"{label}:")
            c.drawString(margin + 65 * mm, y, val)
            y -= 5.5 * mm

        c.showPage()
        c.save()

    def _write_excel_report(
        self,
        target: Path,
        *,
        title: str,
        date_range: str,
        headers: list[str],
        rows: list[list[Any]],
        summary_rows: list[tuple[str, str]],
        money_cols: set[int],
        date_cols: set[int],
    ) -> None:
        wb = Workbook()
        ws = wb.active
        ws.title = title[:31]

        title_font = Font(name="Calibri", size=14, bold=True, color="AD1457")
        sub_font = Font(name="Calibri", size=10, color="2D2A32")
        hdr_font = Font(name="Calibri", size=11, bold=True, color="FFFFFF")
        hdr_fill = PatternFill("solid", fgColor="C2185B")
        alt_fill = PatternFill("solid", fgColor="FFF5F8")
        sum_fill = PatternFill("solid", fgColor="FCE4EC")
        bold_font = Font(name="Calibri", size=11, bold=True, color="2D2A32")
        thin_side = Side(style="thin", color="F3C6D7")
        border = Border(left=thin_side, right=thin_side, top=thin_side, bottom=thin_side)

        ws["A1"] = BUSINESS.receipt_header_name
        ws["A1"].font = title_font
        ws["A2"] = f"{BUSINESS.full_address} | Contact: {BUSINESS.contact}"
        ws["A2"].font = sub_font
        ws["A3"] = f"{title}   |   Date Range: {date_range}"
        ws["A3"].font = bold_font

        start_row = 5
        for col_idx, h in enumerate(headers, start=1):
            cell = ws.cell(row=start_row, column=col_idx, value=h)
            cell.font = hdr_font
            cell.fill = hdr_fill
            cell.alignment = Alignment(horizontal="center", vertical="center")
            cell.border = border

        cur_row = start_row + 1
        for r_idx, row in enumerate(rows):
            for c_idx, val in enumerate(row, start=1):
                zero_idx = c_idx - 1
                out_val = float(val) if (zero_idx in money_cols and isinstance(val, Decimal)) else val
                cell = ws.cell(row=cur_row, column=c_idx, value=out_val)
                cell.border = border
                if r_idx % 2 == 1:
                    cell.fill = alt_fill
                if zero_idx in money_cols and isinstance(out_val, (int, float)):
                    cell.number_format = '#,##0.00'
                    cell.alignment = Alignment(horizontal="right")
                elif zero_idx in date_cols and isinstance(out_val, date):
                    cell.number_format = "yyyy-mm-dd"
                    cell.alignment = Alignment(horizontal="center")
            cur_row += 1

        if summary_rows:
            cur_row += 1
            for label, val in summary_rows:
                c1 = ws.cell(row=cur_row, column=1, value=label)
                c2 = ws.cell(row=cur_row, column=2, value=val)
                c1.font = bold_font
                c2.font = bold_font
                c1.fill = sum_fill
                c2.fill = sum_fill
                c1.border = border
                c2.border = border
                cur_row += 1

        # Auto-size columns
        for col_idx in range(1, len(headers) + 1):
            col_letter = get_column_letter(col_idx)
            max_len = len(str(headers[col_idx - 1]))
            for r in range(start_row + 1, cur_row):
                v = ws.cell(row=r, column=col_idx).value
                if v is not None:
                    max_len = max(max_len, len(str(v)))
            ws.column_dimensions[col_letter].width = min(45, max(12, max_len + 4))

        wb.save(target)

    @staticmethod
    def _write_csv_report(
        target: Path,
        *,
        headers: list[str],
        rows: list[list[Any]],
        money_cols: set[int],
        date_cols: set[int],
    ) -> None:
        with target.open("w", newline="", encoding="utf-8-sig") as fh:
            writer = csv.writer(fh)
            writer.writerow(headers)
            for row in rows:
                formatted = []
                for idx, val in enumerate(row):
                    if idx in money_cols and isinstance(val, Decimal):
                        formatted.append(f"{val:.2f}")
                    elif idx in date_cols and isinstance(val, date):
                        formatted.append(val.strftime("%Y-%m-%d"))
                    elif val is None:
                        formatted.append("")
                    else:
                        formatted.append(str(val))
                writer.writerow(formatted)
