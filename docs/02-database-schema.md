# **THE BIN Fleet OS — Database Blueprint (PostgreSQL 16 + PostGIS)**

> **Executable DDL:** [001_initial_schema.sql](file:///e:/reconciler/schema/001_initial_schema.sql)

## 1. Architectural Design Decisions

1. **Multi-Tenant from Day One:** Every business, operational, financial, and audit table carries `tenant_id UUID NOT NULL REFERENCES tenants(id)`. All natural business keys (`vehicle_number`, `trip_code`, `vendor_code`, `expense_code`, `payment_code`) are unique scoped by `tenant_id`.
2. **Operational vs. Financial vs. Audit Separation:**
   - Operational tables (`attendance`, `trips`, `trip_stops`, `trip_documents`) never mutate financial settlement balances directly.
   - Financial tables (`trip_expenses`, `financial_obligations`, `payments`, `payment_allocations`, `collections`, `vendor_ledger`, `vendor_settlements`) are linked by explicit foreign keys and `source_entity_type` + `source_entity_id`.
   - Audit history lives in append-only `audit_logs`.
3. **Zero Orphan Financial Records (Golden Rule):**
   - `trip_expenses` enforces `CHECK (trip_id IS NOT NULL OR truck_id IS NOT NULL OR non_trip_auth_ref IS NOT NULL)`.
   - `payments` enforces a linked trip, vendor, customer, employee, or driver.
4. **Non-Destructive Financial Corrections:** Posted payments, allocations, and vendor ledger rows are immutable. Adjustments use counter-entries referencing `reversal_of_payment_id` or `reversal_of_id`.
5. **Versioned Contracts & Non-Overlapping Periods:** `truck_contracts` uses a PostgreSQL `EXCLUDE USING gist` constraint (`excl_truck_contract_dates`) so no two `ACTIVE`/`SUPERSEDED` contract versions for the same truck can overlap in date range.

---

## 2. Core Entity-Relationship Diagram

```mermaid
erDiagram
    TENANTS ||--o{ WAREHOUSES : owns
    TENANTS ||--o{ USERS : has
    TENANTS ||--o{ VENDORS : manages
    TENANTS ||--o{ TRUCKS : manages
    USERS ||--o| EMPLOYEES : maps_to
    VENDORS ||--o{ TRUCKS : owns
    VENDORS ||--o{ VENDOR_SETTLEMENTS : settles
    VENDORS ||--o{ VENDOR_LEDGER : posts
    TRUCKS ||--o{ TRUCK_CONTRACTS : governed_by
    TRUCKS ||--o{ ATTENDANCE : logs_daily
    TRUCKS ||--o{ TRIPS : executes
    TRIPS ||--o{ TRIP_STOPS : visits
    TRIPS ||--o{ TRIP_ASSIGNMENTS : assigns
    TRIPS ||--o{ TRIP_DOCUMENTS : stores
    TRIPS ||--o{ TRIP_EXPENSES : incurs
    TRIPS ||--o{ COLLECTIONS : bills
    TRIPS ||--o{ VERIFICATION_CHECKLISTS : verified_by
    TRIP_EXPENSES ||--o| EMPLOYEE_REIMBURSEMENTS : generates
    TRIP_EXPENSES }o--o| VENDOR_SETTLEMENTS : included_in
    FINANCIAL_OBLIGATIONS ||--o{ PAYMENT_ALLOCATIONS : settled_by
    PAYMENTS ||--o{ PAYMENT_ALLOCATIONS : allocates
    VENDOR_SETTLEMENTS ||--o{ VENDOR_SETTLEMENT_LINES : breaks_down
```

---

## 3. Complete Table Reference

### 3.1 Multi-Tenant, Auth & Organization
| Table | PK | Key Foreign Keys | Purpose & Invariants |
|---|---|---|---|
| `tenants` | `id` | — | Tenant isolation root (`tenant_code`, `currency_code`, `timezone`, `settings_json`). |
| `business_units` | `id` | `tenant_id` | Sub-organizations / business verticals within a tenant. |
| `warehouses` | `id` | `tenant_id`, `business_unit_id` | Operational hubs with `GEOGRAPHY(POINT, 4326)` for PostGIS geofencing. |
| `roles` | `id` | `tenant_id` | Tenant-configurable roles + system roles (`CENTRAL_OPS`, `ACCOUNTS_MGR`, etc.). |
| `permissions` | `id` | — | Global permission catalog (`module_name.action_name`). |
| `role_permissions` | `(role_id, permission_id)` | `role_id`, `permission_id` | Grants permission with `scope_level` (`TENANT`, `WAREHOUSE`, `OWN_ONLY`). |
| `users` | `id` | `tenant_id` | Authentication identities (`UNIQUE(tenant_id, email)`). |
| `user_roles` | `(user_id, role_id)` | `user_id`, `role_id` | Multi-role assignment per user. |
| `employees` | `id` | `tenant_id`, `user_id`, `reporting_manager_id`, `primary_warehouse_id` | Employee HR/ops profile; retained permanently for historical audit attribution even when `is_active = FALSE`. |
| `employee_warehouse_scopes` | `(employee_id, warehouse_id)` | `employee_id`, `warehouse_id` | Multi-warehouse access scope for coordinators and managers. |

### 3.2 Supporting Masters
| Table | PK | Key Foreign Keys | Purpose & Invariants |
|---|---|---|---|
| `expense_categories` | `id` | `tenant_id`, `parent_category_id` | Hierarchical categories & subcategories, `default_liability`, `requires_receipt`, `receipt_threshold_amt`, `accounting_code`. |
| `payment_modes` | `id` | `tenant_id` | `NEFT`, `RTGS`, `IMPS`, `UPI`, `CASH`, `FASTAG`, `FUEL_CARD`, `CHEQUE`, `requires_utr`. |
| `accounting_codes` | `id` | `tenant_id` | Chart of accounts mapping (`ASSET`, `LIABILITY`, `EXPENSE`, `REVENUE`). |
| `customers` | `id` | `tenant_id` | Customer billing details, `credit_days`, `opening_receivable`. |
| `drivers` | `id` | `tenant_id`, `vendor_id` | Driver master (`UNIQUE(tenant_id, license_number)`). |

### 3.3 Fleet, Vendors & Versioned Contracts
| Table | PK | Key Foreign Keys | Purpose & Invariants |
|---|---|---|---|
| `vendors` | `id` | `tenant_id`, `created_by` | Vendor KYC, GSTIN/PAN, bank details, `credit_period_days`, `tds_rate_pct`, `opening_balance`, `status`. |
| `vendor_documents` | `id` | `tenant_id`, `vendor_id` | PAN, GST, cancelled cheque, signed agreement. |
| `trucks` | `id` | `tenant_id`, `vendor_id`, `home_warehouse_id`, `assigned_employee_id` | Permanent vehicle master (`UNIQUE(tenant_id, vehicle_number)`), `tonnage_capacity > 0`, `exit_date >= joining_date`. |
| `truck_documents` | `id` | `tenant_id`, `truck_id` | RC, Insurance, Fitness, Permit, PUC with `expiry_date` for automated alerts. |
| `truck_contracts` | `id` | `tenant_id`, `truck_id`, `vendor_id`, `supersedes_contract_id` | Versioned contract terms (`UNIQUE(tenant_id, contract_code, version_no)`). GiST exclusion prevents overlapping active/superseded date ranges per truck. |

### 3.4 Attendance & Odometer Telemetry
| Table | PK | Key Foreign Keys | Purpose & Invariants |
|---|---|---|---|
| `attendance` | `id` | `tenant_id`, `truck_id`, `warehouse_id`, `assigned_employee_id` | One record per truck per day (`UNIQUE(tenant_id, truck_id, attendance_date)`). Generated `daily_km = closing - opening`, `CHECK (closing >= opening)`, `consecutive_idle_days`. |
| `odometer_logs` | `id` | `tenant_id`, `truck_id`, `trip_id`, `attendance_id` | Unified odometer audit trail capturing manual readings alongside `gps_reading_km` and generated `discrepancy_km`. |

### 3.5 Trip Lifecycle & Responsibility Matrix
| Table | PK | Key Foreign Keys | Purpose & Invariants |
|---|---|---|---|
| `trips` | `id` | `tenant_id`, `truck_id`, `vendor_id`, `contract_id`, `customer_id`, `origin_warehouse_id`, `primary_driver_id` | Master trip record (`UNIQUE(tenant_id, trip_code)`). Stores 3 independent statuses: `operational_status`, `verification_status`, `financial_status`. Generated `total_km = ending_km - starting_km`. |
| `trip_stops` | `id` | `tenant_id`, `trip_id`, `warehouse_id` | Supports multiple loading, unloading, transit, and checkpost points (`UNIQUE(trip_id, stop_sequence)`). |
| `trip_drivers` | `id` | `tenant_id`, `trip_id`, `driver_id` | Supports driver handovers / co-drivers during a single trip. |
| `trip_assignments` | `id` | `tenant_id`, `trip_id`, `employee_id` | Records each of the 7 trip responsibilities individually. Partial unique index `uq_trip_active_responsibility` ensures 1 active owner per responsibility per trip while preserving history on reassignment. |
| `trip_documents` | `id` | `tenant_id`, `trip_id`, `stop_id` | LR, Invoice, E-Way Bill, POD, Weight Slip, Toll Receipt with verification tracking. |

### 3.6 Expenses, Obligations, Payments, Collections & Settlements
| Table | PK | Key Foreign Keys | Purpose & Invariants |
|---|---|---|---|
| `trip_expenses` | `id` | `tenant_id`, `trip_id`, `truck_id`, `vendor_id`, `category_id`, `subcategory_id`, `payment_mode_id`, `included_in_vendor_settlement_id` | Separates `incurred_by_*`, `paid_by_*`, and `responsible_party`. Carries `duplicate_hash` for duplicate detection and `included_in_vendor_settlement_id` to prevent double-counting. |
| `financial_obligations` | `id` | `tenant_id`, `trip_id`, `truck_id`, `vendor_id`, `customer_id`, `employee_id`, `driver_id` | Feeds the 4 Accounts queues (`queue_type`). Generated `outstanding_amount = amount_due - amount_settled`, `CHECK (amount_settled <= amount_due)`. |
| `payments` | `id` | `tenant_id`, `payment_mode_id`, `reversal_of_payment_id`, linked entity FKs | Actual cash/bank/UPI/FASTag movements. Supports partial/multi-obligation allocation via generated `unallocated_amount = amount - allocated_amount`. |
| `payment_allocations` | `id` | `tenant_id`, `payment_id`, `obligation_id` | Many-to-many join between payments and obligations; supports reversals without deleting allocation history. |
| `collections` | `id` | `tenant_id`, `trip_id`, `customer_id`, `collection_owner_id`, `obligation_id` | Customer receivable tracking per trip; supports partial payments and credit notes (`outstanding_amount = expected - collected - credit_note`). |
| `employee_reimbursements` | `id` | `tenant_id`, `trip_expense_id`, `obligation_id` | Tracks driver/employee out-of-pocket reimbursement claims (`UNIQUE(tenant_id, trip_expense_id)`). |
| `vendor_settlements` | `id` | `tenant_id`, `vendor_id`, `obligation_id`, `superseded_by_id` | Monthly vendor settlement header (`UNIQUE(tenant_id, vendor_id, billing_year, billing_month, version_no)`). Supports locking (`is_locked`) and versioned reopening. |
| `vendor_settlement_lines` | `id` | `tenant_id`, `settlement_id`, `truck_id`, `contract_id`, `trip_id`, `trip_expense_id` | Full truck-by-truck & trip-by-trip breakdown with `calculation_snapshot` JSONB preserving exact contract rates used. |
| `vendor_ledger` | `id` | `tenant_id`, `vendor_id`, `trip_id`, `truck_id`, `reversal_of_id` | Append-only financial subledger enforcing `CHECK ((debit > 0 AND credit = 0) OR (credit > 0 AND debit = 0))`. |
| `reconciliations` | `id` | `tenant_id`, `obligation_id`, `payment_id` | Bank/statement matching audit record. |
| `period_locks` | `id` | `tenant_id`, `locked_by`, `reopened_by` | Tenant-level monthly accounting period lock (`UNIQUE(tenant_id, billing_year, billing_month)`). |

### 3.7 Central Ops, Exceptions & Audit
| Table | PK | Key Foreign Keys | Purpose & Invariants |
|---|---|---|---|
| `verification_checklists` | `id` | `tenant_id`, `trip_id`, `verifier_id` | Central Ops control room header per trip (`11` checks). |
| `verification_items` | `id` | `checklist_id` | Individual pass/fail/N/A state for each of the 11 checks. |
| `operational_exceptions` | `id` | `tenant_id`, `assigned_to_emp_id`, `escalated_to_emp_id` | Automated alerts & escalations (missing attendance, idle ageing, GPS/odometer mismatch, duplicate expense, overdue collection, contract expiry). |
| `notification_rules` | `id` | `tenant_id` | Configurable thresholds & escalation hours per tenant. |
| `audit_logs` | `id` | `tenant_id`, `actor_user_id`, `approved_by` | Immutable `old_values` / `new_values` JSONB history with `reason`, `ip_address`, `request_id`. |

---

## 4. Database Integrity & Trigger Guardrails (Implementation Notes)

When implementing migrations in PostgreSQL/Alembic, add these 4 database triggers on top of [001_initial_schema.sql](file:///e:/reconciler/schema/001_initial_schema.sql):
1. **`trg_immutable_posted_financials`**: Blocks `UPDATE` (on financial amount/party/date columns) and `DELETE` on `payments` (when `status IN ('POSTED', 'PARTIALLY_ALLOCATED', 'ALLOCATED', 'RECONCILED')`), `vendor_ledger`, and `audit_logs`.
2. **`trg_sync_allocation_totals`**: Inside the same DB transaction when inserting or reversing `payment_allocations`, atomically recalculates `payments.allocated_amount` and `financial_obligations.amount_settled` (and transitions statuses `PARTIALLY_ALLOCATED` / `ALLOCATED`, `PARTIALLY_SETTLED` / `SETTLED`), raising an exception if limits are exceeded.
3. **`trg_block_locked_period_mutations`**: Rejects inserts/updates to `trip_expenses` or `vendor_settlements` in a month where `period_locks.is_locked = TRUE` unless explicitly executed under an authorized reopening transaction.
4. **`trg_prevent_inactive_assignments`**: Prevents creating `trips` or `trucks` referencing a `vendor` whose `status != 'ACTIVE'`, or creating `trips` referencing a `truck` whose `status != 'ACTIVE'`.
