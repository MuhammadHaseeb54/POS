"""Category business logic and database operations."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Optional

from sqlalchemy import func, select, update

from database.connection import DatabaseManager
from database.models import Category, Product
from utils.validators import ValidationError, optional_clean_str, require_non_empty


class CategoryError(ValidationError):
    """Raised when a category operation violates business rules."""


@dataclass(frozen=True)
class CategorySummary:
    """Category record enriched with current product count."""

    id: int
    name: str
    description: str | None
    product_count: int


class CategoryService:
    """Service layer for managing product categories."""

    def __init__(self, db: DatabaseManager) -> None:
        self.db = db

    def list_categories(self) -> list[CategorySummary]:
        """Return all categories ordered alphabetically with product counts."""
        with self.db.session_scope() as session:
            stmt = (
                select(
                    Category.id,
                    Category.name,
                    Category.description,
                    func.count(Product.id).label("product_count"),
                )
                .outerjoin(Product, Product.category_id == Category.id)
                .group_by(Category.id)
                .order_by(func.lower(Category.name))
            )
            rows = session.execute(stmt).all()
            return [
                CategorySummary(
                    id=row.id,
                    name=row.name,
                    description=row.description,
                    product_count=int(row.product_count or 0),
                )
                for row in rows
            ]

    def get_category(self, category_id: int) -> Category:
        """Fetch a single category by ID or raise CategoryError."""
        with self.db.session_scope() as session:
            category = session.get(Category, category_id)
            if category is None:
                raise CategoryError(f"Category with ID {category_id} not found.")
            return category

    def create_category(
        self, name: str, description: str | None = None
    ) -> Category:
        """Create a new category while preventing case-insensitive duplicates."""
        try:
            clean_name = require_non_empty(name, "Category Name")
        except ValidationError as exc:
            raise CategoryError(str(exc)) from exc
        clean_desc = optional_clean_str(description)

        with self.db.session_scope() as session:
            duplicate = session.scalar(
                select(Category).where(func.lower(Category.name) == clean_name.lower())
            )
            if duplicate is not None:
                raise CategoryError(
                    f"Category '{clean_name}' already exists."
                )

            category = Category(name=clean_name, description=clean_desc)
            session.add(category)
            session.flush()
            session.refresh(category)
            return category

    def update_category(
        self, category_id: int, name: str, description: str | None = None
    ) -> Category:
        """Update an existing category's name and description."""
        try:
            clean_name = require_non_empty(name, "Category Name")
        except ValidationError as exc:
            raise CategoryError(str(exc)) from exc
        clean_desc = optional_clean_str(description)

        with self.db.session_scope() as session:
            category = session.get(Category, category_id)
            if category is None:
                raise CategoryError(f"Category with ID {category_id} not found.")

            duplicate = session.scalar(
                select(Category).where(
                    func.lower(Category.name) == clean_name.lower(),
                    Category.id != category_id,
                )
            )
            if duplicate is not None:
                raise CategoryError(
                    f"Another category named '{clean_name}' already exists."
                )

            category.name = clean_name
            category.description = clean_desc
            session.flush()
            session.refresh(category)
            return category

    def delete_category(
        self, category_id: int, reassign_to_id: Optional[int] = None
    ) -> None:
        """Delete a category, requiring reassignment if products currently use it."""
        with self.db.session_scope() as session:
            category = session.get(Category, category_id)
            if category is None:
                raise CategoryError(f"Category with ID {category_id} not found.")

            in_use_count = (
                session.scalar(
                    select(func.count(Product.id)).where(
                        Product.category_id == category_id
                    )
                )
                or 0
            )

            if in_use_count > 0:
                if reassign_to_id is None:
                    raise CategoryError(
                        f"Cannot delete '{category.name}' because {in_use_count} "
                        "product(s) belong to it. Reassign those products first."
                    )
                if reassign_to_id == category_id:
                    raise CategoryError(
                        "Cannot reassign products to the category being deleted."
                    )
                target_category = session.get(Category, reassign_to_id)
                if target_category is None:
                    raise CategoryError("Selected target category does not exist.")

                session.execute(
                    update(Product)
                    .where(Product.category_id == category_id)
                    .values(category_id=reassign_to_id)
                )

            session.delete(category)
