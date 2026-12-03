"""Permanent stock adjustment service for increases, decreases, damage, expiry, and loss."""

from __future__ import annotations

from datetime import date, datetime, time
from typing import Optional

from sqlalchemy import desc, or_, select
from sqlalchemy.orm import joinedload

from config.settings import STOCK_ADJUSTMENT_TYPES
from database.connection import DatabaseManager
from database.models import Product, StockAdjustment
from utils.validators import ValidationError, require_non_empty


class StockAdjustmentError(ValidationError):
    """Raised when a stock adjustment is invalid or would result in negative stock."""


INCREASE_TYPES = frozenset({"Stock Increase", "Returned Products"})
DECREASE_TYPES = frozenset(
    {"Stock Decrease", "Damaged Products", "Expired Products", "Lost Products"}
)


class StockAdjustmentService:
    """Transactional service for recording and querying stock adjustments."""

    def __init__(self, db: DatabaseManager) -> None:
        self.db = db

    def record_adjustment(
        self,
        *,
        product_id: int,
        adjustment_type: str,
        quantity: int | str,
        reason: str,
    ) -> StockAdjustment:
        """
        Apply a stock adjustment atomically and store a permanent audit record.
        For 'Manual Correction', `quantity` can be positive or negative (non-zero).
        For all other types, `quantity` is a positive magnitude applied as + or -.
        """
        clean_type = (adjustment_type or "").strip()
        if clean_type not in STOCK_ADJUSTMENT_TYPES:
            raise StockAdjustmentError(
                f"Invalid adjustment type '{adjustment_type}'. "
                f"Choose from {', '.join(STOCK_ADJUSTMENT_TYPES)}."
            )

        try:
            clean_reason = require_non_empty(reason, "Adjustment Reason")
        except ValidationError as exc:
            raise StockAdjustmentError(str(exc)) from exc

        if isinstance(quantity, bool):
            raise StockAdjustmentError("Adjustment quantity must be a whole number.")
        try:
            parsed_qty = int(str(quantity).strip())
        except ValueError as exc:
            raise StockAdjustmentError("Adjustment quantity must be a whole number.") from exc

        if parsed_qty == 0:
            raise StockAdjustmentError("Adjustment quantity cannot be zero.")

        if clean_type in INCREASE_TYPES:
            if parsed_qty < 0:
                raise StockAdjustmentError(
                    f"Enter a positive quantity for '{clean_type}'."
                )
            delta = parsed_qty
        elif clean_type in DECREASE_TYPES:
            if parsed_qty < 0:
                raise StockAdjustmentError(
                    f"Enter a positive quantity to deduct for '{clean_type}'."
                )
            delta = -parsed_qty
        else:
            # Manual Correction accepts signed +/- integer
            delta = parsed_qty

        with self.db.session_scope() as session:
            product = session.get(Product, product_id)
            if product is None:
                raise StockAdjustmentError(f"Product ID {product_id} not found.")

            prev_stock = product.quantity
            new_stock = prev_stock + delta
            if new_stock < 0:
                raise StockAdjustmentError(
                    f"Cannot deduct {abs(delta)} from '{product.name}'. "
                    f"Current stock is {prev_stock}; stock cannot become negative."
                )

            product.quantity = new_stock
            adj = StockAdjustment(
                product_id=product.id,
                adjustment_type=clean_type,
                previous_stock=prev_stock,
                adjustment_qty=delta,
                new_stock=new_stock,
                reason=clean_reason,
                created_at=datetime.now(),
            )
            session.add(adj)
            session.flush()
            session.refresh(adj)
            _ = adj.product
            return adj

    def list_adjustments(
        self,
        *,
        search_query: str = "",
        adjustment_type: Optional[str] = None,
        start_date: Optional[date] = None,
        end_date: Optional[date] = None,
    ) -> list[StockAdjustment]:
        query_text = (search_query or "").strip()
        with self.db.session_scope() as session:
            stmt = (
                select(StockAdjustment)
                .join(Product, StockAdjustment.product_id == Product.id)
                .options(joinedload(StockAdjustment.product))
                .order_by(desc(StockAdjustment.created_at), desc(StockAdjustment.id))
            )
            if adjustment_type and adjustment_type != "All Types":
                stmt = stmt.where(StockAdjustment.adjustment_type == adjustment_type)
            if start_date is not None:
                stmt = stmt.where(
                    StockAdjustment.created_at >= datetime.combine(start_date, time.min)
                )
            if end_date is not None:
                stmt = stmt.where(
                    StockAdjustment.created_at <= datetime.combine(end_date, time.max)
                )
            if query_text:
                pattern = f"%{query_text}%"
                stmt = stmt.where(
                    or_(
                        Product.name.ilike(pattern),
                        Product.product_code.ilike(pattern),
                        StockAdjustment.reason.ilike(pattern),
                    )
                )
            return list(session.scalars(stmt).all())
