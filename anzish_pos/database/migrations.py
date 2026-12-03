"""Safe, idempotent SQLite schema migrations preserving all Phase 1 & Phase 2 data."""

from __future__ import annotations

from datetime import datetime
from pathlib import Path

from sqlalchemy import text
from sqlalchemy.orm import Session

from config.settings import DEFAULT_BACKUP_DIR
from database.connection import DatabaseManager


def _get_table_columns(session: Session, table_name: str) -> set[str]:
    rows = session.execute(text(f"PRAGMA table_info({table_name})")).all()
    return {str(row[1]) for row in rows}


def _create_pre_migration_backup(db: DatabaseManager) -> Path | None:
    """Create a SQLite-safe Before_Update backup if an existing DB lacks Phase 3 migration."""
    db_path = db.db_file_path
    if db_path is None or not db_path.exists() or db_path.stat().st_size == 0:
        return None
    try:
        with db.engine.connect() as conn:
            has_migrations = conn.exec_driver_sql(
                "SELECT name FROM sqlite_master WHERE type='table' AND name='schema_migrations'"
            ).fetchone()
            if has_migrations:
                already_p3 = conn.exec_driver_sql(
                    "SELECT 1 FROM schema_migrations WHERE version='phase3_v1'"
                ).fetchone()
                if already_p3:
                    return None
            existing_tables = conn.exec_driver_sql(
                "SELECT COUNT(*) FROM sqlite_master WHERE type='table'"
            ).scalar()
            if not existing_tables:
                return None

        backup_dir = DEFAULT_BACKUP_DIR / "Before_Update"
        dest = backup_dir / f"Anzish_Before_Update_{datetime.now():%Y-%m-%d_%H-%M-%S}.db"
        db.sqlite_backup_to(dest)
        return dest
    except Exception:
        return None


def apply_phase2_migrations(db: DatabaseManager) -> list[str]:
    """
    Create missing Phase 2/3 tables and safely add new columns to existing tables.
    Never drops tables or resets existing rows.
    """
    applied: list[str] = []
    _create_pre_migration_backup(db)

    # 1. Create any tables that do not yet exist
    db.create_tables()

    with db.session_scope() as session:
        session.execute(
            text(
                """
                CREATE TABLE IF NOT EXISTS schema_migrations (
                    version TEXT PRIMARY KEY,
                    applied_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP
                )
                """
            )
        )

        # 2. Extend `products` table safely
        product_cols = _get_table_columns(session, "products")
        if "min_stock_level" not in product_cols:
            session.execute(
                text(
                    "ALTER TABLE products ADD COLUMN min_stock_level INTEGER NOT NULL DEFAULT 5"
                )
            )
            applied.append("products.min_stock_level")

        # 3. Extend `sales` table safely
        sales_cols = _get_table_columns(session, "sales")
        if "customer_id" not in sales_cols:
            session.execute(
                text(
                    "ALTER TABLE sales ADD COLUMN customer_id INTEGER REFERENCES customers(id) ON DELETE SET NULL"
                )
            )
            applied.append("sales.customer_id")
        if "balance_due_paisa" not in sales_cols:
            session.execute(
                text(
                    "ALTER TABLE sales ADD COLUMN balance_due_paisa INTEGER NOT NULL DEFAULT 0"
                )
            )
            applied.append("sales.balance_due_paisa")
        if "status" not in sales_cols:
            session.execute(
                text(
                    "ALTER TABLE sales ADD COLUMN status VARCHAR(30) NOT NULL DEFAULT 'Completed'"
                )
            )
            applied.append("sales.status")

        # 4. Extend `sale_items` table safely with historical cost snapshot
        sale_item_cols = _get_table_columns(session, "sale_items")
        if "cost_price_paisa" not in sale_item_cols:
            session.execute(
                text(
                    "ALTER TABLE sale_items ADD COLUMN cost_price_paisa INTEGER NOT NULL DEFAULT 0"
                )
            )
            session.execute(
                text(
                    """
                    UPDATE sale_items
                    SET cost_price_paisa = COALESCE(
                        (SELECT purchase_price_paisa FROM products WHERE products.id = sale_items.product_id),
                        0
                    )
                    """
                )
            )
            applied.append("sale_items.cost_price_paisa")

        # 5. Phase 3 extensions to `users` table
        user_cols = _get_table_columns(session, "users")
        if "must_change_password" not in user_cols:
            session.execute(
                text(
                    "ALTER TABLE users ADD COLUMN must_change_password BOOLEAN NOT NULL DEFAULT 0"
                )
            )
            applied.append("users.must_change_password")
        if "last_login_at" not in user_cols:
            session.execute(
                text("ALTER TABLE users ADD COLUMN last_login_at DATETIME")
            )
            applied.append("users.last_login_at")

        # Normalize legacy role label 'Administrator' -> 'Admin' cleanly
        session.execute(
            text("UPDATE users SET role = 'Admin' WHERE role = 'Administrator'")
        )

        # Record migration markers
        session.execute(
            text(
                "INSERT OR IGNORE INTO schema_migrations (version) VALUES ('phase2_v1')"
            )
        )
        session.execute(
            text(
                "INSERT OR IGNORE INTO schema_migrations (version) VALUES ('phase3_v1')"
            )
        )

    return applied
