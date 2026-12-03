"""Supplier directory, purchase totals, and payable balance service."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

from sqlalchemy import desc, func, or_, select
from sqlalchemy.orm import Session, joinedload

from config.settings import SUPPLIER_CODE_PREFIX
from database.connection import DatabaseManager
from database.models import Purchase, Supplier
from utils.validators import ValidationError, optional_clean_str, require_non_empty


class SupplierError(ValidationError):
    """Raised when a supplier operation violates business rules."""


@dataclass
class SupplierInput:
    """Validated payload for creating or updating a supplier."""

    name: str
    company_name: str | None = None
    phone: str | None = None
    address: str | None = None
    email: str | None = None
    notes: str | None = None


@dataclass(frozen=True)
class SupplierSummary:
    """Supplier record enriched with purchase counts, totals, and outstanding balance."""

    id: int
    supplier_code: str
    name: str
    company_name: str | None
    phone: str | None
    address: str | None
    email: str | None
    notes: str | None
    date_added: datetime
    purchase_count: int
    total_purchases_paisa: int
    total_paid_paisa: int
    outstanding_balance_paisa: int


@dataclass(frozen=True)
class SupplierDetails:
    """Full supplier profile with purchase invoices."""

    summary: SupplierSummary
    purchases: list[Purchase]


class SupplierService:
    """Service layer for managing suppliers and tracking payables."""

    def __init__(self, db: DatabaseManager) -> None:
        self.db = db

    def _generate_code(self, session: Session) -> str:
        seq = (session.scalar(select(func.max(Supplier.id))) or 0) + 1
        while True:
            candidate = f"{SUPPLIER_CODE_PREFIX}-{seq:04d}"
            if (
                session.scalar(
                    select(Supplier.id).where(Supplier.supplier_code == candidate)
                )
                is None
            ):
                return candidate
            seq += 1

    def create_supplier(self, data: SupplierInput) -> Supplier:
        try:
            name = require_non_empty(data.name, "Supplier Name")
        except ValidationError as exc:
            raise SupplierError(str(exc)) from exc

        company = optional_clean_str(data.company_name)
        phone = optional_clean_str(data.phone)
        address = optional_clean_str(data.address)
        email = optional_clean_str(data.email)
        notes = optional_clean_str(data.notes)

        with self.db.session_scope() as session:
            code = self._generate_code(session)
            supplier = Supplier(
                supplier_code=code,
                name=name,
                company_name=company,
                phone=phone,
                address=address,
                email=email,
                notes=notes,
            )
            session.add(supplier)
            session.flush()
            session.refresh(supplier)
            return supplier

    def update_supplier(self, supplier_id: int, data: SupplierInput) -> Supplier:
        try:
            name = require_non_empty(data.name, "Supplier Name")
        except ValidationError as exc:
            raise SupplierError(str(exc)) from exc

        with self.db.session_scope() as session:
            supplier = session.get(Supplier, supplier_id)
            if supplier is None:
                raise SupplierError(f"Supplier ID {supplier_id} not found.")

            supplier.name = name
            supplier.company_name = optional_clean_str(data.company_name)
            supplier.phone = optional_clean_str(data.phone)
            supplier.address = optional_clean_str(data.address)
            supplier.email = optional_clean_str(data.email)
            supplier.notes = optional_clean_str(data.notes)
            session.flush()
            session.refresh(supplier)
            return supplier

    def delete_supplier(self, supplier_id: int) -> None:
        with self.db.session_scope() as session:
            supplier = session.get(Supplier, supplier_id)
            if supplier is None:
                raise SupplierError(f"Supplier ID {supplier_id} not found.")

            pur_count = (
                session.scalar(
                    select(func.count(Purchase.id)).where(
                        Purchase.supplier_id == supplier_id
                    )
                )
                or 0
            )
            if pur_count > 0:
                raise SupplierError(
                    f"Cannot delete '{supplier.name}' because {pur_count} purchase invoice(s) exist for this supplier."
                )

            session.delete(supplier)

    def list_suppliers(self, search_query: str = "") -> list[SupplierSummary]:
        query_text = (search_query or "").strip()
        with self.db.session_scope() as session:
            stmt = (
                select(
                    Supplier,
                    func.count(Purchase.id).label("purchase_count"),
                    func.coalesce(func.sum(Purchase.total_amount_paisa), 0).label("total_pur"),
                    func.coalesce(func.sum(Purchase.paid_amount_paisa), 0).label("total_paid"),
                    func.coalesce(func.sum(Purchase.remaining_balance_paisa), 0).label("outstanding"),
                )
                .outerjoin(Purchase, Purchase.supplier_id == Supplier.id)
                .group_by(Supplier.id)
                .order_by(func.lower(Supplier.name))
            )
            if query_text:
                pattern = f"%{query_text}%"
                stmt = stmt.where(
                    or_(
                        Supplier.name.ilike(pattern),
                        Supplier.company_name.ilike(pattern),
                        Supplier.phone.ilike(pattern),
                        Supplier.supplier_code.ilike(pattern),
                        Supplier.email.ilike(pattern),
                    )
                )

            rows = session.execute(stmt).all()
            return [
                SupplierSummary(
                    id=sup.id,
                    supplier_code=sup.supplier_code,
                    name=sup.name,
                    company_name=sup.company_name,
                    phone=sup.phone,
                    address=sup.address,
                    email=sup.email,
                    notes=sup.notes,
                    date_added=sup.date_added,
                    purchase_count=int(cnt or 0),
                    total_purchases_paisa=int(tot or 0),
                    total_paid_paisa=int(paid or 0),
                    outstanding_balance_paisa=int(out or 0),
                )
                for sup, cnt, tot, paid, out in rows
            ]

    def get_supplier_details(self, supplier_id: int) -> SupplierDetails:
        with self.db.session_scope() as session:
            sup = session.get(Supplier, supplier_id)
            if sup is None:
                raise SupplierError(f"Supplier ID {supplier_id} not found.")

            purchases = list(
                session.scalars(
                    select(Purchase)
                    .options(joinedload(Purchase.items))
                    .where(Purchase.supplier_id == supplier_id)
                    .order_by(desc(Purchase.purchase_date), desc(Purchase.id))
                )
                .unique()
                .all()
            )
            total_pur = sum(p.total_amount_paisa for p in purchases)
            total_paid = sum(p.paid_amount_paisa for p in purchases)
            outstanding = sum(p.remaining_balance_paisa for p in purchases)

            summary = SupplierSummary(
                id=sup.id,
                supplier_code=sup.supplier_code,
                name=sup.name,
                company_name=sup.company_name,
                phone=sup.phone,
                address=sup.address,
                email=sup.email,
                notes=sup.notes,
                date_added=sup.date_added,
                purchase_count=len(purchases),
                total_purchases_paisa=total_pur,
                total_paid_paisa=total_paid,
                outstanding_balance_paisa=outstanding,
            )
            return SupplierDetails(summary=summary, purchases=purchases)
