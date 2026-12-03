"""Advanced inventory management, stock status classification, expiry alerts, and history."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, timedelta
from typing import Optional

from sqlalchemy import or_, select
from sqlalchemy.orm import joinedload

from config.settings import DEFAULT_EXPIRY_ALERT_DAYS
from database.connection import DatabaseManager
from database.models import (
    Product,
    Purchase,
    PurchaseItem,
    PurchaseReturn,
    PurchaseReturnItem,
    Sale,
    SaleItem,
    SalesReturn,
    SalesReturnItem,
    StockAdjustment,
)
from utils.money import MoneyInput, MoneyValidationError, pkr_to_paisa
from utils.validators import ValidationError, parse_non_negative_int, require_non_empty


class InventoryError(ValidationError):
    """Raised when an inventory operation violates validation rules."""


@dataclass(frozen=True)
class InventoryItemView:
    """Product enriched with computed stock & expiry status."""

    product: Product
    stock_status: str
    is_expired: bool
    is_expiring_soon: bool
    is_low_stock: bool
    days_to_expiry: Optional[int]


@dataclass(frozen=True)
class StockMovementEntry:
    """Chronological stock movement ledger entry for a single product."""

    timestamp: datetime
    movement_type: str
    reference: str
    qty_change: int
    details: str


class InventoryService:
    """Service layer for inventory views, expiry filtering, quick updates, and history."""

    def __init__(self, db: DatabaseManager) -> None:
        self.db = db

    @staticmethod
    def classify_product(
        product: Product,
        *,
        today: date | None = None,
        soon_days: int = DEFAULT_EXPIRY_ALERT_DAYS,
    ) -> InventoryItemView:
        ref_day = today or date.today()
        days_left: Optional[int] = None
        is_expired = False
        is_expiring_soon = False

        if product.expiry_date is not None:
            days_left = (product.expiry_date - ref_day).days
            if days_left < 0:
                is_expired = True
            elif days_left <= soon_days:
                is_expiring_soon = True

        is_low_stock = 0 < product.quantity <= product.min_stock_level

        if product.quantity <= 0:
            status = "Out of Stock"
        elif is_expired:
            status = "Expired"
        elif is_expiring_soon:
            status = "Expiring Soon"
        elif is_low_stock:
            status = "Low Stock"
        else:
            status = "In Stock"

        return InventoryItemView(
            product=product,
            stock_status=status,
            is_expired=is_expired,
            is_expiring_soon=is_expiring_soon,
            is_low_stock=is_low_stock,
            days_to_expiry=days_left,
        )

    def list_inventory(
        self,
        *,
        search_query: str = "",
        category_id: Optional[int] = None,
        status_filter: str = "All",
        expiry_filter: str = "All",
        sort_by: str = "Name (A-Z)",
        soon_days: int = DEFAULT_EXPIRY_ALERT_DAYS,
    ) -> list[InventoryItemView]:
        query_text = (search_query or "").strip()
        today = date.today()

        with self.db.session_scope() as session:
            stmt = select(Product).options(joinedload(Product.category))
            if category_id is not None:
                stmt = stmt.where(Product.category_id == category_id)
            if query_text:
                pattern = f"%{query_text}%"
                stmt = stmt.where(
                    or_(
                        Product.name.ilike(pattern),
                        Product.brand.ilike(pattern),
                        Product.product_code.ilike(pattern),
                        Product.barcode.ilike(pattern),
                        Product.qr_code.ilike(pattern),
                    )
                )
            products = list(session.scalars(stmt).all())

        items = [self.classify_product(p, today=today, soon_days=soon_days) for p in products]

        # Stock status filter
        if status_filter and status_filter != "All":
            if status_filter == "Low Stock":
                items = [
                    i
                    for i in items
                    if i.product.quantity <= i.product.min_stock_level
                    and i.product.quantity > 0
                ]
            elif status_filter == "Expired":
                items = [i for i in items if i.is_expired]
            elif status_filter == "Expiring Soon":
                items = [i for i in items if i.is_expiring_soon]
            else:
                items = [i for i in items if i.stock_status == status_filter]

        # Expiry window filter
        if expiry_filter and expiry_filter != "All":
            if expiry_filter == "Expired":
                items = [i for i in items if i.is_expired]
            elif expiry_filter == "Within 30 Days":
                items = [
                    i
                    for i in items
                    if i.days_to_expiry is not None and 0 <= i.days_to_expiry <= 30
                ]
            elif expiry_filter == "Within 60 Days":
                items = [
                    i
                    for i in items
                    if i.days_to_expiry is not None and 0 <= i.days_to_expiry <= 60
                ]
            elif expiry_filter == "Within 90 Days":
                items = [
                    i
                    for i in items
                    if i.days_to_expiry is not None and 0 <= i.days_to_expiry <= 90
                ]
            elif expiry_filter == "No Expiry":
                items = [i for i in items if i.product.expiry_date is None]

        # Sorting
        if sort_by == "Stock (Low to High)":
            items.sort(key=lambda i: (i.product.quantity, i.product.name.lower()))
        elif sort_by == "Stock (High to Low)":
            items.sort(key=lambda i: (-i.product.quantity, i.product.name.lower()))
        elif sort_by == "Expiry (Soonest)":
            items.sort(
                key=lambda i: (
                    i.product.expiry_date is None,
                    i.product.expiry_date or date.max,
                    i.product.name.lower(),
                )
            )
        elif sort_by == "Sale Price (High to Low)":
            items.sort(
                key=lambda i: (-i.product.sale_price_paisa, i.product.name.lower())
            )
        else:
            items.sort(key=lambda i: i.product.name.lower())

        return items

    def get_expiry_buckets(
        self, *, today: date | None = None
    ) -> dict[str, list[Product]]:
        """Group products with expiry dates into Expired, 30-day, 60-day, and 90-day buckets."""
        ref = today or date.today()
        d30 = ref + timedelta(days=30)
        d60 = ref + timedelta(days=60)
        d90 = ref + timedelta(days=90)

        with self.db.session_scope() as session:
            products = list(
                session.scalars(
                    select(Product)
                    .options(joinedload(Product.category))
                    .where(Product.expiry_date.is_not(None))
                    .order_by(Product.expiry_date.asc(), Product.name.asc())
                ).all()
            )

        expired = [p for p in products if p.expiry_date < ref]
        within_30 = [p for p in products if ref <= p.expiry_date <= d30]
        within_60 = [p for p in products if ref <= p.expiry_date <= d60]
        within_90 = [p for p in products if ref <= p.expiry_date <= d90]
        return {
            "expired": expired,
            "within_30": within_30,
            "within_60": within_60,
            "within_90": within_90,
        }

    def quick_update_inventory(
        self,
        product_id: int,
        *,
        quantity: int | str,
        purchase_price: MoneyInput,
        sale_price: MoneyInput,
        min_stock_level: int | str,
        reason: str = "Inventory quick update",
    ) -> Product:
        """Update prices, min stock level, and quantity (logging stock adjustment if qty changes)."""
        try:
            new_qty = parse_non_negative_int(quantity, "Current Stock", allow_zero=True)
            new_min = parse_non_negative_int(
                min_stock_level, "Minimum Stock Level", allow_zero=True
            )
            purchase_paisa = pkr_to_paisa(purchase_price, allow_zero=True)
            sale_paisa = pkr_to_paisa(sale_price, allow_zero=False)
        except (ValidationError, MoneyValidationError) as exc:
            raise InventoryError(str(exc)) from exc

        with self.db.session_scope() as session:
            product = session.get(Product, product_id)
            if product is None:
                raise InventoryError(f"Product ID {product_id} not found.")

            prev_qty = product.quantity
            if new_qty != prev_qty:
                clean_reason = require_non_empty(reason, "Adjustment Reason")
                delta = new_qty - prev_qty
                session.add(
                    StockAdjustment(
                        product_id=product.id,
                        adjustment_type="Manual Correction",
                        previous_stock=prev_qty,
                        adjustment_qty=delta,
                        new_stock=new_qty,
                        reason=clean_reason,
                    )
                )
                product.quantity = new_qty

            product.purchase_price_paisa = purchase_paisa
            product.sale_price_paisa = sale_paisa
            product.min_stock_level = new_min
            session.flush()
            session.refresh(product)
            _ = product.category
            return product

    def get_product_stock_history(self, product_id: int) -> list[StockMovementEntry]:
        """Return unified chronological stock movement history for a product."""
        entries: list[StockMovementEntry] = []
        with self.db.session_scope() as session:
            product = session.get(Product, product_id)
            if product is None:
                raise InventoryError(f"Product ID {product_id} not found.")

            # Purchases (+)
            p_rows = session.execute(
                select(PurchaseItem, Purchase)
                .join(Purchase, PurchaseItem.purchase_id == Purchase.id)
                .where(PurchaseItem.product_id == product_id)
            ).all()
            for pi, pur in p_rows:
                entries.append(
                    StockMovementEntry(
                        timestamp=pur.purchase_date,
                        movement_type="Purchase",
                        reference=pur.invoice_number,
                        qty_change=+pi.quantity,
                        details=f"Purchased @ PKR {pi.unit_cost_paisa / 100:,.2f}",
                    )
                )

            # Purchase Returns (-)
            pr_rows = session.execute(
                select(PurchaseReturnItem, PurchaseReturn)
                .join(PurchaseReturn, PurchaseReturnItem.purchase_return_id == PurchaseReturn.id)
                .where(PurchaseReturnItem.product_id == product_id)
            ).all()
            for pri, pr in pr_rows:
                entries.append(
                    StockMovementEntry(
                        timestamp=pr.created_at,
                        movement_type="Purchase Return",
                        reference=pr.return_number,
                        qty_change=-pri.quantity,
                        details=f"Returned to supplier: {pr.reason}",
                    )
                )

            # Sales (-)
            s_rows = session.execute(
                select(SaleItem, Sale)
                .join(Sale, SaleItem.sale_id == Sale.id)
                .where(SaleItem.product_id == product_id)
            ).all()
            for si, sale in s_rows:
                entries.append(
                    StockMovementEntry(
                        timestamp=sale.created_at,
                        movement_type="Sale",
                        reference=sale.bill_number,
                        qty_change=-si.quantity,
                        details=f"Sold @ PKR {si.unit_price_paisa / 100:,.2f}",
                    )
                )

            # Sales Returns (+) when restored to stock
            sr_rows = session.execute(
                select(SalesReturnItem, SalesReturn)
                .join(SalesReturn, SalesReturnItem.sales_return_id == SalesReturn.id)
                .where(SalesReturnItem.product_id == product_id)
            ).all()
            for sri, sr in sr_rows:
                entries.append(
                    StockMovementEntry(
                        timestamp=sr.created_at,
                        movement_type="Sales Return",
                        reference=sr.return_number,
                        qty_change=+sri.quantity if sri.restored_to_stock else 0,
                        details=(
                            f"Restored ({sri.condition}): {sr.reason}"
                            if sri.restored_to_stock
                            else f"Not restored ({sri.condition}): {sr.reason}"
                        ),
                    )
                )

            # Stock Adjustments (+/-)
            adj_rows = session.scalars(
                select(StockAdjustment).where(StockAdjustment.product_id == product_id)
            ).all()
            for adj in adj_rows:
                entries.append(
                    StockMovementEntry(
                        timestamp=adj.created_at,
                        movement_type=adj.adjustment_type,
                        reference=f"ADJ-{adj.id:04d}",
                        qty_change=adj.adjustment_qty,
                        details=f"{adj.previous_stock} -> {adj.new_stock} | {adj.reason}",
                    )
                )

        entries.sort(key=lambda e: e.timestamp, reverse=True)
        return entries
