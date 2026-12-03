"""Shared pytest fixtures using isolated temporary SQLite databases."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from database.connection import DatabaseManager  # noqa: E402
from database.seed import initialize_database  # noqa: E402
from modules.billing.service import BillingService  # noqa: E402
from modules.categories.service import CategoryService  # noqa: E402
from modules.products.service import ProductService  # noqa: E402
from modules.scanner.scanner_service import ScannerService  # noqa: E402


@pytest.fixture()
def db_manager(tmp_path: Path) -> DatabaseManager:
    """Create a fresh temporary SQLite database with schema and seed data."""
    db_file = tmp_path / "test_anzish_pos.db"
    manager = DatabaseManager(f"sqlite:///{db_file.as_posix()}")
    initialize_database(manager)
    return manager


@pytest.fixture()
def category_service(db_manager: DatabaseManager) -> CategoryService:
    return CategoryService(db_manager)


@pytest.fixture()
def product_service(db_manager: DatabaseManager) -> ProductService:
    return ProductService(db_manager)


@pytest.fixture()
def scanner_service(product_service: ProductService) -> ScannerService:
    return ScannerService(product_service)


@pytest.fixture()
def billing_service(db_manager: DatabaseManager) -> BillingService:
    return BillingService(db_manager)
