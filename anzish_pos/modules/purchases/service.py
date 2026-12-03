"""Supplier purchase invoices, atomic stock intake, PDF export, and purchase returns."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, time
from pathlib import Path
from typing import Callable, Optional

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.units import mm
from reportlab.pdfgen import canvas as pdf_canvas
from sqlalchemy import desc, func, or_, select
from sqlalchemy.orm import Session, joinedload

from config.settings import (
    BUSINESS,
    EXPORTS_DIR,
    PAYMENT_METHODS,
    PURCHASE_INVOICE_PREFIX,
    PURCHASE_RETURN_PREFIX,
    ensure_directories,
)
from database.connection import DatabaseManager
from database.models import (
    Product,
    Purchase,
    PurchaseItem,
    PurchaseReturn,
    PurchaseReturnItem,
    Supplier,
)
from utils.money import MoneyInput, MoneyValidationError, format_pkr, paisa_to_pkr, pkr_to_paisa
from utils.validators import (
    ValidationError,
    optional_clean_str,
    parse_non_negative_int,
    parse_optional_date,
    require_non_empty,
)


class PurchaseError(ValidationError):
    """Raised when purchase or purchase return validation fails."""


@dataclass
class PurchaseLineInput:
    """Single product line on a supplier purchase invoice."""

    product_id: int
    quantity: int | str
    unit_cost: MoneyInput


@dataclass
class PurchaseReturnLineInput:
    """Single product line returned to a supplier."""

    purchase_item_id: int
    quantity: int | str


@dataclass(frozen=True)
class ReturnablePurchaseItem:
    """Purchased line item enriched with previously returned and remaining returnable qty."""

    purchase_item: PurchaseItem
    purchased_qty: int
    already_returned_qty: int
    remaining_returnable_qty: int


class PurchaseService:
    """Transactional service for supplier purchases, PDF invoices, and returns."""

    def __init__(self, db: DatabaseManager) -> None:
        self.db = db
        self._processed_tokens: set[str] = set()

    def _generate_invoice_number(self, session: Session, now: datetime) -> str:
        prefix = f"{PURCHASE_INVOICE_PREFIX}-{now.strftime('%Y%m%d')}-"
        count = (
            session.scalar(
                select(func.count(Purchase.id)).where(
                    Purchase.invoice_number.like(f"{prefix}%")
                )
            )
            or 0
        )
        seq = count + 1
        while True:
            candidate = f"{prefix}{seq:04d}"
            if (
                session.scalar(
                    select(Purchase.id).where(Purchase.invoice_number == candidate)
                )
                is None
            ):
                return candidate
            seq += 1

    def _generate_return_number(self, session: Session, now: datetime) -> str:
        prefix = f"{PURCHASE_RETURN_PREFIX}-{now.strftime('%Y%m%d')}-"
        count = (
            session.scalar(
                select(func.count(PurchaseReturn.id)).where(
                    PurchaseReturn.return_number.like(f"{prefix}%")
                )
            )
            or 0
        )
        seq = count + 1
        while True:
            candidate = f"{prefix}{seq:04d}"
            if (
                session.scalar(
                    select(PurchaseReturn.id).where(
                        PurchaseReturn.return_number == candidate
                    )
                )
                is None
            ):
                return candidate
            seq += 1

    def create_purchase(
        self,
        *,
        supplier_id: int,
        items: list[PurchaseLineInput],
        paid_amount: MoneyInput = 0,
        payment_method: str = "Cash",
        purchase_date: date | datetime | str | None = None,
        invoice_number: str | None = None,
        notes: str | None = None,
        update_product_cost: bool = True,
        submission_token: str | None = None,
        _before_commit_hook: Optional[Callable[[Session, Purchase], None]] = None,
    ) -> Purchase:
        """
        Create a purchase invoice and atomically increase stock & purchase prices.
        Rolls back everything on error and blocks duplicate submissions via token.
        """
        if submission_token and submission_token in self._processed_tokens:
            raise PurchaseError(
                "This purchase invoice has already been submitted. Duplicate stock addition prevented."
            )

        if not items:
            raise PurchaseError("Add at least one product to the purchase invoice.")

        clean_method = (payment_method or "Cash").strip()
        if clean_method not in PAYMENT_METHODS:
            raise PurchaseError(f"Invalid payment method '{payment_method}'.")

        if isinstance(purchase_date, datetime):
            pur_dt = purchase_date
        else:
            try:
                parsed_d = parse_optional_date(purchase_date, "Purchase Date")
            except ValidationError as exc:
                raise PurchaseError(str(exc)) from exc
            pur_dt = (
                datetime.combine(parsed_d, datetime.now().time())
                if parsed_d
                else datetime.now()
            )

        try:
            paid_paisa = pkr_to_paisa(paid_amount, allow_zero=True)
        except MoneyValidationError as exc:
            raise PurchaseError(f"Paid Amount: {exc}") from exc

        normalized_lines: list[tuple[int, int, int]] = []
        for line in items:
            try:
                qty = parse_non_negative_int(line.quantity, "Quantity", allow_zero=False)
                cost_paisa = pkr_to_paisa(line.unit_cost, allow_zero=True)
            except (ValidationError, MoneyValidationError) as exc:
                raise PurchaseError(str(exc)) from exc
            normalized_lines.append((line.product_id, qty, cost_paisa))

        custom_inv = optional_clean_str(invoice_number)
        clean_notes = optional_clean_str(notes)

        with self.db.session_scope() as session:
            supplier = session.get(Supplier, supplier_id)
            if supplier is None:
                raise PurchaseError("Selected supplier does not exist.")

            if custom_inv:
                if (
                    session.scalar(
                        select(Purchase.id).where(Purchase.invoice_number == custom_inv)
                    )
                    is not None
                ):
                    raise PurchaseError(
                        f"Purchase invoice number '{custom_inv}' already exists."
                    )
                inv_num = custom_inv
            else:
                inv_num = self._generate_invoice_number(session, pur_dt)

            total_paisa = 0
            resolved_items: list[tuple[Product, int, int, int]] = []

            for product_id, qty, cost_paisa in normalized_lines:
                product = session.get(Product, product_id)
                if product is None:
                    raise PurchaseError(f"Product ID {product_id} not found.")
                subtotal = qty * cost_paisa
                total_paisa += subtotal
                resolved_items.append((product, qty, cost_paisa, subtotal))

            if paid_paisa > total_paisa:
                raise PurchaseError(
                    "Paid amount cannot exceed the total purchase amount."
                )

            remaining_paisa = total_paisa - paid_paisa
            purchase = Purchase(
                invoice_number=inv_num,
                supplier_id=supplier.id,
                purchase_date=pur_dt,
                total_amount_paisa=total_paisa,
                paid_amount_paisa=paid_paisa,
                remaining_balance_paisa=remaining_paisa,
                payment_method=clean_method,
                notes=clean_notes,
                created_at=datetime.now(),
            )
            session.add(purchase)
            session.flush()

            for product, qty, cost_paisa, subtotal in resolved_items:
                product.quantity += qty
                if update_product_cost and cost_paisa > 0:
                    product.purchase_price_paisa = cost_paisa
                session.add(
                    PurchaseItem(
                        purchase_id=purchase.id,
                        product_id=product.id,
                        product_code=product.product_code,
                        product_name=product.name,
                        quantity=qty,
                        unit_cost_paisa=cost_paisa,
                        subtotal_paisa=subtotal,
                    )
                )

            session.flush()

            if _before_commit_hook is not None:
                _before_commit_hook(session, purchase)

            session.refresh(purchase)
            _ = purchase.items
            _ = purchase.supplier

        if submission_token:
            self._processed_tokens.add(submission_token)

        return purchase

    def list_purchases(
        self,
        *,
        search_query: str = "",
        supplier_id: Optional[int] = None,
        start_date: Optional[date] = None,
        end_date: Optional[date] = None,
    ) -> list[Purchase]:
        query_text = (search_query or "").strip()
        with self.db.session_scope() as session:
            stmt = (
                select(Purchase)
                .join(Supplier, Purchase.supplier_id == Supplier.id)
                .options(joinedload(Purchase.supplier), joinedload(Purchase.items))
                .order_by(desc(Purchase.purchase_date), desc(Purchase.id))
            )
            if supplier_id is not None:
                stmt = stmt.where(Purchase.supplier_id == supplier_id)
            if start_date is not None:
                stmt = stmt.where(
                    Purchase.purchase_date >= datetime.combine(start_date, time.min)
                )
            if end_date is not None:
                stmt = stmt.where(
                    Purchase.purchase_date <= datetime.combine(end_date, time.max)
                )
            if query_text:
                pattern = f"%{query_text}%"
                stmt = stmt.where(
                    or_(
                        Purchase.invoice_number.ilike(pattern),
                        Supplier.name.ilike(pattern),
                        Supplier.company_name.ilike(pattern),
                        Purchase.notes.ilike(pattern),
                    )
                )
            return list(session.scalars(stmt).unique().all())

    def get_purchase(self, purchase_id: int) -> Purchase:
        with self.db.session_scope() as session:
            purchase = (
                session.scalars(
                    select(Purchase)
                    .options(
                        joinedload(Purchase.supplier),
                        joinedload(Purchase.items),
                        joinedload(Purchase.returns).joinedload(PurchaseReturn.items),
                    )
                    .where(Purchase.id == purchase_id)
                )
                .unique()
                .first()
            )
            if purchase is None:
                raise PurchaseError(f"Purchase ID {purchase_id} not found.")
            return purchase

    def get_returnable_items(self, purchase_id: int) -> list[ReturnablePurchaseItem]:
        with self.db.session_scope() as session:
            purchase = (
                session.scalars(
                    select(Purchase)
                    .options(joinedload(Purchase.items))
                    .where(Purchase.id == purchase_id)
                )
                .unique()
                .first()
            )
            if purchase is None:
                raise PurchaseError(f"Purchase ID {purchase_id} not found.")

            returned_rows = session.execute(
                select(
                    PurchaseReturnItem.purchase_item_id,
                    func.coalesce(func.sum(PurchaseReturnItem.quantity), 0),
                )
                .join(
                    PurchaseReturn,
                    PurchaseReturnItem.purchase_return_id == PurchaseReturn.id,
                )
                .where(PurchaseReturn.purchase_id == purchase_id)
                .group_by(PurchaseReturnItem.purchase_item_id)
            ).all()
            returned_map = {int(pid): int(qty) for pid, qty in returned_rows}

            result: list[ReturnablePurchaseItem] = []
            for p_item in purchase.items:
                ret_qty = returned_map.get(p_item.id, 0)
                rem_qty = max(0, p_item.quantity - ret_qty)
                result.append(
                    ReturnablePurchaseItem(
                        purchase_item=p_item,
                        purchased_qty=p_item.quantity,
                        already_returned_qty=ret_qty,
                        remaining_returnable_qty=rem_qty,
                    )
                )
            return result

    def create_purchase_return(
        self,
        *,
        purchase_id: int,
        items: list[PurchaseReturnLineInput],
        reason: str,
    ) -> PurchaseReturn:
        """Return purchased items to supplier, decrease stock atomically, and log permanently."""
        try:
            clean_reason = require_non_empty(reason, "Return Reason")
        except ValidationError as exc:
            raise PurchaseError(str(exc)) from exc

        if not items:
            raise PurchaseError("Select at least one product quantity to return.")

        requested_by_item: dict[int, int] = {}
        for line in items:
            try:
                qty = parse_non_negative_int(
                    line.quantity, "Return Quantity", allow_zero=False
                )
            except ValidationError as exc:
                raise PurchaseError(str(exc)) from exc
            requested_by_item[line.purchase_item_id] = (
                requested_by_item.get(line.purchase_item_id, 0) + qty
            )

        now = datetime.now()
        with self.db.session_scope() as session:
            purchase = (
                session.scalars(
                    select(Purchase)
                    .options(joinedload(Purchase.items), joinedload(Purchase.supplier))
                    .where(Purchase.id == purchase_id)
                )
                .unique()
                .first()
            )
            if purchase is None:
                raise PurchaseError(f"Purchase ID {purchase_id} not found.")

            items_by_id = {pi.id: pi for pi in purchase.items}
            returned_rows = session.execute(
                select(
                    PurchaseReturnItem.purchase_item_id,
                    func.coalesce(func.sum(PurchaseReturnItem.quantity), 0),
                )
                .join(
                    PurchaseReturn,
                    PurchaseReturnItem.purchase_return_id == PurchaseReturn.id,
                )
                .where(PurchaseReturn.purchase_id == purchase_id)
                .group_by(PurchaseReturnItem.purchase_item_id)
            ).all()
            already_returned_map = {int(pid): int(q) for pid, q in returned_rows}

            total_return_paisa = 0
            resolved: list[tuple[PurchaseItem, Product, int, int]] = []

            for pur_item_id, req_qty in requested_by_item.items():
                p_item = items_by_id.get(pur_item_id)
                if p_item is None:
                    raise PurchaseError(
                        f"Purchase item ID {pur_item_id} does not belong to invoice {purchase.invoice_number}."
                    )
                already_ret = already_returned_map.get(pur_item_id, 0)
                max_returnable = p_item.quantity - already_ret
                if req_qty > max_returnable:
                    raise PurchaseError(
                        f"Cannot return {req_qty} of '{p_item.product_name}'. "
                        f"Remaining returnable quantity is {max_returnable}."
                    )

                product = session.get(Product, p_item.product_id)
                if product is None:
                    raise PurchaseError(f"Product ID {p_item.product_id} not found.")
                if product.quantity < req_qty:
                    raise PurchaseError(
                        f"Cannot return {req_qty} of '{product.name}' to supplier because "
                        f"only {product.quantity} unit(s) remain in current inventory."
                    )

                subtotal = req_qty * p_item.unit_cost_paisa
                total_return_paisa += subtotal
                resolved.append((p_item, product, req_qty, subtotal))

            ret_number = self._generate_return_number(session, now)
            pr = PurchaseReturn(
                return_number=ret_number,
                purchase_id=purchase.id,
                supplier_id=purchase.supplier_id,
                total_return_paisa=total_return_paisa,
                reason=clean_reason,
                created_at=now,
            )
            session.add(pr)
            session.flush()

            for p_item, product, req_qty, subtotal in resolved:
                product.quantity -= req_qty
                session.add(
                    PurchaseReturnItem(
                        purchase_return_id=pr.id,
                        purchase_item_id=p_item.id,
                        product_id=product.id,
                        product_name=p_item.product_name,
                        quantity=req_qty,
                        unit_cost_paisa=p_item.unit_cost_paisa,
                        subtotal_paisa=subtotal,
                    )
                )

            session.flush()
            session.refresh(pr)
            _ = pr.items
            _ = pr.supplier
            return pr

    def list_purchase_returns(self, supplier_id: Optional[int] = None) -> list[PurchaseReturn]:
        with self.db.session_scope() as session:
            stmt = (
                select(PurchaseReturn)
                .options(
                    joinedload(PurchaseReturn.supplier),
                    joinedload(PurchaseReturn.purchase),
                    joinedload(PurchaseReturn.items),
                )
                .order_by(desc(PurchaseReturn.created_at), desc(PurchaseReturn.id))
            )
            if supplier_id is not None:
                stmt = stmt.where(PurchaseReturn.supplier_id == supplier_id)
            return list(session.scalars(stmt).unique().all())

    def generate_purchase_invoice_pdf(
        self, purchase_id: int, output_path: Path | None = None
    ) -> Path:
        """Render a branded A4 PDF for a supplier purchase invoice."""
        ensure_directories()
        purchase = self.get_purchase(purchase_id)
        target = output_path or (
            EXPORTS_DIR / f"Purchase_{purchase.invoice_number}.pdf"
        )
        target.parent.mkdir(parents=True, exist_ok=True)

        page_w, page_h = A4
        margin = 18 * mm
        c = pdf_canvas.Canvas(str(target), pagesize=A4)

        c.setFillColor(colors.HexColor("#FCE4EC"))
        c.rect(0, page_h - 34 * mm, page_w, 34 * mm, fill=1, stroke=0)

        c.setFillColor(colors.HexColor("#AD1457"))
        c.setFont("Helvetica-Bold", 17)
        c.drawString(margin, page_h - 14 * mm, BUSINESS.receipt_header_name)

        c.setFillColor(colors.HexColor("#2D2A32"))
        c.setFont("Helvetica", 9.5)
        c.drawString(
            margin,
            page_h - 21 * mm,
            f"{BUSINESS.address_line_1} {BUSINESS.address_line_2}",
        )
        c.drawString(margin, page_h - 26 * mm, f"Contact: {BUSINESS.contact}")

        c.setFont("Helvetica-Bold", 12)
        c.drawRightString(
            page_w - margin, page_h - 14 * mm, f"PURCHASE INVOICE: {purchase.invoice_number}"
        )
        c.setFont("Helvetica", 9.5)
        c.drawRightString(
            page_w - margin,
            page_h - 21 * mm,
            f"Date: {purchase.purchase_date.strftime('%Y-%m-%d %I:%M %p')}",
        )
        sup_name = purchase.supplier.name if purchase.supplier else "-"
        c.drawRightString(page_w - margin, page_h - 26 * mm, f"Supplier: {sup_name}")

        y = page_h - 46 * mm
        c.setFillColor(colors.HexColor("#D81B60"))
        c.rect(margin, y - 2 * mm, page_w - 2 * margin, 8 * mm, fill=1, stroke=0)
        c.setFillColor(colors.white)
        c.setFont("Helvetica-Bold", 10)
        c.drawString(margin + 3 * mm, y, "Product")
        c.drawRightString(page_w - margin - 65 * mm, y, "Qty")
        c.drawRightString(page_w - margin - 35 * mm, y, "Unit Cost (PKR)")
        c.drawRightString(page_w - margin - 3 * mm, y, "Subtotal (PKR)")

        y -= 9 * mm
        c.setFillColor(colors.HexColor("#2D2A32"))
        c.setFont("Helvetica", 10)
        for idx, item in enumerate(purchase.items):
            if y < 45 * mm:
                c.showPage()
                y = page_h - 25 * mm
                c.setFont("Helvetica", 10)
            if idx % 2 == 1:
                c.setFillColor(colors.HexColor("#FFF5F8"))
                c.rect(margin, y - 2 * mm, page_w - 2 * margin, 7 * mm, fill=1, stroke=0)
                c.setFillColor(colors.HexColor("#2D2A32"))

            c.drawString(margin + 3 * mm, y, item.product_name[:44])
            c.drawRightString(page_w - margin - 65 * mm, y, str(item.quantity))
            c.drawRightString(
                page_w - margin - 35 * mm,
                y,
                f"{paisa_to_pkr(item.unit_cost_paisa):,.2f}",
            )
            c.drawRightString(
                page_w - margin - 3 * mm,
                y,
                f"{paisa_to_pkr(item.subtotal_paisa):,.2f}",
            )
            y -= 7 * mm

        y -= 8 * mm
        c.setStrokeColor(colors.HexColor("#F8BBD0"))
        c.line(margin, y, page_w - margin, y)
        y -= 9 * mm

        for label, val, bold in (
            ("Total Purchase Amount:", format_pkr(purchase.total_amount_paisa), True),
            ("Paid Amount:", format_pkr(purchase.paid_amount_paisa), False),
            ("Remaining Balance:", format_pkr(purchase.remaining_balance_paisa), True),
            ("Payment Method:", purchase.payment_method, False),
        ):
            c.setFont("Helvetica-Bold" if bold else "Helvetica", 10.5)
            c.drawString(page_w - margin - 85 * mm, y, label)
            c.drawRightString(page_w - margin - 3 * mm, y, val)
            y -= 7 * mm

        if purchase.notes:
            y -= 4 * mm
            c.setFont("Helvetica", 9.5)
            c.drawString(margin, y, f"Notes: {purchase.notes}")

        c.showPage()
        c.save()
        return target
