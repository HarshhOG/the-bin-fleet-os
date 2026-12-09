# **THE BIN Fleet OS — Workflow, State Machines & RBAC Specification (v1.0)**

## 1. Dual-Track Trip State Machines (Operational vs. Verification vs. Financial)

A trip has **three independent state dimensions** stored on `trips`:
1. `operational_status` — Physical movement & execution.
2. `verification_status` — Central Ops control room audit.
3. `financial_status` — Accounts reconciliation & settlement closure.

> **Core Invariant:** Transitioning `operational_status` to `UNLOADED` or `OPERATIONALLY_COMPLETED` **never** transitions `financial_status` to `CLOSED`.

### 1.1 Operational Lifecycle (`trips.operational_status`)
```
CREATED ──► LOADING ──► IN_TRANSIT ──► UNLOADED ──► SUBMITTED ──► OPERATIONALLY_COMPLETED
   │           │            │
   └───────────┴────────────┴──► CANCELLED (only before UNLOADED; requires reason)
```
| Transition | Actor | Pre-Conditions / Guards |
|---|---|---|
| `CREATED → LOADING` | Ops Coordinator / Fleet Exec | Truck `status = 'ACTIVE'`, Vendor `status = 'ACTIVE'`, `primary_driver_id` assigned, `starting_km` recorded. |
| `LOADING → IN_TRANSIT` | Ops Coordinator / Fleet Exec | At least 1 `LOADING` stop has `departed_at` & `loaded_quantity > 0`; required dispatch docs (`LR` or `EWAY_BILL`) uploaded. |
| `IN_TRANSIT → UNLOADED` | Ops Coordinator / Fleet Exec | All `UNLOADING` stops have `arrived_at`, `unloaded_quantity >= 0`, `ending_km >= starting_km`, `unloading_completed_at` set. Triggers automated request for POD & expense completion. |
| `UNLOADED → SUBMITTED` | Ops Coordinator / Load Arranger | `trip_documents` contains at least 1 `POD`; all 7 `trip_assignments` responsibilities populated (`POD_SUBMISSION`, `CUSTOMER_COLLECTION`, `RECONCILIATION`, `CENTRAL_OPS_VERIFICATION`, etc.). Sets `verification_status = 'PENDING_CENTRAL_OPS'`. |
| `SUBMITTED → OPERATIONALLY_COMPLETED` | System / Fleet Exec | Physical delivery confirmed (`pod_received = TRUE`). Operational work complete; financial lifecycle continues independently. |

### 1.2 Central Ops Verification Lifecycle (`trips.verification_status`)
```
NOT_SUBMITTED ──► PENDING_CENTRAL_OPS ──► IN_REVIEW ──┬──► APPROVED
                                                      ├──► PARTIALLY_APPROVED
                                                      ├──► CORRECTION_REQUIRED ──► IN_REVIEW
                                                      ├──► REJECTED
                                                      └──► ESCALATED ──► IN_REVIEW
```
- **Line-Item Expense Rule:** Central Ops verifies each `trip_expenses` row independently (`PENDING → APPROVED | REJECTED | CORRECTION_REQUIRED | ESCALATED`).
  - Example: 10 expenses on a trip → 8 `APPROVED`, 1 `REJECTED`, 1 `CORRECTION_REQUIRED` (awaiting receipt).
  - Trip `verification_status` becomes `PARTIALLY_APPROVED`.
  - **Only the 8 `APPROVED` expense rows** immediately generate/update `financial_obligations` and enter the Accounts reconciliation queues.
  - The 1 `CORRECTION_REQUIRED` item returns to the submitter's task queue (`My Tasks`) without blocking verified lines.
- **11-Point Checklist:** All 11 `verification_items` must be `PASSED` (or `NOT_APPLICABLE` with notes) before `trips.verification_status` can transition to `APPROVED`.

### 1.3 Financial Closure Lifecycle (`trips.financial_status`)
```
OPEN ──► PARTIALLY_RECONCILED ──► READY_FOR_CLOSURE ──► CLOSED ──► REOPENED (Authorized Manager only)
```
**7 Mandatory Closure Gates (`READY_FOR_CLOSURE → CLOSED`):**
1. **Unloading Confirmed:** `trips.operational_status IN ('UNLOADED', 'SUBMITTED', 'OPERATIONALLY_COMPLETED')` AND `unloading_completed_at IS NOT NULL`.
2. **POD Verified:** `trips.pod_received = TRUE` AND `trips.pod_verified = TRUE` (at least one `trip_documents` with `document_type = 'POD'` and `verification_status = 'VERIFIED'`).
3. **Collection Satisfied or Exception-Approved:** For revenue trips (`expected_revenue_amt > 0`), `collections.status IN ('COLLECTED')` OR (`collections.status IN ('PARTIALLY_COLLECTED', 'PENDING', 'OVERDUE')` AND `collections.exception_approved_by IS NOT NULL`). A pending collection is **never** silently treated as collected.
4. **All Expense Lines Reviewed:** Zero rows in `trip_expenses` for `trip_id` with `verification_status IN ('PENDING', 'CORRECTION_REQUIRED', 'ESCALATED')`.
5. **Obligations Reconciled:** Every `financial_obligations` row linked to `trip_id` has a corresponding `reconciliations` record or settlement allocation.
6. **Payments Settled or Authorized Exception:** Every non-reversed `financial_obligations` row linked to `trip_id` has `status IN ('SETTLED', 'EXCEPTION_APPROVED')`.
7. **Zero Unresolved Exceptions:** Zero `operational_exceptions` for `entity_id = trip_id` (or its expenses/collections) with `status IN ('OPEN', 'ACKNOWLEDGED', 'IN_PROGRESS', 'ESCALATED')`.

---

## 2. Accounts & Settlement Workflows

### 2.1 Four Accounts Work Queues
| Queue (`obligation_queue_type`) | Triggered When | Source Entities | Settlement Action |
|---|---|---|---|
| **1. `VENDOR_PAYABLE`** | Monthly vendor settlement approved OR vendor-funded/reimbursable trip expense approved | `vendor_settlements`, `trip_expenses` | Record `PAYMENT_MADE` (`VENDOR_SETTLEMENT`) and allocate via `payment_allocations` |
| **2. `REIMBURSEMENT`** | Expense paid by `DRIVER` or `EMPLOYEE` where `responsible_party = 'NINJACART'` is `APPROVED` | `employee_reimbursements`, `trip_expenses` | Pay beneficiary (`DRIVER` / `EMPLOYEE`) and allocate |
| **3. `CUSTOMER_RECEIVABLE`** | Revenue trip created/unloaded with `expected_revenue_amt > 0` | `collections` | Record `CUSTOMER_COLLECTION`, update `collected_amount` / `credit_note_amount` |
| **4. `COMPANY_EXPENSE`** | Expense paid directly by `NINJACART` (`FUEL_CARD`, `FASTAG`, `UPI`, `NEFT`) OR `ADVANCE` issued | `trip_expenses`, `payments` (`is_advance = TRUE`) | Match against bank/FASTag/fuel statement (`reconciliations`) or adjust advance against incurred expenses |

### 2.2 Maker-Checker & Non-Destructive Corrections
1. **Maker-Checker Separation:**
   - Creating a `payments` record sets `processed_by = current_user`, `status = 'PENDING_APPROVAL'`.
   - Approving (`status = 'APPROVED' → 'POSTED'`) requires a **different user** (`approved_by != processed_by`) with `accounts.payment.approve` permission.
   - Same maker-checker separation applies to `vendor_settlements` (`generated_by != approved_by`) and `period_locks` reopening.
2. **Reversals & Adjustments:**
   - Once a `payments` row reaches `POSTED` or `RECONCILED`, amounts/parties cannot be edited.
   - To correct an error: create a counter-payment with `classification_type = 'REVERSAL'`, `reversal_of_payment_id = original.id`, mandatory `reason`, and `approved_by != processed_by`. Mark `payment_allocations.is_reversed = TRUE` and recalculate obligation outstanding balances atomically.

### 2.3 Period Locking & Historical Contract Accuracy
- **Monthly Settlement Lock:** When `vendor_settlements.status` moves to `APPROVED_LOCKED`, `is_locked = TRUE` and `period_locks` marks `(tenant_id, year, month)` locked for that vendor/period.
- **Reopening Protocol:** Only `ACCOUNTS_MANAGER` or `TENANT_ADMIN` can invoke `POST /settlements/{id}/reopen` with a mandatory `reopen_reason`. System marks old settlement `SUPERSEDED` (preserving its `calculation_snapshot` and ledger entries intact), creates `version_no + 1` in `DRAFT`, and posts delta adjustment entries rather than mutating historical rows.
- **Contract Amendment Safety:** Amending `truck_contracts` sets `effective_to` on the old version (`SUPERSEDED`) and creates a new row (`version_no + 1`) starting on the new effective date. Already-locked past months continue referencing the old `contract_id`.

---

## 3. Employee RBAC Permission Matrix

| Capability / Permission Code | Fleet Exec / Ops Coord | Load Arranger | Driver / Field Staff | Central Ops Verifier | Accounts Exec | Accounts Manager | Management / Auditor | Tenant Admin |
|---|---|---|---|---|---|---|---|---|
| `fleet.truck.view` | ✅ | ✅ | Own | ✅ | ✅ | ✅ | ✅ | ✅ |
| `fleet.truck.manage` | ✅ | ❌ | ❌ | ❌ | ❌ | ❌ | ❌ | ✅ |
| `fleet.contract.manage` | ✅ (Draft) | ❌ | ❌ | ✅ (Approve) | ❌ | ✅ (Approve) | ❌ | ✅ |
| `attendance.submit` | ✅ | ❌ | ❌ | ❌ | ❌ | ❌ | ❌ | ✅ |
| `attendance.approve` | ✅ (Mgr) | ❌ | ❌ | ✅ | ❌ | ❌ | ❌ | ✅ |
| `trip.create_execute` | ✅ | ✅ (Load) | View/POD | ❌ | ❌ | ❌ | ❌ | ✅ |
| `trip.assign_roles` | ✅ | ❌ | ❌ | ✅ | ❌ | ❌ | ❌ | ✅ |
| `expense.submit` | ✅ | ✅ | ✅ | ❌ | ✅ (Direct) | ❌ | ❌ | ✅ |
| `expense.verify_line` | ❌ | ❌ | ❌ | ✅ | ❌ | ❌ | ❌ | ✅ |
| `central_ops.checklist` | ❌ | ❌ | ❌ | ✅ | ❌ | ❌ | ❌ | ✅ |
| `accounts.payment.create` | ❌ | ❌ | ❌ | ❌ | ✅ | ✅ | ❌ | ✅ |
| `accounts.payment.approve` | ❌ | ❌ | ❌ | ❌ | ❌ | ✅ | ❌ | ✅ |
| `accounts.payment.reverse` | ❌ | ❌ | ❌ | ❌ | ❌ | ✅ | ❌ | ✅ |
| `accounts.collection.update` | ✅ (Coord) | ❌ | ❌ | ❌ | ✅ | ✅ | ❌ | ✅ |
| `settlement.generate` | ❌ | ❌ | ❌ | ❌ | ✅ | ✅ | ❌ | ✅ |
| `settlement.approve_lock` | ❌ | ❌ | ❌ | ❌ | ❌ | ✅ | ❌ | ✅ |
| `settlement.reopen` | ❌ | ❌ | ❌ | ❌ | ❌ | ✅ (2-person) | ❌ | ✅ |
| `trip.financial_close` | ❌ | ❌ | ❌ | ❌ | ✅ (Req) | ✅ | ❌ | ✅ |
| `reports.pnl_export` | Warehouse | ❌ | ❌ | ✅ | ✅ | ✅ | ✅ | ✅ |
| `admin.audit_logs.view` | ❌ | ❌ | ❌ | ✅ (Scoped) | ❌ | ✅ | ✅ | ✅ |

---

## 4. Automated Workflow & Escalation Rules

Executed by the Redis + worker background service using tenant-configurable `notification_rules`:

| # | Trigger Event | Condition / Timing | Automated System Action |
|---|---|---|---|
| 1 | `VEHICLE_CREATED` | On `trucks` insert | Prompt/initialize `truck_contracts` draft; initialize document expiry watch. |
| 2 | `CONTRACT_EXPIRING` | `effective_to - CURRENT_DATE <= 15 days` | Notify Fleet Executive & Vendor Manager. |
| 3 | `DOCUMENT_EXPIRING` | `truck_documents.expiry_date - CURRENT_DATE <= 30 days` | Create alert; escalate at 7 days / expired. |
| 4 | `MISSING_ATTENDANCE` | Daily cutoff (e.g., 11:00 AM IST) with no `attendance` row for `ACTIVE` truck | Create `operational_exceptions` (`MISSING_ATTENDANCE`); notify assigned employee. |
| 5 | `IDLE_VEHICLE_24H` | `attendance.status = 'PRESENT_IDLE'` OR (`PRESENT_WORKING` with 0 active trips) for 1 day | Set `consecutive_idle_days = 1`; notify assigned employee. |
| 6 | `IDLE_VEHICLE_48H` | `consecutive_idle_days >= 2` | Escalate `operational_exceptions` (`IDLE_TRUCK_AGEING`) to Fleet Executive; flag 3+ days to Central Ops. |
| 7 | `ODOMETER_GPS_MISMATCH` | `abs(manual_km - gps_km) > max(10 km, 5%)` | Flag `ODOMETER_GPS_MISMATCH` exception for Central Ops review. |
| 8 | `TRIP_CREATED` | On `trips` insert | Generate sequential `BIN-TRP-YYYY-NNNNN`; assign initial responsibilities. |
| 9 | `TRIP_UNLOADED` | `operational_status = 'UNLOADED'` | Task notification to `POD_SUBMISSION` owner & expense submitter. |
| 10 | `TRIP_SUBMITTED` | `operational_status = 'SUBMITTED'` | Enqueue trip in Central Ops Control Room (`PENDING_CENTRAL_OPS`). |
| 11 | `EXPENSE_DUPLICATE` | Matching `duplicate_hash` found | Raise `DUPLICATE_EXPENSE` warning/exception before approval. |
| 12 | `EXPENSE_VERIFIED` | `trip_expenses.verification_status = 'APPROVED'` | Create/update `financial_obligations` (and `employee_reimbursements` if applicable). |
| 13 | `EXPENSE_REJECTED` | `verification_status IN ('REJECTED', 'CORRECTION_REQUIRED')` | Return to `submitted_by` task queue with remarks. |
| 14 | `PAYMENT_RECORDED` | `payment_allocations` inserted | Atomically reduce `financial_obligations.outstanding_amount` & post `vendor_ledger` if vendor-related. |
| 15 | `COLLECTION_OVERDUE` | `CURRENT_DATE > collections.due_date` and `outstanding_amount > 0` | Transition `collections.status = 'OVERDUE'`; escalate to `CUSTOMER_COLLECTION` owner & Accounts. |
| 16 | `MONTH_END_SETTLEMENT` | Monthly scheduler (1st of next month) | Generate draft `vendor_settlements` per vendor with truck/trip line items. |
| 17 | `TRIP_CLOSURE_READY` | All 7 closure gates satisfied | Mark `trips.financial_status = 'READY_FOR_CLOSURE'`; notify Accounts for closure sign-off. |
