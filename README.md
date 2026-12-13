# PharmaTrack: Medicine Expiry Tracking And Alert System

Full end-to-end web application implementing the architecture and methodology 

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
 
    PharmaTrack Architechture
    <img width="1266" height="1198" alt="image" src="https://github.com/user-attachments/assets/ea3627c5-02d0-4e53-b3f2-6df829b006bd" />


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
- **Household User**: `Rushi@pharmatrack.demo` / `Demo@123`
- **Medical Shop Owner**: `anushka@pharmatrack.demo` / `Demo@123`
- **Pharmacist**: `pranali@pharmatrack.demo` / `Demo@123`
- **Administrator**: `admin@pharmatrack.demo` / `Admin@123`

## Streamlit App

The repository also includes a Streamlit interface that reuses the existing database models, expiry engine, and audit services. Run it locally with:

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m streamlit run streamlit_app.py
```

Streamlit mode disables demo-account seeding. Users can register from the sign-in screen. To create the initial administrator, configure `BOOTSTRAP_ADMIN_EMAIL` and `BOOTSTRAP_ADMIN_PASSWORD` in the environment or Streamlit secrets; the password must be at least 12 characters. Optional `BOOTSTRAP_ADMIN_NAME` and `BOOTSTRAP_ADMIN_ORGANIZATION` set the profile fields.

### Deploy on Streamlit Community Cloud

1. Ensure the latest code is pushed to GitHub.
2. In [Streamlit Community Cloud](https://share.streamlit.io/), create an app from `Rushikeshkhaire07/pharmatrack`, select the `main` branch, and set the app file to `streamlit_app.py`.
3. In the app's **Advanced settings → Secrets**, add the database URL and bootstrap administrator credentials, for example:

   ```toml
   DATABASE_URL = "postgresql://USER:PASSWORD@HOST:5432/DATABASE"
   BOOTSTRAP_ADMIN_EMAIL = "admin@example.com"
   BOOTSTRAP_ADMIN_PASSWORD = "use-a-unique-password-of-at-least-12-characters"
   BOOTSTRAP_ADMIN_NAME = "PharmaTrack Administrator"
   ```

   Use a managed PostgreSQL database for persistent production data. Community Cloud's local filesystem is not persistent across app restarts, so its default SQLite database is suitable only for local testing.
4. Deploy the app. After the first start, sign in with the configured bootstrap administrator and register other users from the app.

Never commit actual credentials or `.streamlit/secrets.toml` to GitHub. Streamlit mode deliberately disables the seeded demo accounts so their public sample passwords cannot be used on the deployed site. The original Flask app remains available with `python app.py`.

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
