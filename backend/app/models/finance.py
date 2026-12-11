from datetime import date, datetime
from decimal import Decimal
from sqlalchemy import Boolean, Date, ForeignKey, Index, JSON, Numeric, SmallInteger, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, TimestampMixin, UTCDateTime, UUIDPrimaryKeyMixin, utc_now


class ExpenseCategory(Base, UUIDPrimaryKeyMixin):
    __tablename__ = "expense_categories"
    __table_args__ = (UniqueConstraint("tenant_id", "category_code"),)

    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), nullable=False)
    category_code: Mapped[str] = mapped_column(String(32), nullable=False)
    category_name: Mapped[str] = mapped_column(String(80), nullable=False)
    parent_category_id: Mapped[str | None] = mapped_column(ForeignKey("expense_categories.id"))
    default_liability: Mapped[str | None] = mapped_column(String(24), default=None, nullable=True)
    requires_receipt: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    receipt_threshold_amt: Mapped[Decimal] = mapped_column(Numeric(12, 2), default=Decimal("0.00"), nullable=False)
    accounting_code: Mapped[str | None] = mapped_column(String(32))
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)


class LiabilityParty(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    """Independent master of financially responsible parties for expenses & settlements."""

    __tablename__ = "liability_parties"
    __table_args__ = (UniqueConstraint("tenant_id", "party_code"),)

    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), nullable=False)
    party_code: Mapped[str] = mapped_column(String(32), nullable=False)
    party_name: Mapped[str] = mapped_column(String(80), nullable=False)
    party_type: Mapped[str] = mapped_column(String(32), default="OTHER", nullable=False)
    description: Mapped[str | None] = mapped_column(Text)
    is_system: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    created_by: Mapped[str | None] = mapped_column(ForeignKey("users.id"))
    last_modified_by: Mapped[str | None] = mapped_column(ForeignKey("users.id"))


class PaymentMode(Base, UUIDPrimaryKeyMixin):
    __tablename__ = "payment_modes"
    __table_args__ = (UniqueConstraint("tenant_id", "mode_code"),)

    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), nullable=False)
    mode_code: Mapped[str] = mapped_column(String(32), nullable=False)
    mode_name: Mapped[str] = mapped_column(String(80), nullable=False)
    requires_utr: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)


class TripExpense(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    __tablename__ = "trip_expenses"
    __table_args__ = (
        UniqueConstraint("tenant_id", "expense_code"),
        Index("ix_trip_expenses_trip_team", "tenant_id", "trip_id", "team_id"),
    )

    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), nullable=False)
    expense_code: Mapped[str] = mapped_column(String(40), nullable=False)
    trip_id: Mapped[str | None] = mapped_column(ForeignKey("trips.id"))
    truck_id: Mapped[str | None] = mapped_column(ForeignKey("trucks.id"))
    vendor_id: Mapped[str | None] = mapped_column(ForeignKey("vendors.id"))
    team_id: Mapped[str | None] = mapped_column(ForeignKey("teams.id"))
    non_trip_auth_ref: Mapped[str | None] = mapped_column(String(64))
    category_id: Mapped[str] = mapped_column(ForeignKey("expense_categories.id"), nullable=False)
    subcategory_id: Mapped[str | None] = mapped_column(ForeignKey("expense_categories.id"))
    description: Mapped[str] = mapped_column(Text, nullable=False)
    notes: Mapped[str | None] = mapped_column(Text)
    is_estimated: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    amount: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    approved_amount: Mapped[Decimal | None] = mapped_column(Numeric(12, 2))
    expense_date: Mapped[date] = mapped_column(Date, nullable=False)
    incurred_by_type: Mapped[str] = mapped_column(String(24), nullable=False)
    incurred_by_id: Mapped[str | None] = mapped_column(String(36))
    paid_by_type: Mapped[str] = mapped_column(String(24), nullable=False)
    paid_by_id: Mapped[str | None] = mapped_column(String(36))
    paid_to: Mapped[str] = mapped_column(String(200), nullable=False)
    payment_mode_id: Mapped[str | None] = mapped_column(ForeignKey("payment_modes.id"))
    transaction_ref: Mapped[str | None] = mapped_column(String(100))
    responsible_party: Mapped[str] = mapped_column(String(24), nullable=False)
    payable_or_receivable: Mapped[str] = mapped_column(String(20), default="PAYABLE", nullable=False)
    reimbursement_beneficiary_type: Mapped[str | None] = mapped_column(String(24))
    reimbursement_beneficiary_id: Mapped[str | None] = mapped_column(String(36))
    classification_type: Mapped[str] = mapped_column(String(32), nullable=False)
    receipt_url: Mapped[str | None] = mapped_column(Text)
    duplicate_hash: Mapped[str | None] = mapped_column(String(64))
    submitted_by: Mapped[str] = mapped_column(ForeignKey("users.id"), nullable=False)
    submitted_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=utc_now, nullable=False)
    verified_by: Mapped[str | None] = mapped_column(ForeignKey("users.id"))
    verified_at: Mapped[datetime | None] = mapped_column(UTCDateTime())
    verification_status: Mapped[str] = mapped_column(String(24), default="PENDING", nullable=False)
    verification_remarks: Mapped[str | None] = mapped_column(Text)
    settlement_status: Mapped[str] = mapped_column(String(32), default="PENDING_VERIFICATION", nullable=False)
    included_in_vendor_settlement_id: Mapped[str | None] = mapped_column(ForeignKey("vendor_settlements.id"))
    last_modified_by: Mapped[str | None] = mapped_column(ForeignKey("users.id"))


class TripExpenseRevision(Base, UUIDPrimaryKeyMixin):
    __tablename__ = "trip_expense_revisions"
    __table_args__ = (UniqueConstraint("trip_expense_id", "revision_no"),)

    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), nullable=False)
    trip_expense_id: Mapped[str] = mapped_column(ForeignKey("trip_expenses.id", ondelete="CASCADE"), nullable=False)
    revision_no: Mapped[int] = mapped_column(SmallInteger, default=1, nullable=False)
    revision_type: Mapped[str] = mapped_column(String(24), nullable=False)  # ESTIMATED, ACTUAL, CORRECTION
    amount: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    paid_by_type: Mapped[str] = mapped_column(String(24), nullable=False)
    responsible_party: Mapped[str] = mapped_column(String(24), nullable=False)
    notes: Mapped[str | None] = mapped_column(Text)
    created_by: Mapped[str] = mapped_column(ForeignKey("users.id"), nullable=False)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=utc_now, nullable=False)


class TripReconciliation(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    __tablename__ = "trip_reconciliations"
    __table_args__ = (UniqueConstraint("tenant_id", "reconciliation_code"),)

    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), nullable=False)
    reconciliation_code: Mapped[str] = mapped_column(String(40), nullable=False)
    trip_id: Mapped[str] = mapped_column(ForeignKey("trips.id", ondelete="CASCADE"), nullable=False)
    estimated_expense_total: Mapped[Decimal] = mapped_column(Numeric(14, 2), default=Decimal("0.00"), nullable=False)
    actual_expense_total: Mapped[Decimal] = mapped_column(Numeric(14, 2), default=Decimal("0.00"), nullable=False)
    difference_amt: Mapped[Decimal] = mapped_column(Numeric(14, 2), default=Decimal("0.00"), nullable=False)
    difference_pct: Mapped[Decimal] = mapped_column(Numeric(8, 2), default=Decimal("0.00"), nullable=False)
    vendor_payable_amt: Mapped[Decimal] = mapped_column(Numeric(14, 2), default=Decimal("0.00"), nullable=False)
    company_payable_amt: Mapped[Decimal] = mapped_column(Numeric(14, 2), default=Decimal("0.00"), nullable=False)
    employee_reimbursement_amt: Mapped[Decimal] = mapped_column(Numeric(14, 2), default=Decimal("0.00"), nullable=False)
    final_odometer_km: Mapped[Decimal | None] = mapped_column(Numeric(12, 2))
    actual_distance_km: Mapped[Decimal | None] = mapped_column(Numeric(10, 2))
    breakdown_json: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False)
    verification_status: Mapped[str] = mapped_column(String(24), default="PENDING", nullable=False)
    reconciled_by: Mapped[str] = mapped_column(ForeignKey("users.id"), nullable=False)
    verified_by: Mapped[str | None] = mapped_column(ForeignKey("users.id"))
    verified_at: Mapped[datetime | None] = mapped_column(UTCDateTime())
    notes: Mapped[str | None] = mapped_column(Text)


class FinancialObligation(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    __tablename__ = "financial_obligations"
    __table_args__ = (
        UniqueConstraint("tenant_id", "obligation_code"),
        UniqueConstraint(
            "tenant_id",
            "source_entity_type",
            "source_entity_id",
            "obligation_type",
            name="uq_fin_obl_source_identity",
        ),
        Index("ix_fin_obls_vendor_team", "tenant_id", "vendor_id", "team_id", "status"),
    )

    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), nullable=False)
    obligation_code: Mapped[str] = mapped_column(String(40), nullable=False)
    queue_type: Mapped[str] = mapped_column(String(32), nullable=False)
    obligation_type: Mapped[str] = mapped_column(String(40), nullable=False)
    direction: Mapped[str] = mapped_column(String(24), nullable=False)
    party_type: Mapped[str] = mapped_column(String(24), nullable=False)
    party_id: Mapped[str] = mapped_column(String(36), nullable=False)
    source_entity_type: Mapped[str] = mapped_column(String(40), nullable=False)
    source_entity_id: Mapped[str] = mapped_column(String(36), nullable=False)
    trip_id: Mapped[str | None] = mapped_column(ForeignKey("trips.id"))
    truck_id: Mapped[str | None] = mapped_column(ForeignKey("trucks.id"))
    vendor_id: Mapped[str | None] = mapped_column(ForeignKey("vendors.id"))
    customer_id: Mapped[str | None] = mapped_column(ForeignKey("customers.id"))
    employee_id: Mapped[str | None] = mapped_column(ForeignKey("employees.id"))
    driver_id: Mapped[str | None] = mapped_column(ForeignKey("drivers.id"))
    team_id: Mapped[str | None] = mapped_column(ForeignKey("teams.id"))
    amount_due: Mapped[Decimal] = mapped_column(Numeric(14, 2), nullable=False)
    amount_settled: Mapped[Decimal] = mapped_column(Numeric(14, 2), default=Decimal("0.00"), nullable=False)
    outstanding_amount: Mapped[Decimal] = mapped_column(Numeric(14, 2), nullable=False)
    due_date: Mapped[date | None] = mapped_column(Date)
    status: Mapped[str] = mapped_column(String(24), default="OPEN", nullable=False)
    verification_status: Mapped[str] = mapped_column(String(24), default="VERIFIED", nullable=False)
    adjusted_from_obligation_id: Mapped[str | None] = mapped_column(
        ForeignKey("financial_obligations.id", name="fk_fin_obls_adjusted_from")
    )
    source_snapshot_json: Mapped[dict | None] = mapped_column(JSON)
    exception_reason: Mapped[str | None] = mapped_column(Text)
    exception_approved_by: Mapped[str | None] = mapped_column(ForeignKey("users.id"))


class Payment(Base, UUIDPrimaryKeyMixin):
    __tablename__ = "payments"
    __table_args__ = (UniqueConstraint("tenant_id", "payment_code"),)

    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), nullable=False)
    payment_code: Mapped[str] = mapped_column(String(40), nullable=False)
    classification_type: Mapped[str] = mapped_column(String(32), nullable=False)
    direction: Mapped[str] = mapped_column(String(24), nullable=False)
    payer_type: Mapped[str] = mapped_column(String(24), nullable=False)
    payer_id: Mapped[str | None] = mapped_column(String(36))
    recipient_type: Mapped[str] = mapped_column(String(24), nullable=False)
    recipient_id: Mapped[str | None] = mapped_column(String(36))
    linked_trip_id: Mapped[str | None] = mapped_column(ForeignKey("trips.id"))
    linked_vendor_id: Mapped[str | None] = mapped_column(ForeignKey("vendors.id"))
    linked_customer_id: Mapped[str | None] = mapped_column(ForeignKey("customers.id"))
    linked_employee_id: Mapped[str | None] = mapped_column(ForeignKey("employees.id"))
    linked_driver_id: Mapped[str | None] = mapped_column(ForeignKey("drivers.id"))
    team_id: Mapped[str | None] = mapped_column(ForeignKey("teams.id"))
    amount: Mapped[Decimal] = mapped_column(Numeric(14, 2), nullable=False)
    allocated_amount: Mapped[Decimal] = mapped_column(Numeric(14, 2), default=Decimal("0.00"), nullable=False)
    unallocated_amount: Mapped[Decimal] = mapped_column(Numeric(14, 2), nullable=False)
    payment_date: Mapped[date] = mapped_column(Date, nullable=False)
    payment_mode_id: Mapped[str] = mapped_column(ForeignKey("payment_modes.id"), nullable=False)
    utr_number: Mapped[str | None] = mapped_column(String(100))
    bank_reference: Mapped[str | None] = mapped_column(String(100))
    proof_url: Mapped[str | None] = mapped_column(Text)
    remarks: Mapped[str | None] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(24), default="PENDING_APPROVAL", nullable=False)
    is_advance: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    reversal_of_payment_id: Mapped[str | None] = mapped_column(ForeignKey("payments.id"))
    processed_by: Mapped[str] = mapped_column(ForeignKey("users.id"), nullable=False)
    approved_by: Mapped[str | None] = mapped_column(ForeignKey("users.id"))
    reconciled_by: Mapped[str | None] = mapped_column(ForeignKey("users.id"))
    reconciled_at: Mapped[datetime | None] = mapped_column(UTCDateTime())
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=utc_now, nullable=False)


class PaymentAllocation(Base, UUIDPrimaryKeyMixin):
    __tablename__ = "payment_allocations"

    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), nullable=False)
    payment_id: Mapped[str] = mapped_column(ForeignKey("payments.id"), nullable=False)
    obligation_id: Mapped[str] = mapped_column(ForeignKey("financial_obligations.id"), nullable=False)
    allocated_amount: Mapped[Decimal] = mapped_column(Numeric(14, 2), nullable=False)
    allocation_date: Mapped[date] = mapped_column(Date, default=date.today, nullable=False)
    is_reversed: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    reversal_reason: Mapped[str | None] = mapped_column(Text)
    allocated_by: Mapped[str] = mapped_column(ForeignKey("users.id"), nullable=False)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=utc_now, nullable=False)


class Collection(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    __tablename__ = "collections"
    __table_args__ = (UniqueConstraint("tenant_id", "collection_code"),)

    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), nullable=False)
    collection_code: Mapped[str] = mapped_column(String(40), nullable=False)
    trip_id: Mapped[str] = mapped_column(ForeignKey("trips.id"), nullable=False)
    customer_id: Mapped[str] = mapped_column(ForeignKey("customers.id"), nullable=False)
    collection_owner_id: Mapped[str] = mapped_column(ForeignKey("employees.id"), nullable=False)
    collection_owner_party: Mapped[str] = mapped_column(String(32), default="COMPANY", nullable=False)
    obligation_id: Mapped[str | None] = mapped_column(ForeignKey("financial_obligations.id"))
    expected_amount: Mapped[Decimal] = mapped_column(Numeric(14, 2), nullable=False)
    collected_amount: Mapped[Decimal] = mapped_column(Numeric(14, 2), default=Decimal("0.00"), nullable=False)
    credit_note_amount: Mapped[Decimal] = mapped_column(Numeric(14, 2), default=Decimal("0.00"), nullable=False)
    outstanding_amount: Mapped[Decimal] = mapped_column(Numeric(14, 2), nullable=False)
    due_date: Mapped[date | None] = mapped_column(Date)
    collection_date: Mapped[date | None] = mapped_column(Date)
    proof_url: Mapped[str | None] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(24), default="PENDING", nullable=False)
    exception_approved_by: Mapped[str | None] = mapped_column(ForeignKey("users.id"))
    exception_reason: Mapped[str | None] = mapped_column(Text)


class EmployeeReimbursement(Base, UUIDPrimaryKeyMixin):
    __tablename__ = "employee_reimbursements"
    __table_args__ = (
        UniqueConstraint("tenant_id", "claim_code"),
        UniqueConstraint("tenant_id", "trip_expense_id"),
    )

    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), nullable=False)
    claim_code: Mapped[str] = mapped_column(String(40), nullable=False)
    beneficiary_type: Mapped[str] = mapped_column(String(24), nullable=False)
    beneficiary_id: Mapped[str] = mapped_column(String(36), nullable=False)
    trip_expense_id: Mapped[str] = mapped_column(ForeignKey("trip_expenses.id"), nullable=False)
    obligation_id: Mapped[str | None] = mapped_column(ForeignKey("financial_obligations.id"))
    claim_amount: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    settled_amount: Mapped[Decimal] = mapped_column(Numeric(12, 2), default=Decimal("0.00"), nullable=False)
    status: Mapped[str] = mapped_column(String(24), default="OPEN", nullable=False)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=utc_now, nullable=False)


class VendorSettlement(Base, UUIDPrimaryKeyMixin):
    __tablename__ = "vendor_settlements"
    __table_args__ = (UniqueConstraint("tenant_id", "vendor_id", "billing_year", "billing_month", "version_no"),)

    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), nullable=False)
    settlement_code: Mapped[str] = mapped_column(String(40), nullable=False)
    version_no: Mapped[int] = mapped_column(SmallInteger, default=1, nullable=False)
    vendor_id: Mapped[str] = mapped_column(ForeignKey("vendors.id"), nullable=False)
    billing_year: Mapped[int] = mapped_column(SmallInteger, nullable=False)
    billing_month: Mapped[int] = mapped_column(SmallInteger, nullable=False)
    period_start: Mapped[date] = mapped_column(Date, nullable=False)
    period_end: Mapped[date] = mapped_column(Date, nullable=False)
    base_rental_amt: Mapped[Decimal] = mapped_column(Numeric(14, 2), default=Decimal("0.00"), nullable=False)
    extra_km_amt: Mapped[Decimal] = mapped_column(Numeric(14, 2), default=Decimal("0.00"), nullable=False)
    approved_expenses_amt: Mapped[Decimal] = mapped_column(Numeric(14, 2), default=Decimal("0.00"), nullable=False)
    previous_dues_amt: Mapped[Decimal] = mapped_column(Numeric(14, 2), default=Decimal("0.00"), nullable=False)
    additions_amt: Mapped[Decimal] = mapped_column(Numeric(14, 2), default=Decimal("0.00"), nullable=False)
    advance_deduction_amt: Mapped[Decimal] = mapped_column(Numeric(14, 2), default=Decimal("0.00"), nullable=False)
    penalty_deduction_amt: Mapped[Decimal] = mapped_column(Numeric(14, 2), default=Decimal("0.00"), nullable=False)
    tds_deduction_amt: Mapped[Decimal] = mapped_column(Numeric(14, 2), default=Decimal("0.00"), nullable=False)
    net_payable_amt: Mapped[Decimal] = mapped_column(Numeric(14, 2), default=Decimal("0.00"), nullable=False)
    config_snapshot_json: Mapped[dict | None] = mapped_column(JSON)
    obligation_id: Mapped[str | None] = mapped_column(ForeignKey("financial_obligations.id"))
    status: Mapped[str] = mapped_column(String(32), default="DRAFT", nullable=False)
    is_locked: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    superseded_by_id: Mapped[str | None] = mapped_column(ForeignKey("vendor_settlements.id"))
    reopen_reason: Mapped[str | None] = mapped_column(Text)
    reopened_by: Mapped[str | None] = mapped_column(ForeignKey("users.id"))
    generated_by: Mapped[str] = mapped_column(ForeignKey("users.id"), nullable=False)
    approved_by: Mapped[str | None] = mapped_column(ForeignKey("users.id"))
    approved_at: Mapped[datetime | None] = mapped_column(UTCDateTime())
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=utc_now, nullable=False)


class VendorSettlementLine(Base, UUIDPrimaryKeyMixin):
    __tablename__ = "vendor_settlement_lines"

    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), nullable=False)
    settlement_id: Mapped[str] = mapped_column(ForeignKey("vendor_settlements.id", ondelete="CASCADE"), nullable=False)
    truck_id: Mapped[str | None] = mapped_column(ForeignKey("trucks.id"))
    contract_id: Mapped[str | None] = mapped_column(ForeignKey("truck_contracts.id"))
    trip_id: Mapped[str | None] = mapped_column(ForeignKey("trips.id"))
    trip_expense_id: Mapped[str | None] = mapped_column(ForeignKey("trip_expenses.id"))
    line_type: Mapped[str] = mapped_column(String(40), nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False)
    present_working_days: Mapped[int] = mapped_column(SmallInteger, default=0)
    present_idle_days: Mapped[int] = mapped_column(SmallInteger, default=0)
    absent_days: Mapped[int] = mapped_column(SmallInteger, default=0)
    billable_days: Mapped[Decimal] = mapped_column(Numeric(6, 2), default=Decimal("0.00"))
    actual_km: Mapped[Decimal] = mapped_column(Numeric(12, 2), default=Decimal("0.00"))
    included_km: Mapped[Decimal] = mapped_column(Numeric(12, 2), default=Decimal("0.00"))
    extra_km: Mapped[Decimal] = mapped_column(Numeric(12, 2), default=Decimal("0.00"))
    amount: Mapped[Decimal] = mapped_column(Numeric(14, 2), nullable=False)
    calculation_snapshot: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False)


class VendorLedger(Base, UUIDPrimaryKeyMixin):
    __tablename__ = "vendor_ledger"
    __table_args__ = (Index("ix_vendor_ledger_vendor_date", "tenant_id", "vendor_id", "entry_date"),)

    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), nullable=False)
    vendor_id: Mapped[str] = mapped_column(ForeignKey("vendors.id"), nullable=False)
    entry_date: Mapped[date] = mapped_column(Date, nullable=False)
    entry_type: Mapped[str] = mapped_column(String(32), nullable=False)
    ledger_bucket: Mapped[str] = mapped_column(String(24), default="PAYABLE", nullable=False)
    reference_type: Mapped[str] = mapped_column(String(40), nullable=False)
    reference_id: Mapped[str] = mapped_column(String(36), nullable=False)
    trip_id: Mapped[str | None] = mapped_column(ForeignKey("trips.id"))
    truck_id: Mapped[str | None] = mapped_column(ForeignKey("trucks.id"))
    team_id: Mapped[str | None] = mapped_column(ForeignKey("teams.id"))
    employee_id: Mapped[str | None] = mapped_column(ForeignKey("employees.id"))
    debit_amount: Mapped[Decimal] = mapped_column(Numeric(14, 2), default=Decimal("0.00"), nullable=False)
    credit_amount: Mapped[Decimal] = mapped_column(Numeric(14, 2), default=Decimal("0.00"), nullable=False)
    running_balance: Mapped[Decimal] = mapped_column(Numeric(14, 2), nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False)
    reversal_of_id: Mapped[str | None] = mapped_column(ForeignKey("vendor_ledger.id"))
    created_by: Mapped[str] = mapped_column(ForeignKey("users.id"), nullable=False)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=utc_now, nullable=False)


class VendorStatement(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    __tablename__ = "vendor_statements"
    __table_args__ = (UniqueConstraint("tenant_id", "statement_code"),)

    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), nullable=False)
    statement_code: Mapped[str] = mapped_column(String(40), nullable=False)
    statement_type: Mapped[str] = mapped_column(String(40), nullable=False)
    document_category: Mapped[str] = mapped_column(String(24), default="STATEMENT", nullable=False)
    vendor_id: Mapped[str] = mapped_column(ForeignKey("vendors.id"), nullable=False)
    period_start: Mapped[date] = mapped_column(Date, nullable=False)
    period_end: Mapped[date] = mapped_column(Date, nullable=False)
    opening_outstanding: Mapped[Decimal] = mapped_column(Numeric(14, 2), default=Decimal("0.00"), nullable=False)
    old_unpaid_bills: Mapped[Decimal] = mapped_column(Numeric(14, 2), default=Decimal("0.00"), nullable=False)
    new_bills: Mapped[Decimal] = mapped_column(Numeric(14, 2), default=Decimal("0.00"), nullable=False)
    debit_notes_amt: Mapped[Decimal] = mapped_column(Numeric(14, 2), default=Decimal("0.00"), nullable=False)
    credit_notes_amt: Mapped[Decimal] = mapped_column(Numeric(14, 2), default=Decimal("0.00"), nullable=False)
    advances_amt: Mapped[Decimal] = mapped_column(Numeric(14, 2), default=Decimal("0.00"), nullable=False)
    payments_amt: Mapped[Decimal] = mapped_column(Numeric(14, 2), default=Decimal("0.00"), nullable=False)
    adjustments_amt: Mapped[Decimal] = mapped_column(Numeric(14, 2), default=Decimal("0.00"), nullable=False)
    gross_receivable_amt: Mapped[Decimal] = mapped_column(Numeric(14, 2), default=Decimal("0.00"), nullable=False)
    gross_payable_amt: Mapped[Decimal] = mapped_column(Numeric(14, 2), default=Decimal("0.00"), nullable=False)
    net_payable: Mapped[Decimal] = mapped_column(Numeric(14, 2), default=Decimal("0.00"), nullable=False)
    net_receivable: Mapped[Decimal] = mapped_column(Numeric(14, 2), default=Decimal("0.00"), nullable=False)
    closing_balance: Mapped[Decimal] = mapped_column(Numeric(14, 2), default=Decimal("0.00"), nullable=False)
    selected_trip_ids_json: Mapped[list] = mapped_column(JSON, default=list, nullable=False)
    acknowledgement_status: Mapped[str] = mapped_column(String(24), default="DRAFT", nullable=False)
    acknowledged_by_name: Mapped[str | None] = mapped_column(String(150))
    acknowledged_at: Mapped[datetime | None] = mapped_column(UTCDateTime())
    dispute_notes: Mapped[str | None] = mapped_column(Text)
    statement_snapshot_json: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False)
    generated_by: Mapped[str] = mapped_column(ForeignKey("users.id"), nullable=False)
    last_modified_by: Mapped[str | None] = mapped_column(ForeignKey("users.id"))


class Reconciliation(Base, UUIDPrimaryKeyMixin):
    __tablename__ = "reconciliations"

    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), nullable=False)
    queue_type: Mapped[str] = mapped_column(String(32), nullable=False)
    obligation_id: Mapped[str] = mapped_column(ForeignKey("financial_obligations.id"), nullable=False)
    payment_id: Mapped[str | None] = mapped_column(ForeignKey("payments.id"))
    statement_ref: Mapped[str | None] = mapped_column(String(100))
    reconciled_amount: Mapped[Decimal] = mapped_column(Numeric(14, 2), nullable=False)
    discrepancy_amount: Mapped[Decimal] = mapped_column(Numeric(14, 2), default=Decimal("0.00"), nullable=False)
    status: Mapped[str] = mapped_column(String(32), default="MATCHED", nullable=False)
    notes: Mapped[str | None] = mapped_column(Text)
    reconciled_by: Mapped[str] = mapped_column(ForeignKey("users.id"), nullable=False)
    reconciled_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=utc_now, nullable=False)


class PeriodLock(Base, UUIDPrimaryKeyMixin):
    __tablename__ = "period_locks"
    __table_args__ = (UniqueConstraint("tenant_id", "billing_year", "billing_month"),)

    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), nullable=False)
    billing_year: Mapped[int] = mapped_column(SmallInteger, nullable=False)
    billing_month: Mapped[int] = mapped_column(SmallInteger, nullable=False)
    is_locked: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    locked_by: Mapped[str] = mapped_column(ForeignKey("users.id"), nullable=False)
    locked_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=utc_now, nullable=False)
    reopened_by: Mapped[str | None] = mapped_column(ForeignKey("users.id"))
    reopened_at: Mapped[datetime | None] = mapped_column(UTCDateTime())
    reopen_reason: Mapped[str | None] = mapped_column(Text)
