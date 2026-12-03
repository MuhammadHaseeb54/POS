"""Tests verifying Phase 1 -> Phase 2 SQLite migrations preserve all existing records."""

from __future__ import annotations

import sqlite3
from pathlib import Path

from database.connection import DatabaseManager
from database.models import Product, Sale, SaleItem
from database.seed import initialize_database


def test_phase1_database_migrates_safely_preserving_all_records(tmp_path: Path) -> None:
    db_path = tmp_path / "legacy_phase1.db"

    # Build an authentic Phase 1-only SQLite database (no Phase 2 columns/tables)
    conn = sqlite3.connect(db_path)
    conn.executescript(
        """
        PRAGMA foreign_keys=ON;
        CREATE TABLE users (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            username VARCHAR(64) NOT NULL UNIQUE,
            full_name VARCHAR(120) NOT NULL,
            role VARCHAR(32) NOT NULL,
            password_hash VARCHAR(255),
            is_active BOOLEAN NOT NULL,
            created_at DATETIME NOT NULL
        );
        CREATE TABLE categories (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name VARCHAR(100) NOT NULL UNIQUE,
            description TEXT,
            created_at DATETIME NOT NULL,
            updated_at DATETIME NOT NULL
        );
        CREATE TABLE products (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            product_code VARCHAR(40) NOT NULL UNIQUE,
            name VARCHAR(200) NOT NULL,
            category_id INTEGER NOT NULL REFERENCES categories(id),
            brand VARCHAR(120),
            purchase_price_paisa INTEGER NOT NULL,
            sale_price_paisa INTEGER NOT NULL,
            quantity INTEGER NOT NULL,
            barcode VARCHAR(100) UNIQUE,
            qr_code VARCHAR(120) UNIQUE,
            expiry_date DATE,
            description TEXT,
            is_active BOOLEAN NOT NULL,
            date_added DATETIME NOT NULL,
            updated_at DATETIME NOT NULL
        );
        CREATE TABLE sales (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            bill_number VARCHAR(50) NOT NULL UNIQUE,
            user_id INTEGER REFERENCES users(id),
            subtotal_paisa INTEGER NOT NULL,
            discount_paisa INTEGER NOT NULL,
            grand_total_paisa INTEGER NOT NULL,
            payment_method VARCHAR(30) NOT NULL,
            amount_received_paisa INTEGER NOT NULL,
            change_return_paisa INTEGER NOT NULL,
            created_at DATETIME NOT NULL
        );
        CREATE TABLE sale_items (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            sale_id INTEGER NOT NULL REFERENCES sales(id),
            product_id INTEGER NOT NULL REFERENCES products(id),
            product_code VARCHAR(40) NOT NULL,
            product_name VARCHAR(200) NOT NULL,
            quantity INTEGER NOT NULL,
            unit_price_paisa INTEGER NOT NULL,
            line_total_paisa INTEGER NOT NULL
        );

        INSERT INTO users VALUES (1, 'admin', 'Store Admin', 'Administrator', NULL, 1, '2026-11-01 10:00:00');
        INSERT INTO categories VALUES (1, 'Lipstick', 'Lipsticks', '2026-11-01 10:00:00', '2026-11-01 10:00:00');
        INSERT INTO products VALUES (
            1, 'ANZ-00001', 'Ruby Lipstick', 1, 'Rivaj', 25000, 45000, 14,
            '690000000001', 'ANZ-00001', NULL, NULL, 1,
            '2026-11-01 10:00:00', '2026-11-01 10:00:00'
        );
        INSERT INTO sales VALUES (
            1, 'ANZ-20261101-0001', 1, 90000, 0, 90000, 'Cash', 100000, 10000, '2026-11-01 12:30:00'
        );
        INSERT INTO sale_items VALUES (
            1, 1, 1, 'ANZ-00001', 'Ruby Lipstick', 2, 45000, 90000
        );
        """
    )
    conn.commit()
    conn.close()

    # Run Phase 2 initialization/migration
    manager = DatabaseManager(f"sqlite:///{db_path.as_posix()}")
    initialize_database(manager)

    # Verify all Phase 1 records survived untouched and new columns/tables were added safely
    with manager.session_scope() as session:
        prod = session.get(Product, 1)
        assert prod is not None
        assert prod.name == "Ruby Lipstick"
        assert prod.quantity == 14
        assert prod.min_stock_level == 5

        sale = session.get(Sale, 1)
        assert sale is not None
        assert sale.bill_number == "ANZ-20261101-0001"
        assert sale.status == "Completed"
        assert sale.balance_due_paisa == 0

        si = session.get(SaleItem, 1)
        assert si is not None
        # Historical cost snapshot backfilled safely from Phase 1 product purchase price
        assert si.cost_price_paisa == 25000
