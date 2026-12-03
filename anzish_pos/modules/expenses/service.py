"""Operating expense CRUD, search, date/category filtering, and totals."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from typing import Optional

from sqlalchemy import desc, or_, select

from config.settings import EXPENSE_CATEGORIES, PAYMENT_METHODS
from database.connection import DatabaseManager
from database.models import Expense
from utils.money import MoneyInput, MoneyValidationError, pkr_to_paisa
from utils.validators import (
    ValidationError,
    optional_clean_str,
    parse_optional_date,
    require_non_empty,
)


class ExpenseError(ValidationError):
    """Raised when an expense input or operation is invalid."""


@dataclass
class ExpenseInput:
    """Validated input payload for creating or editing a shop expense."""

    title: str
    category: str
    amount: MoneyInput
    expense_date: date | str | None = None
    payment_method: str = "Cash"
    description: str | None = None


class ExpenseService:
    """Service layer for recording and querying shop operating expenses."""

    def __init__(self, db: DatabaseManager) -> None:
        self.db = db

    def _validate(self, data: ExpenseInput) -> dict:
        try:
            title = require_non_empty(data.title, "Expense Title")
            parsed_date = parse_optional_date(data.expense_date, "Expense Date")
        except ValidationError as exc:
            raise ExpenseError(str(exc)) from exc

        if parsed_date is None:
            parsed_date = date.today()

        category = (data.category or "").strip()
        if category not in EXPENSE_CATEGORIES:
            raise ExpenseError(
                f"Invalid expense category '{data.category}'. "
                f"Choose from {', '.join(EXPENSE_CATEGORIES)}."
            )

        payment_method = (data.payment_method or "Cash").strip()
        if payment_method not in PAYMENT_METHODS:
            raise ExpenseError(
                f"Invalid payment method '{data.payment_method}'."
            )

        try:
            amount_paisa = pkr_to_paisa(data.amount, allow_zero=False)
        except MoneyValidationError as exc:
            raise ExpenseError(f"Expense Amount: {exc}") from exc

        return {
            "title": title,
            "category": category,
            "amount_paisa": amount_paisa,
            "expense_date": parsed_date,
            "payment_method": payment_method,
            "description": optional_clean_str(data.description),
        }

    def create_expense(self, data: ExpenseInput) -> Expense:
        cleaned = self._validate(data)
        with self.db.session_scope() as session:
            expense = Expense(**cleaned)
            session.add(expense)
            session.flush()
            session.refresh(expense)
            return expense

    def update_expense(self, expense_id: int, data: ExpenseInput) -> Expense:
        cleaned = self._validate(data)
        with self.db.session_scope() as session:
            expense = session.get(Expense, expense_id)
            if expense is None:
                raise ExpenseError(f"Expense ID {expense_id} not found.")
            for k, v in cleaned.items():
                setattr(expense, k, v)
            session.flush()
            session.refresh(expense)
            return expense

    def delete_expense(self, expense_id: int) -> None:
        with self.db.session_scope() as session:
            expense = session.get(Expense, expense_id)
            if expense is None:
                raise ExpenseError(f"Expense ID {expense_id} not found.")
            session.delete(expense)

    def get_expense(self, expense_id: int) -> Expense:
        with self.db.session_scope() as session:
            expense = session.get(Expense, expense_id)
            if expense is None:
                raise ExpenseError(f"Expense ID {expense_id} not found.")
            return expense

    def list_expenses(
        self,
        *,
        search_query: str = "",
        category: Optional[str] = None,
        start_date: Optional[date] = None,
        end_date: Optional[date] = None,
    ) -> list[Expense]:
        query_text = (search_query or "").strip()
        with self.db.session_scope() as session:
            stmt = select(Expense).order_by(
                desc(Expense.expense_date), desc(Expense.id)
            )
            if category and category != "All Categories":
                stmt = stmt.where(Expense.category == category)
            if start_date is not None:
                stmt = stmt.where(Expense.expense_date >= start_date)
            if end_date is not None:
                stmt = stmt.where(Expense.expense_date <= end_date)
            if query_text:
                pattern = f"%{query_text}%"
                stmt = stmt.where(
                    or_(
                        Expense.title.ilike(pattern),
                        Expense.description.ilike(pattern),
                        Expense.category.ilike(pattern),
                    )
                )
            return list(session.scalars(stmt).all())
