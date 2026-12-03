"""Database package for Anzish Shopping Center POS."""

from database.connection import (
    DatabaseIntegrityResult,
    DatabaseManager,
    get_db_manager,
    get_session,
)
from database.migrations import apply_phase2_migrations
from database.models import (
    AppSetting,
    AuditLog,
    BackupRecord,
    Base,
    Category,
    Customer,
    Expense,
    Product,
    Purchase,
    PurchaseItem,
    PurchaseReturn,
    PurchaseReturnItem,
    Sale,
    SaleItem,
    SalesReturn,
    SalesReturnItem,
    StockAdjustment,
    Supplier,
    User,
)
from database.seed import initialize_database

__all__ = [
    "AppSetting",
    "AuditLog",
    "BackupRecord",
    "Base",
    "Category",
    "Customer",
    "DatabaseIntegrityResult",
    "DatabaseManager",
    "Expense",
    "Product",
    "Purchase",
    "PurchaseItem",
    "PurchaseReturn",
    "PurchaseReturnItem",
    "Sale",
    "SaleItem",
    "SalesReturn",
    "SalesReturnItem",
    "StockAdjustment",
    "Supplier",
    "User",
    "apply_phase2_migrations",
    "get_db_manager",
    "get_session",
    "initialize_database",
]
