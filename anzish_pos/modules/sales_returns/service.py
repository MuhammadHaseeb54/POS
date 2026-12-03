"""Customer sales returns, partial refunds, and stock restoration service."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Optional

from sqlalchemy import desc, func, select
from sqlalchemy.orm import Session, joinedload

from config.settings import PAYMENT_METHODS, RETURN_CONDITIONS, SALES_RETURN_PREFIX
from database.connection import DatabaseManager
from database.models import Product, Sale, SaleItem, SalesReturn, SalesReturnItem
from utils.validators import ValidationError, parse_non_negative_int, require_non_empty


class SalesReturnError(ValidationError):
    """Raised when a sales return violates quantity, policy, or integrity rules."""


@dataclass
class SalesReturnLineInput:
    """Single item return specification."""

    sale_item_id: int
    quantity: int | str
    condition: str = "Good"


@dataclass(frozen=True)
class ReturnableSaleItem:
    """Original sale line item enriched with returned & remaining returnable quantities."""

    sale_item: SaleItem
    sold_qty: int
    already_returned_qty: int
    remaining_returnable_qty: int
    effective_unit_refund_paisa: int


class SalesReturnService:
    """Transactional service for partial/full customer sales returns."""

    def __init__(self, db: DatabaseManager) -> None:
        self.db = db

    def _generate_return_number(self, session: Session, now: datetime) -> str:
        prefix = f"{SALES_RETURN_PREFIX}-{now.strftime('%Y%m%d')}-"
        count = (
            session.scalar(
                select(func.count(SalesReturn.id)).where(
                    SalesReturn.return_number.like(f"{prefix}%")
                )
            )
            or 0
        )
        seq = count + 1
        while True:
            candidate = f"{prefix}{seq:04d}"
            if (
                session.scalar(
                    select(SalesReturn.id).where(SalesReturn.return_number == candidate)
                )
                is None
            ):
                return candidate
            seq += 1

    @staticmethod
    def _effective_unit_refund(sale: Sale, item: SaleItem) -> int:
        if sale.discount_paisa == 0 or sale.subtotal_paisa <= 0:
            return item.unit_price_paisa
        return (item.unit_price_paisa * sale.grand_total_paisa) // sale.subtotal_paisa

    def find_sale_by_bill_number(self, bill_number: str) -> Sale:
        clean_bill = (bill_number or "").strip()
        if not clean_bill:
            raise SalesReturnError("Please enter a bill number.")
        with self.db.session_scope() as session:
            sale = (
                session.scalars(
                    select(Sale)
                    .options(
                        joinedload(Sale.items),
                        joinedload(Sale.customer),
                        joinedload(Sale.returns).joinedload(SalesReturn.items),
                    )
                    .where(func.lower(Sale.bill_number) == clean_bill.lower())
                )
                .unique()
                .first()
            )
            if sale is None:
                raise SalesReturnError(f"No completed sale found with bill '{clean_bill}'.")
            return sale

    def get_returnable_items(self, sale_id: int) -> list[ReturnableSaleItem]:
        with self.db.session_scope() as session:
            sale = (
                session.scalars(
                    select(Sale)
                    .options(joinedload(Sale.items))
                    .where(Sale.id == sale_id)
                )
                .unique()
                .first()
            )
            if sale is None:
                raise SalesReturnError(f"Sale ID {sale_id} not found.")

            ret_rows = session.execute(
                select(
                    SalesReturnItem.sale_item_id,
                    func.coalesce(func.sum(SalesReturnItem.quantity), 0),
                )
                .join(SalesReturn, SalesReturnItem.sales_return_id == SalesReturn.id)
                .where(SalesReturn.sale_id == sale_id)
                .group_by(SalesReturnItem.sale_item_id)
            ).all()
            returned_map = {int(sid): int(qty) for sid, qty in ret_rows}

            result: list[ReturnableSaleItem] = []
            for item in sale.items:
                ret_qty = returned_map.get(item.id, 0)
                rem_qty = max(0, item.quantity - ret_qty)
                result.append(
                    ReturnableSaleItem(
                        sale_item=item,
                        sold_qty=item.quantity,
                        already_returned_qty=ret_qty,
                        remaining_returnable_qty=rem_qty,
                        effective_unit_refund_paisa=self._effective_unit_refund(
                            sale, item
                        ),
                    )
                )
            return result

    def create_sales_return(
        self,
        *,
        sale_id: int,
        items: list[SalesReturnLineInput],
        reason: str,
        refund_method: str = "Cash",
        restore_stock: bool = True,
    ) -> SalesReturn:
        """
        Process a partial or full sales return atomically.
        Keeps original Sale intact, records return separately, and restores stock
        for items in Good condition when restore_stock=True.
        """
        try:
            clean_reason = require_non_empty(reason, "Return Reason")
        except ValidationError as exc:
            raise SalesReturnError(str(exc)) from exc

        if not items:
            raise SalesReturnError("Select at least one product quantity to return.")

        clean_method = (refund_method or "Cash").strip()
        if clean_method not in PAYMENT_METHODS:
            raise SalesReturnError(f"Invalid refund method '{refund_method}'.")

        requested_by_item: dict[int, tuple[int, str]] = {}
        for line in items:
            try:
                qty = parse_non_negative_int(
                    line.quantity, "Return Quantity", allow_zero=False
                )
            except ValidationError as exc:
                raise SalesReturnError(str(exc)) from exc
            cond = (line.condition or "Good").strip()
            if cond not in RETURN_CONDITIONS:
                raise SalesReturnError(
                    f"Invalid return condition '{line.condition}'. "
                    f"Choose from {', '.join(RETURN_CONDITIONS)}."
                )
            prev_qty, _ = requested_by_item.get(line.sale_item_id, (0, cond))
            requested_by_item[line.sale_item_id] = (prev_qty + qty, cond)

        now = datetime.now()
        with self.db.session_scope() as session:
            sale = (
                session.scalars(
                    select(Sale)
                    .options(joinedload(Sale.items), joinedload(Sale.customer))
                    .where(Sale.id == sale_id)
                )
                .unique()
                .first()
            )
            if sale is None:
                raise SalesReturnError(f"Sale ID {sale_id} not found.")

            sale_items_by_id = {si.id: si for si in sale.items}

            ret_rows = session.execute(
                select(
                    SalesReturnItem.sale_item_id,
                    func.coalesce(func.sum(SalesReturnItem.quantity), 0),
                )
                .join(SalesReturn, SalesReturnItem.sales_return_id == SalesReturn.id)
                .where(SalesReturn.sale_id == sale_id)
                .group_by(SalesReturnItem.sale_item_id)
            ).all()
            already_returned = {int(sid): int(q) for sid, q in ret_rows}

            prior_refunded_paisa = (
                session.scalar(
                    select(func.coalesce(func.sum(SalesReturn.total_refund_paisa), 0)).where(
                        SalesReturn.sale_id == sale_id
                    )
                )
                or 0
            )

            total_refund_paisa = 0
            resolved: list[tuple[SaleItem, Product, int, int, int, str, bool]] = []

            for sale_item_id, (req_qty, cond) in requested_by_item.items():
                s_item = sale_items_by_id.get(sale_item_id)
                if s_item is None:
                    raise SalesReturnError(
                        f"Sale item ID {sale_item_id} does not belong to bill {sale.bill_number}."
                    )
                prev_ret = already_returned.get(sale_item_id, 0)
                max_ret = s_item.quantity - prev_ret
                if req_qty > max_ret:
                    raise SalesReturnError(
                        f"Cannot return {req_qty} of '{s_item.product_name}'. "
                        f"Remaining returnable quantity is {max_ret}."
                    )

                product = session.get(Product, s_item.product_id)
                if product is None:
                    raise SalesReturnError(f"Product ID {s_item.product_id} not found.")

                unit_refund = self._effective_unit_refund(sale, s_item)
                sub_refund = unit_refund * req_qty
                total_refund_paisa += sub_refund
                should_restore = bool(restore_stock and cond == "Good")
                resolved.append(
                    (
                        s_item,
                        product,
                        req_qty,
                        unit_refund,
                        sub_refund,
                        cond,
                        should_restore,
                    )
                )

            # Cap total cumulative refund at original grand total (guards integer rounding edge cases)
            remaining_refundable_paisa = max(
                0, sale.grand_total_paisa - int(prior_refunded_paisa)
            )
            if total_refund_paisa > remaining_refundable_paisa:
                total_refund_paisa = remaining_refundable_paisa

            ret_number = self._generate_return_number(session, now)
            sales_return = SalesReturn(
                return_number=ret_number,
                sale_id=sale.id,
                customer_id=sale.customer_id,
                total_refund_paisa=total_refund_paisa,
                refund_method=clean_method,
                reason=clean_reason,
                restore_stock=restore_stock,
                created_at=now,
            )
            session.add(sales_return)
            session.flush()

            for (
                s_item,
                product,
                req_qty,
                unit_refund,
                sub_refund,
                cond,
                should_restore,
            ) in resolved:
                if should_restore:
                    product.quantity += req_qty
                session.add(
                    SalesReturnItem(
                        sales_return_id=sales_return.id,
                        sale_item_id=s_item.id,
                        product_id=product.id,
                        product_name=s_item.product_name,
                        quantity=req_qty,
                        unit_price_paisa=unit_refund,
                        cost_price_paisa=s_item.cost_price_paisa,
                        refund_subtotal_paisa=sub_refund,
                        condition=cond,
                        restored_to_stock=should_restore,
                    )
                )

            # Update sale status based on total returned vs sold across all items
            total_sold_units = sum(si.quantity for si in sale.items)
            total_returned_now = sum(already_returned.values()) + sum(
                q for q, _ in requested_by_item.values()
            )
            sale.status = (
                "Returned"
                if total_returned_now >= total_sold_units
                else "Partially Returned"
            )

            session.flush()
            session.refresh(sales_return)
            _ = sales_return.items
            _ = sales_return.sale
            return sales_return

    def list_sales_returns(self, search_query: str = "") -> list[SalesReturn]:
        query_text = (search_query or "").strip()
        with self.db.session_scope() as session:
            stmt = (
                select(SalesReturn)
                .join(Sale, SalesReturn.sale_id == Sale.id)
                .options(
                    joinedload(SalesReturn.sale),
                    joinedload(SalesReturn.customer),
                    joinedload(SalesReturn.items),
                )
                .order_by(desc(SalesReturn.created_at), desc(SalesReturn.id))
            )
            if query_text:
                pattern = f"%{query_text}%"
                stmt = stmt.where(
                    SalesReturn.return_number.ilike(pattern)
                    | Sale.bill_number.ilike(pattern)
                    | SalesReturn.reason.ilike(pattern)
                )
            return list(session.scalars(stmt).unique().all())
