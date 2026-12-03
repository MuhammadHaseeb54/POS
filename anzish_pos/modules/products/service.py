"""Product catalog business logic and database operations."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from typing import Optional

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session, joinedload

from config.settings import LOW_STOCK_THRESHOLD, PRODUCT_CODE_PREFIX
from database.connection import DatabaseManager
from database.models import Category, Product, SaleItem
from utils.money import MoneyInput, MoneyValidationError, pkr_to_paisa
from utils.validators import (
    ValidationError,
    optional_clean_str,
    parse_non_negative_int,
    parse_optional_date,
    require_non_empty,
)


class ProductError(ValidationError):
    """Raised when a product operation violates validation or integrity rules."""


@dataclass
class ProductInput:
    """Validated input payload for creating or updating a product."""

    name: str
    category_id: int
    sale_price: MoneyInput
    purchase_price: MoneyInput = 0
    quantity: int | str = 0
    min_stock_level: int | str = LOW_STOCK_THRESHOLD
    brand: str | None = None
    barcode: str | None = None
    qr_code: str | None = None
    expiry_date: date | str | None = None
    description: str | None = None


class ProductService:
    """Service layer for product CRUD, code generation, and lookup."""

    def __init__(self, db: DatabaseManager) -> None:
        self.db = db

    def _generate_next_product_code(self, session: Session) -> str:
        """Generate a unique internal product code like ANZ-00001."""
        max_id = session.scalar(select(func.max(Product.id))) or 0
        seq = max_id + 1
        while True:
            candidate = f"{PRODUCT_CODE_PREFIX}-{seq:05d}"
            exists = session.scalar(
                select(Product.id).where(Product.product_code == candidate)
            )
            if exists is None:
                return candidate
            seq += 1

    def generate_barcode_value(self, product_code: str | None = None) -> str:
        """Generate a unique numeric/alphanumeric barcode string."""
        with self.db.session_scope() as session:
            base_num = (session.scalar(select(func.max(Product.id))) or 0) + 1
            while True:
                # 12-digit numeric code prefixed with 690 (clean for Code128 & EAN-style scanners)
                candidate = f"690{base_num:09d}"
                exists = session.scalar(
                    select(Product.id).where(Product.barcode == candidate)
                )
                if exists is None:
                    return candidate
                base_num += 1

    def generate_qr_value(self, product_code: str | None = None) -> str:
        """Generate a unique QR code value for a product."""
        with self.db.session_scope() as session:
            base_num = (session.scalar(select(func.max(Product.id))) or 0) + 1
            while True:
                candidate = (
                    f"{product_code}-QR"
                    if product_code
                    else f"{PRODUCT_CODE_PREFIX}-QR-{base_num:05d}"
                )
                exists = session.scalar(
                    select(Product.id).where(Product.qr_code == candidate)
                )
                if exists is None:
                    return candidate
                base_num += 1
                product_code = None

    def _validate_and_normalize(
        self, session: Session, data: ProductInput, *, exclude_product_id: int | None = None
    ) -> dict:
        """Validate all fields and convert prices/quantities safely."""
        try:
            name = require_non_empty(data.name, "Product Name")
            quantity = parse_non_negative_int(data.quantity, "Quantity", allow_zero=True)
            min_stock_level = parse_non_negative_int(
                data.min_stock_level, "Minimum Stock Level", allow_zero=True
            )
            expiry_date = parse_optional_date(data.expiry_date, "Expiry Date")
        except ValidationError as exc:
            raise ProductError(str(exc)) from exc

        brand = optional_clean_str(data.brand)
        description = optional_clean_str(data.description)
        barcode = optional_clean_str(data.barcode)
        qr_code = optional_clean_str(data.qr_code)

        category = session.get(Category, data.category_id)
        if category is None:
            raise ProductError("Selected category does not exist.")

        try:
            purchase_price_paisa = pkr_to_paisa(data.purchase_price, allow_zero=True)
        except MoneyValidationError as exc:
            raise ProductError(f"Purchase Price: {exc}") from exc

        try:
            sale_price_paisa = pkr_to_paisa(data.sale_price, allow_zero=True)
        except MoneyValidationError as exc:
            raise ProductError(f"Sale Price: {exc}") from exc

        if sale_price_paisa <= 0:
            raise ProductError("Sale Price must be greater than zero.")

        if barcode:
            dup_stmt = select(Product.id).where(Product.barcode == barcode)
            if exclude_product_id is not None:
                dup_stmt = dup_stmt.where(Product.id != exclude_product_id)
            if session.scalar(dup_stmt) is not None:
                raise ProductError(f"Barcode '{barcode}' is already assigned to another product.")

        if qr_code:
            dup_qr_stmt = select(Product.id).where(Product.qr_code == qr_code)
            if exclude_product_id is not None:
                dup_qr_stmt = dup_qr_stmt.where(Product.id != exclude_product_id)
            if session.scalar(dup_qr_stmt) is not None:
                raise ProductError(f"QR Code '{qr_code}' is already assigned to another product.")

        return {
            "name": name,
            "category_id": data.category_id,
            "brand": brand,
            "purchase_price_paisa": purchase_price_paisa,
            "sale_price_paisa": sale_price_paisa,
            "quantity": quantity,
            "min_stock_level": min_stock_level,
            "barcode": barcode,
            "qr_code": qr_code,
            "expiry_date": expiry_date,
            "description": description,
        }

    def create_product(self, data: ProductInput) -> Product:
        """Create and persist a new product with an auto-generated product code."""
        with self.db.session_scope() as session:
            cleaned = self._validate_and_normalize(session, data)
            product_code = self._generate_next_product_code(session)

            # Auto-populate QR code with unique value if omitted so every product can be QR-scanned
            if not cleaned["qr_code"]:
                cleaned["qr_code"] = product_code

            product = Product(product_code=product_code, **cleaned)
            session.add(product)
            session.flush()
            session.refresh(product)
            # Load category relationship before session closes
            _ = product.category
            return product

    def update_product(self, product_id: int, data: ProductInput) -> Product:
        """Update an existing product after validating inputs and uniqueness."""
        with self.db.session_scope() as session:
            product = session.get(Product, product_id)
            if product is None:
                raise ProductError(f"Product with ID {product_id} not found.")

            cleaned = self._validate_and_normalize(
                session, data, exclude_product_id=product_id
            )
            for key, value in cleaned.items():
                setattr(product, key, value)

            session.flush()
            session.refresh(product)
            _ = product.category
            return product

    def delete_product(self, product_id: int) -> None:
        """Delete a product if it has no associated historical sale items."""
        with self.db.session_scope() as session:
            product = session.get(Product, product_id)
            if product is None:
                raise ProductError(f"Product with ID {product_id} not found.")

            used_in_sales = (
                session.scalar(
                    select(func.count(SaleItem.id)).where(
                        SaleItem.product_id == product_id
                    )
                )
                or 0
            )
            if used_in_sales > 0:
                raise ProductError(
                    f"Cannot delete '{product.name}' because it appears in {used_in_sales} "
                    "completed bill(s). You can set its stock quantity to 0 instead."
                )

            session.delete(product)

    def get_product(self, product_id: int) -> Product:
        """Fetch a single product by primary key with its category."""
        with self.db.session_scope() as session:
            product = session.scalar(
                select(Product)
                .options(joinedload(Product.category))
                .where(Product.id == product_id)
            )
            if product is None:
                raise ProductError(f"Product with ID {product_id} not found.")
            return product

    def list_products(
        self,
        search_query: str = "",
        category_id: Optional[int] = None,
        *,
        only_in_stock: bool = False,
    ) -> list[Product]:
        """Search products by name, brand, product_code, barcode, or qr_code."""
        query_text = search_query.strip()
        with self.db.session_scope() as session:
            stmt = (
                select(Product)
                .options(joinedload(Product.category))
                .order_by(Product.id.desc())
            )
            if category_id is not None:
                stmt = stmt.where(Product.category_id == category_id)
            if only_in_stock:
                stmt = stmt.where(Product.quantity > 0)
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
            return list(session.scalars(stmt).all())

    def find_by_scan_code(self, code: str) -> Product | None:
        """Look up an exact product match by barcode, QR code, or internal product code."""
        cleaned = (code or "").strip()
        if not cleaned:
            return None
        with self.db.session_scope() as session:
            stmt = (
                select(Product)
                .options(joinedload(Product.category))
                .where(
                    or_(
                        Product.barcode == cleaned,
                        Product.qr_code == cleaned,
                        Product.product_code == cleaned,
                    )
                )
            )
            return session.scalar(stmt)

    def list_low_stock(self, threshold: int | None = None) -> list[Product]:
        """Return products at or below their per-product min_stock_level (or override)."""
        with self.db.session_scope() as session:
            limit_expr = (
                threshold if threshold is not None else Product.min_stock_level
            )
            stmt = (
                select(Product)
                .options(joinedload(Product.category))
                .where(Product.quantity <= limit_expr)
                .order_by(Product.quantity.asc(), Product.name.asc())
            )
            return list(session.scalars(stmt).all())
