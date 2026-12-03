"""Safe initial database creation, Phase 2 & 3 migrations, and seed data."""

from __future__ import annotations

from sqlalchemy import func, select

from config.settings import CUSTOMER_CODE_PREFIX, DEFAULT_APP_SETTINGS, DEFAULT_CATEGORIES
from database.connection import DatabaseManager, get_db_manager
from database.migrations import apply_phase2_migrations
from database.models import AppSetting, Category, Customer, User
from security.password import hash_password


def seed_default_categories(db: DatabaseManager) -> int:
    """Insert default categories only when the categories table is empty."""
    inserted = 0
    with db.session_scope() as session:
        existing_count = session.scalar(select(func.count(Category.id))) or 0
        if existing_count == 0:
            for name in DEFAULT_CATEGORIES:
                session.add(Category(name=name, description=f"{name} products"))
                inserted += 1
    return inserted


def seed_default_user(db: DatabaseManager) -> bool:
    """Ensure a default Admin user exists with a hashed password (upgrading legacy Phase 1/2 user)."""
    with db.session_scope() as session:
        existing_count = session.scalar(select(func.count(User.id))) or 0
        if existing_count == 0:
            session.add(
                User(
                    username="admin",
                    full_name="Store Admin",
                    role="Admin",
                    password_hash=hash_password("admin123"),
                    must_change_password=False,
                    is_active=True,
                )
            )
            return True

        # Upgrade any existing admin user from Phase 1/2 that didn't have a password hash yet
        users_without_pw = list(
            session.scalars(select(User).where(User.password_hash.is_(None))).all()
        )
        for usr in users_without_pw:
            usr.password_hash = hash_password("admin123")
            if usr.role == "Administrator":
                usr.role = "Admin"
    return False


def seed_walk_in_customer(db: DatabaseManager) -> bool:
    """Ensure the default 'Walk-in Customer' record exists without duplicates."""
    with db.session_scope() as session:
        existing = session.scalar(
            select(Customer).where(Customer.is_walk_in.is_(True))
        )
        if existing is None:
            session.add(
                Customer(
                    customer_code=f"{CUSTOMER_CODE_PREFIX}-0000",
                    name="Walk-in Customer",
                    phone=None,
                    address=None,
                    notes="Default retail counter customer",
                    is_walk_in=True,
                )
            )
            return True
    return False


def seed_default_settings(db: DatabaseManager) -> int:
    """Populate missing application setting keys without overwriting user choices."""
    inserted = 0
    with db.session_scope() as session:
        for key, default_val in DEFAULT_APP_SETTINGS.items():
            if session.get(AppSetting, key) is None:
                session.add(AppSetting(key=key, value=default_val))
                inserted += 1
    return inserted


def initialize_database(db: DatabaseManager | None = None) -> DatabaseManager:
    """Create missing tables, apply safe Phase 2 & 3 migrations, and seed initial defaults."""
    manager = db or get_db_manager()
    apply_phase2_migrations(manager)
    seed_default_categories(manager)
    seed_default_user(manager)
    seed_walk_in_customer(manager)
    seed_default_settings(manager)
    return manager
