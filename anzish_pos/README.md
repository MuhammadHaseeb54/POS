# ANZISH SHOPPING CENTER – Web POS & Retail Business Management Software

Point of Sale (POS), Inventory, Purchasing, Customers, Suppliers, Expenses, Financial Reporting, Backup/Recovery Engine, Audit Logging, and Security Web Application built with Python 3, FastAPI, Uvicorn, SQLite (WAL), SQLAlchemy, and a Soft-Pink HTML/CSS/JS Frontend for **Anzish Shopping Center** (Cosmetics & General Store).

## Business Information
- **Shop Name:** Anzish Shopping Center
- **Address:** Block 57, Nizamabad, Norang Shah Road, Dera Ghazi Khan, Pakistan
- **Contact:** `03377907400`
- **Currency:** Pakistani Rupees (`PKR`)
- **Application Language:** English

---

## Implemented Modules

1. **Authentication, User Roles & Password Security (`security/`, `api/`)**
   - Web login screen (`web/index.html`) supporting `Admin` and `Cashier` roles with stateless HMAC-SHA256 cookies for Vercel Serverless compatibility.
   - PBKDF2-HMAC-SHA256 salted password hashing (`260,000` iterations, 16-byte random salt via `security/password.py`).
   - Role-based access control (RBAC) restricting Cashiers to Dashboard (non-profit view), POS Billing, Products (read-only), and Sales History while reserving Inventory, Adjustments, Purchases, Expenses, Customers, Suppliers, Reports, Audit Logs, User Management, and Settings for Admins.
   - Default seeded administrator account: username `admin` / password `admin123` (change immediately after first login).
2. **Audit Log System (`audit/`)**
   - Append-only `audit_logs` table tracking login/logout events, failed logins, user changes, manual/scheduled backups, database restores, product/inventory changes, sales/refunds, purchases, and settings updates with sensitive secret redaction.
   - Web Audit Log viewer (`web/app.js`, `/api/audit-logs`).
3. **Database Safety & Reliability (`database/connection.py`, `database/migrations.py`)**
   - SQLite `PRAGMA journal_mode=WAL`, `PRAGMA synchronous=FULL`, `PRAGMA foreign_keys=ON`, and `PRAGMA busy_timeout=10000` for file-backed databases.
   - Thread-safe engine lock (`RLock`), WAL passive/truncate checkpoints, integrity checks (`PRAGMA integrity_check`), and atomic transaction helpers (`session_scope()`).
   - Automatic pre-migration safety backup (`Before_Update`) prior to applying idempotent Phase 2 and Phase 3 schema migrations (`apply_phase2_migrations()`, `apply_phase3_migrations()`).
4. **Automatic & Manual Backup System (`backup/`)**
   - Online SQLite hot backups via Python's `sqlite3.Connection.backup()` API into structured subfolders (`Daily/`, `Weekly/`, `Monthly/`, `Manual/`, `Before_Update/`, `Before_Restore/`).
   - Post-backup verification (`verify_backup_file`) checking file existence, SHA-256 digest, `PRAGMA integrity_check`, and core table readability.
   - Business-data fingerprint deduplication (`last_backup_fingerprint`) so scheduled backups skip unchanged idle periods without creating empty duplicate files.
   - Background `BackupScheduler` daemon honoring configurable intervals (`Off`, `Hourly`, `Every 4 Hours`, `Every 12 Hours`, `Daily`, `Weekly`, `Monthly`) and retention counts.
   - One-click **Backup to USB** with Windows removable-drive detection (`usb_backup.py`).
   - Optional **Cloud Backup** abstraction (`cloud_provider.py`): automatic sync to a local Google Drive / OneDrive Desktop sync folder, plus a Google Drive OAuth API adapter (`GoogleDriveAPIProvider`) when user OAuth client credentials are supplied.
   - CLI backup entrypoint (`AnzishPOS.exe --backup-only` or `python main.py --backup-only`) for headless scheduled backups.
5. **Data Recovery & Power-Failure Protection (`recovery/`)**
   - Safe verified restore (`RestoreService`): verifies the selected backup first, creates a `Before_Restore` snapshot of the current database, safely disposes active SQLite connections and WAL sidecar files, restores atomically, reinitializes the engine, and automatically rolls back on failure.
   - `SessionShutdownGuard` (`.session_active.json`) detects unclean shutdowns / power losses on next launch and prompts a non-intrusive status notice without deleting data.
   - Rotating logs (`logs/anzish_pos.log`, `logs/diagnostic_crash.log`) with sensitive credential/token redaction and friendly global Tkinter/Python exception dialogs.
6. **Dashboard, Billing, Inventory, Purchases, Customers, Suppliers, Expenses & Reports (`modules/`)**
   - **Dashboard (`modules/dashboard/`)**: Real-time KPI cards, role-filtered profit visibility, backup health status banner, multi-period Matplotlib charts, low-stock/expiry alerts, and recent sales.
   - **POS Billing (`modules/billing/`, `modules/scanner/`)**: USB barcode/QR scanning, `Walk-in Customer` or named customer selection, expired-product warnings/blocking, duplicate checkout token protection, atomic stock & cost snapshot commits, and thermal/A4 PDF receipts (`modules/receipts/`).
   - **Products & Categories (`modules/products/`, `modules/categories/`)**: Auto-generated product codes (`ANZ-00001`), printable QR/Code128 labels, read-only view for Cashiers, and 12 default categories.
   - **Advanced Inventory & Stock Adjustments (`modules/inventory/`)**: Configurable `min_stock_level`, expiry filters, chronological stock history, and mandatory-reason stock adjustments.
   - **Purchases & Returns (`modules/purchases/`)** and **Sales History & Returns (`modules/billing/history_view.py`, `modules/sales_returns/`)**.
   - **Customers (`modules/customers/`)**, **Suppliers (`modules/suppliers/`)**, **Expenses (`modules/expenses/`)**, and **Settings (`modules/settings/`)**.
   - **Reports & Exports (`modules/reports/`)**: Daily/Weekly/Monthly/Custom Date Range analytics across 13 report types exported to **PDF** (ReportLab), **Excel** (`.xlsx` via `openpyxl`), and **CSV**.

---

## Backup & Data Storage Architecture

When running from source (`python main.py`), data is stored inside the project directory (`data/anzish_pos.db`, `logs/`, `Anzish_POS_Backups/`).  
When packaged as the frozen Windows executable (`AnzishPOS.exe`), persistent business data is stored **outside** the application installation directory so upgrades never overwrite live shop data (unless overridden via `ANZISH_POS_DATA_DIR`):

- **Database & Session Files:** `%LOCALAPPDATA%\AnzishShoppingCenterPOS\data\anzish_pos.db`
- **Diagnostic Logs:** `%LOCALAPPDATA%\AnzishShoppingCenterPOS\logs\`
- **Default Backup Root:** `%USERPROFILE%\Documents\Anzish_POS_Backups\`
  - `Daily/` — Automatic daily / interval backups
  - `Weekly/` — Automatic weekly backups
  - `Monthly/` — Automatic monthly backups
  - `Manual/` — User-triggered backups
  - `Before_Update/` — Automatic snapshots before schema migrations
  - `Before_Restore/` — Safety snapshot created before restoring a backup

---

## Restore Procedure

1. Sign in as **Admin** and navigate to **Backup & Recovery** in the sidebar.
2. Locate the desired backup in the verified backup history table (or click **Browse External Backup File...** to pick a `.db` file from a USB drive or external folder).
3. Click **Restore Selected Backup** and confirm the warning prompt.
4. The application automatically:
   - Verifies integrity (`PRAGMA integrity_check`) and core tables on the source backup.
   - Saves a `Before_Restore` snapshot of the current database.
   - Closes database connections, restores the verified database safely, reinitializes SQLAlchemy, and records an audit entry.
   - If restoration fails at any step, it rolls back using the `Before_Restore` snapshot.

> **Note on Hardware Failures:** SQLite WAL + local scheduled backups minimize data loss during power outages or software crashes, but cannot protect against physical drive failure unless copies exist on external storage. Always pair local backups with periodic **Backup to USB** and/or a synced **Cloud Sync Folder**.

---

## USB Backup & Optional Cloud Setup

### USB Backup
1. Insert a removable USB flash drive into Windows.
2. Open **Backup & Recovery** -> **Backup to USB** (or configure a USB path under **Settings**).
3. Select the detected removable drive; the application creates a verified backup copy in `<USB_DRIVE>\Anzish_POS_Backups\`.

### Cloud Backup
- **Sync Folder Mode (Recommended, Zero API Setup):** Install OneDrive Desktop or Google Drive for Desktop on Windows, then set the **Cloud Sync Folder** path in **Backup & Recovery** or **Settings** (e.g., `C:\Users\<User>\OneDrive\AnzishBackups`). Every verified backup can copy cleanly into that synced folder.
- **Google Drive OAuth API Mode (`GoogleDriveAPIProvider`):** Requires your own Google Cloud OAuth desktop `credentials.json` file (optional dependencies `google-api-python-client`, `google-auth-oauthlib`). If no credentials file is configured, the provider safely reports `Not Configured` rather than simulating uploads.

---

## Development Setup & Running the Web POS

Install dependencies:

```bash
cd anzish_pos
pip install -r requirements.txt
```

Run via `main.py` (starts Uvicorn and opens `http://127.0.0.1:8000`):

```bash
cd anzish_pos
python main.py
```

Or run Uvicorn directly (recommended with auto-reload during development):

```bash
cd anzish_pos
uvicorn api.index:app --reload --port 8000
```

Run headless CLI backup from source:

```bash
cd anzish_pos
python main.py --backup-only
```

---

## Deploying to Vercel via GitHub

The repository includes a FastAPI Web POS layer (`api/index.py`, `api/deps.py`) and pink-themed browser frontend (`web/index.html`, `web/styles.css`, `web/app.js`) configured via `vercel.json`, `.gitignore`, and `.vercelignore`.

1. Initialize Git inside `anzish_pos/` and push to your GitHub repository (`.gitignore` automatically excludes local `.db` databases, backups, and logs):
   ```bash
   cd anzish_pos
   git init
   git add .
   git commit -m "Anzish Shopping Center Web POS ready for Vercel"
   git branch -M main
   git remote add origin https://github.com/<YOUR_USERNAME>/<YOUR_REPO>.git
   git push -u origin main
   ```
2. On [vercel.com](https://vercel.com), click **Add New Project**, import your GitHub repository, keep the root directory set to where `vercel.json` lives (`anzish_pos` if pushed from parent, or `.` if `anzish_pos` is the repo root), and click **Deploy**.
3. *(Optional)* Set environment variable `ANZISH_WEB_SECRET` in Vercel Project Settings -> Environment Variables for production cookie signing.

> **Important Storage Note on Vercel:** By default (`VERCEL=1`), the serverless app stores SQLite inside `/tmp/anzish_pos/data/anzish_pos.db`, so data resets automatically when Vercel serverless instances recycle. For permanent cloud persistence, configure an external database via `DATABASE_URL`.

---

## Running Automated Tests

```bash
cd anzish_pos
python -m pytest tests/ -v
```
