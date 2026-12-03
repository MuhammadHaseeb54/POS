"""POS cart management and atomic transactional billing service."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, time
from typing import Callable, Optional

from sqlalchemy import desc, func, or_, select
from sqlalchemy.orm import Session, joinedload

from config.settings import BILL_NUMBER_PREFIX, PAYMENT_METHODS
from database.connection import DatabaseManager
from database.models import Customer, Product, Sale, SaleItem, SalesReturn
from utils.money import MoneyInput, MoneyValidationError, paisa_to_pkr, pkr_to_paisa
from utils.validators import ValidationError


class BillingError(ValidationError):
    """Raised when billing, cart, stock, or payment validation fails."""


@dataclass
class CartItem:
    """In-memory line item held in the POS shopping cart."""

    product_id: int
    product_code: str
    product_name: str
    unit_price_paisa: int
    quantity: int
    available_stock: int

    @property
    def line_total_paisa(self) -> int:
        return self.unit_price_paisa * self.quantity


@dataclass(frozen=True)
class BillSummary:
    """Exact monetary breakdown for the current cart and payment inputs."""

    subtotal_paisa: int
    discount_paisa: int
    grand_total_paisa: int
    amount_received_paisa: int
    change_return_paisa: int


class BillingCart:
    """Stateful POS cart with stock-aware quantity controls and exact paisa math."""

    def __init__(self) -> None:
        self._items: dict[int, CartItem] = {}

    @property
    def items(self) -> list[CartItem]:
        return list(self._items.values())

    @property
    def is_empty(self) -> bool:
        return len(self._items) == 0

    @property
    def total_units(self) -> int:
        return sum(item.quantity for item in self._items.values())

    @property
    def subtotal_paisa(self) -> int:
        return sum(item.line_total_paisa for item in self._items.values())

    def get_quantity(self, product_id: int) -> int:
        item = self._items.get(product_id)
        return item.quantity if item else 0

    def add_product(self, product: Product, qty: int = 1) -> CartItem:
        """Add a product to cart or increase its quantity, enforcing stock limits."""
        if qty <= 0:
            raise BillingError("Quantity to add must be at least 1.")
        if product.quantity <= 0:
            raise BillingError(f"'{product.name}' is out of stock.")

        existing = self._items.get(product.id)
        new_qty = (existing.quantity if existing else 0) + qty
        if new_qty > product.quantity:
            raise BillingError(
                f"Cannot add {qty} x '{product.name}'. Available stock is {product.quantity}."
            )

        if existing is not None:
            existing.quantity = new_qty
            existing.available_stock = product.quantity
            existing.unit_price_paisa = product.sale_price_paisa
            return existing

        item = CartItem(
            product_id=product.id,
            product_code=product.product_code,
            product_name=product.name,
            unit_price_paisa=product.sale_price_paisa,
            quantity=qty,
            available_stock=product.quantity,
        )
        self._items[product.id] = item
        return item

    def set_quantity(self, product_id: int, qty: int) -> None:
        """Set exact quantity for an item in cart; removes item if qty == 0."""
        item = self._items.get(product_id)
        if item is None:
            raise BillingError("Product is not in the cart.")
        if qty < 0:
            raise BillingError("Quantity cannot be negative.")
        if qty == 0:
            del self._items[product_id]
            return
        if qty > item.available_stock:
            raise BillingError(
                f"Only {item.available_stock} unit(s) of '{item.product_name}' available in stock."
            )
        item.quantity = qty

    def increment(self, product_id: int) -> None:
        item = self._items.get(product_id)
        if item is None:
            raise BillingError("Product is not in the cart.")
        self.set_quantity(product_id, item.quantity + 1)

    def decrement(self, product_id: int) -> None:
        item = self._items.get(product_id)
        if item is None:
            raise BillingError("Product is not in the cart.")
        self.set_quantity(product_id, item.quantity - 1)

    def remove_item(self, product_id: int) -> None:
        self._items.pop(product_id, None)

    def clear(self) -> None:
        self._items.clear()

    def calculate_summary(
        self,
        discount: MoneyInput = 0,
        amount_received: MoneyInput | None = None,
        *,
        require_sufficient_payment: bool = True,
    ) -> BillSummary:
        """Compute exact totals, discount, and change in integer paisa."""
        subtotal = self.subtotal_paisa
        try:
            discount_paisa = pkr_to_paisa(discount, allow_zero=True)
        except MoneyValidationError as exc:
            raise BillingError(f"Discount: {exc}") from exc

        if discount_paisa > subtotal:
            raise BillingError("Discount cannot exceed the cart subtotal.")

        grand_total = subtotal - discount_paisa

        if amount_received is None or (
            isinstance(amount_received, str) and not amount_received.strip()
        ):
            received_paisa = 0
        else:
            try:
                received_paisa = pkr_to_paisa(amount_received, allow_zero=True)
            except MoneyValidationError as exc:
                raise BillingError(f"Amount Received: {exc}") from exc

        if require_sufficient_payment and received_paisa < grand_total:
            raise BillingError("Amount received cannot be less than the grand total.")

        change_paisa = max(0, received_paisa - grand_total)
        return BillSummary(
            subtotal_paisa=subtotal,
            discount_paisa=discount_paisa,
            grand_total_paisa=grand_total,
            amount_received_paisa=received_paisa,
            change_return_paisa=change_paisa,
        )


class BillingService:
    """Transactional billing service ensuring atomic sales and stock updates."""

    def __init__(self, db: DatabaseManager) -> None:
        self.db = db
        self._processed_tokens: set[str] = set()

    def generate_bill_number(self, session: Session, now: datetime | None = None) -> str:
        """Generate a unique sequential bill number like ANZ-20261129-0001."""
        ts = now or datetime.now()
        date_part = ts.strftime("%Y%m%d")
        prefix = f"{BILL_NUMBER_PREFIX}-{date_part}-"

        existing_count = (
            session.scalar(
                select(func.count(Sale.id)).where(Sale.bill_number.like(f"{prefix}%"))
            )
            or 0
        )
        seq = existing_count + 1
        while True:
            candidate = f"{prefix}{seq:04d}"
            exists = session.scalar(
                select(Sale.id).where(Sale.bill_number == candidate)
            )
            if exists is None:
                return candidate
            seq += 1

    def complete_sale(
        self,
        cart: BillingCart,
        payment_method: str,
        discount: MoneyInput = 0,
        amount_received: MoneyInput | None = None,
        *,
        user_id: Optional[int] = None,
        customer_id: Optional[int] = None,
        allow_partial_payment: bool = False,
        submission_token: str | None = None,
        _before_commit_hook: Optional[Callable[[Session, Sale], None]] = None,
    ) -> Sale:
        """
        Persist a completed bill, save line items (with historical cost snapshot),
        and deduct stock atomically. Clears the cart only after a successful commit.
        """
        if submission_token and submission_token in self._processed_tokens:
            raise BillingError(
                "This bill has already been submitted. Duplicate submission prevented."
            )
        if cart.is_empty:
            raise BillingError("Cannot complete billing with an empty cart.")

        clean_method = (payment_method or "").strip()
        if clean_method not in PAYMENT_METHODS:
            raise BillingError(
                f"Invalid payment method '{payment_method}'. Choose from {', '.join(PAYMENT_METHODS)}."
            )

        # For Card / Other, default to exact grand total if amount_received wasn't typed
        if clean_method in ("Card", "Other") and (
            amount_received is None
            or (isinstance(amount_received, str) and not amount_received.strip())
        ):
            preview = cart.calculate_summary(
                discount=discount, amount_received=0, require_sufficient_payment=False
            )
            effective_received: MoneyInput = paisa_to_pkr(preview.grand_total_paisa)
        else:
            effective_received = amount_received if amount_received is not None else 0

        summary = cart.calculate_summary(
            discount=discount,
            amount_received=effective_received,
            require_sufficient_payment=not allow_partial_payment,
        )

        # Aggregate quantities by product_id to guarantee duplicate stock deductions cannot occur
        requested_by_product: dict[int, int] = {}
        for item in cart.items:
            if item.quantity <= 0:
                raise BillingError(f"Invalid quantity for '{item.product_name}'.")
            requested_by_product[item.product_id] = (
                requested_by_product.get(item.product_id, 0) + item.quantity
            )

        now = datetime.now()
        with self.db.session_scope() as session:
            resolved_customer_id = customer_id
            if resolved_customer_id is not None:
                if session.get(Customer, resolved_customer_id) is None:
                    raise BillingError("Selected customer does not exist.")
            else:
                walk_in = session.scalar(
                    select(Customer).where(Customer.is_walk_in.is_(True))
                )
                if walk_in is not None:
                    resolved_customer_id = walk_in.id

            products_by_id: dict[int, Product] = {}
            recomputed_subtotal = 0

            for product_id, total_qty in requested_by_product.items():
                product = session.get(Product, product_id)
                if product is None:
                    raise BillingError(
                        f"Product ID {product_id} no longer exists in the catalog."
                    )
                if product.quantity < total_qty:
                    raise BillingError(
                        f"Insufficient stock for '{product.name}'. "
                        f"Available: {product.quantity}, Requested: {total_qty}."
                    )
                products_by_id[product_id] = product
                recomputed_subtotal += product.sale_price_paisa * total_qty

            # Re-verify totals against live DB prices inside the transaction
            if summary.discount_paisa > recomputed_subtotal:
                raise BillingError("Discount exceeds current product subtotal.")
            recomputed_grand_total = recomputed_subtotal - summary.discount_paisa
            if not allow_partial_payment and summary.amount_received_paisa < recomputed_grand_total:
                raise BillingError(
                    "Amount received is less than the updated grand total."
                )

            if summary.amount_received_paisa >= recomputed_grand_total:
                recomputed_change = summary.amount_received_paisa - recomputed_grand_total
                balance_due = 0
            else:
                recomputed_change = 0
                balance_due = recomputed_grand_total - summary.amount_received_paisa

            bill_number = self.generate_bill_number(session, now=now)
            sale = Sale(
                bill_number=bill_number,
                user_id=user_id,
                customer_id=resolved_customer_id,
                subtotal_paisa=recomputed_subtotal,
                discount_paisa=summary.discount_paisa,
                grand_total_paisa=recomputed_grand_total,
                payment_method=clean_method,
                amount_received_paisa=summary.amount_received_paisa,
                change_return_paisa=recomputed_change,
                balance_due_paisa=balance_due,
                status="Completed",
                created_at=now,
            )
            session.add(sale)
            session.flush()

            # Deduct stock once per product_id and save immutable SaleItem snapshots (including cost!)
            for product_id, total_qty in requested_by_product.items():
                product = products_by_id[product_id]
                product.quantity -= total_qty
                line_total = product.sale_price_paisa * total_qty
                session.add(
                    SaleItem(
                        sale_id=sale.id,
                        product_id=product.id,
                        product_code=product.product_code,
                        product_name=product.name,
                        quantity=total_qty,
                        unit_price_paisa=product.sale_price_paisa,
                        cost_price_paisa=product.purchase_price_paisa,
                        line_total_paisa=line_total,
                    )
                )

            session.flush()

            if _before_commit_hook is not None:
                _before_commit_hook(session, sale)

            session.refresh(sale)
            _ = sale.items
            _ = sale.customer

        # Clear cart ONLY after the DB transaction committed cleanly
        if submission_token:
            self._processed_tokens.add(submission_token)
        cart.clear()
        return sale

    def get_sale_with_items(self, sale_id: int) -> Sale:
        """Load a persisted sale along with its line items, customer, and returns."""
        with self.db.session_scope() as session:
            sale = (
                session.scalars(
                    select(Sale)
                    .options(
                        joinedload(Sale.items),
                        joinedload(Sale.user),
                        joinedload(Sale.customer),
                        joinedload(Sale.returns).joinedload(SalesReturn.items),
                    )
                    .where(Sale.id == sale_id)
                )
                .unique()
                .first()
            )
            if sale is None:
                raise BillingError(f"Bill with ID {sale_id} not found.")
            return sale

    def list_recent_sales(self, limit: int = 15) -> list[Sale]:
        """Return most recent sales ordered newest-first."""
        with self.db.session_scope() as session:
            stmt = (
                select(Sale)
                .options(joinedload(Sale.items), joinedload(Sale.customer))
                .order_by(desc(Sale.created_at), desc(Sale.id))
                .limit(limit)
            )
            return list(session.scalars(stmt).unique().all())

    def list_sales(
        self,
        *,
        search_query: str = "",
        start_date: Optional[date] = None,
        end_date: Optional[date] = None,
        payment_method: Optional[str] = None,
    ) -> list[Sale]:
        """Search and filter completed sales history."""
        query_text = (search_query or "").strip()
        with self.db.session_scope() as session:
            stmt = (
                select(Sale)
                .outerjoin(Customer, Sale.customer_id == Customer.id)
                .options(joinedload(Sale.items), joinedload(Sale.customer))
                .order_by(desc(Sale.created_at), desc(Sale.id))
            )
            if start_date is not None:
                stmt = stmt.where(Sale.created_at >= datetime.combine(start_date, time.min))
            if end_date is not None:
                stmt = stmt.where(Sale.created_at <= datetime.combine(end_date, time.max))
            if payment_method and payment_method != "All Methods":
                stmt = stmt.where(Sale.payment_method == payment_method)
            if query_text:
                pattern = f"%{query_text}%"
                stmt = stmt.where(
                    or_(
                        Sale.bill_number.ilike(pattern),
                        Customer.name.ilike(pattern),
                        Customer.phone.ilike(pattern),
                    )
                )
            return list(session.scalars(stmt).unique().all())
