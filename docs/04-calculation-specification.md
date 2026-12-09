# **THE BIN Fleet OS — Financial & Operational Calculation Specification (v1.0)**

> **Implementation Rule:** All financial calculations run exclusively inside a deterministic backend service (`CalculationEngine` in Python/FastAPI using `decimal.Decimal` with `ROUND_HALF_UP` to 2 decimal places). Frontend clients only display backend-computed figures.

---

## 1. Truck Monthly Rental & Extra KM Engine

### 1.1 Period Splitting Across Contract Versions & Joining/Exit Dates
If a truck has multiple `truck_contracts` versions in a billing month $[M_{\text{start}}, M_{\text{end}}]$ (or joined/exited mid-month):
1. Determine the truck's active span in the month:
   $$S_{\text{start}} = \max(M_{\text{start}}, \text{trucks.joining\_date}), \quad S_{\text{end}} = \min(M_{\text{end}}, \text{COALESCE}(\text{trucks.exit\_date}, M_{\text{end}}))$$
2. Intersect $[S_{\text{start}}, S_{\text{end}}]$ with each applicable `truck_contracts` row (`status IN ('ACTIVE', 'SUPERSEDED')`) to obtain contiguous sub-periods $P_1, P_2, \dots, P_k$.
3. Compute Base Rent and Included KM **per sub-period $P_i$** using that sub-period's exact contract version, and snapshot every parameter into `vendor_settlement_lines.calculation_snapshot`.

### 1.2 Billable Days Calculation per Sub-Period $P_i$
For each calendar day $d \in P_i$, inspect `attendance` for `(truck_id, d)`:

| Attendance Status | Billable Day Contribution | Absent Penalty Trigger |
|---|---|---|
| `PRESENT_WORKING` | `1.00` day | None |
| `PRESENT_IDLE` | Depends on `idle_treatment` (see below) | None |
| `STANDBY` | `1.00` if `standby_billable = TRUE` else `0.00` | None |
| `MAINTENANCE` | `1.00` if `maintenance_billable = TRUE` else `0.00` | None |
| `BREAKDOWN` | `1.00` if `breakdown_billable = TRUE` else `0.00` | None |
| `ABSENT` | `0.00` (if deduction applies) or `1.00` (if `NO_DEDUCTION`) | Triggers `absent_treatment` |
| *Missing Attendance* | **Blocked from final settlement** until resolved via exception/approval | Raises `MISSING_ATTENDANCE` |

#### Idle-Day Rules (`truck_contracts.idle_treatment`)
Let $I$ = count of `PRESENT_IDLE` days in sub-period $P_i$:
- `BILLABLE_FULL`: Idle contribution = $I \times 1.00$
- `BILLABLE_PARTIAL`: Idle contribution = $I \times \frac{\text{idle\_billable\_pct}}{100}$
- `NON_BILLABLE`: Idle contribution = $0.00$
- `FREE_DAYS_THEN_NON_BILLABLE`: Idle contribution = $\min(I, \text{free\_idle\_days\_per\_month}) \times 1.00$

#### Absent-Day Rules (`truck_contracts.absent_treatment`)
Let $A$ = count of `ABSENT` days in sub-period $P_i$:
- `PRO_RATA_DEDUCTION`: Absent days add `0.00` to `Billable Days` (so pro-rata rent reduces automatically).
- `FIXED_PENALTY_PER_DAY`: `0.00` billable days **plus** penalty line item $= A \times \text{absent\_penalty\_amount}$.
- `MULTIPLIER_PENALTY`: `0.00` billable days **plus** penalty line item $= A \times \left(\frac{\text{monthly\_rent}}{\text{contract\_period\_days}}\right) \times (\text{absent\_penalty\_multiplier} - 1)$.
- `NO_DEDUCTION`: Absent days count as `1.00` billable day (company absorbs).

### 1.3 Base Rent Formulas by `rental_model`
- **`PRORATED_MONTHLY` (default):**
  $$\text{Base Rent} = \text{Monthly Rent} \times \frac{\text{Billable Days}}{\text{Contract Period Days}}$$
- **`FIXED_MONTHLY`:**
  $$\text{Base Rent} = \text{Monthly Rent} - \text{Absent Deductions (if applicable)}$$
- **`DAILY_RATE`:**
  $$\text{Base Rent} = \text{Daily Rent} \times \text{Billable Days}$$
- **`HYBRID_MIN_GUARANTEE`:**
  $$\text{Base Rent} = \max\left(\text{Minimum Guarantee Rent},\ \text{Daily Rent} \times \text{Billable Days}\right)$$
- **`TRIP_BASED`:**
  $$\text{Base Rent} = \sum_{\text{verified trips } t \in P_i} \text{Contract Trip Rate}(t)$$

### 1.4 Extra KM Formula
Let `Active Days Ratio` $= \frac{\text{Days in } P_i}{\text{Contract Period Days}}$ (when `prorate_included_km = TRUE`, else `1.00`):
$$\text{Effective Included KM} = \text{Included KM} \times \text{Active Days Ratio}$$
$$\text{Actual KM} = \sum_{d \in P_i} \text{attendance.daily\_km}(d) \quad \text{(cross-checked against } \sum \text{trips.total\_km)}$$
$$\text{Extra KM} = \max(0,\ \text{Actual KM} - \text{Effective Included KM})$$
$$\text{Extra KM Cost} = \text{Extra KM} \times \text{Extra KM Rate}$$

### 1.5 Worked Contract Example (from PRD)
- **Contract:** `Monthly Rent = ₹1,35,000`, `Contract Period = 30 days`, `Included KM = 7,000`, `Extra KM Rate = ₹12.50`, `Joining Date = 15 Sep` (16 active days in Sep: Sep 15–30), `0` absent days, `Actual KM = 4,100 km`.
- **Billable Days:** $16$
- **Base Rent:** $1,35,000 \times \frac{16}{30} = ₹72,000.00$
- **Prorated Included KM:** $7,000 \times \frac{16}{30} = 3,733.33\text{ km}$
- **Extra KM:** $\max(0,\ 4,100 - 3,733.33) = 366.67\text{ km}$
- **Extra KM Cost:** $366.67 \times 12.50 = ₹4,583.38$
- **Truck Gross Rental Payable:** $72,000.00 + 4,583.38 = ₹76,583.38$

---

## 2. Three-Layer Expense, Payment & Liability Accounting Matrix

Every `trip_expenses` row tracks **Expense (What)**, **Payment (Who paid)**, and **Liability (Who bears cost)**. Once Central Ops marks `verification_status = 'APPROVED'` (with `approved_amount`), the engine generates the exact obligation below:

| `paid_by_type` | `responsible_party` | `classification_type` | Resulting Financial Obligation (`financial_obligations`) | Ledger / Queue Impact |
|---|---|---|---|---|
| `NINJACART` | `NINJACART` | `NINJACART_DIRECT` | Queue `COMPANY_EXPENSE` (Already paid; requires bank/FASTag/fuel-card reconciliation) | Trip Cost `+amount` |
| `VENDOR` | `VENDOR` | `VENDOR_DIRECT` | None payable by Ninjacart; recorded for Trip Cost / Vendor-funded visibility | Vendor Payable `+0` |
| `VENDOR` | `NINJACART` | `VENDOR_DIRECT` | Queue `VENDOR_PAYABLE` (`VENDOR_TRIP_EXPENSE`) payable to Vendor | Vendor Ledger `CREDIT +approved_amount` |
| `DRIVER` | `NINJACART` | `DRIVER_PAID` | Queue `REIMBURSEMENT` (`DRIVER_REIMBURSEMENT`) payable to Driver (`employee_reimbursements`) | Trip Cost `+approved_amount` |
| `DRIVER` | `VENDOR` | `DRIVER_PAID` | Either Vendor settles directly OR Ninjacart pays Driver (`REIMBURSEMENT`) & debits Vendor (`DEBIT_NOTE` in `vendor_ledger`) | Configurable per tenant |
| `EMPLOYEE` | `NINJACART` | `EMPLOYEE_PAID` | Queue `REIMBURSEMENT` (`EMPLOYEE_REIMBURSEMENT`) payable to Employee (`employee_reimbursements`) | Trip Cost `+approved_amount` |
| `NINJACART` | `VENDOR` | `NINJACART_DIRECT` | Vendor recovery: `vendor_ledger` `DEBIT` (reduces Vendor Net Payable) | Vendor Payable `-approved_amount` |
| `NINJACART` | `CUSTOMER` | `NINJACART_DIRECT` | Queue `CUSTOMER_RECEIVABLE` (added to customer recoverable bill) | Receivable `+approved_amount` |

### 2.1 Worked Expense Example (from PRD: `BIN-TRP-2026-00001`)
- **Loading Expense:** `₹1,500`, `paid_by_type = DRIVER`, `paid_to = "Loading contractor"`, `responsible_party = NINJACART`.
- **Upon Central Ops Approval (`approved_amount = 1500.00`):**
  1. `trip_expenses.settlement_status = 'QUEUED_FOR_SETTLEMENT'`
  2. Creates `employee_reimbursements` (`beneficiary_type = 'DRIVER'`, `claim_amount = 1500.00`)
  3. Creates `financial_obligations` (`queue_type = 'REIMBURSEMENT'`, `amount_due = 1500.00`, `status = 'OPEN'`)
  4. Adds `₹1,500` to Trip Cost for `BIN-TRP-2026-00001` (does **not** double-count into Vendor Payable).

### 2.2 Advance vs. Expense Accounting Rule
- Transferring an advance (`payments.is_advance = TRUE`, `classification_type = 'ADVANCE'`) posts **only** to the Advance / Vendor Ledger (`ADVANCE_ISSUED` debit). It produces **₹0 Expense** in Trip Cost and P&L.
- Only when an incurred `trip_expenses` item is submitted, verified (`APPROVED`), and reconciled against the advance does the expense hit Trip Cost, while `ADVANCE_ADJUSTMENT` offsets the unadjusted advance balance.

### 2.3 Double-Counting Prevention Guard
- When generating a monthly `vendor_settlements` draft, the engine selects only `trip_expenses` where:
  - `verification_status = 'APPROVED'`
  - `responsible_party = 'NINJACART'` AND `paid_by_type = 'VENDOR'`
  - `included_in_vendor_settlement_id IS NULL`
- Upon inclusion, each expense row is linked via `included_in_vendor_settlement_id = settlement.id`. Subsequent settlements or direct vendor payouts **cannot** pick up the same `trip_expense_id` again.

---

## 3. Monthly Vendor Settlement & Outstanding Formulas

### 3.1 Monthly Vendor Settlement (`vendor_settlements`)
$$\text{Net Payable} = \text{Base Rental} + \text{Extra KM} + \text{Approved Expenses} + \text{Previous Dues} + \text{Additions} - \text{Advance Deductions} - \text{Penalties} - \text{TDS}$$

**Worked Example (from PRD):**
| Component | Amount (₹) |
|---|---|
| Base rental | `1,55,000.00` |
| Extra KM | `8,000.00` |
| Approved trip expenses (vendor-paid, Ninjacart-liable) | `12,000.00` |
| Previous dues | `5,000.00` |
| Less: Advance recovery | `-50,000.00` |
| Less: Penalties | `-10,332.00` |
| **Net Payable** | **`1,19,668.00`** |

### 3.2 Vendor Running Outstanding (`vendor_ledger`)
$$\text{Vendor Outstanding} = \text{Opening Balance} + \sum \text{Credits (Liabilities)} - \sum \text{Debits (Payments, Advances, Penalties, Credit Notes)}$$

### 3.3 Customer Receivable Outstanding (`collections`)
$$\text{Receivable Outstanding} = \text{Opening Receivable} + \sum \text{Expected Trip Invoices} - \sum \text{Collected Amounts} - \sum \text{Credit Notes}$$

---

## 4. Trip Costing & Vehicle Profitability KPIs

### 4.1 Trip Cost (Direct Operational Cost)
$$\text{Trip Cost} = \sum_{\text{approved}} (\text{Fuel} + \text{Toll} + \text{Loading} + \text{Unloading} + \text{RTO} + \text{En-route} + \text{Vehicle} + \text{Driver} + \text{Detention} + \text{Other})$$
- **Rule:** Monthly truck rent is tracked separately on the vehicle/month level. Optional `allocated_rent_amt` per trip is calculated as:
  $$\text{Allocated Rent per Trip} = \text{Truck Monthly Rent} \times \frac{\text{Trip Active Days}}{\text{Truck Billable Days in Month}}$$

### 4.2 Monthly Vehicle Profitability & Utilisation Metrics
| Metric | Exact Formula |
|---|---|
| **Vehicle Revenue** | $\sum \text{trips.expected\_revenue\_amt}$ for trips in month |
| **Vehicle Total Cost** | $\text{Base Rent} + \text{Extra KM Cost} + \text{Additions} - \text{Penalties} + \sum \text{Approved Trip Costs (Ninjacart-liable)}$ |
| **Vehicle Contribution (P&L)** | $\text{Vehicle Revenue} - \text{Vehicle Total Cost}$ |
| **Revenue per KM** | $\frac{\text{Vehicle Revenue}}{\text{Actual KM}}$ (when `Actual KM > 0`) |
| **Cost per KM** | $\frac{\text{Vehicle Total Cost}}{\text{Actual KM}}$ (when `Actual KM > 0`) |
| **Utilisation %** | $\frac{\text{COUNT(PRESENT\_WORKING days)}}{\text{Calendar Days in Active Period}} \times 100$ |
| **Idle Cost** | $\sum_{\text{idle days}} \left(\text{Daily Prorated Rent Paid for Non-Working Idle Days}\right)$ |
| **Empty Running KM %** | $\frac{\sum \text{trips.empty\_running\_km}}{\text{Actual KM}} \times 100$ |
| **Average Trip Duration** | $\text{AVG}(\text{unloading\_completed\_at} - \text{loading\_started\_at})$ |
