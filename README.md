# THE BIN — Fleet OS (Admin-Configurable Operations & Financial Control)

**Philosophy:** `QUESTION. SIMPLIFY. BUILD.`

Enterprise-grade Fleet Operations & Financial Control Platform built with **FastAPI**, **SQLAlchemy 2.0**, **Alembic**, **PostgreSQL 16 (Supabase-ready) / SQLite**, and **Next.js 15 + React 19 + Tailwind CSS (Vercel-ready)**.

---

## Core Architectural Principles

- **Zero Hardcoded Business Rules:** All SLA cutoffs (e.g. 16:00 / 4 PM), post-cutoff hours (24h), next-load SLA (24h), transit daily benchmark (400 KM/day), idle alert thresholds (24h), idle reasons, attendance statuses, expense categories, payment terms, collection/paid-by parties, vehicle types, approval rules, and rental contract terms are stored in versioned, effective-dated database records (`system_config_versions`, `truck_contracts`) and editable through the **Admin Configuration Centre**.
- **Historical Version Pinning:** Trips pin their effective `sla_config_version_id` & snapshot at creation; daily rentals & settlements reference the contract version effective on the attendance date.
- **Immutability & Financial Accountability:** Decimal (`Numeric(14, 2)`) arithmetic, timezone-aware timestamps, maker-checker enforcement, double-counting guards, non-destructive expense revisions (`trip_expense_revisions`), and auditable `VendorDebitNote` & `VendorLedger` reversal entries.

---

## Implemented Modules

1. **Authentication, 9-Role RBAC & Teams (`/admin`, `/login`)**:
   - Roles: `SUPER_ADMIN`, `ADMIN`, `LOGISTICS_MANAGER`, `TEAM_LEAD`, `LOGISTICS_EXEC`, `GROUND_OPS`, `CENTRAL_OPS`, `ACCOUNTS`, `VENDOR`.
   - Non-admin role escalation blocked; `VENDOR` role strictly scoped to own vehicles, trips, and statements; tenant isolation via JWT + `X-Tenant-ID`.
2. **Admin Configuration Centre (`/admin`)**:
   - Effective-dated SLA & transit rules, idle & attendance policies, expense categories, users/roles/teams, financial period locks, and full version change history.
3. **Calendar-Based Vehicle Attendance & Idle Control (`/fleet`)**:
   - Daily / Weekly / Monthly calendar views + Vehicle / Vendor / Team filters + split operational events (`attendance_split_events`) + mobile vehicle cards.
   - Configurable 24h idle monitoring with persistent mandatory accountability popup (`idle_incidents`) requiring reason selection (and description for `Other`).
   - Daily contractual rental calculations (`daily_rental_calculations`) & auditable `vendor_debit_notes`.
4. **Trip Transaction Recorder, 13-Step Lifecycle & SLA Engine (`/trips`, `/trips/[id]`, `/sla`)**:
   - 13-step structured lifecycle (`TRIP_CREATED` through `FINANCIAL_CLOSURE`), manual/GPS location & odometer updates, configurable Loading/Unloading/Transit/Next-Load SLA engine, and live SLA Monitoring Control Tower.
5. **Trip Expenses & Estimated vs Actual Reconciliation (`/expenses`, `/trips/[id]`)**:
   - 3-layer accounting (Incurred By, Paid By, Financially Responsible Party), non-overwriting revisions, Estimated vs Actual reconciliation reports, and Central Ops verification before obligation creation.
6. **Vendor, Vehicle & Team Ledger + Statements & Exports (`/vendors`, `/vendors/[id]`, `/accounts`)**:
   - Multi-level traceable ledger (`/api/v1/ledger/traceable`), partial payment allocation with over-allocation prevention, reversal entries, 4 Vendor Statement types, acknowledgement workflow (`DRAFT` → `SENT` → `ACKNOWLEDGED` / `DISPUTED` → `RECONCILED`), and **PDF & Excel (`.xlsx`)** exports.

---

## Infrastructure & Hosting Integration

- **Source Control & CI:** GitHub (`HarshhOG/the-bin-fleet-os`) with `.github/workflows/ci.yml` running Alembic migrations, `pytest`, Next.js production build, and TypeScript checks.
- **Database (Supabase PostgreSQL):** `backend/app/core/config.py` and `backend/app/db/session.py` automatically normalize `postgres://` / `postgresql://` URLs to `postgresql+psycopg://`, enable `pool_pre_ping=True`, and disable prepared statements when using Supabase's port `6543` transaction pooler. See `backend/.env.example`.
- **Backend Hosting (Render / Railway / Fly.io):** Ready via `render.yaml`, `backend/Procfile`, `backend/Dockerfile`, and `backend/requirements.txt`. Runs `alembic upgrade head` prior to starting Uvicorn.
- **Frontend Hosting (Vercel):** Root directory `frontend`, framework preset `Next.js`. Set `NEXT_PUBLIC_API_URL` to your FastAPI service URL (e.g., `https://the-bin-fleet-os-api.onrender.com/api/v1`). See `frontend/.env.example`.

---

## Running Locally

### Backend (FastAPI + Alembic + Pytest)
```bash
cd backend
pip install -e ".[dev]"
alembic upgrade head
pytest tests -v
uvicorn app.main:app --reload --port 8000
```

### Frontend (Next.js 15)
```bash
cd frontend
npm install
npm run build
npm run dev
```

### Docker Compose (PostgreSQL 16 + PostGIS + Backend + Frontend)
```bash
docker compose up --build
```
