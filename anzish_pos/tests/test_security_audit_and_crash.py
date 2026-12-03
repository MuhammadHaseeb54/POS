"""Tests for Phase 3 security, RBAC permissions, audit logging, crash redaction, and shutdown."""

from __future__ import annotations

import logging
from pathlib import Path

import pytest

from audit.service import AuditService
from database.connection import DatabaseManager
from modules.billing.service import BillingCart, BillingError, BillingService
from modules.categories.service import CategoryService
from modules.products.service import ProductInput, ProductService
from recovery.crash_handler import (
    SessionShutdownGuard,
    configure_logging,
)
from security.password import hash_password, verify_password
from security.service import AuthError, AuthService, has_permission


def test_password_hashing_login_and_rbac_permissions(
    db_manager: DatabaseManager,
) -> None:
    audit = AuditService(db_manager)
    auth = AuthService(db_manager, audit)

    # Default admin exists with hashed password
    admin = auth.authenticate("admin", "admin123")
    assert has_permission(admin, "backup") is True
    assert has_permission(admin, "restore") is True
    assert has_permission(admin, "users") is True
    assert has_permission(admin, "view_profits") is True

    # Create a Cashier user
    cashier = auth.create_user(
        username="cashier1",
        full_name="Ayesha Cashier",
        role="Cashier",
        password="cashier_pw_99",
        actor=admin,
    )
    assert cashier.password_hash != "cashier_pw_99"
    assert verify_password("cashier_pw_99", cashier.password_hash) is True

    signed_cashier = auth.authenticate("cashier1", "cashier_pw_99")
    assert has_permission(signed_cashier, "billing") is True
    assert has_permission(signed_cashier, "sales_history") is True
    assert has_permission(signed_cashier, "backup") is False
    assert has_permission(signed_cashier, "restore") is False
    assert has_permission(signed_cashier, "view_profits") is False
    assert has_permission(signed_cashier, "manage_products") is False

    # Cashier cannot create users
    with pytest.raises(AuthError, match="Access denied"):
        auth.create_user(
            username="rogue",
            full_name="Rogue",
            role="Admin",
            password="pass",
            actor=signed_cashier,
        )

    # Cannot deactivate last active Admin
    with pytest.raises(AuthError, match="last active Admin"):
        auth.update_user(
            admin.id,
            full_name="Store Admin",
            role="Admin",
            is_active=False,
            actor=admin,
        )

    # Change password works and rejects wrong current password
    with pytest.raises(AuthError, match="incorrect"):
        auth.change_password(
            cashier.id, current_password="wrong", new_password="new_pw_123"
        )
    auth.change_password(
        cashier.id, current_password="cashier_pw_99", new_password="new_pw_123"
    )
    auth.authenticate("cashier1", "new_pw_123")

    # Audit log recorded actions without exposing passwords
    logs = audit.list_logs()
    assert len(logs) >= 4
    joined = " ".join(l.description for l in logs)
    assert "cashier_pw_99" not in joined
    assert "new_pw_123" not in joined


def test_duplicate_billing_submission_token_blocked(
    category_service: CategoryService,
    product_service: ProductService,
    billing_service: BillingService,
) -> None:
    cat = category_service.list_categories()[0]
    p = product_service.create_product(
        ProductInput(name="Compact", category_id=cat.id, sale_price="500", quantity=10)
    )
    cart1 = BillingCart()
    cart1.add_product(p, qty=1)
    billing_service.complete_sale(
        cart1, "Cash", amount_received="500", submission_token="bill-tok-1"
    )

    cart2 = BillingCart()
    cart2.add_product(product_service.get_product(p.id), qty=1)
    with pytest.raises(BillingError, match="Duplicate submission prevented"):
        billing_service.complete_sale(
            cart2, "Cash", amount_received="500", submission_token="bill-tok-1"
        )
    assert product_service.get_product(p.id).quantity == 9


def test_unclean_shutdown_detection_and_log_redaction(tmp_path: Path) -> None:
    lock_file = tmp_path / ".session_active.json"
    # Simulate crashed previous session with a different PID
    lock_file.write_text('{"pid": 999999, "started_at": "2026-11-29T10:00:00"}', encoding="utf-8")

    guard = SessionShutdownGuard(lock_path=lock_file)
    unclean = guard.mark_session_start()
    assert unclean is not None
    assert unclean["pid"] == 999999

    guard.mark_session_clean_exit()
    assert not lock_file.exists()

    # Check redaction filter in logger
    log_dir = tmp_path / "logs"
    logger = configure_logging(log_dir)
    logger.error("Login failure password=my_secret_pass token=tok123")
    for h in logger.handlers:
        h.flush()
    crash_log = (log_dir / "diagnostic_crash.log").read_text(encoding="utf-8")
    assert "my_secret_pass" not in crash_log
    assert "tok123" not in crash_log
    assert "[REDACTED]" in crash_log
