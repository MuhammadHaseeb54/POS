"""Dashboard KPI queries backed strictly by live SQLite database records."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from typing import Optional

from sqlalchemy import desc, func, select
from sqlalchemy.orm import joinedload

from config.settings import DEFAULT_EXPIRY_ALERT_DAYS
from database.connection import DatabaseManager
from database.models import Category, Customer, Product, Sale
from modules.reports.service import ReportsService, TrendPoint


@dataclass(frozen=True)
class DailySalesPoint:
    """Single day sales total in paisa for Matplotlib charting."""

    day: date
    label: str
    total_paisa: int


@dataclass(frozen=True)
class DashboardMetrics:
    """Aggregated real-time Phase 1 + Phase 2 POS dashboard metrics."""

    todays_sales_paisa: int
    todays_gross_profit_paisa: int
    todays_expenses_paisa: int
    todays_net_profit_paisa: int
    todays_bills: int
    total_products: int
    total_categories: int
    total_customers: int
    total_bills: int
    total_stock_value_paisa: int
    low_stock_products: list[Product]
    out_of_stock_products: list[Product]
    expiring_products: list[Product]
    expired_products: list[Product]
    recent_transactions: list[Sale]
    daily_sales_series: list[DailySalesPoint]
    daily_trend: list[TrendPoint]
    weekly_trend: list[TrendPoint]
    monthly_trend: list[TrendPoint]


class DashboardService:
    """Read-only analytics service for the store dashboard."""

    def __init__(self, db: DatabaseManager) -> None:
        self.db = db
        self.reports_service = ReportsService(db)

    def get_metrics(
        self,
        *,
        low_stock_threshold: Optional[int] = None,
        expiry_alert_days: int = DEFAULT_EXPIRY_ALERT_DAYS,
        chart_days: int = 7,
        recent_limit: int = 12,
    ) -> DashboardMetrics:
        """Compute all dashboard KPIs, alerts, and chart series from the live database."""
        today = date.today()
        soon_cutoff = today + timedelta(days=expiry_alert_days)

        today_report = self.reports_service.get_daily_report(today)

        with self.db.session_scope() as session:
            total_products = session.scalar(select(func.count(Product.id))) or 0
            total_categories = session.scalar(select(func.count(Category.id))) or 0
            total_customers = session.scalar(select(func.count(Customer.id))) or 0
            total_bills = session.scalar(select(func.count(Sale.id))) or 0

            all_products = list(
                session.scalars(
                    select(Product)
                    .options(joinedload(Product.category))
                    .order_by(Product.quantity.asc(), Product.name.asc())
                ).all()
            )

            total_stock_value = sum(p.stock_value_paisa for p in all_products)

            out_of_stock_products = [p for p in all_products if p.quantity <= 0]
            low_stock_products = [
                p
                for p in all_products
                if 0 < p.quantity <= (
                    low_stock_threshold
                    if low_stock_threshold is not None
                    else p.min_stock_level
                )
            ]
            expired_products = sorted(
                [
                    p
                    for p in all_products
                    if p.expiry_date is not None and p.expiry_date < today
                ],
                key=lambda p: p.expiry_date or today,
            )
            expiring_products = sorted(
                [
                    p
                    for p in all_products
                    if p.expiry_date is not None and today <= p.expiry_date <= soon_cutoff
                ],
                key=lambda p: p.expiry_date or today,
            )

            recent_transactions = list(
                session.scalars(
                    select(Sale)
                    .options(joinedload(Sale.items), joinedload(Sale.customer))
                    .order_by(desc(Sale.created_at), desc(Sale.id))
                    .limit(recent_limit)
                )
                .unique()
                .all()
            )

            series: list[DailySalesPoint] = []
            if total_bills > 0:
                start_day = today - timedelta(days=chart_days - 1)
                start_dt = datetime.combine(start_day, time.min)
                sales_rows = session.scalars(
                    select(Sale).where(Sale.created_at >= start_dt)
                ).all()
                totals_by_day: dict[date, int] = {}
                for s in sales_rows:
                    d = s.created_at.date()
                    totals_by_day[d] = totals_by_day.get(d, 0) + s.grand_total_paisa
                for offset in range(chart_days):
                    d = start_day + timedelta(days=offset)
                    series.append(
                        DailySalesPoint(
                            day=d,
                            label=d.strftime("%d %b"),
                            total_paisa=totals_by_day.get(d, 0),
                        )
                    )

        daily_trend = self.reports_service.get_daily_sales_trend(days=7)
        weekly_trend = self.reports_service.get_weekly_sales_trend(weeks=6)
        monthly_trend = self.reports_service.get_monthly_sales_trend(months=6)

        return DashboardMetrics(
            todays_sales_paisa=today_report.net_sales_paisa,
            todays_gross_profit_paisa=today_report.gross_profit_paisa,
            todays_expenses_paisa=today_report.expenses_paisa,
            todays_net_profit_paisa=today_report.net_profit_paisa,
            todays_bills=today_report.number_of_bills,
            total_products=int(total_products),
            total_categories=int(total_categories),
            total_customers=int(total_customers),
            total_bills=int(total_bills),
            total_stock_value_paisa=int(total_stock_value),
            low_stock_products=low_stock_products,
            out_of_stock_products=out_of_stock_products,
            expiring_products=expiring_products,
            expired_products=expired_products,
            recent_transactions=recent_transactions,
            daily_sales_series=series,
            daily_trend=daily_trend,
            weekly_trend=weekly_trend,
            monthly_trend=monthly_trend,
        )
