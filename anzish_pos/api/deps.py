"""Shared FastAPI dependencies, stateless auth tokens, and JSON serializers."""

from __future__ import annotations

import base64
from datetime import date, datetime
import hashlib
import hmac
import json
import os
import threading
import time
from typing import Any, Callable

from fastapi import Depends, HTTPException, Request, status
from sqlalchemy import inspect as sa_inspect

from config.settings import IS_VERCEL, ensure_directories
from database.connection import DatabaseManager, get_db_manager
from database.models import (
    AuditLog,
    Expense,
    Product,
    Purchase,
    PurchaseReturn,
    Sale,
    SalesReturn,
    StockAdjustment,
    User,
)
from database.seed import initialize_database
from modules.billing.service import BillingError
from modules.categories.service import CategoryError, CategorySummary
from modules.customers.service import CustomerError, CustomerProfile, CustomerSummary
from modules.dashboard.service import DashboardMetrics
from modules.expenses.service import ExpenseError
from modules.inventory.adjustment_service import StockAdjustmentError
from modules.inventory.service import InventoryError, InventoryItemView, StockMovementEntry
from modules.products.service import ProductError
from modules.purchases.service import PurchaseError, ReturnablePurchaseItem
from modules.receipts.service import ReceiptError
from modules.reports.export_service import ExportError
from modules.reports.service import PeriodReport, ReportsError
from modules.sales_returns.service import ReturnableSaleItem, SalesReturnError
from modules.settings.service import SettingsError
from modules.suppliers.service import SupplierDetails, SupplierError, SupplierSummary
from security.service import AuthError, ROLE_PERMISSIONS, has_permission, normalize_role
from utils.money import MoneyValidationError, format_pkr, paisa_to_pkr

TOKEN_COOKIE_NAME = "anzish_session"
TOKEN_TTL_SECONDS = 60 * 60 * 12  # 12 hours

DOMAIN_ERRORS = (
    AuthError,
    ProductError,
    CategoryError,
    BillingError,
    InventoryError,
    StockAdjustmentError,
    CustomerError,
    SupplierError,
    PurchaseError,
    SalesReturnError,
    ExpenseError,
    ReportsError,
    ExportError,
    SettingsError,
    ReceiptError,
    MoneyValidationError,
    ValueError,
)

_init_lock = threading.Lock()
_initialized_db_url: str | None = None


def _get_signing_secret() -> bytes:
    raw = (
        os.environ.get("ANZISH_WEB_SECRET")
        or os.environ.get("VERCEL_GIT_COMMIT_SHA")
        or "anzish-pos-local-web-secret-dgk-03377907400"
    )
    return raw.encode("utf-8")


def get_initialized_db() -> DatabaseManager:
    """Return an initialized DatabaseManager, bootstrapping schema & seeds safely once."""
    global _initialized_db_url
    ensure_directories()
    db = get_db_manager()
    db_file = db.db_file_path
    with _init_lock:
        needs_init = _initialized_db_url != db.database_url or (
            db_file is not None and not db_file.exists()
        )
        if needs_init:
            initialize_database(db)
            _initialized_db_url = db.database_url
    return db


def reset_web_db_cache() -> None:
    """Allow test harnesses to reset cached initialization state."""
    global _initialized_db_url
    with _init_lock:
        _initialized_db_url = None


def _b64encode(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).decode("ascii").rstrip("=")


def _b64decode(text: str) -> bytes:
    padding = "=" * ((4 - len(text) % 4) % 4)
    return base64.urlsafe_b64decode((text + padding).encode("ascii"))


def create_session_token(user: User) -> str:
    """Create a stateless HMAC-SHA256 signed session token for serverless compatibility."""
    payload = {
        "uid": int(user.id),
        "usr": user.username,
        "role": normalize_role(user.role),
        "exp": int(time.time()) + TOKEN_TTL_SECONDS,
    }
    payload_b64 = _b64encode(json.dumps(payload, separators=(",", ":")).encode("utf-8"))
    sig = hmac.new(_get_signing_secret(), payload_b64.encode("ascii"), hashlib.sha256).digest()
    return f"{payload_b64}.{_b64encode(sig)}"


def decode_session_token(token: str) -> dict[str, Any] | None:
    """Verify HMAC signature and expiry on a session token."""
    if not token or "." not in token:
        return None
    try:
        payload_b64, sig_b64 = token.split(".", 1)
        expected_sig = hmac.new(
            _get_signing_secret(), payload_b64.encode("ascii"), hashlib.sha256
        ).digest()
        provided_sig = _b64decode(sig_b64)
        if not hmac.compare_digest(expected_sig, provided_sig):
            return None
        payload = json.loads(_b64decode(payload_b64).decode("utf-8"))
        if int(payload.get("exp", 0)) < int(time.time()):
            return None
        return payload
    except Exception:
        return None


def _extract_token(request: Request) -> str | None:
    auth_header = request.headers.get("Authorization", "")
    if auth_header.lower().startswith("bearer "):
        return auth_header[7:].strip()
    cookie_token = request.cookies.get(TOKEN_COOKIE_NAME)
    if cookie_token:
        return cookie_token.strip()
    return None


def get_current_user(
    request: Request,
    db: DatabaseManager = Depends(get_initialized_db),
) -> User:
    """Resolve and validate the authenticated active User from cookie or Bearer token."""
    token = _extract_token(request)
    payload = decode_session_token(token or "")
    if payload is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication required. Please sign in.",
        )
    user_id = int(payload.get("uid", 0))
    with db.session_scope() as session:
        user = session.get(User, user_id)
        if user is None or not user.is_active:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Session is invalid or user account is inactive.",
            )
        return user


def require_perm(permission: str) -> Callable[..., User]:
    """Build a FastAPI dependency enforcing role-based permission on a route."""

    def _dependency(user: User = Depends(get_current_user)) -> User:
        if not has_permission(user, permission):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"Permission '{permission}' is required for this action.",
            )
        return user

    return _dependency


def parse_opt_date(raw: str | None) -> date | None:
    """Parse an optional ISO date string (YYYY-MM-DD)."""
    if not raw or not raw.strip():
        return None
    return date.fromisoformat(raw.strip())


def money_num(paisa: int) -> float:
    return float(paisa_to_pkr(int(paisa or 0)))


def iso_dt(dt: datetime | date | None) -> str | None:
    return dt.isoformat() if dt is not None else None


def serialize_user(user: User) -> dict[str, Any]:
    role = normalize_role(user.role)
    return {
        "id": user.id,
        "username": user.username,
        "full_name": user.full_name,
        "role": role,
        "is_active": bool(user.is_active),
        "must_change_password": bool(user.must_change_password),
        "last_login_at": iso_dt(user.last_login_at),
        "created_at": iso_dt(user.created_at),
        "permissions": sorted(ROLE_PERMISSIONS.get(role, set())),
        "is_vercel": IS_VERCEL,
    }


def serialize_category(cat: CategorySummary) -> dict[str, Any]:
    return {
        "id": cat.id,
        "name": cat.name,
        "description": cat.description or "",
        "product_count": int(cat.product_count),
    }


def _rel(obj: Any, attr: str, default: Any = None) -> Any:
    """Safely read an ORM relationship only when already loaded (avoids DetachedInstanceError)."""
    if obj is None:
        return default
    try:
        state = sa_inspect(obj)
        if attr in state.unloaded:
            return default
        return getattr(obj, attr, default)
    except Exception:
        return default


def serialize_product(p: Product) -> dict[str, Any]:
    cat = _rel(p, "category")
    category_name = cat.name if cat is not None else ""
    return {
        "id": p.id,
        "product_code": p.product_code,
        "name": p.name,
        "category_id": p.category_id,
        "category_name": category_name,
        "brand": p.brand or "",
        "purchase_price": money_num(p.purchase_price_paisa),
        "purchase_price_pkr": format_pkr(p.purchase_price_paisa),
        "sale_price": money_num(p.sale_price_paisa),
        "sale_price_pkr": format_pkr(p.sale_price_paisa),
        "quantity": int(p.quantity),
        "min_stock_level": int(p.min_stock_level),
        "barcode": p.barcode or "",
        "qr_code": p.qr_code or "",
        "expiry_date": iso_dt(p.expiry_date),
        "description": p.description or "",
        "date_added": iso_dt(p.date_added),
        "is_low_stock": p.quantity <= p.min_stock_level,
        "is_expired": bool(p.expiry_date and p.expiry_date < date.today()),
    }


def serialize_inventory_item(item: InventoryItemView) -> dict[str, Any]:
    data = serialize_product(item.product)
    data.update(
        {
            "stock_status": item.stock_status,
            "is_expired": item.is_expired,
            "is_expiring_soon": item.is_expiring_soon,
            "is_low_stock": item.is_low_stock,
            "days_to_expiry": item.days_to_expiry,
        }
    )
    return data


def serialize_stock_movement(entry: StockMovementEntry) -> dict[str, Any]:
    return {
        "timestamp": iso_dt(entry.timestamp),
        "movement_type": entry.movement_type,
        "reference": entry.reference,
        "qty_change": entry.qty_change,
        "details": entry.details,
    }


def serialize_sale(sale: Sale, *, include_items: bool = False) -> dict[str, Any]:
    cust = _rel(sale, "customer")
    usr = _rel(sale, "user")
    loaded_items = _rel(sale, "items")
    customer_name = cust.name if cust is not None else "Walk-in Customer"
    cashier_name = usr.full_name if usr is not None else "System"
    data: dict[str, Any] = {
        "id": sale.id,
        "bill_number": sale.bill_number,
        "user_id": sale.user_id,
        "cashier_name": cashier_name,
        "customer_id": sale.customer_id,
        "customer_name": customer_name,
        "subtotal": money_num(sale.subtotal_paisa),
        "subtotal_pkr": format_pkr(sale.subtotal_paisa),
        "discount": money_num(sale.discount_paisa),
        "discount_pkr": format_pkr(sale.discount_paisa),
        "grand_total": money_num(sale.grand_total_paisa),
        "grand_total_pkr": format_pkr(sale.grand_total_paisa),
        "payment_method": sale.payment_method,
        "amount_received": money_num(sale.amount_received_paisa),
        "change_return": money_num(sale.change_return_paisa),
        "balance_due": money_num(sale.balance_due_paisa),
        "balance_due_pkr": format_pkr(sale.balance_due_paisa),
        "status": sale.status,
        "created_at": iso_dt(sale.created_at),
        "item_count": len(loaded_items) if loaded_items is not None else 0,
    }
    if include_items:
        data["items"] = [
            {
                "id": it.id,
                "product_id": it.product_id,
                "product_code": it.product_code,
                "product_name": it.product_name,
                "quantity": it.quantity,
                "unit_price": money_num(it.unit_price_paisa),
                "unit_price_pkr": format_pkr(it.unit_price_paisa),
                "line_total": money_num(it.line_total_paisa),
                "line_total_pkr": format_pkr(it.line_total_paisa),
            }
            for it in (loaded_items or [])
        ]
    return data


def serialize_customer_summary(cs: CustomerSummary) -> dict[str, Any]:
    return {
        "id": cs.id,
        "customer_code": cs.customer_code,
        "name": cs.name,
        "phone": cs.phone or "",
        "address": cs.address or "",
        "notes": cs.notes or "",
        "is_walk_in": bool(cs.is_walk_in),
        "date_added": iso_dt(cs.date_added),
        "bill_count": cs.bill_count,
        "total_purchased": money_num(cs.total_purchased_paisa),
        "total_purchased_pkr": format_pkr(cs.total_purchased_paisa),
        "outstanding_balance": money_num(cs.outstanding_balance_paisa),
        "outstanding_balance_pkr": format_pkr(cs.outstanding_balance_paisa),
    }


def serialize_customer_profile(profile: CustomerProfile) -> dict[str, Any]:
    return {
        "summary": serialize_customer_summary(profile.summary),
        "sales": [serialize_sale(s, include_items=False) for s in profile.sales],
    }


def serialize_supplier_summary(ss: SupplierSummary) -> dict[str, Any]:
    return {
        "id": ss.id,
        "supplier_code": ss.supplier_code,
        "name": ss.name,
        "company_name": ss.company_name or "",
        "phone": ss.phone or "",
        "address": ss.address or "",
        "email": ss.email or "",
        "notes": ss.notes or "",
        "date_added": iso_dt(ss.date_added),
        "purchase_count": ss.purchase_count,
        "total_purchases": money_num(ss.total_purchases_paisa),
        "total_purchases_pkr": format_pkr(ss.total_purchases_paisa),
        "total_paid": money_num(ss.total_paid_paisa),
        "total_paid_pkr": format_pkr(ss.total_paid_paisa),
        "outstanding_balance": money_num(ss.outstanding_balance_paisa),
        "outstanding_balance_pkr": format_pkr(ss.outstanding_balance_paisa),
    }


def serialize_purchase(p: Purchase, *, include_items: bool = False) -> dict[str, Any]:
    sup = _rel(p, "supplier")
    sup_name = sup.name if sup is not None else ""
    loaded_items = _rel(p, "items")
    data: dict[str, Any] = {
        "id": p.id,
        "invoice_number": p.invoice_number,
        "supplier_id": p.supplier_id,
        "supplier_name": sup_name,
        "purchase_date": iso_dt(p.purchase_date),
        "total_amount": money_num(p.total_amount_paisa),
        "total_amount_pkr": format_pkr(p.total_amount_paisa),
        "paid_amount": money_num(p.paid_amount_paisa),
        "paid_amount_pkr": format_pkr(p.paid_amount_paisa),
        "remaining_balance": money_num(p.remaining_balance_paisa),
        "remaining_balance_pkr": format_pkr(p.remaining_balance_paisa),
        "payment_method": p.payment_method,
        "notes": p.notes or "",
        "created_at": iso_dt(p.created_at),
    }
    if include_items:
        data["items"] = [
            {
                "id": it.id,
                "product_id": it.product_id,
                "product_code": it.product_code,
                "product_name": it.product_name,
                "quantity": it.quantity,
                "unit_cost": money_num(it.unit_cost_paisa),
                "unit_cost_pkr": format_pkr(it.unit_cost_paisa),
                "subtotal": money_num(it.subtotal_paisa),
                "subtotal_pkr": format_pkr(it.subtotal_paisa),
            }
            for it in (loaded_items or [])
        ]
    return data


def serialize_supplier_details(details: SupplierDetails) -> dict[str, Any]:
    return {
        "summary": serialize_supplier_summary(details.summary),
        "purchases": [serialize_purchase(p, include_items=False) for p in details.purchases],
    }


def serialize_returnable_purchase_item(item: ReturnablePurchaseItem) -> dict[str, Any]:
    pi = item.purchase_item
    return {
        "purchase_item_id": pi.id,
        "product_id": pi.product_id,
        "product_code": pi.product_code,
        "product_name": pi.product_name,
        "unit_cost": money_num(pi.unit_cost_paisa),
        "unit_cost_pkr": format_pkr(pi.unit_cost_paisa),
        "purchased_qty": item.purchased_qty,
        "already_returned_qty": item.already_returned_qty,
        "remaining_returnable_qty": item.remaining_returnable_qty,
    }


def serialize_purchase_return(pr: PurchaseReturn) -> dict[str, Any]:
    pur = _rel(pr, "purchase")
    sup = _rel(pr, "supplier")
    return {
        "id": pr.id,
        "return_number": pr.return_number,
        "purchase_id": pr.purchase_id,
        "invoice_number": pur.invoice_number if pur is not None else "",
        "supplier_id": pr.supplier_id,
        "supplier_name": sup.name if sup is not None else "",
        "total_return": money_num(pr.total_return_paisa),
        "total_return_pkr": format_pkr(pr.total_return_paisa),
        "reason": pr.reason,
        "created_at": iso_dt(pr.created_at),
    }


def serialize_returnable_sale_item(item: ReturnableSaleItem) -> dict[str, Any]:
    si = item.sale_item
    return {
        "sale_item_id": si.id,
        "product_id": si.product_id,
        "product_code": si.product_code,
        "product_name": si.product_name,
        "sold_qty": item.sold_qty,
        "already_returned_qty": item.already_returned_qty,
        "remaining_returnable_qty": item.remaining_returnable_qty,
        "effective_unit_refund": money_num(item.effective_unit_refund_paisa),
        "effective_unit_refund_pkr": format_pkr(item.effective_unit_refund_paisa),
    }


def serialize_sales_return(sr: SalesReturn) -> dict[str, Any]:
    sale_rel = _rel(sr, "sale")
    cust_rel = _rel(sr, "customer")
    return {
        "id": sr.id,
        "return_number": sr.return_number,
        "sale_id": sr.sale_id,
        "bill_number": sale_rel.bill_number if sale_rel is not None else "",
        "customer_id": sr.customer_id,
        "customer_name": cust_rel.name if cust_rel is not None else "Walk-in Customer",
        "total_refund": money_num(sr.total_refund_paisa),
        "total_refund_pkr": format_pkr(sr.total_refund_paisa),
        "refund_method": sr.refund_method,
        "reason": sr.reason,
        "restore_stock": bool(sr.restore_stock),
        "created_at": iso_dt(sr.created_at),
    }


def serialize_expense(exp: Expense) -> dict[str, Any]:
    return {
        "id": exp.id,
        "title": exp.title,
        "category": exp.category,
        "amount": money_num(exp.amount_paisa),
        "amount_pkr": format_pkr(exp.amount_paisa),
        "expense_date": iso_dt(exp.expense_date),
        "payment_method": exp.payment_method,
        "description": exp.description or "",
        "created_at": iso_dt(exp.created_at),
    }


def serialize_adjustment(adj: StockAdjustment) -> dict[str, Any]:
    prod = _rel(adj, "product")
    return {
        "id": adj.id,
        "product_id": adj.product_id,
        "product_code": prod.product_code if prod is not None else "",
        "product_name": prod.name if prod is not None else "",
        "adjustment_type": adj.adjustment_type,
        "previous_stock": adj.previous_stock,
        "adjustment_qty": adj.adjustment_qty,
        "new_stock": adj.new_stock,
        "reason": adj.reason,
        "created_at": iso_dt(adj.created_at),
    }


def serialize_audit_log(log: AuditLog) -> dict[str, Any]:
    return {
        "id": log.id,
        "user_id": log.user_id,
        "username": log.username,
        "user_role": log.user_role,
        "action": log.action,
        "module": log.module,
        "description": log.description,
        "created_at": iso_dt(log.created_at),
    }


def serialize_dashboard(metrics: DashboardMetrics, *, show_profits: bool) -> dict[str, Any]:
    return {
        "show_profits": show_profits,
        "todays_sales": money_num(metrics.todays_sales_paisa),
        "todays_sales_pkr": format_pkr(metrics.todays_sales_paisa),
        "todays_gross_profit": money_num(metrics.todays_gross_profit_paisa) if show_profits else None,
        "todays_gross_profit_pkr": format_pkr(metrics.todays_gross_profit_paisa) if show_profits else "Restricted",
        "todays_expenses": money_num(metrics.todays_expenses_paisa) if show_profits else None,
        "todays_expenses_pkr": format_pkr(metrics.todays_expenses_paisa) if show_profits else "Restricted",
        "todays_net_profit": money_num(metrics.todays_net_profit_paisa) if show_profits else None,
        "todays_net_profit_pkr": format_pkr(metrics.todays_net_profit_paisa) if show_profits else "Restricted",
        "todays_bills": metrics.todays_bills,
        "total_products": metrics.total_products,
        "total_categories": metrics.total_categories,
        "total_customers": metrics.total_customers,
        "total_bills": metrics.total_bills,
        "total_stock_value_pkr": format_pkr(metrics.total_stock_value_paisa) if show_profits else "Restricted",
        "low_stock_products": [serialize_product(p) for p in metrics.low_stock_products],
        "out_of_stock_products": [serialize_product(p) for p in metrics.out_of_stock_products],
        "expiring_products": [serialize_product(p) for p in metrics.expiring_products],
        "expired_products": [serialize_product(p) for p in metrics.expired_products],
        "recent_transactions": [serialize_sale(s) for s in metrics.recent_transactions],
        "daily_trend": [
            {"label": pt.label, "sales": money_num(pt.sales_paisa), "profit": money_num(pt.profit_paisa) if show_profits else 0}
            for pt in metrics.daily_trend
        ],
        "weekly_trend": [
            {"label": pt.label, "sales": money_num(pt.sales_paisa), "profit": money_num(pt.profit_paisa) if show_profits else 0}
            for pt in metrics.weekly_trend
        ],
        "monthly_trend": [
            {"label": pt.label, "sales": money_num(pt.sales_paisa), "profit": money_num(pt.profit_paisa) if show_profits else 0}
            for pt in metrics.monthly_trend
        ],
    }


def serialize_period_report(r: PeriodReport) -> dict[str, Any]:
    return {
        "period_label": r.period_label,
        "start_date": iso_dt(r.start_date),
        "end_date": iso_dt(r.end_date),
        "number_of_bills": r.number_of_bills,
        "total_items_sold": r.total_items_sold,
        "gross_revenue": money_num(r.gross_revenue_paisa),
        "gross_revenue_pkr": format_pkr(r.gross_revenue_paisa),
        "discounts": money_num(r.discounts_paisa),
        "discounts_pkr": format_pkr(r.discounts_paisa),
        "returns": money_num(r.returns_paisa),
        "returns_pkr": format_pkr(r.returns_paisa),
        "net_sales": money_num(r.net_sales_paisa),
        "net_sales_pkr": format_pkr(r.net_sales_paisa),
        "cost_of_sold_products": money_num(r.cost_of_sold_products_paisa),
        "cost_of_sold_products_pkr": format_pkr(r.cost_of_sold_products_paisa),
        "gross_profit": money_num(r.gross_profit_paisa),
        "gross_profit_pkr": format_pkr(r.gross_profit_paisa),
        "expenses": money_num(r.expenses_paisa),
        "expenses_pkr": format_pkr(r.expenses_paisa),
        "net_profit": money_num(r.net_profit_paisa),
        "net_profit_pkr": format_pkr(r.net_profit_paisa),
        "cash_sales_pkr": format_pkr(r.cash_sales_paisa),
        "card_sales_pkr": format_pkr(r.card_sales_paisa),
        "other_sales_pkr": format_pkr(r.other_sales_paisa),
        "purchase_totals_pkr": format_pkr(r.purchase_totals_paisa),
        "supplier_payments_pkr": format_pkr(r.supplier_payments_paisa),
        "top_selling_products": [
            {
                "product_code": p.product_code,
                "product_name": p.product_name,
                "net_qty": p.net_qty,
                "net_revenue": money_num(p.net_revenue_paisa),
                "net_revenue_pkr": format_pkr(p.net_revenue_paisa),
                "gross_profit_pkr": format_pkr(p.gross_profit_paisa),
            }
            for p in r.top_selling_products
        ],
        "best_selling_categories": [
            {
                "category_name": c.category_name,
                "net_qty": c.net_qty,
                "net_revenue": money_num(c.net_revenue_paisa),
                "net_revenue_pkr": format_pkr(c.net_revenue_paisa),
            }
            for c in r.best_selling_categories
        ],
        "expense_by_category": [
            {"category": cat, "amount": money_num(amt), "amount_pkr": format_pkr(amt)}
            for cat, amt in r.expense_by_category.items()
        ],
        "stock_status_counts": r.stock_status_counts,
        "low_stock_products": [serialize_product(p) for p in r.low_stock_products],
    }
