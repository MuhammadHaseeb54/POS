# ANZISH SHOPPING CENTER – Futuristic Web POS & Retail Business Management Software

Full-stack Point of Sale (POS), Inventory, Purchasing, Customers, Suppliers, Expenses, Financial Reporting, Backup/Recovery Engine, Audit Logging, and Security Web Application built with Python 3, FastAPI, Uvicorn, SQLite (WAL), SQLAlchemy, and a responsive **Dark & Light Glass Bento Web Frontend** for **Anzish Shopping Center** (Cosmetics & General Store).

## Business Information
- **Shop Name:** Anzish Shopping Center
- **Address:** Block 57, Nizamabad, Norang Shah Road, Dera Ghazi Khan, Pakistan
- **Contact:** `03377907400`
- **Currency:** Pakistani Rupees (`PKR`)
- **Application Language:** English

---

## Frontend & UX Features (`web/`, `api/`)

- **Interactive Front Page (Before Sign-In):** Hero showcase featuring a mouse-reactive CSS 3D glass prism, floating particle starfield, scroll-linked parallax depth, scroll-reveal feature cards, modules overview, and store contact banner (`web/index.html`, `web/styles.css`, `web/app.js`).
- **Dark & Light Glass Bento Theme:** Built on `#090E13`, `#24DCFF`, `#59D585`, `#FFD500`, and `#FFFFFF` with instant **Dark / Light Mode** switching persisted in browser storage (`anzish_theme`).
- **Animations & Micro-Interactions:** Custom orbital loader, pointer glow halo, 3D magnetic card tilt, button click ripples, smooth view transitions, and full `@media (prefers-reduced-motion: reduce)` accessibility support.
- **Default User & Switch User Controls:** Remember a default counter username on login, switch active staff accounts from the top-right user menu (`/api/auth/switchable-users`), or toggle Admin **Cashier Preview Mode** cleanly from the header.

---

## Implemented Modules

1. **Authentication, Roles & Password Security (`security/`, `api/`)**
   - Stateless HMAC-SHA256 cookie & Bearer token authentication (`api/deps.py`) for Vercel Serverless compatibility.
   - PBKDF2-HMAC-SHA256 salted password hashing (`260,000` iterations, 16-byte random salt via `security/password.py`).
   - Role-based access control (RBAC) restricting Cashiers to Dashboard (non-profit view), POS Counter, Products (read-only), and Sales History, while reserving Inventory, Adjustments, Purchases, Expenses, Customers, Suppliers, Reports, Audit Logs, User Management, and Settings for Admins.
   - Default seeded administrator account: username `admin` / password `admin123` (change immediately after first login).
2. **Audit Log System (`audit/`)**
   - Append-only `audit_logs` table tracking logins, failed logins, logouts, user management, backups, restores, product/inventory changes, sales/refunds, purchases, report exports, and settings updates with sensitive secret redaction.
   - Web Audit Log viewer (`/api/audit-logs`).
3. **Database Safety & Reliability (`database/connection.py`, `database/migrations.py`)**
   - SQLite `PRAGMA journal_mode=WAL`, `PRAGMA synchronous=FULL`, `PRAGMA foreign_keys=ON`, and `PRAGMA busy_timeout=10000` for file-backed databases.
   - Thread-safe engine lock (`RLock`), WAL passive/truncate checkpoints, integrity checking (`PRAGMA integrity_check`), and atomic transaction helpers (`session_scope()`).
   - Automatic pre-migration safety backup (`Before_Update`) prior to applying idempotent Phase 2 and Phase 3 schema migrations (`apply_phase2_migrations()`).
4. **Backup & Recovery Engine (`backup/`, `recovery/`)**
   - Online SQLite hot backups via `sqlite3.Connection.backup()` into structured subfolders (`Daily/`, `Weekly/`, `Monthly/`, `Manual/`, `Before_Update/`, `Before_Restore/`), with SHA-256 + integrity verification (`verify_backup_file`) and business-data fingerprint deduplication (`last_backup_fingerprint`).
   - Background `BackupScheduler`, Windows USB removable drive support (`usb_backup.py`), local Cloud Sync Folder / optional Google Drive OAuth adapter (`cloud_provider.py`), and verified atomic database restore (`RestoreService`) with automatic `Before_Restore` rollback on failure.
   - CLI backup entrypoint (`python main.py --backup-only`) and crash/unclean shutdown tracking (`SessionShutdownGuard`, `logs/anzish_pos.log`, `logs/diagnostic_crash.log`).
5. **Retail POS & Business Modules (`modules/`)**
   - **Dashboard (`modules/dashboard/service.py`):** Today's Overview, SVG Store Health Score gauge, SVG Sales Over Time line/area chart (`Daily` / `Weekly` / `Monthly`), Live Store Pulse, Stock Readiness & Coverage meters, Smart Store Alerts, and Recent Transactions.
   - **POS Billing & Receipts (`modules/billing/service.py`, `modules/scanner/scanner_service.py`, `modules/receipts/service.py`):** Barcode/QR scan lookup, `Walk-in Customer` or named customer selection, expired-product policy (`warn` / `block`), duplicate-checkout `submission_token` protection, atomic stock & historical cost (`cost_price_paisa`) snapshots, and downloadable `80mm` / `58mm` / `A4` PDF + formatted text receipts.
   - **Products & Categories (`modules/products/`, `modules/categories/`):** Auto-generated product codes (`ANZ-00001`), printable QR/Code128 label service (`label_generator.py`), and 12 default categories with safe reassignment before deletion.
   - **Advanced Inventory & Stock Adjustments (`modules/inventory/`):** Stock/expiry filtering, quick quantity/price updates, movement history, and mandatory-reason permanent stock adjustments.
   - **Purchases & Sales Returns (`modules/purchases/`, `modules/sales_returns/`):** Supplier purchase invoices with A4 PDF export, supplier purchase returns, and customer sales returns with item condition (`Good`, `Damaged`, `Expired`).
   - **Customers, Suppliers, Expenses & Settings (`modules/customers/`, `modules/suppliers/`, `modules/expenses/`, `modules/settings/`):** Full CRUD, customer purchase profiles, supplier payable tracking, 8 expense categories, and configurable store rules.
   - **Reports & Exports (`modules/reports/`):** Daily, Weekly, Monthly, and Custom Date Range financial analytics across **13** report types exported to **CSV**, **Excel (`.xlsx`)**, and **PDF**.

---

## Financial & Profit Calculation Rules

All monetary values are stored in SQLite as integer **paisa** (`1 PKR = 100 paisa`) using `Decimal` arithmetic (`utils/money.py`):
- **Net Sales:** `Gross Revenue - Discounts - Sales Returns`
- **COGS:** Historical `(SaleItem.quantity × SaleItem.cost_price_paisa)` minus returned items' historical cost
- **Gross Profit:** `Net Sales - COGS`
- **Net Profit:** `Gross Profit - Operating Expenses`

---

## Data Storage Paths

- **Local Development (`python main.py` / `uvicorn`):** Data is stored locally inside `data/anzish_pos.db`, `logs/`, `reports/`, and `Anzish_POS_Backups/`. Overridable via `ANZISH_POS_DATA_DIR` or `DATABASE_URL`.
- **Vercel Serverless (`VERCEL=1`):** Writable SQLite, logs, receipts, and exports automatically resolve inside `/tmp/anzish_pos/` (ephemeral serverless storage unless a persistent external database is configured via `DATABASE_URL`).

---

## Development Setup & Running Locally

Install dependencies:

```bash
cd /c/Users/HP/Desktop/POS/anzish_pos
pip install -r requirements.txt
```

Start the Web POS via `main.py` (launches Uvicorn and opens your browser automatically; use `--port 8010` if port `8000` is occupied):

```bash
python main.py --port 8010
```

Or run Uvicorn directly in Git Bash:

```bash
python -m uvicorn api.index:app --reload --port 8010
```

Then open **`http://127.0.0.1:8010`** and sign in with **`admin`** / **`admin123`**.

Run a headless verified SQLite backup:

```bash
python main.py --backup-only
```

---

## Deploying to Vercel via GitHub

The project includes [vercel.json](file:///c:/Users/HP/Desktop/POS/anzish_pos/vercel.json) (routing all traffic to `/api/index` and bundling `web/` + `assets/` via `includeFiles`), [.gitignore](file:///c:/Users/HP/Desktop/POS/anzish_pos/.gitignore), and [.vercelignore](file:///c:/Users/HP/Desktop/POS/anzish_pos/.vercelignore).

1. Commit and push to GitHub (configure `user.name` and `user.email` first if not set):
   ```bash
   git config user.name "<YOUR_NAME>"
   git config user.email "<YOUR_GITHUB_EMAIL>"
   git add .
   git commit -m "Anzish Shopping Center POS ready for Vercel"
   git branch -M main
   git remote add origin https://github.com/<YOUR_USERNAME>/<YOUR_REPO>.git
   git push -u origin main
   ```
2. On [vercel.com](https://vercel.com), click **Add New... -> Project** and import your GitHub repository.
3. If your `.git` repository sits in the parent `POS/` folder, set **Root Directory** to `anzish_pos` (if `anzish_pos` itself is the repo root, keep `./`).
4. Leave **Framework Preset** as **Other**, optionally add `ANZISH_WEB_SECRET` (and optional `DATABASE_URL`) in **Environment Variables**, and click **Deploy**.

---

## Running Automated Tests

```bash
cd /c/Users/HP/Desktop/POS/anzish_pos
python -m pytest tests/ -v
```
