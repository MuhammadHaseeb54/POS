"""Customer management, purchase history, and outstanding balance service."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Optional

from sqlalchemy import desc, func, or_, select
from sqlalchemy.orm import Session, joinedload

from config.settings import CUSTOMER_CODE_PREFIX
from database.connection import DatabaseManager
from database.models import Customer, Sale
from utils.validators import ValidationError, optional_clean_str, require_non_empty


class CustomerError(ValidationError):
    """Raised when a customer operation violates business rules."""


@dataclass
class CustomerInput:
    """Validated payload for creating or updating a customer."""

    name: str
    phone: str | None = None
    address: str | None = None
    notes: str | None = None


@dataclass(frozen=True)
class CustomerSummary:
    """Customer row enriched with bill count, total purchased, and balance due."""

    id: int
    customer_code: str
    name: str
    phone: str | None
    address: str | None
    notes: str | None
    is_walk_in: bool
    date_added: datetime
    bill_count: int
    total_purchased_paisa: int
    outstanding_balance_paisa: int


@dataclass(frozen=True)
class CustomerProfile:
    """Full customer profile including previous bills."""

    summary: CustomerSummary
    sales: list[Sale]


class CustomerService:
    """Service layer for customer directory and purchase history."""

    def __init__(self, db: DatabaseManager) -> None:
        self.db = db

    def _generate_code(self, session: Session) -> str:
        seq = (session.scalar(select(func.max(Customer.id))) or 0) + 1
        while True:
            candidate = f"{CUSTOMER_CODE_PREFIX}-{seq:04d}"
            if (
                session.scalar(
                    select(Customer.id).where(Customer.customer_code == candidate)
                )
                is None
            ):
                return candidate
            seq += 1

    def get_walk_in_customer(self) -> Customer | None:
        with self.db.session_scope() as session:
            return session.scalar(
                select(Customer).where(Customer.is_walk_in.is_(True))
            )

    def create_customer(self, data: CustomerInput) -> Customer:
        try:
            name = require_non_empty(data.name, "Customer Name")
        except ValidationError as exc:
            raise CustomerError(str(exc)) from exc

        phone = optional_clean_str(data.phone)
        address = optional_clean_str(data.address)
        notes = optional_clean_str(data.notes)

        with self.db.session_scope() as session:
            if phone:
                dup = session.scalar(select(Customer).where(Customer.phone == phone))
                if dup is not None:
                    raise CustomerError(
                        f"Phone number '{phone}' is already registered to '{dup.name}'."
                    )
            code = self._generate_code(session)
            customer = Customer(
                customer_code=code,
                name=name,
                phone=phone,
                address=address,
                notes=notes,
                is_walk_in=False,
            )
            session.add(customer)
            session.flush()
            session.refresh(customer)
            return customer

    def update_customer(self, customer_id: int, data: CustomerInput) -> Customer:
        try:
            name = require_non_empty(data.name, "Customer Name")
        except ValidationError as exc:
            raise CustomerError(str(exc)) from exc

        phone = optional_clean_str(data.phone)
        address = optional_clean_str(data.address)
        notes = optional_clean_str(data.notes)

        with self.db.session_scope() as session:
            customer = session.get(Customer, customer_id)
            if customer is None:
                raise CustomerError(f"Customer ID {customer_id} not found.")
            if customer.is_walk_in and name != "Walk-in Customer":
                raise CustomerError("Default 'Walk-in Customer' name cannot be renamed.")

            if phone:
                dup = session.scalar(
                    select(Customer).where(
                        Customer.phone == phone, Customer.id != customer_id
                    )
                )
                if dup is not None:
                    raise CustomerError(
                        f"Phone number '{phone}' is already registered to '{dup.name}'."
                    )

            customer.name = name
            customer.phone = phone
            customer.address = address
            customer.notes = notes
            session.flush()
            session.refresh(customer)
            return customer

    def delete_customer(self, customer_id: int) -> None:
        with self.db.session_scope() as session:
            customer = session.get(Customer, customer_id)
            if customer is None:
                raise CustomerError(f"Customer ID {customer_id} not found.")
            if customer.is_walk_in:
                raise CustomerError("The default 'Walk-in Customer' cannot be deleted.")

            sales_count = (
                session.scalar(
                    select(func.count(Sale.id)).where(Sale.customer_id == customer_id)
                )
                or 0
            )
            if sales_count > 0:
                raise CustomerError(
                    f"Cannot delete '{customer.name}' because {sales_count} bill(s) are linked to this customer."
                )

            session.delete(customer)

    def list_customers(self, search_query: str = "") -> list[CustomerSummary]:
        query_text = (search_query or "").strip()
        with self.db.session_scope() as session:
            stmt = (
                select(
                    Customer,
                    func.count(Sale.id).label("bill_count"),
                    func.coalesce(func.sum(Sale.grand_total_paisa), 0).label("total_purchased"),
                    func.coalesce(func.sum(Sale.balance_due_paisa), 0).label("outstanding"),
                )
                .outerjoin(Sale, Sale.customer_id == Customer.id)
                .group_by(Customer.id)
                .order_by(desc(Customer.is_walk_in), func.lower(Customer.name))
            )
            if query_text:
                pattern = f"%{query_text}%"
                stmt = stmt.where(
                    or_(
                        Customer.name.ilike(pattern),
                        Customer.phone.ilike(pattern),
                        Customer.customer_code.ilike(pattern),
                        Customer.address.ilike(pattern),
                    )
                )

            rows = session.execute(stmt).all()
            return [
                CustomerSummary(
                    id=cust.id,
                    customer_code=cust.customer_code,
                    name=cust.name,
                    phone=cust.phone,
                    address=cust.address,
                    notes=cust.notes,
                    is_walk_in=cust.is_walk_in,
                    date_added=cust.date_added,
                    bill_count=int(bill_count or 0),
                    total_purchased_paisa=int(total_purchased or 0),
                    outstanding_balance_paisa=int(outstanding or 0),
                )
                for cust, bill_count, total_purchased, outstanding in rows
            ]

    def get_customer_profile(self, customer_id: int) -> CustomerProfile:
        with self.db.session_scope() as session:
            cust = session.get(Customer, customer_id)
            if cust is None:
                raise CustomerError(f"Customer ID {customer_id} not found.")

            sales = list(
                session.scalars(
                    select(Sale)
                    .options(joinedload(Sale.items))
                    .where(Sale.customer_id == customer_id)
                    .order_by(desc(Sale.created_at), desc(Sale.id))
                )
                .unique()
                .all()
            )
            total_purchased = sum(s.grand_total_paisa for s in sales)
            outstanding = sum(s.balance_due_paisa for s in sales)

            summary = CustomerSummary(
                id=cust.id,
                customer_code=cust.customer_code,
                name=cust.name,
                phone=cust.phone,
                address=cust.address,
                notes=cust.notes,
                is_walk_in=cust.is_walk_in,
                date_added=cust.date_added,
                bill_count=len(sales),
                total_purchased_paisa=total_purchased,
                outstanding_balance_paisa=outstanding,
            )
            return CustomerProfile(summary=summary, sales=sales)
