"""SQLAlchemy ORM models for Anzish Shopping Center POS (Phase 1 & Phase 2)."""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from typing import Optional

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    Integer,
    String,
    Text,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship

from utils.money import paisa_to_pkr


class Base(DeclarativeBase):
    """Base declarative class for all POS database models."""


class AppSetting(Base):
    """Persistent key-value store for business and operational preferences."""

    __tablename__ = "app_settings"

    key: Mapped[str] = mapped_column(String(80), primary_key=True)
    value: Mapped[str] = mapped_column(String(255), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, default=datetime.now, onupdate=datetime.now
    )


class User(Base):
    """Application user account with hashed password and role-based access control."""

    __tablename__ = "users"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    username: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    full_name: Mapped[str] = mapped_column(String(120), nullable=False)
    role: Mapped[str] = mapped_column(String(32), nullable=False, default="Cashier")
    password_hash: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    must_change_password: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False
    )
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    last_login_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, default=datetime.now
    )

    sales: Mapped[list["Sale"]] = relationship("Sale", back_populates="user")

    def __repr__(self) -> str:
        return f"<User(id={self.id}, username={self.username!r}, role={self.role!r})>"


class Category(Base):
    """Product category table."""

    __tablename__ = "categories"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    name: Mapped[str] = mapped_column(String(100), unique=True, nullable=False)
    description: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, default=datetime.now
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, default=datetime.now, onupdate=datetime.now
    )

    products: Mapped[list["Product"]] = relationship(
        "Product",
        back_populates="category",
        passive_deletes=True,
    )

    def __repr__(self) -> str:
        return f"<Category(id={self.id}, name={self.name!r})>"


class Customer(Base):
    """Store customer directory including default Walk-in Customer."""

    __tablename__ = "customers"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    customer_code: Mapped[str] = mapped_column(String(40), unique=True, nullable=False)
    name: Mapped[str] = mapped_column(String(150), nullable=False, index=True)
    phone: Mapped[Optional[str]] = mapped_column(String(40), nullable=True, index=True)
    address: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    notes: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    is_walk_in: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    date_added: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, default=datetime.now
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, default=datetime.now, onupdate=datetime.now
    )

    sales: Mapped[list["Sale"]] = relationship("Sale", back_populates="customer")

    def __repr__(self) -> str:
        return f"<Customer(id={self.id}, code={self.customer_code!r}, name={self.name!r})>"


class Supplier(Base):
    """Vendor / supplier directory for inventory purchases."""

    __tablename__ = "suppliers"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    supplier_code: Mapped[str] = mapped_column(String(40), unique=True, nullable=False)
    name: Mapped[str] = mapped_column(String(150), nullable=False, index=True)
    company_name: Mapped[Optional[str]] = mapped_column(String(180), nullable=True)
    phone: Mapped[Optional[str]] = mapped_column(String(40), nullable=True, index=True)
    address: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    email: Mapped[Optional[str]] = mapped_column(String(150), nullable=True)
    notes: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    date_added: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, default=datetime.now
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, default=datetime.now, onupdate=datetime.now
    )

    purchases: Mapped[list["Purchase"]] = relationship(
        "Purchase", back_populates="supplier", passive_deletes=True
    )

    def __repr__(self) -> str:
        return f"<Supplier(id={self.id}, code={self.supplier_code!r}, name={self.name!r})>"


class Product(Base):
    """Product catalog and inventory table. Monetary values stored in integer paisa."""

    __tablename__ = "products"
    __table_args__ = (
        CheckConstraint("purchase_price_paisa >= 0", name="ck_product_purchase_nonneg"),
        CheckConstraint("sale_price_paisa >= 0", name="ck_product_sale_nonneg"),
        CheckConstraint("quantity >= 0", name="ck_product_qty_nonneg"),
        CheckConstraint("min_stock_level >= 0", name="ck_product_min_stock_nonneg"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    product_code: Mapped[str] = mapped_column(String(40), unique=True, nullable=False)
    name: Mapped[str] = mapped_column(String(200), nullable=False, index=True)
    category_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("categories.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    brand: Mapped[Optional[str]] = mapped_column(String(120), nullable=True)
    purchase_price_paisa: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    sale_price_paisa: Mapped[int] = mapped_column(Integer, nullable=False)
    quantity: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    min_stock_level: Mapped[int] = mapped_column(Integer, nullable=False, default=5)
    barcode: Mapped[Optional[str]] = mapped_column(
        String(100), unique=True, nullable=True, index=True
    )
    qr_code: Mapped[Optional[str]] = mapped_column(
        String(120), unique=True, nullable=True, index=True
    )
    expiry_date: Mapped[Optional[date]] = mapped_column(Date, nullable=True, index=True)
    description: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    date_added: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, default=datetime.now
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, default=datetime.now, onupdate=datetime.now
    )

    category: Mapped["Category"] = relationship("Category", back_populates="products")
    sale_items: Mapped[list["SaleItem"]] = relationship(
        "SaleItem",
        back_populates="product",
        passive_deletes=True,
    )
    stock_adjustments: Mapped[list["StockAdjustment"]] = relationship(
        "StockAdjustment",
        back_populates="product",
        passive_deletes=True,
    )
    purchase_items: Mapped[list["PurchaseItem"]] = relationship(
        "PurchaseItem",
        back_populates="product",
        passive_deletes=True,
    )

    @property
    def purchase_price_pkr(self) -> Decimal:
        return paisa_to_pkr(self.purchase_price_paisa)

    @property
    def sale_price_pkr(self) -> Decimal:
        return paisa_to_pkr(self.sale_price_paisa)

    @property
    def stock_value_paisa(self) -> int:
        return self.purchase_price_paisa * self.quantity

    def __repr__(self) -> str:
        return (
            f"<Product(id={self.id}, code={self.product_code!r}, "
            f"name={self.name!r}, qty={self.quantity})>"
        )


class StockAdjustment(Base):
    """Permanent audit log of manual, damaged, expired, lost, or returned stock changes."""

    __tablename__ = "stock_adjustments"
    __table_args__ = (
        CheckConstraint("previous_stock >= 0", name="ck_adj_prev_nonneg"),
        CheckConstraint("new_stock >= 0", name="ck_adj_new_nonneg"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    product_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("products.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    adjustment_type: Mapped[str] = mapped_column(String(50), nullable=False)
    previous_stock: Mapped[int] = mapped_column(Integer, nullable=False)
    adjustment_qty: Mapped[int] = mapped_column(Integer, nullable=False)
    new_stock: Mapped[int] = mapped_column(Integer, nullable=False)
    reason: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, default=datetime.now, index=True
    )

    product: Mapped["Product"] = relationship(
        "Product", back_populates="stock_adjustments"
    )


class Sale(Base):
    """Completed POS bill/sale header. Monetary values stored in integer paisa."""

    __tablename__ = "sales"
    __table_args__ = (
        CheckConstraint("subtotal_paisa >= 0", name="ck_sale_subtotal_nonneg"),
        CheckConstraint("discount_paisa >= 0", name="ck_sale_discount_nonneg"),
        CheckConstraint("grand_total_paisa >= 0", name="ck_sale_total_nonneg"),
        CheckConstraint("amount_received_paisa >= 0", name="ck_sale_received_nonneg"),
        CheckConstraint("change_return_paisa >= 0", name="ck_sale_change_nonneg"),
        CheckConstraint("balance_due_paisa >= 0", name="ck_sale_balance_nonneg"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    bill_number: Mapped[str] = mapped_column(
        String(50), unique=True, nullable=False, index=True
    )
    user_id: Mapped[Optional[int]] = mapped_column(
        Integer,
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
    customer_id: Mapped[Optional[int]] = mapped_column(
        Integer,
        ForeignKey("customers.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    subtotal_paisa: Mapped[int] = mapped_column(Integer, nullable=False)
    discount_paisa: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    grand_total_paisa: Mapped[int] = mapped_column(Integer, nullable=False)
    payment_method: Mapped[str] = mapped_column(String(30), nullable=False)
    amount_received_paisa: Mapped[int] = mapped_column(Integer, nullable=False)
    change_return_paisa: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    balance_due_paisa: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    status: Mapped[str] = mapped_column(String(30), nullable=False, default="Completed")
    created_at: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, default=datetime.now, index=True
    )

    user: Mapped[Optional["User"]] = relationship("User", back_populates="sales")
    customer: Mapped[Optional["Customer"]] = relationship(
        "Customer", back_populates="sales"
    )
    items: Mapped[list["SaleItem"]] = relationship(
        "SaleItem",
        back_populates="sale",
        cascade="all, delete-orphan",
        order_by="SaleItem.id",
    )
    returns: Mapped[list["SalesReturn"]] = relationship(
        "SalesReturn",
        back_populates="sale",
        order_by="SalesReturn.created_at",
    )

    @property
    def subtotal_pkr(self) -> Decimal:
        return paisa_to_pkr(self.subtotal_paisa)

    @property
    def discount_pkr(self) -> Decimal:
        return paisa_to_pkr(self.discount_paisa)

    @property
    def grand_total_pkr(self) -> Decimal:
        return paisa_to_pkr(self.grand_total_paisa)

    @property
    def amount_received_pkr(self) -> Decimal:
        return paisa_to_pkr(self.amount_received_paisa)

    @property
    def change_return_pkr(self) -> Decimal:
        return paisa_to_pkr(self.change_return_paisa)

    @property
    def balance_due_pkr(self) -> Decimal:
        return paisa_to_pkr(self.balance_due_paisa)

    def __repr__(self) -> str:
        return f"<Sale(id={self.id}, bill={self.bill_number!r}, total_paisa={self.grand_total_paisa})>"


class SaleItem(Base):
    """Individual line item belonging to a Sale, preserving cost snapshot at time of sale."""

    __tablename__ = "sale_items"
    __table_args__ = (
        CheckConstraint("quantity > 0", name="ck_sale_item_qty_pos"),
        CheckConstraint("unit_price_paisa >= 0", name="ck_sale_item_price_nonneg"),
        CheckConstraint("cost_price_paisa >= 0", name="ck_sale_item_cost_nonneg"),
        CheckConstraint("line_total_paisa >= 0", name="ck_sale_item_total_nonneg"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    sale_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("sales.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    product_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("products.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    product_code: Mapped[str] = mapped_column(String(40), nullable=False)
    product_name: Mapped[str] = mapped_column(String(200), nullable=False)
    quantity: Mapped[int] = mapped_column(Integer, nullable=False)
    unit_price_paisa: Mapped[int] = mapped_column(Integer, nullable=False)
    cost_price_paisa: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    line_total_paisa: Mapped[int] = mapped_column(Integer, nullable=False)

    sale: Mapped["Sale"] = relationship("Sale", back_populates="items")
    product: Mapped["Product"] = relationship("Product", back_populates="sale_items")
    return_items: Mapped[list["SalesReturnItem"]] = relationship(
        "SalesReturnItem", back_populates="sale_item"
    )

    @property
    def unit_price_pkr(self) -> Decimal:
        return paisa_to_pkr(self.unit_price_paisa)

    @property
    def cost_price_pkr(self) -> Decimal:
        return paisa_to_pkr(self.cost_price_paisa)

    @property
    def line_total_pkr(self) -> Decimal:
        return paisa_to_pkr(self.line_total_paisa)

    def __repr__(self) -> str:
        return (
            f"<SaleItem(sale_id={self.sale_id}, product={self.product_name!r}, "
            f"qty={self.quantity}, line_total_paisa={self.line_total_paisa})>"
        )


class SalesReturn(Base):
    """Customer sales return & refund header linked to the original Sale."""

    __tablename__ = "sales_returns"
    __table_args__ = (
        CheckConstraint("total_refund_paisa >= 0", name="ck_sr_refund_nonneg"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    return_number: Mapped[str] = mapped_column(
        String(50), unique=True, nullable=False, index=True
    )
    sale_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("sales.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    customer_id: Mapped[Optional[int]] = mapped_column(
        Integer,
        ForeignKey("customers.id", ondelete="SET NULL"),
        nullable=True,
    )
    total_refund_paisa: Mapped[int] = mapped_column(Integer, nullable=False)
    refund_method: Mapped[str] = mapped_column(String(30), nullable=False)
    reason: Mapped[str] = mapped_column(Text, nullable=False)
    restore_stock: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, default=datetime.now, index=True
    )

    sale: Mapped["Sale"] = relationship("Sale", back_populates="returns")
    customer: Mapped[Optional["Customer"]] = relationship("Customer")
    items: Mapped[list["SalesReturnItem"]] = relationship(
        "SalesReturnItem",
        back_populates="sales_return",
        cascade="all, delete-orphan",
        order_by="SalesReturnItem.id",
    )


class SalesReturnItem(Base):
    """Individual line item returned from a SaleItem."""

    __tablename__ = "sales_return_items"
    __table_args__ = (
        CheckConstraint("quantity > 0", name="ck_sri_qty_pos"),
        CheckConstraint("unit_price_paisa >= 0", name="ck_sri_price_nonneg"),
        CheckConstraint("cost_price_paisa >= 0", name="ck_sri_cost_nonneg"),
        CheckConstraint("refund_subtotal_paisa >= 0", name="ck_sri_sub_nonneg"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    sales_return_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("sales_returns.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    sale_item_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("sale_items.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    product_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("products.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    product_name: Mapped[str] = mapped_column(String(200), nullable=False)
    quantity: Mapped[int] = mapped_column(Integer, nullable=False)
    unit_price_paisa: Mapped[int] = mapped_column(Integer, nullable=False)
    cost_price_paisa: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    refund_subtotal_paisa: Mapped[int] = mapped_column(Integer, nullable=False)
    condition: Mapped[str] = mapped_column(String(30), nullable=False, default="Good")
    restored_to_stock: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)

    sales_return: Mapped["SalesReturn"] = relationship(
        "SalesReturn", back_populates="items"
    )
    sale_item: Mapped["SaleItem"] = relationship(
        "SaleItem", back_populates="return_items"
    )
    product: Mapped["Product"] = relationship("Product")


class Purchase(Base):
    """Supplier purchase invoice header."""

    __tablename__ = "purchases"
    __table_args__ = (
        CheckConstraint("total_amount_paisa >= 0", name="ck_pur_total_nonneg"),
        CheckConstraint("paid_amount_paisa >= 0", name="ck_pur_paid_nonneg"),
        CheckConstraint("remaining_balance_paisa >= 0", name="ck_pur_bal_nonneg"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    invoice_number: Mapped[str] = mapped_column(
        String(50), unique=True, nullable=False, index=True
    )
    supplier_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("suppliers.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    purchase_date: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, default=datetime.now, index=True
    )
    total_amount_paisa: Mapped[int] = mapped_column(Integer, nullable=False)
    paid_amount_paisa: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    remaining_balance_paisa: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0
    )
    payment_method: Mapped[str] = mapped_column(String(30), nullable=False, default="Cash")
    notes: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, default=datetime.now
    )

    supplier: Mapped["Supplier"] = relationship("Supplier", back_populates="purchases")
    items: Mapped[list["PurchaseItem"]] = relationship(
        "PurchaseItem",
        back_populates="purchase",
        cascade="all, delete-orphan",
        order_by="PurchaseItem.id",
    )
    returns: Mapped[list["PurchaseReturn"]] = relationship(
        "PurchaseReturn",
        back_populates="purchase",
        order_by="PurchaseReturn.created_at",
    )


class PurchaseItem(Base):
    """Line item belonging to a Purchase invoice."""

    __tablename__ = "purchase_items"
    __table_args__ = (
        CheckConstraint("quantity > 0", name="ck_pur_item_qty_pos"),
        CheckConstraint("unit_cost_paisa >= 0", name="ck_pur_item_cost_nonneg"),
        CheckConstraint("subtotal_paisa >= 0", name="ck_pur_item_sub_nonneg"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    purchase_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("purchases.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    product_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("products.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    product_code: Mapped[str] = mapped_column(String(40), nullable=False)
    product_name: Mapped[str] = mapped_column(String(200), nullable=False)
    quantity: Mapped[int] = mapped_column(Integer, nullable=False)
    unit_cost_paisa: Mapped[int] = mapped_column(Integer, nullable=False)
    subtotal_paisa: Mapped[int] = mapped_column(Integer, nullable=False)

    purchase: Mapped["Purchase"] = relationship("Purchase", back_populates="items")
    product: Mapped["Product"] = relationship(
        "Product", back_populates="purchase_items"
    )
    return_items: Mapped[list["PurchaseReturnItem"]] = relationship(
        "PurchaseReturnItem", back_populates="purchase_item"
    )


class PurchaseReturn(Base):
    """Return of purchased items back to a supplier."""

    __tablename__ = "purchase_returns"
    __table_args__ = (
        CheckConstraint("total_return_paisa >= 0", name="ck_pr_total_nonneg"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    return_number: Mapped[str] = mapped_column(
        String(50), unique=True, nullable=False, index=True
    )
    purchase_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("purchases.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    supplier_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("suppliers.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    total_return_paisa: Mapped[int] = mapped_column(Integer, nullable=False)
    reason: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, default=datetime.now, index=True
    )

    purchase: Mapped["Purchase"] = relationship("Purchase", back_populates="returns")
    supplier: Mapped["Supplier"] = relationship("Supplier")
    items: Mapped[list["PurchaseReturnItem"]] = relationship(
        "PurchaseReturnItem",
        back_populates="purchase_return",
        cascade="all, delete-orphan",
        order_by="PurchaseReturnItem.id",
    )


class PurchaseReturnItem(Base):
    """Line item returned to a supplier from a PurchaseItem."""

    __tablename__ = "purchase_return_items"
    __table_args__ = (
        CheckConstraint("quantity > 0", name="ck_pri_qty_pos"),
        CheckConstraint("unit_cost_paisa >= 0", name="ck_pri_cost_nonneg"),
        CheckConstraint("subtotal_paisa >= 0", name="ck_pri_sub_nonneg"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    purchase_return_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("purchase_returns.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    purchase_item_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("purchase_items.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    product_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("products.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    product_name: Mapped[str] = mapped_column(String(200), nullable=False)
    quantity: Mapped[int] = mapped_column(Integer, nullable=False)
    unit_cost_paisa: Mapped[int] = mapped_column(Integer, nullable=False)
    subtotal_paisa: Mapped[int] = mapped_column(Integer, nullable=False)

    purchase_return: Mapped["PurchaseReturn"] = relationship(
        "PurchaseReturn", back_populates="items"
    )
    purchase_item: Mapped["PurchaseItem"] = relationship(
        "PurchaseItem", back_populates="return_items"
    )
    product: Mapped["Product"] = relationship("Product")


class Expense(Base):
    """Shop operating expense record (non-inventory operating costs)."""

    __tablename__ = "expenses"
    __table_args__ = (
        CheckConstraint("amount_paisa > 0", name="ck_expense_amount_pos"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    title: Mapped[str] = mapped_column(String(180), nullable=False, index=True)
    category: Mapped[str] = mapped_column(String(60), nullable=False, index=True)
    amount_paisa: Mapped[int] = mapped_column(Integer, nullable=False)
    expense_date: Mapped[date] = mapped_column(Date, nullable=False, index=True)
    payment_method: Mapped[str] = mapped_column(String(30), nullable=False, default="Cash")
    description: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, default=datetime.now
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, default=datetime.now, onupdate=datetime.now
    )

    @property
    def amount_pkr(self) -> Decimal:
        return paisa_to_pkr(self.amount_paisa)


class BackupRecord(Base):
    """Metadata and verification history for local, USB, and cloud database backups."""

    __tablename__ = "backup_history"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    backup_code: Mapped[str] = mapped_column(String(60), unique=True, nullable=False)
    backup_type: Mapped[str] = mapped_column(String(40), nullable=False, index=True)
    filename: Mapped[str] = mapped_column(String(255), nullable=False)
    file_path: Mapped[str] = mapped_column(Text, nullable=False)
    storage_target: Mapped[str] = mapped_column(
        String(30), nullable=False, default="Local", index=True
    )
    backup_date: Mapped[date] = mapped_column(Date, nullable=False, index=True)
    backup_time: Mapped[str] = mapped_column(String(20), nullable=False)
    file_size_bytes: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    db_hash_sha256: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    verification_status: Mapped[str] = mapped_column(
        String(30), nullable=False, default="Pending"
    )
    result: Mapped[str] = mapped_column(String(30), nullable=False, default="Pending")
    is_protected: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    error_message: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, default=datetime.now, index=True
    )


class AuditLog(Base):
    """Append-only audit trail for sensitive business and security actions."""

    __tablename__ = "audit_logs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    user_id: Mapped[Optional[int]] = mapped_column(
        Integer,
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    username: Mapped[str] = mapped_column(String(64), nullable=False)
    user_role: Mapped[str] = mapped_column(String(32), nullable=False)
    action: Mapped[str] = mapped_column(String(80), nullable=False, index=True)
    module: Mapped[str] = mapped_column(String(60), nullable=False, index=True)
    description: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, default=datetime.now, index=True
    )
