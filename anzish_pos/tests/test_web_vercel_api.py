"""End-to-end tests for the Vercel FastAPI Web POS layer and serverless path config."""

from __future__ import annotations

import importlib
from pathlib import Path

from fastapi.testclient import TestClient

import api.deps as api_deps
from api.index import app


def test_vercel_env_routes_paths_to_temp(monkeypatch) -> None:
    """When VERCEL=1 is set without ANZISH_POS_DATA_DIR, writable paths move to temp."""
    import config.settings as settings_mod

    monkeypatch.setenv("VERCEL", "1")
    monkeypatch.delenv("ANZISH_POS_DATA_DIR", raising=False)
    reloaded = importlib.reload(settings_mod)
    try:
        assert reloaded.IS_VERCEL is True
        assert reloaded.PERSISTENT_DIR.name == "anzish_pos"
        assert str(reloaded.DB_PATH).endswith("anzish_pos.db")
    finally:
        monkeypatch.delenv("VERCEL", raising=False)
        importlib.reload(settings_mod)


def test_web_pos_end_to_end_flows_and_rbac(db_manager, tmp_path: Path, monkeypatch) -> None:
    """Verify Web POS UI, auth, billing, inventory, purchases, returns, reports, and RBAC."""
    monkeypatch.setattr("api.index.EXPORTS_DIR", tmp_path / "exports")
    monkeypatch.setattr("api.index.RECEIPTS_DIR", tmp_path / "receipts")
    (tmp_path / "exports").mkdir(parents=True, exist_ok=True)
    (tmp_path / "receipts").mkdir(parents=True, exist_ok=True)

    app.dependency_overrides[api_deps.get_initialized_db] = lambda: db_manager
    try:
        client = TestClient(app)

        # Static web assets & health
        assert client.get("/").status_code == 200
        home_html = client.get("/").text
        assert "Anzish Shopping Center" in home_html
        assert "landing-screen" in home_html
        assert "hero-cube-3d" in home_html
        assert "app-loader" in home_html
        assert "magic-particles" in home_html
        assert "theme-toggle-btn" in home_html
        assert "user-switch-btn" in home_html
        css_text = client.get("/styles.css").text
        assert "prefers-reduced-motion" in css_text
        assert client.get("/styles.css").status_code == 200
        assert client.get("/app.js").status_code == 200
        assert client.get("/api/health").json()["integrity_healthy"] is True

        # Protected routes reject unauthenticated access
        assert client.get("/api/dashboard").status_code == 401

        # Admin login
        login = client.post(
            "/api/auth/login", json={"username": "admin", "password": "admin123"}
        )
        assert login.status_code == 200
        assert login.json()["user"]["role"] == "Admin"

        # Categories & Products CRUD
        cats = client.get("/api/categories").json()
        assert len(cats) == 12
        cat_id = cats[0]["id"]

        prod_res = client.post(
            "/api/products",
            json={
                "name": "Rose Glow Serum",
                "category_id": cat_id,
                "purchase_price": 500,
                "sale_price": 850,
                "quantity": 10,
                "min_stock_level": 3,
                "barcode": "8901234567001",
            },
        )
        assert prod_res.status_code == 201
        prod = prod_res.json()

        # POS scan & checkout
        scan = client.get("/api/billing/scan?code=8901234567001")
        assert scan.status_code == 200
        assert scan.json()["id"] == prod["id"]

        sale_res = client.post(
            "/api/billing/checkout",
            json={
                "items": [{"product_id": prod["id"], "quantity": 2}],
                "payment_method": "Cash",
                "discount": 50,
                "amount_received": 2000,
                "submission_token": "web-tok-1",
            },
        )
        assert sale_res.status_code == 201
        sale = sale_res.json()
        assert sale["grand_total"] == 1650.0
        assert client.get(f"/api/sales/{sale['id']}/receipt").status_code == 200
        assert client.get(f"/api/sales/{sale['id']}/receipt.pdf").status_code == 200

        # Inventory reflects sale deduction & supports adjustment
        inv = client.get("/api/inventory").json()
        assert inv[0]["quantity"] == 8
        adj = client.post(
            "/api/adjustments",
            json={
                "product_id": prod["id"],
                "adjustment_type": "Stock Increase",
                "quantity": 4,
                "reason": "Restock batch",
            },
        )
        assert adj.status_code == 201
        assert adj.json()["new_stock"] == 12

        # Supplier, Purchase & Expense
        sup = client.post("/api/suppliers", json={"name": "DGK Cosmetics Supply"}).json()
        pur = client.post(
            "/api/purchases",
            json={
                "supplier_id": sup["id"],
                "items": [{"product_id": prod["id"], "quantity": 5, "unit_cost": 480}],
                "paid_amount": 2400,
            },
        )
        assert pur.status_code == 201
        exp = client.post(
            "/api/expenses",
            json={"title": "Shop Electricity", "category": "Electricity", "amount": 300},
        )
        assert exp.status_code == 201

        # Sales return
        ret_lookup = client.get(f"/api/sales/by-bill/{sale['bill_number']}/returnable").json()
        sr = client.post(
            "/api/sales-returns",
            json={
                "sale_id": sale["id"],
                "items": [
                    {
                        "sale_item_id": ret_lookup["returnable_items"][0]["sale_item_id"],
                        "quantity": 1,
                        "condition": "Good",
                    }
                ],
                "reason": "Shade exchange",
            },
        )
        assert sr.status_code == 201

        # Reports, CSV export, Audit logs & Settings
        assert client.get("/api/reports?period=daily").status_code == 200
        exp_csv = client.get("/api/reports/export?report_type=Sales+Report&fmt=csv")
        assert exp_csv.status_code == 200
        assert len(client.get("/api/audit-logs").json()) >= 1
        assert client.get("/api/settings").status_code == 200

        # Create Cashier and enforce RBAC
        cashier = client.post(
            "/api/users",
            json={
                "username": "cashier1",
                "full_name": "Counter Cashier",
                "role": "Cashier",
                "password": "pass1234",
            },
        )
        assert cashier.status_code == 201

        client.post("/api/auth/logout")
        c_login = client.post(
            "/api/auth/login", json={"username": "cashier1", "password": "pass1234"}
        )
        assert c_login.status_code == 200
        sw = client.get("/api/auth/switchable-users")
        assert sw.status_code == 200
        assert {u["username"] for u in sw.json()} >= {"admin", "cashier1"}
        assert "cashier_permissions" in client.get("/api/constants").json()
        assert client.get("/api/users").status_code == 403
        assert client.get("/api/reports").status_code == 403
        assert client.get("/api/products").status_code == 200
        assert client.get("/api/dashboard").json()["show_profits"] is False
    finally:
        app.dependency_overrides.clear()
