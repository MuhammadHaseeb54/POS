"""Tests for Phase 3 migrations, data exports (CSV/Excel/PDF), and GUI smoke check."""

from __future__ import annotations

import sqlite3
from pathlib import Path

from database.connection import DatabaseManager
from database.models import User
from database.seed import initialize_database
from modules.billing.service import BillingCart, BillingService
from modules.categories.service import CategoryService
from modules.products.service import ProductInput, ProductService
from modules.reports.export_service import ExportService, REPORT_TYPES
from security.password import verify_password


def test_phase2_to_phase3_migration_preserves_data_and_upgrades_admin(
    tmp_path: Path,
) -> None:
    db_path = tmp_path / "phase2_legacy.db"
    conn = sqlite3.connect(db_path)
    conn.executescript(
        """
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
            category_id INTEGER NOT NULL,
            brand VARCHAR(120),
            purchase_price_paisa INTEGER NOT NULL,
            sale_price_paisa INTEGER NOT NULL,
            quantity INTEGER NOT NULL,
            min_stock_level INTEGER NOT NULL DEFAULT 5,
            barcode VARCHAR(100) UNIQUE,
            qr_code VARCHAR(120) UNIQUE,
            expiry_date DATE,
            description TEXT,
            is_active BOOLEAN NOT NULL,
            date_added DATETIME NOT NULL,
            updated_at DATETIME NOT NULL
        );
        INSERT INTO users VALUES (1, 'admin', 'Store Admin', 'Administrator', NULL, 1, '2026-11-01 10:00:00');
        INSERT INTO categories VALUES (1, 'Face Cream', 'Creams', '2026-11-01 10:00:00', '2026-11-01 10:00:00');
        INSERT INTO products VALUES (
            1, 'ANZ-00001', 'Fairness Cream', 1, 'Glow', 20000, 35000, 12, 5,
            '690111', 'ANZ-00001', NULL, NULL, 1, '2026-11-01 10:00:00', '2026-11-01 10:00:00'
        );
        """
    )
    conn.commit()
    conn.close()

    mgr = DatabaseManager(f"sqlite:///{db_path.as_posix()}")
    initialize_database(mgr)

    with mgr.session_scope() as session:
        u = session.get(User, 1)
        assert u is not None
        assert u.role == "Admin"
        assert u.password_hash is not None
        assert verify_password("admin123", u.password_hash) is True


def test_csv_exports_for_all_business_entities(
    tmp_path: Path,
    db_manager: DatabaseManager,
    category_service: CategoryService,
    product_service: ProductService,
    billing_service: BillingService,
) -> None:
    cat = category_service.list_categories()[0]
    p = product_service.create_product(
        ProductInput(name="BB Cream", category_id=cat.id, purchase_price="300", sale_price="550", quantity=6)
    )
    cart = BillingCart()
    cart.add_product(p, qty=2)
    billing_service.complete_sale(cart, "Cash", amount_received="1100")

    exporter = ExportService(db_manager, output_dir=tmp_path / "csv_exports")
    for rep_type in REPORT_TYPES:
        csv_path = exporter.export_report(rep_type, "csv")
        assert csv_path.exists()
        assert csv_path.stat().st_size > 0
