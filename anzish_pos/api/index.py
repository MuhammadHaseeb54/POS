"""FastAPI web entrypoint for Vercel Serverless and local Uvicorn Web POS.

Reuses all existing SQLAlchemy models, services, RBAC permissions, and audit logs.
"""

from __future__ import annotations

from datetime import date, timedelta
from pathlib import Path
import sys
from typing import Any, Optional

# Ensure project root is importable when loaded directly by Vercel (@vercel/python)
ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from fastapi import Depends, FastAPI, HTTPException, Query, Request, Response
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse
from pydantic import BaseModel, Field

from api.deps import (
    DOMAIN_ERRORS,
    TOKEN_COOKIE_NAME,
    TOKEN_TTL_SECONDS,
    create_session_token,
    get_current_user,
    get_initialized_db,
    parse_opt_date,
    require_perm,
    serialize_adjustment,
    serialize_audit_log,
    serialize_category,
    serialize_customer_profile,
    serialize_customer_summary,
    serialize_dashboard,
    serialize_expense,
    serialize_inventory_item,
    serialize_period_report,
    serialize_product,
    serialize_purchase,
    serialize_purchase_return,
    serialize_returnable_purchase_item,
    serialize_returnable_sale_item,
    serialize_sale,
    serialize_sales_return,
    serialize_stock_movement,
    serialize_supplier_details,
    serialize_supplier_summary,
    serialize_user,
)
from audit.service import AuditService
from config.settings import (
    BUSINESS,
    EXPORTS_DIR,
    EXPENSE_CATEGORIES,
    IMAGES_DIR,
    IS_VERCEL,
    PAYMENT_METHODS,
    RECEIPT_LAYOUTS,
    RECEIPTS_DIR,
    RESOURCE_DIR,
    RETURN_CONDITIONS,
    STOCK_ADJUSTMENT_TYPES,
    USER_ROLES,
)
from database.connection import DatabaseManager
from database.models import User
from modules.billing.service import BillingCart, BillingError, BillingService
from modules.categories.service import CategoryService
from modules.customers.service import CustomerInput, CustomerService
from modules.dashboard.service import DashboardService
from modules.expenses.service import ExpenseInput, ExpenseService
from modules.inventory.adjustment_service import StockAdjustmentService
from modules.inventory.service import InventoryService
from modules.products.service import ProductInput, ProductService
from modules.purchases.service import (
    PurchaseLineInput,
    PurchaseReturnLineInput,
    PurchaseService,
)
from modules.receipts.service import ReceiptService
from modules.reports.export_service import ExportService, REPORT_TYPES
from modules.reports.service import ReportsService
from modules.sales_returns.service import SalesReturnLineInput, SalesReturnService
from modules.settings.service import SettingsService
from modules.suppliers.service import SupplierInput, SupplierService
from security.service import AuthService, ROLE_PERMISSIONS, has_permission, normalize_role

WEB_DIR = RESOURCE_DIR / "web"

app = FastAPI(
    title="Anzish Shopping Center POS API",
    version="3.0.0",
    docs_url="/api/docs",
    redoc_url=None,
)


@app.exception_handler(Exception)
async def global_domain_exception_handler(_request: Request, exc: Exception) -> JSONResponse:
    if isinstance(exc, DOMAIN_ERRORS):
        return JSONResponse(status_code=400, content={"detail": str(exc)})
    raise exc


# ---------------------------------------------------------------------------
# Pydantic Request Schemas
# ---------------------------------------------------------------------------


class LoginPayload(BaseModel):
    username: str = Field(..., min_length=1)
    password: str = Field(..., min_length=1)


class ChangePasswordPayload(BaseModel):
    current_password: str = Field(..., min_length=1)
    new_password: str = Field(..., min_length=4)


class UserCreatePayload(BaseModel):
    username: str = Field(..., min_length=2)
    full_name: str = Field(..., min_length=2)
    role: str = "Cashier"
    password: str = Field(..., min_length=4)


class UserUpdatePayload(BaseModel):
    full_name: str = Field(..., min_length=2)
    role: str = "Cashier"
    is_active: bool = True


class AdminResetPasswordPayload(BaseModel):
    new_password: str = Field(..., min_length=4)


class CategoryPayload(BaseModel):
    name: str = Field(..., min_length=1)
    description: Optional[str] = None


class ProductPayload(BaseModel):
    name: str = Field(..., min_length=1)
    category_id: int
    sale_price: Any
    purchase_price: Any = 0
    quantity: int = 0
    min_stock_level: int = 5
    brand: Optional[str] = None
    barcode: Optional[str] = None
    qr_code: Optional[str] = None
    expiry_date: Optional[str] = None
    description: Optional[str] = None


class QuickInventoryPayload(BaseModel):
    quantity: int
    purchase_price: Any
    sale_price: Any
    min_stock_level: int = 5
    reason: str = "Web inventory quick update"


class StockAdjustmentPayload(BaseModel):
    product_id: int
    adjustment_type: str
    quantity: int
    reason: str = Field(..., min_length=2)


class CartLinePayload(BaseModel):
    product_id: int
    quantity: int = Field(..., gt=0)


class CheckoutPayload(BaseModel):
    items: list[CartLinePayload] = Field(..., min_length=1)
    payment_method: str = "Cash"
    discount: Any = 0
    amount_received: Optional[Any] = None
    customer_id: Optional[int] = None
    confirm_expired: bool = False
    submission_token: Optional[str] = None


class CustomerPayload(BaseModel):
    name: str = Field(..., min_length=1)
    phone: Optional[str] = None
    address: Optional[str] = None
    notes: Optional[str] = None


class SupplierPayload(BaseModel):
    name: str = Field(..., min_length=1)
    company_name: Optional[str] = None
    phone: Optional[str] = None
    address: Optional[str] = None
    email: Optional[str] = None
    notes: Optional[str] = None


class PurchaseItemPayload(BaseModel):
    product_id: int
    quantity: int = Field(..., gt=0)
    unit_cost: Any


class PurchasePayload(BaseModel):
    supplier_id: int
    items: list[PurchaseItemPayload] = Field(..., min_length=1)
    paid_amount: Any = 0
    payment_method: str = "Cash"
    purchase_date: Optional[str] = None
    invoice_number: Optional[str] = None
    notes: Optional[str] = None
    update_product_cost: bool = True
    submission_token: Optional[str] = None


class PurchaseReturnLinePayload(BaseModel):
    purchase_item_id: int
    quantity: int = Field(..., gt=0)


class PurchaseReturnPayload(BaseModel):
    items: list[PurchaseReturnLinePayload] = Field(..., min_length=1)
    reason: str = Field(..., min_length=2)


class SalesReturnLinePayload(BaseModel):
    sale_item_id: int
    quantity: int = Field(..., gt=0)
    condition: str = "Good"


class SalesReturnPayload(BaseModel):
    sale_id: int
    items: list[SalesReturnLinePayload] = Field(..., min_length=1)
    reason: str = Field(..., min_length=2)
    refund_method: str = "Cash"
    restore_stock: bool = True


class ExpensePayload(BaseModel):
    title: str = Field(..., min_length=1)
    category: str = "Other"
    amount: Any
    expense_date: Optional[str] = None
    payment_method: str = "Cash"
    description: Optional[str] = None


class SettingsUpdatePayload(BaseModel):
    settings: dict[str, Any]


# ---------------------------------------------------------------------------
# Static Frontend & Health Endpoints
# ---------------------------------------------------------------------------


def _serve_web_file(filename: str, media_type: str) -> Response:
    path = WEB_DIR / filename
    if not path.exists():
        raise HTTPException(status_code=404, detail=f"Web asset '{filename}' not found.")
    return FileResponse(path, media_type=media_type)


@app.get("/", response_class=HTMLResponse)
def web_home() -> Response:
    return _serve_web_file("index.html", "text/html; charset=utf-8")


@app.get("/styles.css")
def web_styles() -> Response:
    return _serve_web_file("styles.css", "text/css; charset=utf-8")


@app.get("/app.js")
def web_script() -> Response:
    return _serve_web_file("app.js", "application/javascript; charset=utf-8")


@app.get("/assets/anzish_logo.png")
def web_logo() -> Response:
    logo = IMAGES_DIR / "anzish_logo.png"
    if not logo.exists():
        raise HTTPException(status_code=404, detail="Logo not found")
    return FileResponse(logo, media_type="image/png")


@app.get("/api/health")
def api_health(db: DatabaseManager = Depends(get_initialized_db)) -> dict[str, Any]:
    integrity = db.check_integrity()
    return {
        "status": "ok" if integrity.is_healthy else "degraded",
        "is_vercel": IS_VERCEL,
        "ephemeral_storage": IS_VERCEL and str(db.database_url).startswith("sqlite"),
        "business_name": BUSINESS.shop_name,
        "integrity_healthy": integrity.is_healthy,
    }


@app.get("/api/constants")
def api_constants(_user: User = Depends(get_current_user)) -> dict[str, Any]:
    return {
        "business": {
            "shop_name": BUSINESS.shop_name,
            "address": BUSINESS.full_address,
            "contact": BUSINESS.contact,
            "currency": BUSINESS.currency_code,
        },
        "payment_methods": list(PAYMENT_METHODS),
        "receipt_layouts": list(RECEIPT_LAYOUTS),
        "expense_categories": list(EXPENSE_CATEGORIES),
        "stock_adjustment_types": list(STOCK_ADJUSTMENT_TYPES),
        "return_conditions": list(RETURN_CONDITIONS),
        "report_types": list(REPORT_TYPES),
        "user_roles": list(USER_ROLES),
        "cashier_permissions": sorted(ROLE_PERMISSIONS.get("Cashier", set())),
    }


# ---------------------------------------------------------------------------
# Auth & User Management
# ---------------------------------------------------------------------------


@app.post("/api/auth/login")
def api_login(
    payload: LoginPayload,
    response: Response,
    db: DatabaseManager = Depends(get_initialized_db),
) -> dict[str, Any]:
    audit = AuditService(db)
    auth = AuthService(db, audit)
    user = auth.authenticate(payload.username, payload.password)
    token = create_session_token(user)
    response.set_cookie(
        key=TOKEN_COOKIE_NAME,
        value=token,
        max_age=TOKEN_TTL_SECONDS,
        httponly=True,
        samesite="lax",
        secure=IS_VERCEL,
    )
    return {"user": serialize_user(user), "token": token}


@app.post("/api/auth/logout")
def api_logout(
    request: Request,
    response: Response,
    db: DatabaseManager = Depends(get_initialized_db),
) -> dict[str, str]:
    try:
        user = get_current_user(request, db)
        AuthService(db, AuditService(db)).log_logout(user)
    except HTTPException:
        pass
    response.delete_cookie(TOKEN_COOKIE_NAME)
    return {"status": "logged_out"}


@app.get("/api/auth/me")
def api_me(user: User = Depends(get_current_user)) -> dict[str, Any]:
    return {"user": serialize_user(user)}


@app.get("/api/auth/switchable-users")
def api_switchable_users(
    _user: User = Depends(get_current_user),
    db: DatabaseManager = Depends(get_initialized_db),
) -> list[dict[str, str]]:
    """Return active user display names/roles so staff can select who to sign in as."""
    users = AuthService(db, AuditService(db)).list_users()
    return [
        {
            "username": u.username,
            "full_name": u.full_name,
            "role": normalize_role(u.role),
        }
        for u in users
        if u.is_active
    ]


@app.post("/api/auth/change-password")
def api_change_password(
    payload: ChangePasswordPayload,
    user: User = Depends(get_current_user),
    db: DatabaseManager = Depends(get_initialized_db),
) -> dict[str, str]:
    AuthService(db, AuditService(db)).change_password(
        user.id,
        current_password=payload.current_password,
        new_password=payload.new_password,
    )
    return {"status": "password_updated"}


@app.get("/api/users")
def api_list_users(
    _admin: User = Depends(require_perm("users")),
    db: DatabaseManager = Depends(get_initialized_db),
) -> list[dict[str, Any]]:
    users = AuthService(db, AuditService(db)).list_users()
    return [serialize_user(u) for u in users]


@app.post("/api/users", status_code=201)
def api_create_user(
    payload: UserCreatePayload,
    admin: User = Depends(require_perm("users")),
    db: DatabaseManager = Depends(get_initialized_db),
) -> dict[str, Any]:
    user = AuthService(db, AuditService(db)).create_user(
        username=payload.username,
        full_name=payload.full_name,
        role=payload.role,
        password=payload.password,
        actor=admin,
    )
    return serialize_user(user)


@app.put("/api/users/{user_id}")
def api_update_user(
    user_id: int,
    payload: UserUpdatePayload,
    admin: User = Depends(require_perm("users")),
    db: DatabaseManager = Depends(get_initialized_db),
) -> dict[str, Any]:
    user = AuthService(db, AuditService(db)).update_user(
        user_id,
        full_name=payload.full_name,
        role=payload.role,
        is_active=payload.is_active,
        actor=admin,
    )
    return serialize_user(user)


@app.post("/api/users/{user_id}/reset-password")
def api_reset_password(
    user_id: int,
    payload: AdminResetPasswordPayload,
    admin: User = Depends(require_perm("users")),
    db: DatabaseManager = Depends(get_initialized_db),
) -> dict[str, str]:
    AuthService(db, AuditService(db)).admin_reset_password(
        actor=admin, target_user_id=user_id, new_password=payload.new_password
    )
    return {"status": "password_reset"}


# ---------------------------------------------------------------------------
# Dashboard
# ---------------------------------------------------------------------------


@app.get("/api/dashboard")
def api_dashboard(
    user: User = Depends(require_perm("dashboard")),
    db: DatabaseManager = Depends(get_initialized_db),
) -> dict[str, Any]:
    settings = SettingsService(db)
    threshold = settings.get_int("default_min_stock_level", 5)
    expiry_days = settings.get_int("expiry_alert_days", 30)
    metrics = DashboardService(db).get_metrics(
        low_stock_threshold=threshold, expiry_alert_days=expiry_days
    )
    return serialize_dashboard(metrics, show_profits=has_permission(user, "view_profits"))


# ---------------------------------------------------------------------------
# Categories & Products
# ---------------------------------------------------------------------------


@app.get("/api/categories")
def api_list_categories(
    _user: User = Depends(get_current_user),
    db: DatabaseManager = Depends(get_initialized_db),
) -> list[dict[str, Any]]:
    return [serialize_category(c) for c in CategoryService(db).list_categories()]


@app.post("/api/categories", status_code=201)
def api_create_category(
    payload: CategoryPayload,
    user: User = Depends(require_perm("categories")),
    db: DatabaseManager = Depends(get_initialized_db),
) -> dict[str, Any]:
    cat = CategoryService(db).create_category(payload.name, payload.description)
    AuditService(db).log_action(
        action="CATEGORY_CREATED",
        module="Categories",
        description=f"Created category '{cat.name}'",
        user=user,
    )
    return {"id": cat.id, "name": cat.name, "description": cat.description or "", "product_count": 0}


@app.put("/api/categories/{category_id}")
def api_update_category(
    category_id: int,
    payload: CategoryPayload,
    user: User = Depends(require_perm("categories")),
    db: DatabaseManager = Depends(get_initialized_db),
) -> dict[str, Any]:
    cat = CategoryService(db).update_category(category_id, payload.name, payload.description)
    AuditService(db).log_action(
        action="CATEGORY_UPDATED",
        module="Categories",
        description=f"Updated category '{cat.name}'",
        user=user,
    )
    return {"id": cat.id, "name": cat.name, "description": cat.description or ""}


@app.delete("/api/categories/{category_id}")
def api_delete_category(
    category_id: int,
    reassign_to_id: Optional[int] = Query(default=None),
    user: User = Depends(require_perm("categories")),
    db: DatabaseManager = Depends(get_initialized_db),
) -> dict[str, str]:
    CategoryService(db).delete_category(category_id, reassign_to_id=reassign_to_id)
    AuditService(db).log_action(
        action="CATEGORY_DELETED",
        module="Categories",
        description=f"Deleted category ID {category_id}",
        user=user,
    )
    return {"status": "deleted"}


@app.get("/api/products")
def api_list_products(
    search: str = "",
    category_id: Optional[int] = Query(default=None),
    only_in_stock: bool = False,
    _user: User = Depends(require_perm("products")),
    db: DatabaseManager = Depends(get_initialized_db),
) -> list[dict[str, Any]]:
    products = ProductService(db).list_products(
        search_query=search, category_id=category_id, only_in_stock=only_in_stock
    )
    return [serialize_product(p) for p in products]


@app.get("/api/products/generate-codes")
def api_generate_product_codes(
    _user: User = Depends(require_perm("manage_products")),
    db: DatabaseManager = Depends(get_initialized_db),
) -> dict[str, str]:
    svc = ProductService(db)
    return {
        "barcode": svc.generate_barcode_value(),
        "qr_code": svc.generate_qr_value(),
    }


@app.post("/api/products", status_code=201)
def api_create_product(
    payload: ProductPayload,
    user: User = Depends(require_perm("manage_products")),
    db: DatabaseManager = Depends(get_initialized_db),
) -> dict[str, Any]:
    product = ProductService(db).create_product(
        ProductInput(
            name=payload.name,
            category_id=payload.category_id,
            sale_price=payload.sale_price,
            purchase_price=payload.purchase_price,
            quantity=payload.quantity,
            min_stock_level=payload.min_stock_level,
            brand=payload.brand,
            barcode=payload.barcode,
            qr_code=payload.qr_code,
            expiry_date=parse_opt_date(payload.expiry_date),
            description=payload.description,
        )
    )
    AuditService(db).log_action(
        action="PRODUCT_CREATED",
        module="Products",
        description=f"Created product {product.product_code} ({product.name})",
        user=user,
    )
    return serialize_product(product)


@app.put("/api/products/{product_id}")
def api_update_product(
    product_id: int,
    payload: ProductPayload,
    user: User = Depends(require_perm("manage_products")),
    db: DatabaseManager = Depends(get_initialized_db),
) -> dict[str, Any]:
    product = ProductService(db).update_product(
        product_id,
        ProductInput(
            name=payload.name,
            category_id=payload.category_id,
            sale_price=payload.sale_price,
            purchase_price=payload.purchase_price,
            quantity=payload.quantity,
            min_stock_level=payload.min_stock_level,
            brand=payload.brand,
            barcode=payload.barcode,
            qr_code=payload.qr_code,
            expiry_date=parse_opt_date(payload.expiry_date),
            description=payload.description,
        ),
    )
    AuditService(db).log_action(
        action="PRODUCT_UPDATED",
        module="Products",
        description=f"Updated product {product.product_code} ({product.name})",
        user=user,
    )
    return serialize_product(product)


@app.delete("/api/products/{product_id}")
def api_delete_product(
    product_id: int,
    user: User = Depends(require_perm("manage_products")),
    db: DatabaseManager = Depends(get_initialized_db),
) -> dict[str, str]:
    ProductService(db).delete_product(product_id)
    AuditService(db).log_action(
        action="PRODUCT_DELETED",
        module="Products",
        description=f"Deleted product ID {product_id}",
        user=user,
    )
    return {"status": "deleted"}


# ---------------------------------------------------------------------------
# POS Billing, Sales History & Receipts
# ---------------------------------------------------------------------------


@app.get("/api/billing/scan")
def api_scan_product(
    code: str = Query(..., min_length=1),
    _user: User = Depends(require_perm("billing")),
    db: DatabaseManager = Depends(get_initialized_db),
) -> dict[str, Any]:
    product = ProductService(db).find_by_scan_code(code)
    if product is None:
        raise HTTPException(status_code=404, detail=f"No product found matching '{code}'.")
    return serialize_product(product)


@app.post("/api/billing/checkout", status_code=201)
def api_checkout(
    payload: CheckoutPayload,
    user: User = Depends(require_perm("billing")),
    db: DatabaseManager = Depends(get_initialized_db),
) -> dict[str, Any]:
    product_svc = ProductService(db)
    settings = SettingsService(db)
    expired_policy = settings.get_expired_product_policy()
    allow_credit = settings.get_bool("allow_customer_credit", False)

    cart = BillingCart()
    today = date.today()
    for line in payload.items:
        prod = product_svc.get_product(line.product_id)
        if prod.expiry_date and prod.expiry_date < today:
            if expired_policy == "block":
                raise BillingError(
                    f"Sale blocked: '{prod.name}' expired on {prod.expiry_date.isoformat()}."
                )
            if expired_policy == "warn" and not payload.confirm_expired:
                raise BillingError(
                    f"'{prod.name}' expired on {prod.expiry_date.isoformat()}. Confirm expired override to sell."
                )
        cart.add_product(prod, qty=line.quantity)

    sale = BillingService(db).complete_sale(
        cart=cart,
        payment_method=payload.payment_method,
        discount=payload.discount,
        amount_received=payload.amount_received,
        user_id=user.id,
        customer_id=payload.customer_id,
        allow_partial_payment=allow_credit,
        submission_token=payload.submission_token,
    )
    AuditService(db).log_action(
        action="SALE_COMPLETED",
        module="Billing",
        description=f"Completed bill {sale.bill_number} (PKR {sale.grand_total_paisa / 100:.2f})",
        user=user,
    )
    full_sale = BillingService(db).get_sale_with_items(sale.id)
    return serialize_sale(full_sale, include_items=True)


@app.get("/api/sales")
def api_list_sales(
    search: str = "",
    start_date: Optional[str] = None,
    end_date: Optional[str] = None,
    payment_method: Optional[str] = None,
    _user: User = Depends(require_perm("sales_history")),
    db: DatabaseManager = Depends(get_initialized_db),
) -> list[dict[str, Any]]:
    sales = BillingService(db).list_sales(
        search_query=search,
        start_date=parse_opt_date(start_date),
        end_date=parse_opt_date(end_date),
        payment_method=payment_method or None,
    )
    return [serialize_sale(s, include_items=False) for s in sales]


@app.get("/api/sales/{sale_id}")
def api_get_sale(
    sale_id: int,
    _user: User = Depends(require_perm("sales_history")),
    db: DatabaseManager = Depends(get_initialized_db),
) -> dict[str, Any]:
    sale = BillingService(db).get_sale_with_items(sale_id)
    return serialize_sale(sale, include_items=True)


@app.get("/api/sales/{sale_id}/receipt")
def api_get_sale_receipt_text(
    sale_id: int,
    layout: str = "80mm",
    _user: User = Depends(require_perm("sales_history")),
    db: DatabaseManager = Depends(get_initialized_db),
) -> dict[str, str]:
    sale = BillingService(db).get_sale_with_items(sale_id)
    text = ReceiptService(RECEIPTS_DIR).format_text_receipt(sale, layout=layout)
    return {"bill_number": sale.bill_number, "layout": layout, "text": text}


@app.get("/api/sales/{sale_id}/receipt.pdf")
def api_download_sale_receipt_pdf(
    sale_id: int,
    layout: str = "80mm",
    _user: User = Depends(require_perm("sales_history")),
    db: DatabaseManager = Depends(get_initialized_db),
) -> Response:
    sale = BillingService(db).get_sale_with_items(sale_id)
    pdf_path = ReceiptService(RECEIPTS_DIR).generate_pdf_receipt(sale, layout=layout)
    return FileResponse(
        pdf_path,
        media_type="application/pdf",
        filename=f"{sale.bill_number}_{layout}.pdf",
    )


# ---------------------------------------------------------------------------
# Inventory & Stock Adjustments
# ---------------------------------------------------------------------------


@app.get("/api/inventory")
def api_list_inventory(
    search: str = "",
    category_id: Optional[int] = Query(default=None),
    status_filter: str = "All",
    expiry_filter: str = "All",
    sort_by: str = "Name (A-Z)",
    _user: User = Depends(require_perm("inventory")),
    db: DatabaseManager = Depends(get_initialized_db),
) -> list[dict[str, Any]]:
    soon_days = SettingsService(db).get_int("expiry_alert_days", 30)
    rows = InventoryService(db).list_inventory(
        search_query=search,
        category_id=category_id,
        status_filter=status_filter,
        expiry_filter=expiry_filter,
        sort_by=sort_by,
        soon_days=soon_days,
    )
    return [serialize_inventory_item(r) for r in rows]


@app.put("/api/inventory/{product_id}")
def api_quick_update_inventory(
    product_id: int,
    payload: QuickInventoryPayload,
    user: User = Depends(require_perm("inventory")),
    db: DatabaseManager = Depends(get_initialized_db),
) -> dict[str, Any]:
    product = InventoryService(db).quick_update_inventory(
        product_id,
        quantity=payload.quantity,
        purchase_price=payload.purchase_price,
        sale_price=payload.sale_price,
        min_stock_level=payload.min_stock_level,
        reason=payload.reason,
    )
    AuditService(db).log_action(
        action="INVENTORY_UPDATED",
        module="Inventory",
        description=f"Quick updated {product.product_code} stock={product.quantity}",
        user=user,
    )
    return serialize_product(product)


@app.get("/api/inventory/{product_id}/history")
def api_inventory_history(
    product_id: int,
    _user: User = Depends(require_perm("inventory")),
    db: DatabaseManager = Depends(get_initialized_db),
) -> list[dict[str, Any]]:
    entries = InventoryService(db).get_product_stock_history(product_id)
    return [serialize_stock_movement(e) for e in entries]


@app.get("/api/adjustments")
def api_list_adjustments(
    search: str = "",
    adjustment_type: Optional[str] = None,
    _user: User = Depends(require_perm("stock_adjustments")),
    db: DatabaseManager = Depends(get_initialized_db),
) -> list[dict[str, Any]]:
    rows = StockAdjustmentService(db).list_adjustments(
        search_query=search, adjustment_type=adjustment_type or None
    )
    return [serialize_adjustment(r) for r in rows]


@app.post("/api/adjustments", status_code=201)
def api_create_adjustment(
    payload: StockAdjustmentPayload,
    user: User = Depends(require_perm("stock_adjustments")),
    db: DatabaseManager = Depends(get_initialized_db),
) -> dict[str, Any]:
    adj = StockAdjustmentService(db).record_adjustment(
        product_id=payload.product_id,
        adjustment_type=payload.adjustment_type,
        quantity=payload.quantity,
        reason=payload.reason,
    )
    AuditService(db).log_action(
        action="STOCK_ADJUSTED",
        module="Inventory",
        description=f"Adjusted product ID {payload.product_id} ({payload.adjustment_type}: {payload.quantity})",
        user=user,
    )
    return serialize_adjustment(adj)


# ---------------------------------------------------------------------------
# Customers & Suppliers
# ---------------------------------------------------------------------------


@app.get("/api/customers")
def api_list_customers(
    search: str = "",
    _user: User = Depends(get_current_user),
    db: DatabaseManager = Depends(get_initialized_db),
) -> list[dict[str, Any]]:
    return [serialize_customer_summary(c) for c in CustomerService(db).list_customers(search)]


@app.get("/api/customers/{customer_id}")
def api_get_customer(
    customer_id: int,
    _user: User = Depends(require_perm("customers")),
    db: DatabaseManager = Depends(get_initialized_db),
) -> dict[str, Any]:
    return serialize_customer_profile(CustomerService(db).get_customer_profile(customer_id))


@app.post("/api/customers", status_code=201)
def api_create_customer(
    payload: CustomerPayload,
    user: User = Depends(get_current_user),
    db: DatabaseManager = Depends(get_initialized_db),
) -> dict[str, Any]:
    c = CustomerService(db).create_customer(
        CustomerInput(
            name=payload.name,
            phone=payload.phone,
            address=payload.address,
            notes=payload.notes,
        )
    )
    AuditService(db).log_action(
        action="CUSTOMER_CREATED",
        module="Customers",
        description=f"Created customer '{c.name}' ({c.customer_code})",
        user=user,
    )
    return {"id": c.id, "customer_code": c.customer_code, "name": c.name}


@app.put("/api/customers/{customer_id}")
def api_update_customer(
    customer_id: int,
    payload: CustomerPayload,
    user: User = Depends(require_perm("customers")),
    db: DatabaseManager = Depends(get_initialized_db),
) -> dict[str, Any]:
    c = CustomerService(db).update_customer(
        customer_id,
        CustomerInput(
            name=payload.name,
            phone=payload.phone,
            address=payload.address,
            notes=payload.notes,
        ),
    )
    AuditService(db).log_action(
        action="CUSTOMER_UPDATED",
        module="Customers",
        description=f"Updated customer '{c.name}'",
        user=user,
    )
    return {"id": c.id, "customer_code": c.customer_code, "name": c.name}


@app.delete("/api/customers/{customer_id}")
def api_delete_customer(
    customer_id: int,
    user: User = Depends(require_perm("customers")),
    db: DatabaseManager = Depends(get_initialized_db),
) -> dict[str, str]:
    CustomerService(db).delete_customer(customer_id)
    AuditService(db).log_action(
        action="CUSTOMER_DELETED",
        module="Customers",
        description=f"Deleted customer ID {customer_id}",
        user=user,
    )
    return {"status": "deleted"}


@app.get("/api/suppliers")
def api_list_suppliers(
    search: str = "",
    _user: User = Depends(require_perm("suppliers")),
    db: DatabaseManager = Depends(get_initialized_db),
) -> list[dict[str, Any]]:
    return [serialize_supplier_summary(s) for s in SupplierService(db).list_suppliers(search)]


@app.get("/api/suppliers/{supplier_id}")
def api_get_supplier(
    supplier_id: int,
    _user: User = Depends(require_perm("suppliers")),
    db: DatabaseManager = Depends(get_initialized_db),
) -> dict[str, Any]:
    return serialize_supplier_details(SupplierService(db).get_supplier_details(supplier_id))


@app.post("/api/suppliers", status_code=201)
def api_create_supplier(
    payload: SupplierPayload,
    user: User = Depends(require_perm("suppliers")),
    db: DatabaseManager = Depends(get_initialized_db),
) -> dict[str, Any]:
    s = SupplierService(db).create_supplier(
        SupplierInput(
            name=payload.name,
            company_name=payload.company_name,
            phone=payload.phone,
            address=payload.address,
            email=payload.email,
            notes=payload.notes,
        )
    )
    AuditService(db).log_action(
        action="SUPPLIER_CREATED",
        module="Suppliers",
        description=f"Created supplier '{s.name}' ({s.supplier_code})",
        user=user,
    )
    return {"id": s.id, "supplier_code": s.supplier_code, "name": s.name}


@app.put("/api/suppliers/{supplier_id}")
def api_update_supplier(
    supplier_id: int,
    payload: SupplierPayload,
    user: User = Depends(require_perm("suppliers")),
    db: DatabaseManager = Depends(get_initialized_db),
) -> dict[str, Any]:
    s = SupplierService(db).update_supplier(
        supplier_id,
        SupplierInput(
            name=payload.name,
            company_name=payload.company_name,
            phone=payload.phone,
            address=payload.address,
            email=payload.email,
            notes=payload.notes,
        ),
    )
    AuditService(db).log_action(
        action="SUPPLIER_UPDATED",
        module="Suppliers",
        description=f"Updated supplier '{s.name}'",
        user=user,
    )
    return {"id": s.id, "supplier_code": s.supplier_code, "name": s.name}


@app.delete("/api/suppliers/{supplier_id}")
def api_delete_supplier(
    supplier_id: int,
    user: User = Depends(require_perm("suppliers")),
    db: DatabaseManager = Depends(get_initialized_db),
) -> dict[str, str]:
    SupplierService(db).delete_supplier(supplier_id)
    AuditService(db).log_action(
        action="SUPPLIER_DELETED",
        module="Suppliers",
        description=f"Deleted supplier ID {supplier_id}",
        user=user,
    )
    return {"status": "deleted"}


# ---------------------------------------------------------------------------
# Purchases & Purchase Returns
# ---------------------------------------------------------------------------


@app.get("/api/purchases")
def api_list_purchases(
    search: str = "",
    supplier_id: Optional[int] = Query(default=None),
    _user: User = Depends(require_perm("purchases")),
    db: DatabaseManager = Depends(get_initialized_db),
) -> list[dict[str, Any]]:
    rows = PurchaseService(db).list_purchases(search_query=search, supplier_id=supplier_id)
    return [serialize_purchase(p, include_items=False) for p in rows]


@app.get("/api/purchases/{purchase_id}")
def api_get_purchase(
    purchase_id: int,
    _user: User = Depends(require_perm("purchases")),
    db: DatabaseManager = Depends(get_initialized_db),
) -> dict[str, Any]:
    return serialize_purchase(PurchaseService(db).get_purchase(purchase_id), include_items=True)


@app.post("/api/purchases", status_code=201)
def api_create_purchase(
    payload: PurchasePayload,
    user: User = Depends(require_perm("purchases")),
    db: DatabaseManager = Depends(get_initialized_db),
) -> dict[str, Any]:
    p = PurchaseService(db).create_purchase(
        supplier_id=payload.supplier_id,
        items=[
            PurchaseLineInput(
                product_id=it.product_id, quantity=it.quantity, unit_cost=it.unit_cost
            )
            for it in payload.items
        ],
        paid_amount=payload.paid_amount,
        payment_method=payload.payment_method,
        purchase_date=parse_opt_date(payload.purchase_date),
        invoice_number=payload.invoice_number,
        notes=payload.notes,
        update_product_cost=payload.update_product_cost,
        submission_token=payload.submission_token,
    )
    AuditService(db).log_action(
        action="PURCHASE_CREATED",
        module="Purchases",
        description=f"Recorded purchase {p.invoice_number}",
        user=user,
    )
    return serialize_purchase(PurchaseService(db).get_purchase(p.id), include_items=True)


@app.get("/api/purchases/{purchase_id}/returnable")
def api_purchase_returnable(
    purchase_id: int,
    _user: User = Depends(require_perm("purchases")),
    db: DatabaseManager = Depends(get_initialized_db),
) -> list[dict[str, Any]]:
    return [
        serialize_returnable_purchase_item(r)
        for r in PurchaseService(db).get_returnable_items(purchase_id)
    ]


@app.post("/api/purchases/{purchase_id}/returns", status_code=201)
def api_create_purchase_return(
    purchase_id: int,
    payload: PurchaseReturnPayload,
    user: User = Depends(require_perm("purchases")),
    db: DatabaseManager = Depends(get_initialized_db),
) -> dict[str, Any]:
    pr = PurchaseService(db).create_purchase_return(
        purchase_id=purchase_id,
        items=[
            PurchaseReturnLineInput(purchase_item_id=it.purchase_item_id, quantity=it.quantity)
            for it in payload.items
        ],
        reason=payload.reason,
    )
    AuditService(db).log_action(
        action="PURCHASE_RETURNED",
        module="Purchases",
        description=f"Purchase return {pr.return_number} recorded",
        user=user,
    )
    return serialize_purchase_return(pr)


@app.get("/api/purchase-returns")
def api_list_purchase_returns(
    _user: User = Depends(require_perm("purchases")),
    db: DatabaseManager = Depends(get_initialized_db),
) -> list[dict[str, Any]]:
    return [serialize_purchase_return(r) for r in PurchaseService(db).list_purchase_returns()]


@app.get("/api/purchases/{purchase_id}/invoice.pdf")
def api_download_purchase_pdf(
    purchase_id: int,
    _user: User = Depends(require_perm("purchases")),
    db: DatabaseManager = Depends(get_initialized_db),
) -> Response:
    pdf_path = PurchaseService(db).generate_purchase_invoice_pdf(purchase_id)
    return FileResponse(pdf_path, media_type="application/pdf", filename=Path(pdf_path).name)


# ---------------------------------------------------------------------------
# Sales Returns
# ---------------------------------------------------------------------------


@app.get("/api/sales-returns")
def api_list_sales_returns(
    search: str = "",
    _user: User = Depends(require_perm("sales_returns")),
    db: DatabaseManager = Depends(get_initialized_db),
) -> list[dict[str, Any]]:
    return [serialize_sales_return(r) for r in SalesReturnService(db).list_sales_returns(search)]


@app.get("/api/sales/by-bill/{bill_number}/returnable")
def api_sale_returnable_by_bill(
    bill_number: str,
    _user: User = Depends(require_perm("sales_returns")),
    db: DatabaseManager = Depends(get_initialized_db),
) -> dict[str, Any]:
    svc = SalesReturnService(db)
    sale = svc.find_sale_by_bill_number(bill_number)
    full_sale = BillingService(db).get_sale_with_items(sale.id)
    items = svc.get_returnable_items(sale.id)
    return {
        "sale": serialize_sale(full_sale, include_items=False),
        "returnable_items": [serialize_returnable_sale_item(it) for it in items],
    }


@app.post("/api/sales-returns", status_code=201)
def api_create_sales_return(
    payload: SalesReturnPayload,
    user: User = Depends(require_perm("sales_returns")),
    db: DatabaseManager = Depends(get_initialized_db),
) -> dict[str, Any]:
    sr = SalesReturnService(db).create_sales_return(
        sale_id=payload.sale_id,
        items=[
            SalesReturnLineInput(
                sale_item_id=it.sale_item_id,
                quantity=it.quantity,
                condition=it.condition,
            )
            for it in payload.items
        ],
        reason=payload.reason,
        refund_method=payload.refund_method,
        restore_stock=payload.restore_stock,
    )
    AuditService(db).log_action(
        action="SALES_RETURNED",
        module="SalesReturns",
        description=f"Sales return {sr.return_number} created",
        user=user,
    )
    return serialize_sales_return(sr)


# ---------------------------------------------------------------------------
# Expenses
# ---------------------------------------------------------------------------


@app.get("/api/expenses")
def api_list_expenses(
    search: str = "",
    category: Optional[str] = None,
    start_date: Optional[str] = None,
    end_date: Optional[str] = None,
    _user: User = Depends(require_perm("expenses")),
    db: DatabaseManager = Depends(get_initialized_db),
) -> list[dict[str, Any]]:
    rows = ExpenseService(db).list_expenses(
        search_query=search,
        category=category or None,
        start_date=parse_opt_date(start_date),
        end_date=parse_opt_date(end_date),
    )
    return [serialize_expense(e) for e in rows]


@app.post("/api/expenses", status_code=201)
def api_create_expense(
    payload: ExpensePayload,
    user: User = Depends(require_perm("expenses")),
    db: DatabaseManager = Depends(get_initialized_db),
) -> dict[str, Any]:
    exp = ExpenseService(db).create_expense(
        ExpenseInput(
            title=payload.title,
            category=payload.category,
            amount=payload.amount,
            expense_date=parse_opt_date(payload.expense_date),
            payment_method=payload.payment_method,
            description=payload.description,
        )
    )
    AuditService(db).log_action(
        action="EXPENSE_CREATED",
        module="Expenses",
        description=f"Recorded expense '{exp.title}'",
        user=user,
    )
    return serialize_expense(exp)


@app.put("/api/expenses/{expense_id}")
def api_update_expense(
    expense_id: int,
    payload: ExpensePayload,
    user: User = Depends(require_perm("expenses")),
    db: DatabaseManager = Depends(get_initialized_db),
) -> dict[str, Any]:
    exp = ExpenseService(db).update_expense(
        expense_id,
        ExpenseInput(
            title=payload.title,
            category=payload.category,
            amount=payload.amount,
            expense_date=parse_opt_date(payload.expense_date),
            payment_method=payload.payment_method,
            description=payload.description,
        ),
    )
    AuditService(db).log_action(
        action="EXPENSE_UPDATED",
        module="Expenses",
        description=f"Updated expense '{exp.title}'",
        user=user,
    )
    return serialize_expense(exp)


@app.delete("/api/expenses/{expense_id}")
def api_delete_expense(
    expense_id: int,
    user: User = Depends(require_perm("expenses")),
    db: DatabaseManager = Depends(get_initialized_db),
) -> dict[str, str]:
    ExpenseService(db).delete_expense(expense_id)
    AuditService(db).log_action(
        action="EXPENSE_DELETED",
        module="Expenses",
        description=f"Deleted expense ID {expense_id}",
        user=user,
    )
    return {"status": "deleted"}


# ---------------------------------------------------------------------------
# Reports, Exports, Audit Logs & Settings
# ---------------------------------------------------------------------------


@app.get("/api/reports")
def api_reports(
    period: str = "daily",
    start_date: Optional[str] = None,
    end_date: Optional[str] = None,
    _user: User = Depends(require_perm("reports")),
    db: DatabaseManager = Depends(get_initialized_db),
) -> dict[str, Any]:
    svc = ReportsService(db)
    today = date.today()
    if period == "weekly":
        report = svc.get_weekly_report(today)
    elif period == "monthly":
        report = svc.get_monthly_report(today.year, today.month)
    elif period == "custom":
        sd = parse_opt_date(start_date) or (today - timedelta(days=30))
        ed = parse_opt_date(end_date) or today
        report = svc.get_period_report(sd, ed, label=f"{sd.isoformat()} to {ed.isoformat()}")
    else:
        report = svc.get_daily_report(today)

    return {
        "report": serialize_period_report(report),
        "daily_trend": [
            {"label": p.label, "sales": p.sales_paisa / 100.0, "profit": p.profit_paisa / 100.0}
            for p in svc.get_daily_sales_trend(7)
        ],
    }


@app.get("/api/reports/export")
def api_export_report(
    report_type: str = "Sales Report",
    fmt: str = "csv",
    start_date: Optional[str] = None,
    end_date: Optional[str] = None,
    user: User = Depends(require_perm("reports")),
    db: DatabaseManager = Depends(get_initialized_db),
) -> Response:
    out_path = ExportService(db, EXPORTS_DIR).export_report(
        report_type=report_type,
        fmt=fmt,
        start_date=parse_opt_date(start_date),
        end_date=parse_opt_date(end_date),
    )
    AuditService(db).log_action(
        action="REPORT_EXPORTED",
        module="Reports",
        description=f"Exported '{report_type}' as {fmt.upper()}",
        user=user,
    )
    media_map = {
        "csv": "text/csv; charset=utf-8",
        "excel": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        "xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        "pdf": "application/pdf",
    }
    return FileResponse(
        out_path,
        media_type=media_map.get(fmt.lower(), "application/octet-stream"),
        filename=out_path.name,
    )


@app.get("/api/audit-logs")
def api_audit_logs(
    search: str = "",
    module: Optional[str] = None,
    _user: User = Depends(require_perm("audit")),
    db: DatabaseManager = Depends(get_initialized_db),
) -> list[dict[str, Any]]:
    logs = AuditService(db).list_logs(search_query=search, module=module or None, limit=300)
    return [serialize_audit_log(log) for log in logs]


@app.get("/api/settings")
def api_get_settings(
    _user: User = Depends(require_perm("settings")),
    db: DatabaseManager = Depends(get_initialized_db),
) -> dict[str, str]:
    return SettingsService(db).get_all()


@app.put("/api/settings")
def api_update_settings(
    payload: SettingsUpdatePayload,
    user: User = Depends(require_perm("settings")),
    db: DatabaseManager = Depends(get_initialized_db),
) -> dict[str, str]:
    cleaned = {k: str(v) for k, v in payload.settings.items()}
    updated = SettingsService(db).update_settings(cleaned)
    AuditService(db).log_action(
        action="SETTINGS_UPDATED",
        module="Settings",
        description=f"Updated {len(cleaned)} setting keys",
        user=user,
    )
    return updated
