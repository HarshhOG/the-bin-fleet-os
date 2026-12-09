# **THE BIN Fleet OS — Product Requirements & Screen Specification (v1.0)**

## 1. Product Vision & Foundational Rules

**THE BIN Fleet OS** is a centralized, multi-user, multi-tenant-ready fleet operations and financial control platform covering the full lifecycle:

> **Vehicle onboarding → Daily attendance → Trip creation → Trip execution → Expense recording → Central Ops verification → Accounts reconciliation → Payment → Financial closure.**

### 1.1 Confirmed Business Rules
| Business Rule | System Enforcement |
|---|---|
| **Rental calculation** | Contract-specific (`truck_contracts` versioned per period: fixed monthly, daily, prorated, trip-based, hybrid minimum guarantee, included KM, extra KM rate). |
| **Idle / absent treatment** | Individual truck contract (`idle_treatment`, `idle_billable_pct`, `free_idle_days_per_month`, `absent_treatment`, `absent_penalty_amount/multiplier`). |
| **Trip closure** | `trips.operational_status` is decoupled from `trips.financial_status`. Financial closure requires POD + collection/approved outstanding + expense review + obligation reconciliation + payment settlement. |
| **Financial tracking** | Four-party tracking: **Ninjacart (Company) + Vendor + Employee + Driver** across expenses, advances, reimbursements, payables, and receivables. |

### 1.2 The Golden Rule
**No financial transaction may exist without a traceable business reference.**
- Every `trip_expenses` row must reference `trip_id`, `truck_id`, or `non_trip_auth_ref` (enforced via `chk_expense_traceable_ref`).
- Every `payments` row must reference at least one linked entity (`linked_trip_id`, `linked_vendor_id`, `linked_customer_id`, `linked_employee_id`, or `linked_driver_id`).
- Every `financial_obligations` row must carry `source_entity_type` + `source_entity_id`.

---

## 2. Navigation Architecture & Phase-1 MVP Scope

### 2.1 Full Application Navigation (10 Primary Modules)
1. **Dashboard** (`/dashboard`) — Personalized task queue, fleet position, financial control KPIs
2. **Fleet Management** (`/fleet`) — Truck master, contracts, documents, vehicle detail
3. **Trip Management** (`/trips`) — Trip creation, 6-stage execution, responsibility matrix, detail view
4. **Attendance & Utilisation** (`/attendance`) — Daily truck status, odometer logs, idle ageing & calendar
5. **Vendors & Employees** (`/vendors`, `/employees`) — Vendor master/ledger, employee profiles & activity KPIs
6. **Expenses & Payments** (`/expenses`, `/payments`) — Classified expense register, payment register, advances
7. **Accounts & Reconciliation** (`/accounts`) — 4 Accounts work queues, allocations, trip closure gate, settlements
8. **Documents & POD** (`/documents`) — Central POD, LR, invoice, e-way bill, RC/insurance expiry tracker
9. **Reports & Analytics** (`/reports`) — Truck P&L, cost/KM, vendor exposure, employee SLA, Redash/exports
10. **Administration** (`/admin`) — Tenants, warehouses, users, RBAC roles/permissions, expense categories, notification rules, audit viewer

### 2.2 Phase-1 First Deliverable (6 Interconnected MVP Screens)
Before building analytics and external telematics, the first engineering milestone delivers these 6 interconnected screens:
1. **Login & User Dashboard**
2. **Fleet Register** (Trucks, Vendors, Contracts, Attendance & Rental)
3. **Trip Register** (Creation, Execution, Responsibilities & POD)
4. **Expense Register** (Classified Expenses, Payer/Liability, Receipts & Verification)
5. **Vendor Ledger** (Monthly Rent, Advances, Expenses, Penalties & Settlement)
6. **Accounts Control** (4 Work Queues, Reconciliation, Collections, Payments & Trip Closure)

---

## 3. Master Dropdowns & Enumerations

All UI dropdowns bind strictly to PostgreSQL enum types in [001_initial_schema.sql](file:///e:/reconciler/schema/001_initial_schema.sql):

| Dropdown / Status | Allowed Values |
|---|---|
| **Truck Status** (`truck_status`) | `ACTIVE`, `INACTIVE`, `MAINTENANCE`, `DECOMMISSIONED` |
| **Ownership Type** (`ownership_type`) | `VENDOR_OWNED`, `COMPANY_OWNED`, `LEASED`, `MARKET_ADHOC` |
| **Vehicle Type** | `14FT`, `17FT`, `20FT`, `22FT`, `32FT_SXL`, `32FT_MXL`, `REEFER`, `LCV`, `PICKUP` |
| **Vendor Status** (`vendor_status`) | `ACTIVE`, `INACTIVE`, `BLACKLISTED`, `ON_HOLD` |
| **Rental Model** (`rental_model_type`) | `FIXED_MONTHLY`, `DAILY_RATE`, `PRORATED_MONTHLY`, `TRIP_BASED`, `HYBRID_MIN_GUARANTEE` |
| **Idle Treatment** (`idle_treatment_type`) | `BILLABLE_FULL`, `BILLABLE_PARTIAL`, `NON_BILLABLE`, `FREE_DAYS_THEN_NON_BILLABLE` |
| **Absent Treatment** (`absent_treatment_type`) | `PRO_RATA_DEDUCTION`, `FIXED_PENALTY_PER_DAY`, `MULTIPLIER_PENALTY`, `NO_DEDUCTION` |
| **Contract Status** (`contract_status`) | `DRAFT`, `ACTIVE`, `SUPERSEDED`, `EXPIRED`, `TERMINATED` |
| **Attendance Status** (`attendance_status`) | `PRESENT_WORKING`, `PRESENT_IDLE`, `ABSENT`, `MAINTENANCE`, `BREAKDOWN`, `STANDBY` |
| **Trip Type** (`trip_type`) | `DEDICATED_CONTRACT`, `ADHOC_MARKET`, `INTER_WAREHOUSE`, `CUSTOMER_DELIVERY`, `RETURN_EMPTY` |
| **Trip Operational Status** | `CREATED`, `LOADING`, `IN_TRANSIT`, `UNLOADED`, `SUBMITTED`, `OPERATIONALLY_COMPLETED`, `CANCELLED` |
| **Trip Verification Status** | `NOT_SUBMITTED`, `PENDING_CENTRAL_OPS`, `IN_REVIEW`, `CORRECTION_REQUIRED`, `PARTIALLY_APPROVED`, `APPROVED`, `REJECTED`, `ESCALATED` |
| **Trip Financial Status** | `OPEN`, `PARTIALLY_RECONCILED`, `READY_FOR_CLOSURE`, `CLOSED`, `REOPENED` |
| **Trip Stop Type** (`trip_stop_type`) | `LOADING`, `UNLOADING`, `TRANSIT_HUB`, `CHECKPOST` |
| **Trip Responsibility** | `TRIP_CREATION`, `LOAD_ARRANGEMENT`, `VEHICLE_COORDINATION`, `POD_SUBMISSION`, `CUSTOMER_COLLECTION`, `RECONCILIATION`, `CENTRAL_OPS_VERIFICATION` |
| **Party Type** (`party_type`) | `NINJACART`, `VENDOR`, `DRIVER`, `EMPLOYEE`, `CUSTOMER`, `OTHER` |
| **Expense Category** | `Fuel`, `Toll`, `Loading`, `Unloading`, `RTO`, `En-route`, `Vehicle`, `Driver`, `Detention`, `Other` |
| **Expense Verification Status** | `PENDING`, `APPROVED`, `REJECTED`, `CORRECTION_REQUIRED`, `ESCALATED` |
| **Payment Classification** | `NINJACART_DIRECT`, `VENDOR_DIRECT`, `DRIVER_PAID`, `EMPLOYEE_PAID`, `ADVANCE`, `VENDOR_SETTLEMENT`, `CUSTOMER_COLLECTION`, `REFUND`, `REVERSAL` |
| **Payment Modes** | `NEFT`, `RTGS`, `IMPS`, `UPI`, `CASH`, `FASTAG`, `FUEL_CARD`, `CHEQUE` |
| **Accounts Queue Type** | `VENDOR_PAYABLE`, `REIMBURSEMENT`, `CUSTOMER_RECEIVABLE`, `COMPANY_EXPENSE` |
| **Settlement Status** | `DRAFT`, `PENDING_OPS_REVIEW`, `PENDING_ACCOUNTS_APPROVAL`, `APPROVED_LOCKED`, `PARTIALLY_PAID`, `PAID`, `REOPENED`, `SUPERSEDED` |

---

## 4. Screen-by-Screen Field Specification

### Screen 1: Login & Personalized User Dashboard (`/login`, `/dashboard`)
**Purpose:** Role-scoped entry point surfacing immediate personal action queues and live fleet/financial status.

- **Login Fields:** `email` (required, RFC-5322), `password` (required), `tenant_code` (optional/subdomain resolved), MFA OTP (if `mfa_enabled = true`).
- **Dashboard Widgets (Role-Filtered):**
  1. **My Task Queue:** Assigned trips awaiting POD (`POD_SUBMISSION`), pending collections (`CUSTOMER_COLLECTION`), assigned idle trucks (`PRESENT_IDLE` > 24h), rejected expenses (`CORRECTION_REQUIRED`), Central Ops verification queue, Accounts reconciliation queue.
  2. **Fleet Live Summary:** Count by `attendance.status` (`PRESENT_WORKING`, `PRESENT_IDLE`, `ABSENT`, `MAINTENANCE`, `BREAKDOWN`, `STANDBY`, plus `MISSING_ATTENDANCE`).
  3. **Exception Alerts:** Idle 1d / 2d / 3+d ageing, odometer vs GPS discrepancies, expiring contracts/RC/insurance, overdue customer collections.
  4. **Financial Snapshot:** Month-to-date Accrued Rental, Pending Vendor Payables, Pending Reimbursements, Overdue Receivables, Trips Awaiting Financial Closure.

---

### Screen 2: Fleet Register & Truck Detail (`/fleet`, `/fleet/:truckId`)
**Purpose:** Single permanent vehicle record with seamless tabs for Overview, Contracts (Versioned), Attendance Calendar, Trips, Odometer Logs, Expenses, and Monthly Rental/Payout History.

#### 2A. Truck Master Create/Edit Form
| Section | Field Label | DB Column | Type | Required | Validation / Rules |
|---|---|---|---|---|---|
| Identification | Vehicle Number | `trucks.vehicle_number` | Text | Yes | Uppercase Indian reg format regex, unique per tenant |
| Identification | Vehicle Type | `trucks.vehicle_type` | Dropdown | Yes | Enum/Master list |
| Identification | Tonnage Capacity | `trucks.tonnage_capacity` | Decimal | Yes | `> 0` (MT) |
| Ownership | Ownership Type | `trucks.ownership` | Dropdown | Yes | `ownership_type` |
| Ownership | Vendor | `trucks.vendor_id` | Searchable Select | Yes | Must be `vendors.status = 'ACTIVE'` |
| Operations | Home Warehouse | `trucks.home_warehouse_id` | Select | Yes | Active warehouse in tenant |
| Operations | Assigned Employee | `trucks.assigned_employee_id` | Select | Yes | Active employee |
| Operations | Joining Date | `trucks.joining_date` | Date | Yes | Default today |
| Operations | Exit Date | `trucks.exit_date` | Date | No | `>= joining_date` |
| Operations | Current Odometer (KM) | `trucks.current_odometer_km` | Decimal | Yes | `>= 0` |
| Operations | GPS Device ID | `trucks.gps_device_id` | Text | No | Optional telematics link |
| Status | Truck Status | `trucks.status` | Dropdown | Yes | `truck_status` |
| Documents | RC / Insurance / Fitness / Permit / PUC | `truck_documents.*` | Multi-row Upload | Recommended | `document_type`, `document_number`, `issued_on`, `expiry_date`, `file_url` |

#### 2B. Truck Contract Configuration Modal / Tab (`truck_contracts`)
- **Fields:** `contract_code`, `effective_from`, `effective_to`, `rental_model`, `monthly_rent`, `daily_rent`, `contract_period_days`, `included_km`, `extra_km_rate`, `prorate_included_km` (bool), `idle_treatment`, `idle_billable_pct`, `free_idle_days_per_month`, `absent_treatment`, `absent_penalty_amount`, `absent_penalty_multiplier`, `maintenance_billable` (bool), `breakdown_billable` (bool), `standby_billable` (bool), `fuel_included_in_rent` (bool), `driver_included_in_rent` (bool), `toll_included_in_rent` (bool), `amendment_reason`.
- **Rules:** Date ranges cannot overlap another `ACTIVE`/`SUPERSEDED` contract for the same truck (`excl_truck_contract_dates`). Amending an active contract creates `version_no + 1` and sets the prior version to `SUPERSEDED` with `effective_to` set cleanly without altering already-locked monthly settlements.

---

### Screen 3: Attendance & Utilisation Calendar (`/attendance`)
**Purpose:** Daily status capture decoupled from trip creation, feeding idle ageing alerts and monthly rental calculation.

- **Grid / Calendar Controls:** Filter by Date, Warehouse, Vendor, Assigned Employee, Attendance Status, Missing Attendance Only.
- **Daily Attendance Entry Fields (`attendance`):**
  - `attendance_date` (Date, required)
  - `truck_id` (required, active truck)
  - `status` (`PRESENT_WORKING`, `PRESENT_IDLE`, `ABSENT`, `MAINTENANCE`, `BREAKDOWN`, `STANDBY`)
  - `opening_odometer_km` (Decimal `>= 0`; defaults to previous day closing odometer)
  - `closing_odometer_km` (Decimal `>= opening_odometer_km`)
  - `daily_km` (Auto-computed read-only: `closing - opening`)
  - `warehouse_id` (Location/warehouse)
  - `idle_or_absent_reason` (Required if status != `PRESENT_WORKING`)
  - `assigned_employee_id` (Responsible coordinator)
  - `remarks` (Text)
  - `approval_status` / `approved_by` (Read-only audit/approval controls)
- **Automated Indicators:**
  - Badge: `MISSING ATTENDANCE` (if active truck has no entry by cutoff time).
  - Badge: `IDLE EXCEPTION (1d / 2d / 3+d)` (if `PRESENT_IDLE` or `PRESENT_WORKING` without an active trip).

---

### Screen 4: Trip Register & Trip Detail (`/trips`, `/trips/:tripId`)
**Purpose:** Complete 6-stage operational execution, multi-stop & multi-driver support, 7-role responsibility matrix, documentation, and dual-status visibility.

#### 4A. Trip Creation & Execution Form (`trips`, `trip_stops`, `trip_assignments`, `trip_drivers`, `trip_documents`)
| Group | Field | DB Column | Required | Validation / Notes |
|---|---|---|---|---|
| Identity | Trip ID | `trips.trip_code` | Auto | `BIN-TRP-YYYY-NNNNN` |
| Identity | Trip Type | `trips.trip_type` | Yes | `trip_type` enum |
| Identity | Booking Date | `trips.booking_date` | Yes | Date |
| Vehicle | Truck | `trips.truck_id` | Yes | Must be `ACTIVE`; vendor must be `ACTIVE` |
| Vehicle | Vendor | `trips.vendor_id` | Auto | Derived from truck at booking |
| Route | Origin & Destination | `origin_location`, `destination_location` | Yes | Plus `origin_warehouse_id` |
| Route | Intermediate Stops | `trip_stops[]` | Dynamic | `stop_sequence`, `stop_type`, `location_name`, `arrived_at`, `departed_at`, `quantity_handled`, `odometer_km` |
| Cargo | Customer | `trips.customer_id` | Conditional | Required for `CUSTOMER_DELIVERY` |
| Cargo | Product, Load Type, Planned Qty | `cargo_product`, `cargo_load_type`, `planned_quantity`, `quantity_unit` | Yes | `> 0` |
| Loading/Unloading | Loaded Qty, Unloaded Qty, Timestamps | `loaded_quantity`, `unloaded_quantity`, `loading_started_at`, `unloading_completed_at` | Stage-gated | Required at Loading / Unloading stages |
| Distance | Starting KM, Ending KM | `starting_km`, `ending_km` | Stage-gated | `ending_km >= starting_km`; `total_km` auto-computed; warns if `abs(total_km - gps_verified_km) > threshold` |
| Distance | Empty Running KM | `empty_running_km` | No | `>= 0` |
| Drivers | Primary & Co-Drivers | `trip_drivers[]` | Yes (at dispatch) | `driver_id`, `is_primary`, `assigned_from`, `assigned_to` |
| Responsibility Matrix | 7 Distinct Roles | `trip_assignments[]` | Yes | `TRIP_CREATION`, `LOAD_ARRANGEMENT`, `VEHICLE_COORDINATION`, `POD_SUBMISSION`, `CUSTOMER_COLLECTION`, `RECONCILIATION`, `CENTRAL_OPS_VERIFICATION` |
| Documentation | LR, Invoice, E-Way Bill, POD | `trip_documents[]` | Stage-gated | POD required before `SUBMITTED` |
| Collection | Collection Owner, Expected Amt | `collections.collection_owner_id`, `expected_amount` | Yes (if revenue trip) | Links to receivable obligation |

---

### Screen 5: Expense Register (`/expenses`)
**Purpose:** 3-layer financial capture (Incurred vs. Paid By vs. Responsible Party) with line-item Central Ops verification and duplicate detection.

- **Fields (`trip_expenses`):**
  - `expense_code` (Auto `EXP-YYYY-NNNNN`)
  - Reference Type selector: `TRIP` (`trip_id`) | `TRUCK` (`truck_id`) | `AUTHORIZED_NON_TRIP` (`non_trip_auth_ref`) — **at least one required**
  - `vendor_id` (Auto-populated from trip/truck if applicable)
  - `category_id` & `subcategory_id` (Dropdown from `expense_categories`)
  - `description` (Text, required)
  - `amount` (Decimal `> 0`, required)
  - `expense_date` (Date, required)
  - `incurred_by_type` + `incurred_by_id`
  - `paid_by_type` (`NINJACART`, `VENDOR`, `DRIVER`, `EMPLOYEE`, `OTHER`) + `paid_by_id`
  - `paid_to` (Vendor/bunk/labour contractor name, required)
  - `payment_mode_id` & `transaction_ref`
  - `responsible_party` (`NINJACART`, `VENDOR`, `CUSTOMER`, `DRIVER`, `EMPLOYEE`)
  - `reimbursement_beneficiary_type` & `reimbursement_beneficiary_id` (Auto-derived when `paid_by != responsible_party`)
  - `classification_type` (Auto-derived / validated)
  - `receipt_url` (File upload; mandatory if category `requires_receipt = true` and `amount >= receipt_threshold_amt`)
- **Inline Alerts:** Duplicate warning triggered if `duplicate_hash` matches an existing non-rejected expense on same truck/trip, category, date, and amount.

---

### Screen 6: Central Ops Control Room (`/central-ops`)
**Purpose:** Dedicated verification workspace with the 11-point interactive checklist and line-by-line expense approval.

- **Queue Filters:** Warehouse, Trip Date, Assigned Coordinator, Verification Status (`PENDING_CENTRAL_OPS`, `IN_REVIEW`, `PARTIALLY_APPROVED`, `CORRECTION_REQUIRED`, `ESCALATED`), Ageing > 24h.
- **11-Point Checklist (`verification_items`):**
  1. `TRUCK_VENDOR_VERIFIED` — Truck and vendor details verified
  2. `LOADING_UNLOADING_VERIFIED` — Loading and unloading details verified
  3. `ODOMETER_KM_VERIFIED` — Starting and ending KM verified (vs GPS if available)
  4. `RENTAL_CALC_VERIFIED` — Rental calculation / contract mapping verified
  5. `EXPENSE_LINES_REVIEWED` — All expense line items reviewed
  6. `PAYER_LIABILITY_CHECKED` — Payer and responsible party checked
  7. `BILLS_UPLOADED` — Supporting bills uploaded
  8. `POD_VALIDATED` — POD received and validated
  9. `COLLECTION_UPDATED` — Collection details updated
  10. `DUPLICATES_CHECKED` — Duplicate expenses checked
  11. `RESPONSIBILITIES_ASSIGNED` — All trip responsibilities assigned
- **Line-Item Expense Review:** Verifier marks each `trip_expenses` row `APPROVED` (with `approved_amount <= amount`), `REJECTED`, `CORRECTION_REQUIRED`, or `ESCALATED` with `verification_remarks`. Only `APPROVED` amounts generate/update `financial_obligations`.

---

### Screen 7: Vendor Ledger & Monthly Settlement (`/vendors`, `/vendors/:vendorId`)
**Purpose:** Consolidated vendor account, running ledger, and versioned monthly settlement statement with per-truck/trip breakdown.

- **Vendor Master Fields:** `vendor_code`, `business_name`, `owner_name`, `contact_phone`, `contact_email`, `pan_number`, `gstin`, `bank_account_name`, `bank_account_no`, `bank_ifsc`, `bank_name`, `registered_address`, `credit_period_days`, `tds_rate_pct`, `opening_balance`, `status`, `vendor_documents[]`.
- **Vendor Ledger Tab:** Chronological `vendor_ledger` table showing `entry_date`, `entry_type`, `reference_type/id`, `trip_code`, `vehicle_number`, `debit_amount`, `credit_amount`, `running_balance`, `description`.
- **Monthly Settlement Generator (`/settlements`):**
  - Select `vendor_id`, `billing_year`, `billing_month`.
  - Displays itemized per-truck calculation (`Base Rental + Extra KM + Approved Trip Expenses + Additions + Previous Dues - Advances - Penalties - TDS = Net Payable`).
  - Double-counting guard: marks included `trip_expenses` with `included_in_vendor_settlement_id`.
  - Actions: `Generate Draft` → `Submit Ops Review` → `Accounts Approve & Lock` → `Reopen (Authorized Only, creates v+1)`.

---

### Screen 8: Accounts & Reconciliation Control (`/accounts`)
**Purpose:** Maker-checker settlement execution across 4 distinct queues + trip financial closure.

- **Four Accounts Work Queues (`financial_obligations` filtered by `queue_type`):**
  1. **Vendor Payable Queue** (`VENDOR_PAYABLE`) — Monthly settlements, approved vendor trip expenses.
  2. **Employee / Driver Reimbursement Queue** (`REIMBURSEMENT`) — Out-of-pocket claims (`employee_reimbursements`).
  3. **Customer Receivables Queue** (`CUSTOMER_RECEIVABLE`) — Expected vs collected vs credit notes vs overdue ageing (`collections`).
  4. **Company Direct Expenses & Advances Queue** (`COMPANY_EXPENSE`) — Direct Ninjacart payments, fuel cards, FASTag, issued advances awaiting reconciliation.
- **Payment Recording & Allocation Modal (`payments` + `payment_allocations`):**
  - Fields: `classification_type`, `direction`, `payer_type/id`, `recipient_type/id`, linked reference(s), `amount`, `payment_date`, `payment_mode_id`, `utr_number`, `bank_reference`, `proof_url`, `is_advance`, `remarks`.
  - Allocation Picker: Select one or more open `financial_obligations`, specify `allocated_amount` per obligation (validated: `SUM <= payment.amount` and `<= obligation.outstanding_amount`).
  - Maker-Checker: Creator (`processed_by`) cannot be the same user as Approver (`approved_by`) for payouts above threshold.
  - Reversal Modal: Creates a counter-entry (`reversal_of_payment_id`) with mandatory `reason`; never deletes or overwrites posted rows.
- **Trip Financial Closure Panel:** Displays live 7-condition checklist for any trip in `READY_FOR_CLOSURE` / `PARTIALLY_RECONCILED` and enables `Close Trip Financially` only when all 7 gates pass.

---

### Screen 9: Employee Management & Activity (`/employees`, `/employees/:employeeId`)
- **Fields:** `employee_code`, `full_name`, `department`, `designation`, `phone`, `email`, `reporting_manager_id`, `primary_warehouse_id`, `employee_warehouse_scopes[]`, `roles[]`, `is_active`.
- **Activity & SLA Tab:** Trips created/completed, loads arranged, POD submission rate %, collections achieved vs overdue, expense first-time approval %, average reconciliation turnaround hours, open task ageing.

---

### Screen 10: Reports & Management Intelligence (`/reports`)
Key computed metrics exposed natively (and via Redash-ready SQL views):
1. **Truck Monthly Cost & P&L:** Revenue, Base Rent, Extra KM, Trip Expenses, Total Cost, Gross Contribution, Revenue/KM, Cost/KM, Utilisation % (`Working Days / Calendar Days`), Idle Cost, Empty Running KM %, Avg Trip Duration.
2. **Vendor Exposure:** Opening Balance, Accrued Liabilities, Advances Outstanding, Payments Made, Net Payable, Overdue Invoices.
3. **Receivables Ageing:** Current, 1–15d, 16–30d, 31–60d, 60+d buckets by Customer and Collection Owner.
4. **Control & Bottleneck Report:** Trips awaiting Central Ops > 24h/48h, Expenses awaiting receipts, Advances unadjusted > 15 days.

---

## 5. Minimum Acceptance & Validation Rules Checklist
- Inactive/Blacklisted/On-Hold vendor cannot be assigned to a new truck or new trip.
- Inactive truck cannot be assigned to a new trip.
- Negative trip distance (`ending_km < starting_km`) and negative daily odometer delta (`closing < opening`) blocked at DB and API layers.
- Duplicate expense hash blocks blind submission (requires explicit override justification or blocks exact duplicate).
- Payment allocation cannot exceed `payment.unallocated_amount` or `obligation.outstanding_amount`.
- Maker-checker enforced on settlement locking, payment approval, and period reopening.
- Deactivating an employee preserves all historical `trip_assignments` and `audit_logs` attribution.
- Reversing a payment or ledger entry creates a new reversal record and preserves the original entry intact.
