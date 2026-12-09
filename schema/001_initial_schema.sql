-- =============================================================================
-- THE BIN FLEET OS - Master PostgreSQL + PostGIS Database Schema (v1.0)
-- =============================================================================
-- Target Engine : PostgreSQL 16+ with PostGIS 3.4+ & pgcrypto
-- Architecture  : Multi-tenant from day one (tenant_id scoped)
-- Core Principles:
--   1. Separation of Operational, Financial, and Audit records.
--   2. No financial transaction without a traceable business reference.
--   3. Non-destructive financial history (reversals & adjustments only).
--   4. Contract-versioned rental & idle/absent rules (historical accuracy).
--   5. Line-item Central Ops verification before Accounts queues.
-- =============================================================================

BEGIN;

CREATE EXTENSION IF NOT EXISTS pgcrypto;
CREATE EXTENSION IF NOT EXISTS postgis;
CREATE EXTENSION IF NOT EXISTS btree_gist;

-- =============================================================================
-- 1. ENUMERATED TYPES (Dropdowns & State Machines)
-- =============================================================================

CREATE TYPE tenant_status AS ENUM ('ACTIVE', 'SUSPENDED', 'TRIAL', 'ARCHIVED');

CREATE TYPE user_status AS ENUM ('ACTIVE', 'INACTIVE', 'LOCKED', 'INVITED');

CREATE TYPE warehouse_status AS ENUM ('ACTIVE', 'INACTIVE');

CREATE TYPE vendor_status AS ENUM ('ACTIVE', 'INACTIVE', 'BLACKLISTED', 'ON_HOLD');

CREATE TYPE truck_status AS ENUM ('ACTIVE', 'INACTIVE', 'MAINTENANCE', 'DECOMMISSIONED');

CREATE TYPE ownership_type AS ENUM ('VENDOR_OWNED', 'COMPANY_OWNED', 'LEASED', 'MARKET_ADHOC');

CREATE TYPE document_verification_status AS ENUM ('PENDING', 'VERIFIED', 'REJECTED', 'EXPIRED');

CREATE TYPE rental_model_type AS ENUM (
    'FIXED_MONTHLY',
    'DAILY_RATE',
    'PRORATED_MONTHLY',
    'TRIP_BASED',
    'HYBRID_MIN_GUARANTEE'
);

CREATE TYPE idle_treatment_type AS ENUM (
    'BILLABLE_FULL',
    'BILLABLE_PARTIAL',
    'NON_BILLABLE',
    'FREE_DAYS_THEN_NON_BILLABLE'
);

CREATE TYPE absent_treatment_type AS ENUM (
    'PRO_RATA_DEDUCTION',
    'FIXED_PENALTY_PER_DAY',
    'MULTIPLIER_PENALTY',
    'NO_DEDUCTION'
);

CREATE TYPE contract_status AS ENUM ('DRAFT', 'ACTIVE', 'SUPERSEDED', 'EXPIRED', 'TERMINATED');

CREATE TYPE attendance_status AS ENUM (
    'PRESENT_WORKING',
    'PRESENT_IDLE',
    'ABSENT',
    'MAINTENANCE',
    'BREAKDOWN',
    'STANDBY'
);

CREATE TYPE attendance_approval_status AS ENUM ('PENDING', 'APPROVED', 'REJECTED', 'ESCALATED');

CREATE TYPE odometer_source_type AS ENUM (
    'ATTENDANCE_OPENING',
    'ATTENDANCE_CLOSING',
    'TRIP_LOADING',
    'TRIP_UNLOADING',
    'GPS_SYNC',
    'MANUAL_ADJUSTMENT'
);

CREATE TYPE trip_type AS ENUM (
    'DEDICATED_CONTRACT',
    'ADHOC_MARKET',
    'INTER_WAREHOUSE',
    'CUSTOMER_DELIVERY',
    'RETURN_EMPTY'
);

CREATE TYPE trip_operational_status AS ENUM (
    'CREATED',
    'LOADING',
    'IN_TRANSIT',
    'UNLOADED',
    'SUBMITTED',
    'OPERATIONALLY_COMPLETED',
    'CANCELLED'
);

CREATE TYPE trip_verification_status AS ENUM (
    'NOT_SUBMITTED',
    'PENDING_CENTRAL_OPS',
    'IN_REVIEW',
    'CORRECTION_REQUIRED',
    'PARTIALLY_APPROVED',
    'APPROVED',
    'REJECTED',
    'ESCALATED'
);

CREATE TYPE trip_financial_status AS ENUM (
    'OPEN',
    'PARTIALLY_RECONCILED',
    'READY_FOR_CLOSURE',
    'CLOSED',
    'REOPENED'
);

CREATE TYPE trip_stop_type AS ENUM ('LOADING', 'UNLOADING', 'TRANSIT_HUB', 'CHECKPOST');

CREATE TYPE trip_responsibility_type AS ENUM (
    'TRIP_CREATION',
    'LOAD_ARRANGEMENT',
    'VEHICLE_COORDINATION',
    'POD_SUBMISSION',
    'CUSTOMER_COLLECTION',
    'RECONCILIATION',
    'CENTRAL_OPS_VERIFICATION'
);

CREATE TYPE trip_document_type AS ENUM (
    'LR',
    'INVOICE',
    'EWAY_BILL',
    'POD',
    'WEIGHT_SLIP',
    'TOLL_RECEIPT',
    'OTHER'
);

CREATE TYPE party_type AS ENUM ('NINJACART', 'VENDOR', 'DRIVER', 'EMPLOYEE', 'CUSTOMER', 'OTHER');

CREATE TYPE expense_verification_status AS ENUM (
    'PENDING',
    'APPROVED',
    'REJECTED',
    'CORRECTION_REQUIRED',
    'ESCALATED'
);

CREATE TYPE expense_settlement_status AS ENUM (
    'NOT_APPLICABLE',
    'PENDING_VERIFICATION',
    'QUEUED_FOR_SETTLEMENT',
    'PARTIALLY_SETTLED',
    'SETTLED',
    'WRITTEN_OFF',
    'REVERSED'
);

CREATE TYPE payment_classification_type AS ENUM (
    'NINJACART_DIRECT',
    'VENDOR_DIRECT',
    'DRIVER_PAID',
    'EMPLOYEE_PAID',
    'ADVANCE',
    'VENDOR_SETTLEMENT',
    'CUSTOMER_COLLECTION',
    'REFUND',
    'REVERSAL'
);

CREATE TYPE payment_direction_type AS ENUM ('PAYABLE', 'RECEIVABLE', 'INTERNAL_ADJUSTMENT');

CREATE TYPE payment_record_status AS ENUM (
    'DRAFT',
    'PENDING_APPROVAL',
    'APPROVED',
    'POSTED',
    'PARTIALLY_ALLOCATED',
    'ALLOCATED',
    'RECONCILED',
    'REVERSED',
    'CANCELLED'
);

CREATE TYPE obligation_type AS ENUM (
    'VENDOR_RENTAL_SETTLEMENT',
    'VENDOR_TRIP_EXPENSE',
    'EMPLOYEE_REIMBURSEMENT',
    'DRIVER_REIMBURSEMENT',
    'CUSTOMER_RECEIVABLE',
    'COMPANY_DIRECT_EXPENSE',
    'VENDOR_ADVANCE_RECOVERY',
    'PENALTY_RECOVERY'
);

CREATE TYPE obligation_queue_type AS ENUM (
    'VENDOR_PAYABLE',
    'REIMBURSEMENT',
    'CUSTOMER_RECEIVABLE',
    'COMPANY_EXPENSE'
);

CREATE TYPE obligation_status AS ENUM (
    'OPEN',
    'PARTIALLY_SETTLED',
    'SETTLED',
    'EXCEPTION_APPROVED',
    'DISPUTED',
    'REVERSED'
);

CREATE TYPE collection_status AS ENUM (
    'PENDING',
    'PARTIALLY_COLLECTED',
    'COLLECTED',
    'OVERDUE',
    'DISPUTED',
    'WRITTEN_OFF'
);

CREATE TYPE ledger_entry_type AS ENUM (
    'OPENING_BALANCE',
    'MONTHLY_RENTAL',
    'EXTRA_KM_CHARGE',
    'APPROVED_TRIP_EXPENSE',
    'VENDOR_FUNDED_EXPENSE',
    'ADVANCE_ISSUED',
    'ADVANCE_ADJUSTMENT',
    'PENALTY',
    'REIMBURSEMENT',
    'PAYMENT_MADE',
    'CREDIT_NOTE',
    'DEBIT_NOTE',
    'REVERSAL',
    'ADJUSTMENT'
);

CREATE TYPE settlement_status AS ENUM (
    'DRAFT',
    'PENDING_OPS_REVIEW',
    'PENDING_ACCOUNTS_APPROVAL',
    'APPROVED_LOCKED',
    'PARTIALLY_PAID',
    'PAID',
    'REOPENED',
    'SUPERSEDED'
);

CREATE TYPE exception_severity AS ENUM ('LOW', 'MEDIUM', 'HIGH', 'CRITICAL');

CREATE TYPE exception_status AS ENUM ('OPEN', 'ACKNOWLEDGED', 'IN_PROGRESS', 'RESOLVED', 'DISMISSED', 'ESCALATED');

CREATE TYPE verification_check_status AS ENUM ('PENDING', 'PASSED', 'FAILED', 'NOT_APPLICABLE');

-- =============================================================================
-- 2. MULTI-TENANT, AUTH, RBAC & ORGANIZATION MASTER
-- =============================================================================

CREATE TABLE tenants (
    id              UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_code     VARCHAR(32) NOT NULL UNIQUE,
    legal_name      VARCHAR(200) NOT NULL,
    display_name    VARCHAR(150) NOT NULL,
    country_code    CHAR(2) NOT NULL DEFAULT 'IN',
    currency_code   CHAR(3) NOT NULL DEFAULT 'INR',
    timezone        VARCHAR(64) NOT NULL DEFAULT 'Asia/Kolkata',
    status          tenant_status NOT NULL DEFAULT 'ACTIVE',
    settings_json   JSONB NOT NULL DEFAULT '{}'::jsonb,
    created_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at      TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE business_units (
    id              UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id       UUID NOT NULL REFERENCES tenants(id),
    bu_code         VARCHAR(32) NOT NULL,
    name            VARCHAR(150) NOT NULL,
    is_active       BOOLEAN NOT NULL DEFAULT TRUE,
    created_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (tenant_id, bu_code)
);

CREATE TABLE warehouses (
    id              UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id       UUID NOT NULL REFERENCES tenants(id),
    business_unit_id UUID REFERENCES business_units(id),
    warehouse_code  VARCHAR(32) NOT NULL,
    name            VARCHAR(150) NOT NULL,
    city            VARCHAR(100) NOT NULL,
    state           VARCHAR(100) NOT NULL,
    address_line    TEXT,
    geo_point       GEOGRAPHY(POINT, 4326),
    status          warehouse_status NOT NULL DEFAULT 'ACTIVE',
    created_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (tenant_id, warehouse_code)
);

CREATE TABLE roles (
    id              UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id       UUID NOT NULL REFERENCES tenants(id),
    role_code       VARCHAR(64) NOT NULL,
    role_name       VARCHAR(120) NOT NULL,
    description     TEXT,
    is_system_role  BOOLEAN NOT NULL DEFAULT FALSE,
    created_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (tenant_id, role_code)
);

CREATE TABLE permissions (
    id              UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    permission_code VARCHAR(100) NOT NULL UNIQUE,
    module_name     VARCHAR(64) NOT NULL,
    action_name     VARCHAR(64) NOT NULL,
    description     TEXT
);

CREATE TABLE role_permissions (
    role_id         UUID NOT NULL REFERENCES roles(id) ON DELETE CASCADE,
    permission_id   UUID NOT NULL REFERENCES permissions(id) ON DELETE CASCADE,
    scope_level     VARCHAR(32) NOT NULL DEFAULT 'TENANT', -- TENANT, WAREHOUSE, OWN_ONLY
    PRIMARY KEY (role_id, permission_id)
);

CREATE TABLE users (
    id              UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id       UUID NOT NULL REFERENCES tenants(id),
    email           VARCHAR(255) NOT NULL,
    phone           VARCHAR(20),
    password_hash   TEXT NOT NULL,
    status          user_status NOT NULL DEFAULT 'ACTIVE',
    mfa_enabled     BOOLEAN NOT NULL DEFAULT FALSE,
    last_login_at   TIMESTAMPTZ,
    failed_attempts SMALLINT NOT NULL DEFAULT 0,
    created_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (tenant_id, email)
);

CREATE TABLE user_roles (
    user_id         UUID NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    role_id         UUID NOT NULL REFERENCES roles(id) ON DELETE CASCADE,
    assigned_at     TIMESTAMPTZ NOT NULL DEFAULT now(),
    assigned_by     UUID REFERENCES users(id),
    PRIMARY KEY (user_id, role_id)
);

CREATE TABLE employees (
    id                      UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id               UUID NOT NULL REFERENCES tenants(id),
    user_id                 UUID UNIQUE REFERENCES users(id),
    employee_code           VARCHAR(32) NOT NULL,
    full_name               VARCHAR(150) NOT NULL,
    department              VARCHAR(100) NOT NULL,
    designation             VARCHAR(100) NOT NULL,
    phone                   VARCHAR(20) NOT NULL,
    email                   VARCHAR(255) NOT NULL,
    reporting_manager_id    UUID REFERENCES employees(id),
    primary_warehouse_id    UUID REFERENCES warehouses(id),
    is_active               BOOLEAN NOT NULL DEFAULT TRUE,
    joined_on               DATE,
    deactivated_on          DATE,
    created_at              TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at              TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (tenant_id, employee_code)
);

CREATE TABLE employee_warehouse_scopes (
    employee_id     UUID NOT NULL REFERENCES employees(id) ON DELETE CASCADE,
    warehouse_id    UUID NOT NULL REFERENCES warehouses(id) ON DELETE CASCADE,
    PRIMARY KEY (employee_id, warehouse_id)
);

-- =============================================================================
-- 3. SUPPORTING MASTER TABLES (Categories, Modes, Accounting, Customers, Drivers)
-- =============================================================================

CREATE TABLE expense_categories (
    id                      UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id               UUID NOT NULL REFERENCES tenants(id),
    category_code           VARCHAR(32) NOT NULL,
    category_name           VARCHAR(80) NOT NULL, -- Fuel, Toll, Loading, Unloading, RTO, En-route, Vehicle, Driver, Detention, Other
    parent_category_id      UUID REFERENCES expense_categories(id),
    default_liability       party_type NOT NULL DEFAULT 'NINJACART',
    requires_receipt        BOOLEAN NOT NULL DEFAULT TRUE,
    receipt_threshold_amt   NUMERIC(12,2) NOT NULL DEFAULT 0.00,
    accounting_code         VARCHAR(32),
    is_active               BOOLEAN NOT NULL DEFAULT TRUE,
    UNIQUE (tenant_id, category_code)
);

CREATE TABLE payment_modes (
    id              UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id       UUID NOT NULL REFERENCES tenants(id),
    mode_code       VARCHAR(32) NOT NULL, -- NEFT, RTGS, IMPS, UPI, CASH, FASTAG, FUEL_CARD, CHEQUE
    mode_name       VARCHAR(80) NOT NULL,
    requires_utr    BOOLEAN NOT NULL DEFAULT TRUE,
    is_active       BOOLEAN NOT NULL DEFAULT TRUE,
    UNIQUE (tenant_id, mode_code)
);

CREATE TABLE accounting_codes (
    id              UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id       UUID NOT NULL REFERENCES tenants(id),
    gl_code         VARCHAR(32) NOT NULL,
    gl_name         VARCHAR(150) NOT NULL,
    account_type    VARCHAR(32) NOT NULL, -- ASSET, LIABILITY, EXPENSE, REVENUE
    is_active       BOOLEAN NOT NULL DEFAULT TRUE,
    UNIQUE (tenant_id, gl_code)
);

CREATE TABLE customers (
    id              UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id       UUID NOT NULL REFERENCES tenants(id),
    customer_code   VARCHAR(32) NOT NULL,
    legal_name      VARCHAR(200) NOT NULL,
    trade_name      VARCHAR(200),
    gstin           VARCHAR(20),
    contact_name    VARCHAR(120),
    contact_phone   VARCHAR(20),
    contact_email   VARCHAR(255),
    billing_address TEXT,
    credit_days     SMALLINT NOT NULL DEFAULT 15,
    opening_receivable NUMERIC(14,2) NOT NULL DEFAULT 0.00,
    is_active       BOOLEAN NOT NULL DEFAULT TRUE,
    created_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (tenant_id, customer_code)
);

CREATE TABLE drivers (
    id              UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id       UUID NOT NULL REFERENCES tenants(id),
    driver_code     VARCHAR(32) NOT NULL,
    full_name       VARCHAR(150) NOT NULL,
    mobile          VARCHAR(20) NOT NULL,
    license_number  VARCHAR(64) NOT NULL,
    license_expiry  DATE,
    vendor_id       UUID, -- FK added after vendors table
    is_active       BOOLEAN NOT NULL DEFAULT TRUE,
    created_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (tenant_id, driver_code),
    UNIQUE (tenant_id, license_number)
);

-- =============================================================================
-- 4. VENDOR & VEHICLE MASTER + VERSIONED TRUCK CONTRACTS
-- =============================================================================

CREATE TABLE vendors (
    id                  UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id           UUID NOT NULL REFERENCES tenants(id),
    vendor_code         VARCHAR(32) NOT NULL,
    business_name       VARCHAR(200) NOT NULL,
    owner_name          VARCHAR(150),
    contact_phone       VARCHAR(20) NOT NULL,
    contact_email       VARCHAR(255),
    pan_number          VARCHAR(16),
    gstin               VARCHAR(20),
    bank_account_name   VARCHAR(150),
    bank_account_no     VARCHAR(40),
    bank_ifsc           VARCHAR(16),
    bank_name           VARCHAR(100),
    registered_address  TEXT,
    credit_period_days  SMALLINT NOT NULL DEFAULT 30,
    tds_rate_pct        NUMERIC(5,2) NOT NULL DEFAULT 1.00,
    opening_balance     NUMERIC(14,2) NOT NULL DEFAULT 0.00, -- +ve = payable by company, -ve = advance with vendor
    status              vendor_status NOT NULL DEFAULT 'ACTIVE',
    created_by          UUID REFERENCES users(id),
    created_at          TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at          TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (tenant_id, vendor_code)
);

ALTER TABLE drivers
    ADD CONSTRAINT fk_drivers_vendor FOREIGN KEY (vendor_id) REFERENCES vendors(id);

CREATE TABLE vendor_documents (
    id                  UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id           UUID NOT NULL REFERENCES tenants(id),
    vendor_id           UUID NOT NULL REFERENCES vendors(id),
    document_type       VARCHAR(64) NOT NULL, -- PAN, GST_CERT, CANCELLED_CHEQUE, AGREEMENT, TDS_DECLARATION
    document_number     VARCHAR(100),
    file_url            TEXT NOT NULL,
    valid_from          DATE,
    valid_to            DATE,
    verification_status document_verification_status NOT NULL DEFAULT 'PENDING',
    uploaded_by         UUID REFERENCES users(id),
    verified_by         UUID REFERENCES users(id),
    created_at          TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE trucks (
    id                      UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id               UUID NOT NULL REFERENCES tenants(id),
    vehicle_number          VARCHAR(24) NOT NULL,
    vehicle_type            VARCHAR(64) NOT NULL, -- 14FT, 17FT, 20FT, 22FT, 32FT_SXL, 32FT_MXL, REEFER
    tonnage_capacity        NUMERIC(8,2) NOT NULL CHECK (tonnage_capacity > 0),
    ownership               ownership_type NOT NULL DEFAULT 'VENDOR_OWNED',
    vendor_id               UUID NOT NULL REFERENCES vendors(id),
    home_warehouse_id       UUID REFERENCES warehouses(id),
    assigned_employee_id    UUID REFERENCES employees(id),
    gps_device_id           VARCHAR(64),
    joining_date            DATE NOT NULL,
    exit_date               DATE,
    current_odometer_km     NUMERIC(12,2) NOT NULL DEFAULT 0.00 CHECK (current_odometer_km >= 0),
    status                  truck_status NOT NULL DEFAULT 'ACTIVE',
    created_by              UUID REFERENCES users(id),
    created_at              TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at              TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (tenant_id, vehicle_number),
    CHECK (exit_date IS NULL OR exit_date >= joining_date)
);

CREATE TABLE truck_documents (
    id                  UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id           UUID NOT NULL REFERENCES tenants(id),
    truck_id            UUID NOT NULL REFERENCES trucks(id),
    document_type       VARCHAR(32) NOT NULL, -- RC, INSURANCE, FITNESS, PERMIT, PUC
    document_number     VARCHAR(100),
    issued_on           DATE,
    expiry_date         DATE,
    file_url            TEXT NOT NULL,
    verification_status document_verification_status NOT NULL DEFAULT 'PENDING',
    uploaded_by         UUID REFERENCES users(id),
    created_at          TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- Versioned contract table: historical versions are never overwritten; amendments create a new version.
CREATE TABLE truck_contracts (
    id                          UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id                   UUID NOT NULL REFERENCES tenants(id),
    contract_code               VARCHAR(40) NOT NULL,
    version_no                  SMALLINT NOT NULL DEFAULT 1,
    truck_id                    UUID NOT NULL REFERENCES trucks(id),
    vendor_id                   UUID NOT NULL REFERENCES vendors(id),
    effective_from              DATE NOT NULL,
    effective_to                DATE, -- NULL = open-ended
    rental_model                rental_model_type NOT NULL DEFAULT 'PRORATED_MONTHLY',
    monthly_rent                NUMERIC(12,2) NOT NULL DEFAULT 0.00 CHECK (monthly_rent >= 0),
    daily_rent                  NUMERIC(12,2) NOT NULL DEFAULT 0.00 CHECK (daily_rent >= 0),
    contract_period_days        SMALLINT NOT NULL DEFAULT 30 CHECK (contract_period_days > 0),
    included_km                 NUMERIC(10,2) NOT NULL DEFAULT 0.00 CHECK (included_km >= 0),
    extra_km_rate               NUMERIC(10,2) NOT NULL DEFAULT 0.00 CHECK (extra_km_rate >= 0),
    prorate_included_km         BOOLEAN NOT NULL DEFAULT TRUE,
    idle_treatment              idle_treatment_type NOT NULL DEFAULT 'BILLABLE_FULL',
    idle_billable_pct           NUMERIC(5,2) NOT NULL DEFAULT 100.00 CHECK (idle_billable_pct BETWEEN 0 AND 100),
    free_idle_days_per_month    SMALLINT NOT NULL DEFAULT 0 CHECK (free_idle_days_per_month >= 0),
    absent_treatment            absent_treatment_type NOT NULL DEFAULT 'PRO_RATA_DEDUCTION',
    absent_penalty_amount       NUMERIC(10,2) NOT NULL DEFAULT 0.00 CHECK (absent_penalty_amount >= 0),
    absent_penalty_multiplier   NUMERIC(5,2) NOT NULL DEFAULT 1.00 CHECK (absent_penalty_multiplier >= 0),
    maintenance_billable        BOOLEAN NOT NULL DEFAULT FALSE,
    breakdown_billable          BOOLEAN NOT NULL DEFAULT FALSE,
    standby_billable            BOOLEAN NOT NULL DEFAULT TRUE,
    fuel_included_in_rent       BOOLEAN NOT NULL DEFAULT FALSE,
    driver_included_in_rent     BOOLEAN NOT NULL DEFAULT TRUE,
    toll_included_in_rent       BOOLEAN NOT NULL DEFAULT FALSE,
    amendment_reason            TEXT,
    supersedes_contract_id      UUID REFERENCES truck_contracts(id),
    status                      contract_status NOT NULL DEFAULT 'DRAFT',
    approved_by                 UUID REFERENCES users(id),
    approved_at                 TIMESTAMPTZ,
    created_by                  UUID REFERENCES users(id),
    created_at                  TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (tenant_id, contract_code, version_no),
    CHECK (effective_to IS NULL OR effective_to >= effective_from)
);

-- Prevent overlapping ACTIVE/SUPERSEDED contracts for the same truck in the same period
ALTER TABLE truck_contracts
    ADD CONSTRAINT excl_truck_contract_dates
    EXCLUDE USING gist (
        tenant_id WITH =,
        truck_id WITH =,
        daterange(effective_from, COALESCE(effective_to, '9999-12-31'::date), '[]') WITH &&
    ) WHERE (status IN ('ACTIVE', 'SUPERSEDED'));

-- =============================================================================
-- 5. DAILY TRUCK ATTENDANCE & ODOMETER TELEMETRY
-- =============================================================================

CREATE TABLE attendance (
    id                      UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id               UUID NOT NULL REFERENCES tenants(id),
    attendance_date         DATE NOT NULL,
    truck_id                UUID NOT NULL REFERENCES trucks(id),
    warehouse_id            UUID REFERENCES warehouses(id),
    status                  attendance_status NOT NULL,
    opening_odometer_km     NUMERIC(12,2) CHECK (opening_odometer_km >= 0),
    closing_odometer_km     NUMERIC(12,2) CHECK (closing_odometer_km >= 0),
    daily_km                NUMERIC(10,2) GENERATED ALWAYS AS (
                                CASE
                                    WHEN opening_odometer_km IS NOT NULL AND closing_odometer_km IS NOT NULL
                                    THEN closing_odometer_km - opening_odometer_km
                                    ELSE NULL
                                END
                            ) STORED,
    idle_or_absent_reason   TEXT,
    consecutive_idle_days   SMALLINT NOT NULL DEFAULT 0,
    assigned_employee_id    UUID REFERENCES employees(id),
    remarks                 TEXT,
    approval_status         attendance_approval_status NOT NULL DEFAULT 'PENDING',
    submitted_by            UUID REFERENCES users(id),
    approved_by             UUID REFERENCES users(id),
    approved_at             TIMESTAMPTZ,
    created_at              TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at              TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (tenant_id, truck_id, attendance_date),
    CHECK (closing_odometer_km IS NULL OR opening_odometer_km IS NULL OR closing_odometer_km >= opening_odometer_km)
);

CREATE TABLE odometer_logs (
    id                  UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id           UUID NOT NULL REFERENCES tenants(id),
    truck_id            UUID NOT NULL REFERENCES trucks(id),
    trip_id             UUID, -- FK added after trips table
    attendance_id       UUID REFERENCES attendance(id),
    reading_km          NUMERIC(12,2) NOT NULL CHECK (reading_km >= 0),
    gps_reading_km      NUMERIC(12,2) CHECK (gps_reading_km >= 0),
    discrepancy_km      NUMERIC(10,2) GENERATED ALWAYS AS (
                            CASE WHEN gps_reading_km IS NOT NULL THEN ABS(reading_km - gps_reading_km) ELSE NULL END
                        ) STORED,
    source              odometer_source_type NOT NULL,
    recorded_at         TIMESTAMPTZ NOT NULL DEFAULT now(),
    geo_point           GEOGRAPHY(POINT, 4326),
    photo_url           TEXT,
    recorded_by         UUID REFERENCES users(id),
    verified_by         UUID REFERENCES users(id)
);

-- =============================================================================
-- 6. TRIP MANAGEMENT & RESPONSIBILITY MATRIX
-- =============================================================================

CREATE TABLE trips (
    id                          UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id                   UUID NOT NULL REFERENCES tenants(id),
    trip_code                   VARCHAR(40) NOT NULL, -- e.g. BIN-TRP-2026-00001
    trip_type                   trip_type NOT NULL,
    booking_date                DATE NOT NULL,
    truck_id                    UUID NOT NULL REFERENCES trucks(id),
    vendor_id                   UUID NOT NULL REFERENCES vendors(id),
    contract_id                 UUID REFERENCES truck_contracts(id),
    customer_id                 UUID REFERENCES customers(id),
    origin_warehouse_id         UUID REFERENCES warehouses(id),
    origin_location             VARCHAR(255) NOT NULL,
    destination_location        VARCHAR(255) NOT NULL,
    cargo_product               VARCHAR(150),
    cargo_load_type             VARCHAR(64), -- FTL, PTL, CRATES, PALLETS, BULK
    planned_quantity            NUMERIC(12,3),
    quantity_unit               VARCHAR(20) DEFAULT 'KG',
    loaded_quantity             NUMERIC(12,3),
    unloaded_quantity           NUMERIC(12,3),
    starting_km                 NUMERIC(12,2) CHECK (starting_km >= 0),
    ending_km                   NUMERIC(12,2) CHECK (ending_km >= 0),
    total_km                    NUMERIC(10,2) GENERATED ALWAYS AS (
                                    CASE
                                        WHEN starting_km IS NOT NULL AND ending_km IS NOT NULL
                                        THEN ending_km - starting_km
                                        ELSE NULL
                                    END
                                ) STORED,
    gps_verified_km             NUMERIC(10,2) CHECK (gps_verified_km >= 0),
    empty_running_km            NUMERIC(10,2) NOT NULL DEFAULT 0.00 CHECK (empty_running_km >= 0),
    primary_driver_id           UUID REFERENCES drivers(id),
    loading_started_at          TIMESTAMPTZ,
    unloading_completed_at      TIMESTAMPTZ,
    expected_revenue_amt        NUMERIC(14,2) NOT NULL DEFAULT 0.00 CHECK (expected_revenue_amt >= 0),
    allocated_rent_amt          NUMERIC(12,2) NOT NULL DEFAULT 0.00,
    operational_status          trip_operational_status NOT NULL DEFAULT 'CREATED',
    verification_status         trip_verification_status NOT NULL DEFAULT 'NOT_SUBMITTED',
    financial_status            trip_financial_status NOT NULL DEFAULT 'OPEN',
    pod_received                BOOLEAN NOT NULL DEFAULT FALSE,
    pod_verified                BOOLEAN NOT NULL DEFAULT FALSE,
    submitted_at                TIMESTAMPTZ,
    central_ops_verified_at     TIMESTAMPTZ,
    financially_closed_at       TIMESTAMPTZ,
    financially_closed_by       UUID REFERENCES users(id),
    created_by                  UUID NOT NULL REFERENCES users(id),
    created_at                  TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at                  TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (tenant_id, trip_code),
    CHECK (ending_km IS NULL OR starting_km IS NULL OR ending_km >= starting_km)
);

ALTER TABLE odometer_logs
    ADD CONSTRAINT fk_odometer_trip FOREIGN KEY (trip_id) REFERENCES trips(id);

CREATE TABLE trip_stops (
    id                  UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id           UUID NOT NULL REFERENCES tenants(id),
    trip_id             UUID NOT NULL REFERENCES trips(id) ON DELETE CASCADE,
    stop_sequence       SMALLINT NOT NULL CHECK (stop_sequence > 0),
    stop_type           trip_stop_type NOT NULL,
    location_name       VARCHAR(255) NOT NULL,
    warehouse_id        UUID REFERENCES warehouses(id),
    geo_point           GEOGRAPHY(POINT, 4326),
    scheduled_at        TIMESTAMPTZ,
    arrived_at          TIMESTAMPTZ,
    departed_at         TIMESTAMPTZ,
    quantity_handled    NUMERIC(12,3),
    quantity_unit       VARCHAR(20),
    odometer_km         NUMERIC(12,2) CHECK (odometer_km >= 0),
    remarks             TEXT,
    UNIQUE (trip_id, stop_sequence)
);

CREATE TABLE trip_drivers (
    id              UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id       UUID NOT NULL REFERENCES tenants(id),
    trip_id         UUID NOT NULL REFERENCES trips(id) ON DELETE CASCADE,
    driver_id       UUID NOT NULL REFERENCES drivers(id),
    is_primary      BOOLEAN NOT NULL DEFAULT FALSE,
    assigned_from   TIMESTAMPTZ NOT NULL DEFAULT now(),
    assigned_to     TIMESTAMPTZ,
    UNIQUE (trip_id, driver_id, assigned_from)
);

-- Trip Responsibility Matrix: individually records every role assignment
CREATE TABLE trip_assignments (
    id              UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id       UUID NOT NULL REFERENCES tenants(id),
    trip_id         UUID NOT NULL REFERENCES trips(id) ON DELETE CASCADE,
    responsibility  trip_responsibility_type NOT NULL,
    employee_id     UUID NOT NULL REFERENCES employees(id),
    assigned_by     UUID NOT NULL REFERENCES users(id),
    assigned_at     TIMESTAMPTZ NOT NULL DEFAULT now(),
    is_active       BOOLEAN NOT NULL DEFAULT TRUE,
    completed_at    TIMESTAMPTZ
);

CREATE UNIQUE INDEX uq_trip_active_responsibility
    ON trip_assignments (trip_id, responsibility)
    WHERE is_active = TRUE;

CREATE TABLE trip_documents (
    id                  UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id           UUID NOT NULL REFERENCES tenants(id),
    trip_id             UUID NOT NULL REFERENCES trips(id) ON DELETE CASCADE,
    stop_id             UUID REFERENCES trip_stops(id),
    document_type       trip_document_type NOT NULL,
    document_number     VARCHAR(100),
    file_url            TEXT NOT NULL,
    verification_status document_verification_status NOT NULL DEFAULT 'PENDING',
    rejection_reason    TEXT,
    uploaded_by         UUID NOT NULL REFERENCES users(id),
    verified_by         UUID REFERENCES users(id),
    verified_at         TIMESTAMPTZ,
    created_at          TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- =============================================================================
-- 7. EXPENSES, FINANCIAL OBLIGATIONS, PAYMENTS, COLLECTIONS & SETTLEMENTS
-- =============================================================================

CREATE TABLE trip_expenses (
    id                              UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id                       UUID NOT NULL REFERENCES tenants(id),
    expense_code                    VARCHAR(40) NOT NULL, -- e.g. EXP-2026-00001
    -- Golden Rule: Must link to a trip, truck, or authorized non-trip reference
    trip_id                         UUID REFERENCES trips(id),
    truck_id                        UUID REFERENCES trucks(id),
    vendor_id                       UUID REFERENCES vendors(id),
    non_trip_auth_ref               VARCHAR(64),
    category_id                     UUID NOT NULL REFERENCES expense_categories(id),
    subcategory_id                  UUID REFERENCES expense_categories(id),
    description                     TEXT NOT NULL,
    amount                          NUMERIC(12,2) NOT NULL CHECK (amount > 0),
    approved_amount                 NUMERIC(12,2) CHECK (approved_amount >= 0),
    expense_date                    DATE NOT NULL,
    -- Layer 1: Who incurred
    incurred_by_type                party_type NOT NULL,
    incurred_by_id                  UUID,
    -- Layer 2: Who actually paid
    paid_by_type                    party_type NOT NULL,
    paid_by_id                      UUID,
    paid_to                         VARCHAR(200) NOT NULL,
    payment_mode_id                 UUID REFERENCES payment_modes(id),
    transaction_ref                 VARCHAR(100),
    -- Layer 3: Who bears ultimate financial liability
    responsible_party               party_type NOT NULL,
    reimbursement_beneficiary_type  party_type,
    reimbursement_beneficiary_id    UUID,
    classification_type             payment_classification_type NOT NULL,
    receipt_url                     TEXT,
    duplicate_hash                  VARCHAR(64), -- SHA-256 of (tenant, truck/trip, category, date, amount)
    submitted_by                    UUID NOT NULL REFERENCES users(id),
    submitted_at                    TIMESTAMPTZ NOT NULL DEFAULT now(),
    verified_by                     UUID REFERENCES users(id),
    verified_at                     TIMESTAMPTZ,
    verification_status             expense_verification_status NOT NULL DEFAULT 'PENDING',
    verification_remarks            TEXT,
    settlement_status               expense_settlement_status NOT NULL DEFAULT 'PENDING_VERIFICATION',
    included_in_vendor_settlement_id UUID, -- prevents double counting
    created_at                      TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at                      TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (tenant_id, expense_code),
    CONSTRAINT chk_expense_traceable_ref CHECK (
        trip_id IS NOT NULL OR truck_id IS NOT NULL OR non_trip_auth_ref IS NOT NULL
    )
);

-- Unified Financial Obligations Queue (feeds the 4 Accounts Work Queues)
CREATE TABLE financial_obligations (
    id                  UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id           UUID NOT NULL REFERENCES tenants(id),
    obligation_code     VARCHAR(40) NOT NULL,
    queue_type          obligation_queue_type NOT NULL,
    obligation_type     obligation_type NOT NULL,
    direction           payment_direction_type NOT NULL,
    party_type          party_type NOT NULL,
    party_id            UUID NOT NULL,
    -- Golden Rule reference
    source_entity_type  VARCHAR(40) NOT NULL, -- TRIP_EXPENSE, VENDOR_SETTLEMENT, TRIP_COLLECTION, ADVANCE
    source_entity_id    UUID NOT NULL,
    trip_id             UUID REFERENCES trips(id),
    truck_id            UUID REFERENCES trucks(id),
    vendor_id           UUID REFERENCES vendors(id),
    customer_id         UUID REFERENCES customers(id),
    employee_id         UUID REFERENCES employees(id),
    driver_id           UUID REFERENCES drivers(id),
    amount_due          NUMERIC(14,2) NOT NULL CHECK (amount_due > 0),
    amount_settled      NUMERIC(14,2) NOT NULL DEFAULT 0.00 CHECK (amount_settled >= 0),
    outstanding_amount  NUMERIC(14,2) GENERATED ALWAYS AS (amount_due - amount_settled) STORED,
    due_date            DATE,
    status              obligation_status NOT NULL DEFAULT 'OPEN',
    exception_reason    TEXT,
    exception_approved_by UUID REFERENCES users(id),
    created_at          TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at          TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (tenant_id, obligation_code),
    CHECK (amount_settled <= amount_due)
);

-- Actual Money Movements (Payable, Receivable, Advances, Refunds, Reversals)
CREATE TABLE payments (
    id                      UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id               UUID NOT NULL REFERENCES tenants(id),
    payment_code            VARCHAR(40) NOT NULL, -- e.g. PAY-2026-00001
    classification_type     payment_classification_type NOT NULL,
    direction               payment_direction_type NOT NULL,
    payer_type              party_type NOT NULL,
    payer_id                UUID,
    recipient_type          party_type NOT NULL,
    recipient_id            UUID,
    -- Traceable business reference (Golden Rule)
    linked_trip_id          UUID REFERENCES trips(id),
    linked_vendor_id        UUID REFERENCES vendors(id),
    linked_customer_id      UUID REFERENCES customers(id),
    linked_employee_id      UUID REFERENCES employees(id),
    linked_driver_id        UUID REFERENCES drivers(id),
    amount                  NUMERIC(14,2) NOT NULL CHECK (amount > 0),
    allocated_amount        NUMERIC(14,2) NOT NULL DEFAULT 0.00 CHECK (allocated_amount >= 0),
    unallocated_amount      NUMERIC(14,2) GENERATED ALWAYS AS (amount - allocated_amount) STORED,
    payment_date            DATE NOT NULL,
    payment_mode_id         UUID NOT NULL REFERENCES payment_modes(id),
    utr_number              VARCHAR(100),
    bank_reference          VARCHAR(100),
    proof_url               TEXT,
    remarks                 TEXT,
    status                  payment_record_status NOT NULL DEFAULT 'DRAFT',
    is_advance              BOOLEAN NOT NULL DEFAULT FALSE,
    reversal_of_payment_id  UUID REFERENCES payments(id),
    processed_by            UUID NOT NULL REFERENCES users(id),
    approved_by             UUID REFERENCES users(id),
    reconciled_by           UUID REFERENCES users(id),
    reconciled_at           TIMESTAMPTZ,
    created_at              TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (tenant_id, payment_code),
    CHECK (allocated_amount <= amount),
    CHECK (
        linked_trip_id IS NOT NULL
        OR linked_vendor_id IS NOT NULL
        OR linked_customer_id IS NOT NULL
        OR linked_employee_id IS NOT NULL
        OR linked_driver_id IS NOT NULL
    )
);

-- Many-to-many allocation between Payments and Financial Obligations
CREATE TABLE payment_allocations (
    id                  UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id           UUID NOT NULL REFERENCES tenants(id),
    payment_id          UUID NOT NULL REFERENCES payments(id),
    obligation_id       UUID NOT NULL REFERENCES financial_obligations(id),
    allocated_amount    NUMERIC(14,2) NOT NULL CHECK (allocated_amount > 0),
    allocation_date     DATE NOT NULL DEFAULT CURRENT_DATE,
    is_reversed         BOOLEAN NOT NULL DEFAULT FALSE,
    reversal_reason     TEXT,
    allocated_by        UUID NOT NULL REFERENCES users(id),
    created_at          TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- Customer Collections (Receivables per Trip, supports partial collections)
CREATE TABLE collections (
    id                      UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id               UUID NOT NULL REFERENCES tenants(id),
    collection_code         VARCHAR(40) NOT NULL,
    trip_id                 UUID NOT NULL REFERENCES trips(id),
    customer_id             UUID NOT NULL REFERENCES customers(id),
    collection_owner_id     UUID NOT NULL REFERENCES employees(id),
    obligation_id           UUID REFERENCES financial_obligations(id),
    expected_amount         NUMERIC(14,2) NOT NULL CHECK (expected_amount >= 0),
    collected_amount        NUMERIC(14,2) NOT NULL DEFAULT 0.00 CHECK (collected_amount >= 0),
    credit_note_amount      NUMERIC(14,2) NOT NULL DEFAULT 0.00 CHECK (credit_note_amount >= 0),
    outstanding_amount      NUMERIC(14,2) GENERATED ALWAYS AS (
                                expected_amount - collected_amount - credit_note_amount
                            ) STORED,
    due_date                DATE,
    status                  collection_status NOT NULL DEFAULT 'PENDING',
    exception_approved_by   UUID REFERENCES users(id),
    exception_reason        TEXT,
    created_at              TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at              TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (tenant_id, collection_code)
);

-- Employee / Driver Reimbursements
CREATE TABLE employee_reimbursements (
    id                  UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id           UUID NOT NULL REFERENCES tenants(id),
    claim_code          VARCHAR(40) NOT NULL,
    beneficiary_type    party_type NOT NULL CHECK (beneficiary_type IN ('EMPLOYEE', 'DRIVER')),
    beneficiary_id      UUID NOT NULL,
    trip_expense_id     UUID NOT NULL REFERENCES trip_expenses(id),
    obligation_id       UUID REFERENCES financial_obligations(id),
    claim_amount        NUMERIC(12,2) NOT NULL CHECK (claim_amount > 0),
    settled_amount      NUMERIC(12,2) NOT NULL DEFAULT 0.00 CHECK (settled_amount >= 0),
    status              obligation_status NOT NULL DEFAULT 'OPEN',
    created_at          TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (tenant_id, claim_code),
    UNIQUE (tenant_id, trip_expense_id)
);

-- Monthly Vendor Settlements (Versioned & Period-Locked)
CREATE TABLE vendor_settlements (
    id                      UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id               UUID NOT NULL REFERENCES tenants(id),
    settlement_code         VARCHAR(40) NOT NULL, -- e.g. SET-2026-09-V001
    version_no              SMALLINT NOT NULL DEFAULT 1,
    vendor_id               UUID NOT NULL REFERENCES vendors(id),
    billing_year            SMALLINT NOT NULL,
    billing_month           SMALLINT NOT NULL CHECK (billing_month BETWEEN 1 AND 12),
    period_start            DATE NOT NULL,
    period_end              DATE NOT NULL,
    base_rental_amt         NUMERIC(14,2) NOT NULL DEFAULT 0.00,
    extra_km_amt            NUMERIC(14,2) NOT NULL DEFAULT 0.00,
    approved_expenses_amt   NUMERIC(14,2) NOT NULL DEFAULT 0.00,
    previous_dues_amt       NUMERIC(14,2) NOT NULL DEFAULT 0.00,
    additions_amt           NUMERIC(14,2) NOT NULL DEFAULT 0.00,
    advance_deduction_amt   NUMERIC(14,2) NOT NULL DEFAULT 0.00,
    penalty_deduction_amt   NUMERIC(14,2) NOT NULL DEFAULT 0.00,
    tds_deduction_amt       NUMERIC(14,2) NOT NULL DEFAULT 0.00,
    net_payable_amt         NUMERIC(14,2) NOT NULL DEFAULT 0.00,
    obligation_id           UUID REFERENCES financial_obligations(id),
    status                  settlement_status NOT NULL DEFAULT 'DRAFT',
    is_locked               BOOLEAN NOT NULL DEFAULT FALSE,
    superseded_by_id        UUID REFERENCES vendor_settlements(id),
    reopen_reason           TEXT,
    reopened_by             UUID REFERENCES users(id),
    generated_by            UUID NOT NULL REFERENCES users(id),
    approved_by             UUID REFERENCES users(id),
    approved_at             TIMESTAMPTZ,
    created_at              TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (tenant_id, vendor_id, billing_year, billing_month, version_no)
);

CREATE TABLE vendor_settlement_lines (
    id                      UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id               UUID NOT NULL REFERENCES tenants(id),
    settlement_id           UUID NOT NULL REFERENCES vendor_settlements(id) ON DELETE CASCADE,
    truck_id                UUID REFERENCES trucks(id),
    contract_id             UUID REFERENCES truck_contracts(id),
    trip_id                 UUID REFERENCES trips(id),
    trip_expense_id         UUID REFERENCES trip_expenses(id),
    line_type               VARCHAR(40) NOT NULL, -- BASE_RENT, EXTRA_KM, TRIP_EXPENSE, ADVANCE_RECOVERY, PENALTY, ADDITION
    description             TEXT NOT NULL,
    present_working_days    SMALLINT DEFAULT 0,
    present_idle_days       SMALLINT DEFAULT 0,
    absent_days             SMALLINT DEFAULT 0,
    billable_days           NUMERIC(6,2) DEFAULT 0,
    actual_km               NUMERIC(12,2) DEFAULT 0,
    included_km             NUMERIC(12,2) DEFAULT 0,
    extra_km                NUMERIC(12,2) DEFAULT 0,
    amount                  NUMERIC(14,2) NOT NULL,
    calculation_snapshot    JSONB NOT NULL DEFAULT '{}'::jsonb
);

-- Double-counting guard FK
ALTER TABLE trip_expenses
    ADD CONSTRAINT fk_expense_settlement FOREIGN KEY (included_in_vendor_settlement_id)
    REFERENCES vendor_settlements(id);

-- Append-Only Vendor Ledger
CREATE TABLE vendor_ledger (
    id                  UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id           UUID NOT NULL REFERENCES tenants(id),
    vendor_id           UUID NOT NULL REFERENCES vendors(id),
    entry_date          DATE NOT NULL,
    entry_type          ledger_entry_type NOT NULL,
    reference_type      VARCHAR(40) NOT NULL, -- VENDOR_SETTLEMENT, TRIP_EXPENSE, PAYMENT, OPENING_BALANCE, MANUAL_ADJUSTMENT
    reference_id        UUID NOT NULL,
    trip_id             UUID REFERENCES trips(id),
    truck_id            UUID REFERENCES trucks(id),
    debit_amount        NUMERIC(14,2) NOT NULL DEFAULT 0.00 CHECK (debit_amount >= 0),  -- reduces payable (payments, advances, penalties)
    credit_amount       NUMERIC(14,2) NOT NULL DEFAULT 0.00 CHECK (credit_amount >= 0), -- increases payable (rent, extra km, approved exp)
    running_balance     NUMERIC(14,2) NOT NULL,
    description         TEXT NOT NULL,
    reversal_of_id      UUID REFERENCES vendor_ledger(id),
    created_by          UUID NOT NULL REFERENCES users(id),
    created_at          TIMESTAMPTZ NOT NULL DEFAULT now(),
    CHECK ((debit_amount > 0 AND credit_amount = 0) OR (credit_amount > 0 AND debit_amount = 0))
);

CREATE TABLE reconciliations (
    id                  UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id           UUID NOT NULL REFERENCES tenants(id),
    queue_type          obligation_queue_type NOT NULL,
    obligation_id       UUID NOT NULL REFERENCES financial_obligations(id),
    payment_id          UUID REFERENCES payments(id),
    statement_ref       VARCHAR(100),
    reconciled_amount   NUMERIC(14,2) NOT NULL CHECK (reconciled_amount >= 0),
    discrepancy_amount  NUMERIC(14,2) NOT NULL DEFAULT 0.00,
    status              VARCHAR(32) NOT NULL DEFAULT 'MATCHED', -- MATCHED, PARTIAL, DISCREPANCY, REVERSED
    notes               TEXT,
    reconciled_by       UUID NOT NULL REFERENCES users(id),
    reconciled_at       TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE period_locks (
    id              UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id       UUID NOT NULL REFERENCES tenants(id),
    billing_year    SMALLINT NOT NULL,
    billing_month   SMALLINT NOT NULL CHECK (billing_month BETWEEN 1 AND 12),
    is_locked       BOOLEAN NOT NULL DEFAULT TRUE,
    locked_by       UUID NOT NULL REFERENCES users(id),
    locked_at       TIMESTAMPTZ NOT NULL DEFAULT now(),
    reopened_by     UUID REFERENCES users(id),
    reopened_at     TIMESTAMPTZ,
    reopen_reason   TEXT,
    UNIQUE (tenant_id, billing_year, billing_month)
);

-- =============================================================================
-- 8. CENTRAL OPS VERIFICATION, EXCEPTIONS, AUTOMATION & IMMUTABLE AUDIT LOGS
-- =============================================================================

CREATE TABLE verification_checklists (
    id                  UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id           UUID NOT NULL REFERENCES tenants(id),
    trip_id             UUID NOT NULL REFERENCES trips(id) ON DELETE CASCADE,
    verifier_id         UUID NOT NULL REFERENCES users(id),
    overall_outcome     trip_verification_status NOT NULL DEFAULT 'IN_REVIEW',
    completed_checks    SMALLINT NOT NULL DEFAULT 0,
    total_checks        SMALLINT NOT NULL DEFAULT 11,
    remarks             TEXT,
    verified_at         TIMESTAMPTZ,
    created_at          TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at          TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE verification_items (
    id              UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    checklist_id    UUID NOT NULL REFERENCES verification_checklists(id) ON DELETE CASCADE,
    check_code      VARCHAR(64) NOT NULL,
    check_label     VARCHAR(200) NOT NULL,
    status          verification_check_status NOT NULL DEFAULT 'PENDING',
    notes           TEXT,
    checked_by      UUID REFERENCES users(id),
    checked_at      TIMESTAMPTZ,
    UNIQUE (checklist_id, check_code)
);

CREATE TABLE operational_exceptions (
    id                  UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id           UUID NOT NULL REFERENCES tenants(id),
    exception_code      VARCHAR(40) NOT NULL,
    exception_type      VARCHAR(64) NOT NULL, -- MISSING_ATTENDANCE, IDLE_TRUCK_AGEING, ODOMETER_GPS_MISMATCH, DUPLICATE_EXPENSE, OVERDUE_COLLECTION, CONTRACT_EXPIRING
    severity            exception_severity NOT NULL DEFAULT 'MEDIUM',
    entity_type         VARCHAR(40) NOT NULL, -- TRUCK, TRIP, ATTENDANCE, EXPENSE, CONTRACT, COLLECTION
    entity_id           UUID NOT NULL,
    assigned_to_emp_id  UUID REFERENCES employees(id),
    escalated_to_emp_id UUID REFERENCES employees(id),
    ageing_days         SMALLINT NOT NULL DEFAULT 0,
    details_json        JSONB NOT NULL DEFAULT '{}'::jsonb,
    status              exception_status NOT NULL DEFAULT 'OPEN',
    resolution_notes    TEXT,
    resolved_by         UUID REFERENCES users(id),
    resolved_at         TIMESTAMPTZ,
    created_at          TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (tenant_id, exception_code)
);

CREATE TABLE notification_rules (
    id                      UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id               UUID NOT NULL REFERENCES tenants(id),
    rule_code               VARCHAR(64) NOT NULL,
    trigger_event           VARCHAR(64) NOT NULL,
    threshold_hours         INTEGER,
    escalate_after_hours    INTEGER,
    target_roles            TEXT[] NOT NULL,
    channels                TEXT[] NOT NULL DEFAULT ARRAY['IN_APP'],
    is_active               BOOLEAN NOT NULL DEFAULT TRUE,
    UNIQUE (tenant_id, rule_code)
);

CREATE TABLE audit_logs (
    id              UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id       UUID NOT NULL REFERENCES tenants(id),
    actor_user_id   UUID REFERENCES users(id),
    actor_role      VARCHAR(64),
    action          VARCHAR(64) NOT NULL, -- CREATE, UPDATE, STATUS_CHANGE, APPROVE, REJECT, LOCK, REOPEN, REVERSE
    entity_type     VARCHAR(64) NOT NULL,
    entity_id       UUID NOT NULL,
    old_values      JSONB,
    new_values      JSONB,
    reason          TEXT,
    approved_by     UUID REFERENCES users(id),
    ip_address      INET,
    request_id      VARCHAR(64),
    created_at      TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- =============================================================================
-- 9. PERFORMANCE INDEXES
-- =============================================================================

CREATE INDEX idx_trucks_tenant_status ON trucks(tenant_id, status);
CREATE INDEX idx_trucks_vendor ON trucks(tenant_id, vendor_id);
CREATE INDEX idx_contracts_truck_dates ON truck_contracts(tenant_id, truck_id, effective_from, effective_to);
CREATE INDEX idx_attendance_date_status ON attendance(tenant_id, attendance_date, status);
CREATE INDEX idx_trips_statuses ON trips(tenant_id, operational_status, verification_status, financial_status);
CREATE INDEX idx_trips_truck_booking ON trips(tenant_id, truck_id, booking_date);
CREATE INDEX idx_trip_assignments_emp ON trip_assignments(tenant_id, employee_id, is_active);
CREATE INDEX idx_expenses_trip_verif ON trip_expenses(tenant_id, trip_id, verification_status);
CREATE INDEX idx_expenses_dup_hash ON trip_expenses(tenant_id, duplicate_hash);
CREATE INDEX idx_obligations_queue ON financial_obligations(tenant_id, queue_type, status);
CREATE INDEX idx_payments_date_status ON payments(tenant_id, payment_date, status);
CREATE INDEX idx_vendor_ledger_vendor_date ON vendor_ledger(tenant_id, vendor_id, entry_date, created_at);
CREATE INDEX idx_exceptions_status ON operational_exceptions(tenant_id, status, severity);
CREATE INDEX idx_audit_entity ON audit_logs(tenant_id, entity_type, entity_id, created_at DESC);

COMMIT;
