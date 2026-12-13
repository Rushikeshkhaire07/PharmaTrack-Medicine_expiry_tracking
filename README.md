# PharmaTrack: Medicine Expiry Tracking And Alert System

Full end-to-end web application implementing the architecture and methodology from *"Pharmatrack: Medicine Expiry Tracking And Alert System"* (IJARSCT, Vol. 6, Issue 3, October 2026).

## Key Features Implemented
- **Multi-Role User Layer (Section 5.1.1)**:
  - **Household User**: Private home medicine cabinet tracking and expiry alerts.
  - **Medical Shop Owner** & **Pharmacist**: Shared medical-store batch inventory, low-stock tracking, stock checks, and disposal logs.
  - **Administrator**: Full user/role management and system-wide activity audit logs.
- **Expiry Analysis Engine (Sections V & VI)**:
  - Configurable warning threshold (default **4 days** before expiry, customizable per user).
  - Status classification:
    - **Green / Safe**: `remaining_days > warning_days`
    - **Yellow / Warning (Expiring Soon)**: `0 <= remaining_days <= warning_days`
    - **Red / Expired**: `remaining_days < 0`
  - Clear date-explicit alert messages (e.g., `"Paracetamol 500mg will expire on 15 December 2026. Please check the medicine before its expiry date."`).
- **Input Validation & Audit Logging (Sections 5.1.3 & 5.1.4)**:
  - Validates completeness, date formatting, and logical date order (`exp_date > mfg_date`, `quantity >= 0`).
  - Records logins, medicine CRUD, stock checks, disposals, alert acknowledgments, and report exports in `ActivityLog`.
- **Dashboard, Expiry Calendar & Reports (Section VII)**:
  - Summary KPIs (Total, Safe, Expiring Soon, Expired, Low Stock).
  - Interactive monthly Expiry Calendar + Chart.js status/category/horizon charts.
  - Search & filter by name, composition, batch number, category, expiry status, and low stock.
  - CSV report download (`/reports/export.csv`) and print-friendly PDF view.
- **Optional Extensions (Section VIII) & JSON REST API**:
  - Barcode / QR catalog & JSON payload parser (`/extensions/scanner`).
  - OCR packaging label text extractor (`Batch`, `MFG`, `EXP`) with mandatory physical verification notice.
  - REST API under `/api/v1/*` including `/api/v1/health`.

## Quick Start (Local)

```powershell
cd "D:\New Project\pharmatrack"
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe app.py
```

Or run with Waitress (production-grade Windows WSGI server):

```powershell
.\.venv\Scripts\waitress-serve.exe --host=127.0.0.1 --port=5000 app:app
```

Open `http://127.0.0.1:5000` in your browser. Demo accounts are seeded automatically on first boot (`AUTO_SEED_DEMO=true`):
- **Household User**: `anushka@pharmatrack.demo` / `Demo@123`
- **Medical Shop Owner**: `sampada@pharmatrack.demo` / `Demo@123`
- **Pharmacist**: `pranali@pharmatrack.demo` / `Demo@123`
- **Administrator**: `admin@pharmatrack.demo` / `Admin@123`

## Deployment Options

### 1. Render (Blueprint via `render.yaml`)
1. Push `pharmatrack/` to a GitHub repository.
2. In Render, choose **New + -> Blueprint** and select the repo.
3. Render automatically provisions the Python Web Service (`gunicorn --bind 0.0.0.0:$PORT app:app`) and managed PostgreSQL database (`pharmatrack-db`), using `/api/v1/health` as the health check.

### 2. Docker / Docker Compose (App + PostgreSQL)
```bash
docker compose up --build -d
```
App runs at `http://localhost:8000`.

### 3. Railway / Heroku / Gunicorn PaaS
Uses `Procfile` (`web: gunicorn --bind 0.0.0.0:$PORT app:app`) and `DATABASE_URL` environment variable automatically.

## Running Automated Tests (Section IX)
```powershell
.\.venv\Scripts\python.exe -m pytest -v
```
