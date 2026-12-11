from datetime import date, datetime
from decimal import Decimal
from sqlalchemy import Boolean, Date, ForeignKey, Index, JSON, Numeric, SmallInteger, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, TimestampMixin, UTCDateTime, UUIDPrimaryKeyMixin, utc_now


class Customer(Base, UUIDPrimaryKeyMixin):
    __tablename__ = "customers"
    __table_args__ = (UniqueConstraint("tenant_id", "customer_code"),)

    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), nullable=False)
    customer_code: Mapped[str] = mapped_column(String(32), nullable=False)
    legal_name: Mapped[str] = mapped_column(String(200), nullable=False)
    trade_name: Mapped[str | None] = mapped_column(String(200))
    gstin: Mapped[str | None] = mapped_column(String(20))
    contact_name: Mapped[str | None] = mapped_column(String(120))
    contact_phone: Mapped[str | None] = mapped_column(String(20))
    contact_email: Mapped[str | None] = mapped_column(String(255))
    billing_address: Mapped[str | None] = mapped_column(Text)
    credit_days: Mapped[int] = mapped_column(SmallInteger, default=15, nullable=False)
    opening_receivable: Mapped[Decimal] = mapped_column(Numeric(14, 2), default=Decimal("0.00"), nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)


class Vendor(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    __tablename__ = "vendors"
    __table_args__ = (UniqueConstraint("tenant_id", "vendor_code"),)

    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), nullable=False)
    vendor_code: Mapped[str] = mapped_column(String(32), nullable=False)
    business_name: Mapped[str] = mapped_column(String(200), nullable=False)
    owner_name: Mapped[str | None] = mapped_column(String(150))
    contact_phone: Mapped[str] = mapped_column(String(20), nullable=False)
    contact_email: Mapped[str | None] = mapped_column(String(255))
    pan_number: Mapped[str | None] = mapped_column(String(16))
    gstin: Mapped[str | None] = mapped_column(String(20))
    bank_account_name: Mapped[str | None] = mapped_column(String(150))
    bank_account_no: Mapped[str | None] = mapped_column(String(40))
    bank_ifsc: Mapped[str | None] = mapped_column(String(16))
    bank_name: Mapped[str | None] = mapped_column(String(100))
    registered_address: Mapped[str | None] = mapped_column(Text)
    credit_period_days: Mapped[int] = mapped_column(SmallInteger, default=30, nullable=False)
    tds_rate_pct: Mapped[Decimal] = mapped_column(Numeric(5, 2), default=Decimal("1.00"), nullable=False)
    opening_balance: Mapped[Decimal] = mapped_column(Numeric(14, 2), default=Decimal("0.00"), nullable=False)
    payment_terms_default: Mapped[str | None] = mapped_column(String(32))
    status: Mapped[str] = mapped_column(String(20), default="ACTIVE", nullable=False)
    created_by: Mapped[str | None] = mapped_column(ForeignKey("users.id"))
    last_modified_by: Mapped[str | None] = mapped_column(ForeignKey("users.id"))


class Driver(Base, UUIDPrimaryKeyMixin):
    __tablename__ = "drivers"
    __table_args__ = (
        UniqueConstraint("tenant_id", "driver_code"),
        UniqueConstraint("tenant_id", "license_number"),
    )

    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), nullable=False)
    driver_code: Mapped[str] = mapped_column(String(32), nullable=False)
    full_name: Mapped[str] = mapped_column(String(150), nullable=False)
    mobile: Mapped[str] = mapped_column(String(20), nullable=False)
    license_number: Mapped[str] = mapped_column(String(64), nullable=False)
    license_expiry: Mapped[date | None] = mapped_column(Date)
    vendor_id: Mapped[str | None] = mapped_column(ForeignKey("vendors.id"))
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)


class Truck(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    __tablename__ = "trucks"
    __table_args__ = (
        UniqueConstraint("tenant_id", "vehicle_number"),
        Index("ix_trucks_tenant_vendor_team", "tenant_id", "vendor_id", "team_id"),
    )

    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), nullable=False)
    vehicle_number: Mapped[str] = mapped_column(String(24), nullable=False)
    vehicle_type: Mapped[str] = mapped_column(String(64), nullable=False)
    tonnage_capacity: Mapped[Decimal] = mapped_column(Numeric(8, 2), nullable=False)
    ownership: Mapped[str] = mapped_column(String(32), default="VENDOR_OWNED", nullable=False)
    vendor_id: Mapped[str] = mapped_column(ForeignKey("vendors.id"), nullable=False)
    home_warehouse_id: Mapped[str | None] = mapped_column(ForeignKey("warehouses.id"))
    team_id: Mapped[str | None] = mapped_column(ForeignKey("teams.id"))
    assigned_employee_id: Mapped[str | None] = mapped_column(ForeignKey("employees.id"))
    gps_device_id: Mapped[str | None] = mapped_column(String(64))
    joining_date: Mapped[date] = mapped_column(Date, nullable=False)
    exit_date: Mapped[date | None] = mapped_column(Date)
    current_odometer_km: Mapped[Decimal] = mapped_column(Numeric(12, 2), default=Decimal("0.00"), nullable=False)
    status: Mapped[str] = mapped_column(String(24), default="ACTIVE", nullable=False)
    created_by: Mapped[str | None] = mapped_column(ForeignKey("users.id"))
    last_modified_by: Mapped[str | None] = mapped_column(ForeignKey("users.id"))


class TruckDocument(Base, UUIDPrimaryKeyMixin):
    __tablename__ = "truck_documents"

    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), nullable=False)
    truck_id: Mapped[str] = mapped_column(ForeignKey("trucks.id"), nullable=False)
    document_type: Mapped[str] = mapped_column(String(32), nullable=False)
    document_number: Mapped[str | None] = mapped_column(String(100))
    issued_on: Mapped[date | None] = mapped_column(Date)
    expiry_date: Mapped[date | None] = mapped_column(Date)
    file_url: Mapped[str] = mapped_column(Text, nullable=False)
    verification_status: Mapped[str] = mapped_column(String(24), default="PENDING", nullable=False)
    uploaded_by: Mapped[str | None] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=utc_now, nullable=False)


class TruckContract(Base, UUIDPrimaryKeyMixin):
    __tablename__ = "truck_contracts"
    __table_args__ = (
        UniqueConstraint("tenant_id", "contract_code", "version_no"),
        Index("ix_contracts_truck_effective", "tenant_id", "truck_id", "effective_from", "effective_to"),
    )

    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), nullable=False)
    contract_code: Mapped[str] = mapped_column(String(40), nullable=False)
    version_no: Mapped[int] = mapped_column(SmallInteger, default=1, nullable=False)
    truck_id: Mapped[str] = mapped_column(ForeignKey("trucks.id"), nullable=False)
    vendor_id: Mapped[str] = mapped_column(ForeignKey("vendors.id"), nullable=False)
    effective_from: Mapped[date] = mapped_column(Date, nullable=False)
    effective_to: Mapped[date | None] = mapped_column(Date)
    rental_model: Mapped[str] = mapped_column(String(32), default="PRORATED_MONTHLY", nullable=False)
    rental_charging_basis: Mapped[str] = mapped_column(String(32), default="MONTHLY_PRORATED", nullable=False)
    monthly_rent: Mapped[Decimal] = mapped_column(Numeric(12, 2), default=Decimal("0.00"), nullable=False)
    daily_rent: Mapped[Decimal] = mapped_column(Numeric(12, 2), default=Decimal("0.00"), nullable=False)
    fixed_trip_rental_amt: Mapped[Decimal] = mapped_column(Numeric(12, 2), default=Decimal("0.00"), nullable=False)
    fixed_profit_share_amt: Mapped[Decimal] = mapped_column(Numeric(12, 2), default=Decimal("0.00"), nullable=False)
    contract_period_days: Mapped[int] = mapped_column(SmallInteger, default=30, nullable=False)
    included_km: Mapped[Decimal] = mapped_column(Numeric(10, 2), default=Decimal("0.00"), nullable=False)
    extra_km_rate: Mapped[Decimal] = mapped_column(Numeric(10, 2), default=Decimal("0.00"), nullable=False)
    prorate_included_km: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    idle_treatment: Mapped[str] = mapped_column(String(40), default="BILLABLE_FULL", nullable=False)
    idle_billable_pct: Mapped[Decimal] = mapped_column(Numeric(5, 2), default=Decimal("100.00"), nullable=False)
    free_idle_days_per_month: Mapped[int] = mapped_column(SmallInteger, default=0, nullable=False)
    absent_treatment: Mapped[str] = mapped_column(String(40), default="PRO_RATA_DEDUCTION", nullable=False)
    absent_penalty_amount: Mapped[Decimal] = mapped_column(Numeric(10, 2), default=Decimal("0.00"), nullable=False)
    absent_penalty_multiplier: Mapped[Decimal] = mapped_column(Numeric(5, 2), default=Decimal("1.00"), nullable=False)
    maintenance_billable: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    maintenance_treatment: Mapped[str] = mapped_column(String(40), default="PRO_RATA_DEDUCTION", nullable=False)
    maintenance_penalty_amount: Mapped[Decimal] = mapped_column(Numeric(10, 2), default=Decimal("0.00"), nullable=False)
    breakdown_billable: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    breakdown_treatment: Mapped[str] = mapped_column(String(40), default="PRO_RATA_DEDUCTION", nullable=False)
    breakdown_penalty_amount: Mapped[Decimal] = mapped_column(Numeric(10, 2), default=Decimal("0.00"), nullable=False)
    standby_billable: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    fuel_included_in_rent: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    driver_included_in_rent: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    toll_included_in_rent: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    expense_recovery_rules_json: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False)
    commercial_terms_json: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False)
    amendment_reason: Mapped[str | None] = mapped_column(Text)
    supersedes_contract_id: Mapped[str | None] = mapped_column(ForeignKey("truck_contracts.id"))
    status: Mapped[str] = mapped_column(String(24), default="ACTIVE", nullable=False)
    approved_by: Mapped[str | None] = mapped_column(ForeignKey("users.id"))
    approved_at: Mapped[datetime | None] = mapped_column(UTCDateTime())
    created_by: Mapped[str | None] = mapped_column(ForeignKey("users.id"))
    last_modified_by: Mapped[str | None] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=utc_now, nullable=False)


class Attendance(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    __tablename__ = "attendance"
    __table_args__ = (
        UniqueConstraint("tenant_id", "truck_id", "attendance_date"),
        Index("ix_attendance_date_team", "tenant_id", "attendance_date", "team_id"),
    )

    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), nullable=False)
    attendance_date: Mapped[date] = mapped_column(Date, nullable=False)
    truck_id: Mapped[str] = mapped_column(ForeignKey("trucks.id"), nullable=False)
    warehouse_id: Mapped[str | None] = mapped_column(ForeignKey("warehouses.id"))
    team_id: Mapped[str | None] = mapped_column(ForeignKey("teams.id"))
    linked_trip_id: Mapped[str | None] = mapped_column(ForeignKey("trips.id"))
    status: Mapped[str] = mapped_column(String(32), nullable=False)
    opening_odometer_km: Mapped[Decimal | None] = mapped_column(Numeric(12, 2))
    closing_odometer_km: Mapped[Decimal | None] = mapped_column(Numeric(12, 2))
    daily_km: Mapped[Decimal | None] = mapped_column(Numeric(10, 2))
    idle_reason_code: Mapped[str | None] = mapped_column(String(64))
    idle_or_absent_reason: Mapped[str | None] = mapped_column(Text)
    idle_started_at: Mapped[datetime | None] = mapped_column(UTCDateTime())
    idle_ended_at: Mapped[datetime | None] = mapped_column(UTCDateTime())
    consecutive_idle_days: Mapped[int] = mapped_column(SmallInteger, default=0, nullable=False)
    assigned_employee_id: Mapped[str | None] = mapped_column(ForeignKey("employees.id"))
    remarks: Mapped[str | None] = mapped_column(Text)
    approval_status: Mapped[str] = mapped_column(String(24), default="PENDING", nullable=False)
    submitted_by: Mapped[str | None] = mapped_column(ForeignKey("users.id"))
    approved_by: Mapped[str | None] = mapped_column(ForeignKey("users.id"))
    approved_at: Mapped[datetime | None] = mapped_column(UTCDateTime())
    last_modified_by: Mapped[str | None] = mapped_column(ForeignKey("users.id"))


class AttendanceSplitEvent(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    __tablename__ = "attendance_split_events"

    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), nullable=False)
    attendance_id: Mapped[str] = mapped_column(ForeignKey("attendance.id", ondelete="CASCADE"), nullable=False)
    truck_id: Mapped[str] = mapped_column(ForeignKey("trucks.id"), nullable=False)
    trip_id: Mapped[str | None] = mapped_column(ForeignKey("trips.id"))
    event_status: Mapped[str] = mapped_column(String(32), nullable=False)
    started_at: Mapped[datetime] = mapped_column(UTCDateTime(), nullable=False)
    ended_at: Mapped[datetime | None] = mapped_column(UTCDateTime())
    odometer_km: Mapped[Decimal | None] = mapped_column(Numeric(12, 2))
    team_id: Mapped[str | None] = mapped_column(ForeignKey("teams.id"))
    responsible_employee_id: Mapped[str | None] = mapped_column(ForeignKey("employees.id"))
    notes: Mapped[str | None] = mapped_column(Text)
    created_by: Mapped[str | None] = mapped_column(ForeignKey("users.id"))
    last_modified_by: Mapped[str | None] = mapped_column(ForeignKey("users.id"))


class IdleIncident(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    __tablename__ = "idle_incidents"
    __table_args__ = (
        UniqueConstraint("tenant_id", "incident_code"),
        Index("ix_idle_incidents_status", "tenant_id", "alert_status", "truck_id"),
    )

    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), nullable=False)
    incident_code: Mapped[str] = mapped_column(String(40), nullable=False)
    truck_id: Mapped[str] = mapped_column(ForeignKey("trucks.id"), nullable=False)
    vendor_id: Mapped[str] = mapped_column(ForeignKey("vendors.id"), nullable=False)
    attendance_id: Mapped[str | None] = mapped_column(ForeignKey("attendance.id"))
    team_id: Mapped[str | None] = mapped_column(ForeignKey("teams.id"))
    responsible_employee_id: Mapped[str | None] = mapped_column(ForeignKey("employees.id"))
    idle_started_at: Mapped[datetime] = mapped_column(UTCDateTime(), nullable=False)
    idle_ended_at: Mapped[datetime | None] = mapped_column(UTCDateTime())
    duration_hours: Mapped[Decimal] = mapped_column(Numeric(8, 2), default=Decimal("0.00"), nullable=False)
    threshold_hours_snapshot: Mapped[Decimal] = mapped_column(Numeric(8, 2), nullable=False)
    config_version_id: Mapped[str | None] = mapped_column(ForeignKey("system_config_versions.id"))
    alert_status: Mapped[str] = mapped_column(String(24), default="OPEN", nullable=False)
    idle_reason_code: Mapped[str | None] = mapped_column(String(64))
    idle_reason_description: Mapped[str | None] = mapped_column(Text)
    reason_submitted_by: Mapped[str | None] = mapped_column(ForeignKey("users.id"))
    reason_submitted_at: Mapped[datetime | None] = mapped_column(UTCDateTime())
    created_by: Mapped[str | None] = mapped_column(ForeignKey("users.id"))
    last_modified_by: Mapped[str | None] = mapped_column(ForeignKey("users.id"))


class VendorDebitNote(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    __tablename__ = "vendor_debit_notes"
    __table_args__ = (
        UniqueConstraint("tenant_id", "debit_note_code"),
        UniqueConstraint("tenant_id", "truck_id", "attendance_date", "reason_type"),
    )

    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), nullable=False)
    debit_note_code: Mapped[str] = mapped_column(String(40), nullable=False)
    vendor_id: Mapped[str] = mapped_column(ForeignKey("vendors.id"), nullable=False)
    truck_id: Mapped[str] = mapped_column(ForeignKey("trucks.id"), nullable=False)
    team_id: Mapped[str | None] = mapped_column(ForeignKey("teams.id"))
    responsible_employee_id: Mapped[str | None] = mapped_column(ForeignKey("employees.id"))
    contract_id: Mapped[str | None] = mapped_column(ForeignKey("truck_contracts.id"))
    contract_version_no: Mapped[int | None] = mapped_column(SmallInteger)
    attendance_date: Mapped[date] = mapped_column(Date, nullable=False)
    reason_type: Mapped[str] = mapped_column(String(32), nullable=False)
    amount: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(String(24), default="OPEN", nullable=False)
    created_by: Mapped[str | None] = mapped_column(ForeignKey("users.id"))
    approved_by: Mapped[str | None] = mapped_column(ForeignKey("users.id"))
    last_modified_by: Mapped[str | None] = mapped_column(ForeignKey("users.id"))


class DailyRentalCalculation(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    __tablename__ = "daily_rental_calculations"
    __table_args__ = (
        UniqueConstraint("tenant_id", "truck_id", "attendance_date"),
        Index("ix_daily_rental_vendor_date", "tenant_id", "vendor_id", "attendance_date"),
    )

    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), nullable=False)
    attendance_date: Mapped[date] = mapped_column(Date, nullable=False)
    attendance_id: Mapped[str] = mapped_column(ForeignKey("attendance.id"), nullable=False)
    truck_id: Mapped[str] = mapped_column(ForeignKey("trucks.id"), nullable=False)
    vendor_id: Mapped[str] = mapped_column(ForeignKey("vendors.id"), nullable=False)
    team_id: Mapped[str | None] = mapped_column(ForeignKey("teams.id"))
    responsible_employee_id: Mapped[str | None] = mapped_column(ForeignKey("employees.id"))
    contract_id: Mapped[str | None] = mapped_column(ForeignKey("truck_contracts.id"))
    contract_version_no: Mapped[int | None] = mapped_column(SmallInteger)
    attendance_status: Mapped[str] = mapped_column(String(32), nullable=False)
    contractual_daily_rental: Mapped[Decimal] = mapped_column(Numeric(12, 2), default=Decimal("0.00"), nullable=False)
    actual_working_rental: Mapped[Decimal] = mapped_column(Numeric(12, 2), default=Decimal("0.00"), nullable=False)
    idle_rental: Mapped[Decimal] = mapped_column(Numeric(12, 2), default=Decimal("0.00"), nullable=False)
    absent_deduction: Mapped[Decimal] = mapped_column(Numeric(12, 2), default=Decimal("0.00"), nullable=False)
    maintenance_deduction: Mapped[Decimal] = mapped_column(Numeric(12, 2), default=Decimal("0.00"), nullable=False)
    breakdown_deduction: Mapped[Decimal] = mapped_column(Numeric(12, 2), default=Decimal("0.00"), nullable=False)
    net_vendor_payable: Mapped[Decimal] = mapped_column(Numeric(12, 2), default=Decimal("0.00"), nullable=False)
    operational_loss: Mapped[Decimal] = mapped_column(Numeric(12, 2), default=Decimal("0.00"), nullable=False)
    debit_note_id: Mapped[str | None] = mapped_column(ForeignKey("vendor_debit_notes.id"))
    calculation_snapshot_json: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False)
    created_by: Mapped[str | None] = mapped_column(ForeignKey("users.id"))
    last_modified_by: Mapped[str | None] = mapped_column(ForeignKey("users.id"))


class OdometerLog(Base, UUIDPrimaryKeyMixin):
    __tablename__ = "odometer_logs"

    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), nullable=False)
    truck_id: Mapped[str] = mapped_column(ForeignKey("trucks.id"), nullable=False)
    trip_id: Mapped[str | None] = mapped_column(ForeignKey("trips.id"))
    attendance_id: Mapped[str | None] = mapped_column(ForeignKey("attendance.id"))
    reading_km: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    gps_reading_km: Mapped[Decimal | None] = mapped_column(Numeric(12, 2))
    discrepancy_km: Mapped[Decimal | None] = mapped_column(Numeric(10, 2))
    source: Mapped[str] = mapped_column(String(32), nullable=False)
    recorded_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=utc_now, nullable=False)
    photo_url: Mapped[str | None] = mapped_column(Text)
    recorded_by: Mapped[str | None] = mapped_column(ForeignKey("users.id"))
    verified_by: Mapped[str | None] = mapped_column(ForeignKey("users.id"))
