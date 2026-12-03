"""Daily, weekly, monthly, custom-range profit & analytics reports from live SQLite data."""

from __future__ import annotations

import calendar
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from typing import Optional

from sqlalchemy import select
from sqlalchemy.orm import joinedload

from database.connection import DatabaseManager
from database.models import (
    Expense,
    Product,
    Purchase,
    Sale,
    SaleItem,
    SalesReturn,
    SalesReturnItem,
)
from utils.validators import ValidationError


class ReportsError(ValidationError):
    """Raised when report parameters (e.g. date range) are invalid."""


@dataclass(frozen=True)
class ProductSalesSummary:
    product_id: int
    product_code: str
    product_name: str
    net_qty: int
    net_revenue_paisa: int
    gross_profit_paisa: int


@dataclass(frozen=True)
class CategorySalesSummary:
    category_name: str
    net_qty: int
    net_revenue_paisa: int


@dataclass(frozen=True)
class TrendPoint:
    label: str
    sales_paisa: int
    profit_paisa: int


@dataclass(frozen=True)
class PeriodReport:
    """Comprehensive financial and operational report for any date range."""

    period_label: str
    start_date: date
    end_date: date
    number_of_bills: int
    total_items_sold: int
    gross_revenue_paisa: int
    discounts_paisa: int
    returns_paisa: int
    net_sales_paisa: int
    cost_of_sold_products_paisa: int
    gross_profit_paisa: int
    expenses_paisa: int
    net_profit_paisa: int
    cash_sales_paisa: int
    card_sales_paisa: int
    other_sales_paisa: int
    purchase_totals_paisa: int
    supplier_payments_paisa: int
    top_selling_products: list[ProductSalesSummary]
    best_selling_categories: list[CategorySalesSummary]
    expense_by_category: dict[str, int]
    low_stock_products: list[Product]
    stock_status_counts: dict[str, int]


class ReportsService:
    """Computes exact financial reports and chart analytics using historical cost snapshots."""

    def __init__(self, db: DatabaseManager) -> None:
        self.db = db

    def get_period_report(
        self, start_date: date, end_date: date, *, label: str | None = None
    ) -> PeriodReport:
        if end_date < start_date:
            raise ReportsError("End date cannot be earlier than start date.")

        start_dt = datetime.combine(start_date, time.min)
        end_dt = datetime.combine(end_date, time.max)
        period_label = label or f"{start_date:%Y-%m-%d} to {end_date:%Y-%m-%d}"

        with self.db.session_scope() as session:
            sales = list(
                session.scalars(
                    select(Sale)
                    .options(
                        joinedload(Sale.items)
                        .joinedload(SaleItem.product)
                        .joinedload(Product.category)
                    )
                    .where(Sale.created_at >= start_dt, Sale.created_at <= end_dt)
                )
                .unique()
                .all()
            )

            sales_returns = list(
                session.scalars(
                    select(SalesReturn)
                    .options(
                        joinedload(SalesReturn.items)
                        .joinedload(SalesReturnItem.product)
                        .joinedload(Product.category)
                    )
                    .where(
                        SalesReturn.created_at >= start_dt,
                        SalesReturn.created_at <= end_dt,
                    )
                )
                .unique()
                .all()
            )

            expenses = list(
                session.scalars(
                    select(Expense).where(
                        Expense.expense_date >= start_date,
                        Expense.expense_date <= end_date,
                    )
                ).all()
            )

            purchases = list(
                session.scalars(
                    select(Purchase).where(
                        Purchase.purchase_date >= start_dt,
                        Purchase.purchase_date <= end_dt,
                    )
                ).all()
            )

            all_products = list(
                session.scalars(
                    select(Product).options(joinedload(Product.category))
                ).all()
            )

        gross_revenue = sum(s.subtotal_paisa for s in sales)
        discounts = sum(s.discount_paisa for s in sales)
        returns_total = sum(sr.total_refund_paisa for sr in sales_returns)
        net_sales = gross_revenue - discounts - returns_total

        sold_qty = sum(si.quantity for s in sales for si in s.items)
        returned_qty = sum(sri.quantity for sr in sales_returns for sri in sr.items)
        total_items_sold = sold_qty - returned_qty

        # Historical cost of sold products (net of returned items' historical cost)
        sold_cogs = sum(
            si.quantity * si.cost_price_paisa for s in sales for si in s.items
        )
        returned_cogs = sum(
            sri.quantity * sri.cost_price_paisa
            for sr in sales_returns
            for sri in sr.items
        )
        cogs = max(0, sold_cogs - returned_cogs)

        gross_profit = net_sales - cogs
        expenses_total = sum(e.amount_paisa for e in expenses)
        net_profit = gross_profit - expenses_total

        # Payment method net totals
        cash_sales = sum(
            s.grand_total_paisa for s in sales if s.payment_method == "Cash"
        ) - sum(sr.total_refund_paisa for sr in sales_returns if sr.refund_method == "Cash")
        card_sales = sum(
            s.grand_total_paisa for s in sales if s.payment_method == "Card"
        ) - sum(sr.total_refund_paisa for sr in sales_returns if sr.refund_method == "Card")
        other_sales = sum(
            s.grand_total_paisa for s in sales if s.payment_method == "Other"
        ) - sum(sr.total_refund_paisa for sr in sales_returns if sr.refund_method == "Other")

        purchase_totals = sum(p.total_amount_paisa for p in purchases)
        supplier_payments = sum(p.paid_amount_paisa for p in purchases)

        # Product & Category aggregations (net of returns)
        prod_map: dict[int, dict] = {}
        cat_map: dict[str, dict] = {}

        for s in sales:
            # Distribute bill discount proportionally when computing per-item net revenue
            for si in s.items:
                if s.discount_paisa > 0 and s.subtotal_paisa > 0:
                    item_net_rev = (
                        si.line_total_paisa * s.grand_total_paisa
                    ) // s.subtotal_paisa
                else:
                    item_net_rev = si.line_total_paisa
                item_cost = si.quantity * si.cost_price_paisa

                p_entry = prod_map.setdefault(
                    si.product_id,
                    {
                        "code": si.product_code,
                        "name": si.product_name,
                        "qty": 0,
                        "rev": 0,
                        "cost": 0,
                    },
                )
                p_entry["qty"] += si.quantity
                p_entry["rev"] += item_net_rev
                p_entry["cost"] += item_cost

                cat_name = (
                    si.product.category.name
                    if (si.product and si.product.category)
                    else "Uncategorized"
                )
                c_entry = cat_map.setdefault(cat_name, {"qty": 0, "rev": 0})
                c_entry["qty"] += si.quantity
                c_entry["rev"] += item_net_rev

        for sr in sales_returns:
            for sri in sr.items:
                p_entry = prod_map.get(sri.product_id)
                if p_entry is not None:
                    p_entry["qty"] -= sri.quantity
                    p_entry["rev"] -= sri.refund_subtotal_paisa
                    p_entry["cost"] -= sri.quantity * sri.cost_price_paisa

                cat_name = (
                    sri.product.category.name
                    if (sri.product and sri.product.category)
                    else "Uncategorized"
                )
                c_entry = cat_map.get(cat_name)
                if c_entry is not None:
                    c_entry["qty"] -= sri.quantity
                    c_entry["rev"] -= sri.refund_subtotal_paisa

        top_products = [
            ProductSalesSummary(
                product_id=pid,
                product_code=v["code"],
                product_name=v["name"],
                net_qty=v["qty"],
                net_revenue_paisa=v["rev"],
                gross_profit_paisa=v["rev"] - v["cost"],
            )
            for pid, v in prod_map.items()
            if v["qty"] > 0
        ]
        top_products.sort(key=lambda x: (-x.net_qty, -x.net_revenue_paisa))

        best_categories = [
            CategorySalesSummary(
                category_name=cname,
                net_qty=v["qty"],
                net_revenue_paisa=v["rev"],
            )
            for cname, v in cat_map.items()
            if v["qty"] > 0
        ]
        best_categories.sort(key=lambda x: (-x.net_revenue_paisa, -x.net_qty))

        expense_by_cat: dict[str, int] = {}
        for exp in expenses:
            expense_by_cat[exp.category] = (
                expense_by_cat.get(exp.category, 0) + exp.amount_paisa
            )

        today = date.today()
        low_stock_products = [
            p for p in all_products if p.quantity <= p.min_stock_level
        ]
        low_stock_products.sort(key=lambda p: (p.quantity, p.name.lower()))

        stock_counts = {
            "In Stock": 0,
            "Low Stock": 0,
            "Out of Stock": 0,
            "Expired": 0,
        }
        for p in all_products:
            if p.quantity <= 0:
                stock_counts["Out of Stock"] += 1
            elif p.expiry_date is not None and p.expiry_date < today:
                stock_counts["Expired"] += 1
            elif p.quantity <= p.min_stock_level:
                stock_counts["Low Stock"] += 1
            else:
                stock_counts["In Stock"] += 1

        return PeriodReport(
            period_label=period_label,
            start_date=start_date,
            end_date=end_date,
            number_of_bills=len(sales),
            total_items_sold=total_items_sold,
            gross_revenue_paisa=gross_revenue,
            discounts_paisa=discounts,
            returns_paisa=returns_total,
            net_sales_paisa=net_sales,
            cost_of_sold_products_paisa=cogs,
            gross_profit_paisa=gross_profit,
            expenses_paisa=expenses_total,
            net_profit_paisa=net_profit,
            cash_sales_paisa=cash_sales,
            card_sales_paisa=card_sales,
            other_sales_paisa=other_sales,
            purchase_totals_paisa=purchase_totals,
            supplier_payments_paisa=supplier_payments,
            top_selling_products=top_products[:10],
            best_selling_categories=best_categories[:10],
            expense_by_category=expense_by_cat,
            low_stock_products=low_stock_products,
            stock_status_counts=stock_counts,
        )

    def get_daily_report(self, target_date: date | None = None) -> PeriodReport:
        day = target_date or date.today()
        return self.get_period_report(
            day, day, label=f"Daily Report ({day:%Y-%m-%d})"
        )

    def get_weekly_report(self, reference_date: date | None = None) -> PeriodReport:
        end_d = reference_date or date.today()
        start_d = end_d - timedelta(days=6)
        return self.get_period_report(
            start_d, end_d, label=f"Weekly Report ({start_d:%d %b} - {end_d:%d %b %Y})"
        )

    def get_monthly_report(
        self, year: Optional[int] = None, month: Optional[int] = None
    ) -> PeriodReport:
        today = date.today()
        y = year or today.year
        m = month or today.month
        last_day = calendar.monthrange(y, m)[1]
        start_d = date(y, m, 1)
        end_d = date(y, m, last_day)
        return self.get_period_report(
            start_d, end_d, label=f"Monthly Report ({start_d:%B %Y})"
        )

    def get_daily_sales_trend(self, days: int = 7) -> list[TrendPoint]:
        """Return daily net sales and gross profit points for the last N days if any sales exist."""
        today = date.today()
        start_d = today - timedelta(days=days - 1)
        start_dt = datetime.combine(start_d, time.min)

        with self.db.session_scope() as session:
            sales = list(
                session.scalars(
                    select(Sale)
                    .options(joinedload(Sale.items))
                    .where(Sale.created_at >= start_dt)
                )
                .unique()
                .all()
            )
            returns = list(
                session.scalars(
                    select(SalesReturn)
                    .options(joinedload(SalesReturn.items))
                    .where(SalesReturn.created_at >= start_dt)
                )
                .unique()
                .all()
            )
            if not sales and not returns:
                return []

        by_day_sales: dict[date, int] = {}
        by_day_cogs: dict[date, int] = {}
        for s in sales:
            d = s.created_at.date()
            by_day_sales[d] = by_day_sales.get(d, 0) + s.grand_total_paisa
            by_day_cogs[d] = by_day_cogs.get(d, 0) + sum(
                si.quantity * si.cost_price_paisa for si in s.items
            )
        for sr in returns:
            d = sr.created_at.date()
            by_day_sales[d] = by_day_sales.get(d, 0) - sr.total_refund_paisa
            by_day_cogs[d] = by_day_cogs.get(d, 0) - sum(
                sri.quantity * sri.cost_price_paisa for sri in sr.items
            )

        points: list[TrendPoint] = []
        for offset in range(days):
            d = start_d + timedelta(days=offset)
            rev = by_day_sales.get(d, 0)
            cogs = by_day_cogs.get(d, 0)
            points.append(
                TrendPoint(label=d.strftime("%d %b"), sales_paisa=rev, profit_paisa=rev - cogs)
            )
        return points

    def get_weekly_sales_trend(self, weeks: int = 8) -> list[TrendPoint]:
        """Return weekly net sales and gross profit points for the last N weeks."""
        today = date.today()
        # Align to Monday of current week
        cur_monday = today - timedelta(days=today.weekday())
        start_d = cur_monday - timedelta(weeks=weeks - 1)
        start_dt = datetime.combine(start_d, time.min)

        with self.db.session_scope() as session:
            sales = list(
                session.scalars(
                    select(Sale)
                    .options(joinedload(Sale.items))
                    .where(Sale.created_at >= start_dt)
                )
                .unique()
                .all()
            )
            returns = list(
                session.scalars(
                    select(SalesReturn)
                    .options(joinedload(SalesReturn.items))
                    .where(SalesReturn.created_at >= start_dt)
                )
                .unique()
                .all()
            )
            if not sales and not returns:
                return []

        points: list[TrendPoint] = []
        for w in range(weeks):
            w_start = start_d + timedelta(weeks=w)
            w_end = w_start + timedelta(days=6)
            rev = 0
            cogs = 0
            for s in sales:
                sd = s.created_at.date()
                if w_start <= sd <= w_end:
                    rev += s.grand_total_paisa
                    cogs += sum(si.quantity * si.cost_price_paisa for si in s.items)
            for sr in returns:
                rd = sr.created_at.date()
                if w_start <= rd <= w_end:
                    rev -= sr.total_refund_paisa
                    cogs -= sum(sri.quantity * sri.cost_price_paisa for sri in sr.items)
            points.append(
                TrendPoint(
                    label=f"{w_start:%d %b}",
                    sales_paisa=rev,
                    profit_paisa=rev - cogs,
                )
            )
        return points

    def get_monthly_sales_trend(self, months: int = 6) -> list[TrendPoint]:
        """Return monthly net sales and gross profit points for the last N calendar months."""
        today = date.today()
        month_list: list[tuple[int, int]] = []
        y, m = today.year, today.month
        for _ in range(months):
            month_list.append((y, m))
            m -= 1
            if m == 0:
                m = 12
                y -= 1
        month_list.reverse()

        first_y, first_m = month_list[0]
        start_dt = datetime.combine(date(first_y, first_m, 1), time.min)

        with self.db.session_scope() as session:
            sales = list(
                session.scalars(
                    select(Sale)
                    .options(joinedload(Sale.items))
                    .where(Sale.created_at >= start_dt)
                )
                .unique()
                .all()
            )
            returns = list(
                session.scalars(
                    select(SalesReturn)
                    .options(joinedload(SalesReturn.items))
                    .where(SalesReturn.created_at >= start_dt)
                )
                .unique()
                .all()
            )
            if not sales and not returns:
                return []

        by_ym_sales: dict[tuple[int, int], int] = {}
        by_ym_cogs: dict[tuple[int, int], int] = {}
        for s in sales:
            key = (s.created_at.year, s.created_at.month)
            by_ym_sales[key] = by_ym_sales.get(key, 0) + s.grand_total_paisa
            by_ym_cogs[key] = by_ym_cogs.get(key, 0) + sum(
                si.quantity * si.cost_price_paisa for si in s.items
            )
        for sr in returns:
            key = (sr.created_at.year, sr.created_at.month)
            by_ym_sales[key] = by_ym_sales.get(key, 0) - sr.total_refund_paisa
            by_ym_cogs[key] = by_ym_cogs.get(key, 0) - sum(
                sri.quantity * sri.cost_price_paisa for sri in sr.items
            )

        points: list[TrendPoint] = []
        for yr, mo in month_list:
            rev = by_ym_sales.get((yr, mo), 0)
            cogs = by_ym_cogs.get((yr, mo), 0)
            points.append(
                TrendPoint(
                    label=date(yr, mo, 1).strftime("%b %Y"),
                    sales_paisa=rev,
                    profit_paisa=rev - cogs,
                )
            )
        return points
