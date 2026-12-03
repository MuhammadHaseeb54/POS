"""Tests for Phase 3 SQLite backups, verification, retention, scheduling, USB, cloud, and restore."""

from __future__ import annotations

from datetime import datetime, timedelta
from pathlib import Path

import pytest

from audit.service import AuditService
from backup.cloud_provider import (
    CloudBackupManager,
    OneDriveSyncFolderProvider,
    UnconfiguredCloudProvider,
)
from backup.scheduler import BackupScheduler
from backup.service import BackupError, BackupService
from backup.usb_backup import USBBackupManager
from backup.verification import verify_backup_file
from database.connection import DatabaseManager
from database.models import BackupRecord
from modules.billing.service import BillingCart, BillingService
from modules.categories.service import CategoryService
from modules.products.service import ProductInput, ProductService
from modules.settings.service import SettingsService
from recovery.service import IntegrityMonitor, RecoveryError, RestoreService


def _setup_backup_stack(tmp_path: Path, db_manager: DatabaseManager):
    backup_root = tmp_path / "Anzish_POS_Backups"
    settings = SettingsService(db_manager)
    settings.update_settings({"local_backup_dir": str(backup_root)})
    audit = AuditService(db_manager)
    bkp_svc = BackupService(db_manager, settings, audit)
    rst_svc = RestoreService(db_manager, settings, audit, logs_dir=tmp_path / "logs")
    monitor = IntegrityMonitor(db_manager, logs_dir=tmp_path / "logs")
    return settings, audit, bkp_svc, rst_svc, monitor, backup_root


def test_manual_backup_verification_and_unchanged_dedup(
    tmp_path: Path,
    db_manager: DatabaseManager,
    category_service: CategoryService,
    product_service: ProductService,
) -> None:
    _settings, _audit, bkp_svc, _rst, _mon, backup_root = _setup_backup_stack(
        tmp_path, db_manager
    )
    cat = category_service.list_categories()[0]
    product_service.create_product(
        ProductInput(name="Rose Toner", category_id=cat.id, sale_price="450", quantity=10)
    )

    rec, _, _ = bkp_svc.create_backup("Manual")
    assert rec is not None
    assert rec.verification_status == "Verified"
    assert rec.result == "Success"
    assert rec.is_protected is True
    assert Path(rec.file_path).parent == backup_root / "Manual"
    assert Path(rec.file_path).exists()

    # Duplicate scheduled backup skipped when database has not changed
    dup_rec, _, _ = bkp_svc.create_backup("Daily", skip_if_unchanged=True)
    assert dup_rec is None

    # Corrupted file fails verification
    bad_file = tmp_path / "corrupt.db"
    bad_file.write_bytes(b"NOT_A_SQLITE_DB" * 400)
    bad_check = verify_backup_file(bad_file)
    assert bad_check.is_valid is False


def test_backup_retention_and_scheduler(
    tmp_path: Path,
    db_manager: DatabaseManager,
    category_service: CategoryService,
    product_service: ProductService,
) -> None:
    settings, _audit, bkp_svc, _rst, _mon, _root = _setup_backup_stack(
        tmp_path, db_manager
    )
    settings.update_settings({"retention_daily_days": "7"})

    # Create an old Daily backup and a newer Daily backup
    old_rec, _, _ = bkp_svc.create_backup("Daily", is_protected=False)
    assert old_rec is not None
    with db_manager.session_scope() as session:
        row = session.get(BackupRecord, old_rec.id)
        row.created_at = datetime.now() - timedelta(days=20)
        row.backup_date = row.created_at.date()

    # Protected manual backup older than retention must NEVER be deleted
    manual_rec, _, _ = bkp_svc.create_backup("Manual", is_protected=True)
    assert manual_rec is not None
    with db_manager.session_scope() as session:
        row = session.get(BackupRecord, manual_rec.id)
        row.created_at = datetime.now() - timedelta(days=90)

    cat = category_service.list_categories()[0]
    product_service.create_product(
        ProductInput(name="Lip Balm", category_id=cat.id, sale_price="220", quantity=5)
    )
    new_rec, _, _ = bkp_svc.create_backup("Daily", is_protected=False)
    assert new_rec is not None

    deleted = bkp_svc.apply_retention_policy()
    assert deleted == 1
    assert not Path(old_rec.file_path).exists()
    assert Path(new_rec.file_path).exists()
    assert Path(manual_rec.file_path).exists()

    # Scheduler runs due Weekly & Monthly without creating duplicates
    scheduler = BackupScheduler(bkp_svc)
    ran = scheduler.run_due_backups()
    assert "Weekly" in ran and "Monthly" in ran


def test_usb_and_cloud_backups(
    tmp_path: Path,
    db_manager: DatabaseManager,
) -> None:
    settings, _audit, bkp_svc, _rst, _mon, _root = _setup_backup_stack(
        tmp_path, db_manager
    )
    rec, _, _ = bkp_svc.create_backup("Manual")
    assert rec is not None
    local_file = Path(rec.file_path)

    # USB backup to valid writable folder
    usb_dir = tmp_path / "USB_DRIVE"
    usb_dir.mkdir()
    usb_mgr = USBBackupManager()
    usb_ok = usb_mgr.backup_to_usb(local_file, usb_dir)
    assert usb_ok.success is True
    assert usb_ok.destination_path is not None and usb_ok.destination_path.exists()

    # Missing USB drive fails gracefully without crashing
    usb_missing = usb_mgr.backup_to_usb(local_file, tmp_path / "NON_EXISTENT_USB")
    assert usb_missing.success is False
    assert "unavailable" in usb_missing.message.lower()

    # Cloud: unconfigured provider explicitly refuses instead of faking success
    cloud_mgr = CloudBackupManager()
    unconf = cloud_mgr.upload_verified_backup(local_file, UnconfiguredCloudProvider())
    assert unconf.success is False

    # Cloud: OneDrive/Drive sync folder copies & verifies SHA-256
    sync_dir = tmp_path / "OneDriveSync"
    sync_dir.mkdir()
    provider = OneDriveSyncFolderProvider(sync_dir)
    cloud_ok = cloud_mgr.upload_verified_backup(local_file, provider)
    assert cloud_ok.success is True
    assert Path(cloud_ok.remote_path_or_id).exists()


def test_verified_restore_and_corrupt_restore_rejection(
    tmp_path: Path,
    db_manager: DatabaseManager,
    category_service: CategoryService,
    product_service: ProductService,
    billing_service: BillingService,
) -> None:
    _settings, _audit, bkp_svc, rst_svc, _mon, _root = _setup_backup_stack(
        tmp_path, db_manager
    )
    cat = category_service.list_categories()[0]
    p1 = product_service.create_product(
        ProductInput(name="Before Backup Cream", category_id=cat.id, sale_price="500", quantity=10)
    )
    bkp_rec, _, _ = bkp_svc.create_backup("Manual")
    assert bkp_rec is not None

    # Make changes AFTER backup
    product_service.create_product(
        ProductInput(name="After Backup Lotion", category_id=cat.id, sale_price="700", quantity=8)
    )
    cart = BillingCart()
    cart.add_product(p1, qty=2)
    billing_service.complete_sale(cart=cart, payment_method="Cash", amount_received="1000")
    assert len(product_service.list_products()) == 2

    # Unverified/corrupt backup must be rejected without altering live DB
    corrupt_bkp = tmp_path / "broken_backup.db"
    corrupt_bkp.write_bytes(b"BROKEN_DATA" * 600)
    with pytest.raises(RecoveryError, match="invalid"):
        rst_svc.restore_from_backup(corrupt_bkp)
    assert len(product_service.list_products()) == 2

    # Valid restore rolls live DB cleanly back to the backed-up state & creates Before_Restore
    res = rst_svc.restore_from_backup(Path(bkp_rec.file_path))
    assert res.success is True
    assert res.safety_backup_path is not None and res.safety_backup_path.exists()

    restored_products = product_service.list_products()
    assert len(restored_products) == 1
    assert restored_products[0].name == "Before Backup Cream"
    assert restored_products[0].quantity == 10


def test_live_corruption_detection_preserves_diagnostic_copy(tmp_path: Path) -> None:
    db_file = tmp_path / "damaged_test.db"
    mgr = DatabaseManager(f"sqlite:///{db_file.as_posix()}")
    mgr.create_tables()
    mgr.safe_shutdown()

    # Simulate physical file corruption on test DB (NOT live DB)
    db_file.write_bytes(b"CORRUPTED_BYTES_HEADER" * 500)

    monitor = IntegrityMonitor(mgr, logs_dir=tmp_path / "diag_logs")
    diag = monitor.diagnose_live_database()
    assert diag.is_healthy is False
    assert diag.diagnostic_copy_path is not None
    assert diag.diagnostic_copy_path.exists()
    # Original damaged file is never deleted automatically
    assert db_file.exists()
