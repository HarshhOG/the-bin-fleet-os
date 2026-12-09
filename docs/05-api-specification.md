# **THE BIN Fleet OS — REST API Specification (FastAPI v1.0)**

## 1. API Conventions & Security Headers

- **Base Path:** `/api/v1`
- **Authentication:** `Authorization: Bearer <JWT>` (RS256/HS256, short-lived access token + refresh rotation).
- **Multi-Tenant Isolation:** Every request resolves `tenant_id` from JWT claims (verified against `X-Tenant-ID` if provided); all SQL queries execute with `tenant_id = :tenant_id` (and PostgreSQL Row-Level Security optional defense-in-depth).
- **Idempotency:** All financial mutation endpoints (`POST /payments`, `POST /payments/{id}/allocations`, `POST /settlements/generate`, `POST /payments/{id}/reverse`) **require** an `Idempotency-Key: <uuid>` header to guarantee zero duplicate postings on network retries.
- **Pagination & Filtering:** `?page=1&page_size=25&sort_by=created_at&sort_dir=desc` returning `{ "items": [...], "total": 142, "page": 1, "page_size": 25 }`.
- **Standard Error Envelope:**
  ```json
  {
    "error": {
      "code": "TRIP_CLOSURE_BLOCKED",
      "message": "Trip BIN-TRP-2026-00001 cannot be financially closed.",
      "details": [
        { "gate": "EXPENSE_LINES_REVIEWED", "status": "FAILED", "pending_count": 1 }
      ],
      "request_id": "req_01J..."
    }
  }
  ```

---

## 2. Complete Endpoint Catalog

### 2.1 Auth, Users, Employees & Admin
| Method | Endpoint | Permission | Description |
|---|---|---|---|
| `POST` | `/auth/login` | Public | Authenticate user, issue JWT + tenant/role claims |
| `POST` | `/auth/refresh` | Authenticated | Rotate refresh token |
| `GET` | `/me/tasks` | Authenticated | Personalized task queue (pending PODs, collections, idle trucks, verification/accounts items) |
| `GET/POST` | `/employees` | `admin.employees.manage` | List/create employee accounts & warehouse scopes |
| `GET/PATCH` | `/employees/{employee_id}` | `admin.employees.manage` | Update employee profile/deactivate (retains history) |
| `GET` | `/employees/{employee_id}/performance` | `reports.pnl_export` | Trips created/completed, POD rate, collection SLA, reconciliation TAT |
| `GET` | `/audit-logs` | `admin.audit_logs.view` | Query immutable `audit_logs` by `entity_type`, `entity_id`, `actor_user_id`, date range |

### 2.2 Vendors, Trucks & Versioned Contracts
| Method | Endpoint | Permission | Description |
|---|---|---|---|
| `GET/POST` | `/vendors` | `fleet.truck.view` / `fleet.truck.manage` | List/register vendors with KYC & bank details |
| `GET/PATCH` | `/vendors/{vendor_id}` | `fleet.truck.manage` | View vendor profile or update status (`ACTIVE`, `ON_HOLD`, etc.) |
| `GET/POST` | `/trucks` | `fleet.truck.view` / `fleet.truck.manage` | List/onboard trucks (blocks inactive vendor) |
| `GET` | `/trucks/{truck_id}/overview` | `fleet.truck.view` | Unified Truck Detail (master, active contract, attendance summary, recent trips, ledger) |
| `POST` | `/trucks/{truck_id}/documents` | `fleet.truck.manage` | Upload RC, Insurance, Fitness, Permit, PUC |
| `GET/POST` | `/trucks/{truck_id}/contracts` | `fleet.contract.manage` | List contract versions / create new contract draft |
| `POST` | `/contracts/{contract_id}/amend` | `fleet.contract.manage` | Create `version_no + 1` without mutating historical locked months |
| `POST` | `/contracts/{contract_id}/approve` | `fleet.contract.manage` | Activate contract version & supersede prior version cleanly |

### 2.3 Attendance & Odometer Telemetry
| Method | Endpoint | Permission | Description |
|---|---|---|---|
| `GET` | `/attendance` | `fleet.truck.view` | Attendance calendar / daily matrix with missing & idle-ageing flags |
| `POST` | `/attendance` | `attendance.submit` | Submit daily truck attendance (`closing >= opening` enforced) |
| `POST` | `/attendance/{attendance_id}/approve` | `attendance.approve` | Approve or reject daily attendance |
| `GET` | `/attendance/exceptions` | `fleet.truck.view` | List missing attendance & 1d/2d/3+d idle ageing exceptions |
| `POST` | `/telemetry/gps-odometer-sync` | System / Integration | Ingest GPS KM logs & raise `ODOMETER_GPS_MISMATCH` if delta exceeds threshold |

### 2.4 Trip Management & Responsibility Matrix
| Method | Endpoint | Permission | Description |
|---|---|---|---|
| `GET/POST` | `/trips` | `trip.create_execute` | List trips / create trip (`BIN-TRP-YYYY-NNNNN`, validates active truck & vendor) |
| `GET` | `/trips/{trip_id}` | `fleet.truck.view` | Full trip detail (stops, drivers, 7 assignments, docs, expenses, obligations, closure gates) |
| `POST` | `/trips/{trip_id}/stops` | `trip.create_execute` | Add/update multi-point loading/unloading stops |
| `PUT` | `/trips/{trip_id}/assignments` | `trip.assign_roles` | Set/reassign individual employee responsibilities in `trip_assignments` |
| `POST` | `/trips/{trip_id}/stage-transition` | `trip.create_execute` | Transition `operational_status` (`LOADING → IN_TRANSIT → UNLOADED → SUBMITTED`) |
| `POST` | `/trips/{trip_id}/documents` | `trip.create_execute` | Upload LR, Invoice, E-Way Bill, POD |
| `POST` | `/trips/{trip_id}/documents/{doc_id}/verify` | `central_ops.checklist` | Verify/reject POD or shipping document |

### 2.5 Expenses & Duplicate Control
| Method | Endpoint | Permission | Description |
|---|---|---|---|
| `GET/POST` | `/expenses` | `expense.submit` | List/create 3-layer expense (`trip_id` / `truck_id` / `non_trip_auth_ref` required) |
| `POST` | `/expenses/check-duplicate` | `expense.submit` | Pre-flight `duplicate_hash` check |
| `PATCH` | `/expenses/{expense_id}` | `expense.submit` | Edit/resubmit only while `PENDING` or `CORRECTION_REQUIRED` |

### 2.6 Central Ops Control Room
| Method | Endpoint | Permission | Description |
|---|---|---|---|
| `GET` | `/central-ops/queue` | `central_ops.checklist` | Trips awaiting verification (`PENDING_CENTRAL_OPS`, `IN_REVIEW`, `PARTIALLY_APPROVED`, `ESCALATED`) |
| `GET` | `/central-ops/trips/{trip_id}/checklist` | `central_ops.checklist` | Get 11-point interactive checklist + all expense lines |
| `PUT` | `/central-ops/trips/{trip_id}/checklist/{check_code}` | `central_ops.checklist` | Update single check (`PASSED`, `FAILED`, `NOT_APPLICABLE`) |
| `POST` | `/central-ops/expenses/{expense_id}/verify` | `expense.verify_line` | Line-item decision (`APPROVED` with `approved_amount`, `REJECTED`, `CORRECTION_REQUIRED`, `ESCALATED`) |
| `POST` | `/central-ops/trips/{trip_id}/finalize-verification` | `central_ops.checklist` | Complete trip verification (`APPROVED`, `PARTIALLY_APPROVED`, `REJECTED`, `CORRECTION_REQUIRED`, `ESCALATED`) |

### 2.7 Accounts Queues, Payments, Collections & Closure
| Method | Endpoint | Permission | Description |
|---|---|---|---|
| `GET` | `/accounts/queues/{queue_type}` | `accounts.payment.create` | Query `VENDOR_PAYABLE`, `REIMBURSEMENT`, `CUSTOMER_RECEIVABLE`, `COMPANY_EXPENSE` |
| `GET/POST` | `/payments` | `accounts.payment.create` | List/record payment or advance (requires `Idempotency-Key` & business link) |
| `POST` | `/payments/{payment_id}/approve` | `accounts.payment.approve` | Maker-checker approval (`approved_by != processed_by`) → `POSTED` |
| `POST` | `/payments/{payment_id}/allocations` | `accounts.payment.create` | Allocate payment across one or more `financial_obligations` atomically |
| `POST` | `/payments/{payment_id}/reverse` | `accounts.payment.reverse` | Post counter-reversal entry with mandatory `reason` |
| `GET/POST` | `/collections` | `accounts.collection.update` | List/record customer collections & credit notes (supports partial collections) |
| `POST` | `/collections/{collection_id}/exception` | `accounts.payment.approve` | Formally approve outstanding receivable exception for trip closure |
| `GET` | `/trips/{trip_id}/closure-eligibility` | `accounts.payment.create` | Evaluate all 7 trip financial closure gates |
| `POST` | `/trips/{trip_id}/financial-close` | `trip.financial_close` | Close trip financially (`financial_status = 'CLOSED'`) if all 7 gates pass |

### 2.8 Vendor Ledger, Settlements & Period Locks
| Method | Endpoint | Permission | Description |
|---|---|---|---|
| `GET` | `/vendors/{vendor_id}/ledger` | `accounts.payment.create` | Running `vendor_ledger` statement with filters |
| `POST` | `/settlements/generate` | `settlement.generate` | Run backend `CalculationEngine` to generate monthly draft settlement |
| `GET` | `/settlements/{settlement_id}` | `settlement.generate` | Full truck-by-truck & trip-by-trip breakdown |
| `POST` | `/settlements/{settlement_id}/approve-lock` | `settlement.approve_lock` | Maker-checker approve & lock period (`is_locked = TRUE`) |
| `POST` | `/settlements/{settlement_id}/reopen` | `settlement.reopen` | Authorized reopen with `reopen_reason`; creates `version_no + 1` |

### 2.9 Dashboards, Analytics & Migration
| Method | Endpoint | Permission | Description |
|---|---|---|---|
| `GET` | `/reports/fleet-pnl` | `reports.pnl_export` | Monthly truck cost, revenue, contribution, cost/KM, utilisation %, idle cost |
| `GET` | `/reports/vendor-exposure` | `reports.pnl_export` | Consolidated vendor balances, advances, payables |
| `GET` | `/reports/receivables-ageing` | `reports.pnl_export` | Customer collection ageing buckets |
| `POST` | `/migrations/import/{entity_type}` | `admin.employees.manage` | Validated bulk onboarding import (trucks, vendors, contracts, opening balances) |

---

## 3. Sample Key Payloads

### 3.1 Create 3-Layer Expense (`POST /api/v1/expenses`)
```json
{
  "trip_id": "a9c8f102-...",
  "category_id": "cat-loading-uuid",
  "description": "Unloading & loading labour at Hub 2",
  "amount": "1500.00",
  "expense_date": "2026-09-18",
  "incurred_by_type": "DRIVER",
  "incurred_by_id": "drv-uuid",
  "paid_by_type": "DRIVER",
  "paid_by_id": "drv-uuid",
  "paid_to": "Sri Sai Loading Contractor",
  "payment_mode_id": "mode-cash-uuid",
  "responsible_party": "NINJACART",
  "receipt_url": "s3://bin-docs/receipts/exp-001.jpg"
}
```

### 3.2 Allocate Payment Across Multiple Obligations (`POST /api/v1/payments/{id}/allocations`)
```json
{
  "allocations": [
    { "obligation_id": "obl-settlement-uuid", "allocated_amount": "100000.00" },
    { "obligation_id": "obl-trip-exp-uuid", "allocated_amount": "19668.00" }
  ]
}
```
Response (`201 Created`):
```json
{
  "payment_id": "pay-uuid",
  "total_allocated": "119668.00",
  "unallocated_amount": "0.00",
  "payment_status": "ALLOCATED",
  "updated_obligations": [
    { "obligation_id": "obl-settlement-uuid", "outstanding_amount": "0.00", "status": "SETTLED" },
    { "obligation_id": "obl-trip-exp-uuid", "outstanding_amount": "0.00", "status": "SETTLED" }
  ]
}
```

### 3.3 Trip Closure Eligibility Check (`GET /api/v1/trips/{id}/closure-eligibility`)
```json
{
  "trip_code": "BIN-TRP-2026-00001",
  "eligible_for_closure": false,
  "gates": [
    { "code": "UNLOADING_CONFIRMED", "passed": true },
    { "code": "POD_VERIFIED", "passed": true },
    { "code": "COLLECTION_SATISFIED", "passed": false, "detail": "Outstanding ₹12,500.00 without approved exception" },
    { "code": "ALL_EXPENSES_REVIEWED", "passed": true },
    { "code": "OBLIGATIONS_RECONCILED", "passed": true },
    { "code": "PAYMENTS_SETTLED", "passed": true },
    { "code": "ZERO_OPEN_EXCEPTIONS", "passed": true }
  ]
}
```
