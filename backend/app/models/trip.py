from datetime import date, datetime
from decimal import Decimal
from sqlalchemy import Boolean, Date, ForeignKey, Index, JSON, Numeric, SmallInteger, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, TimestampMixin, UTCDateTime, UUIDPrimaryKeyMixin, utc_now


class Trip(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    __tablename__ = "trips"
    __table_args__ = (
        UniqueConstraint("tenant_id", "trip_code"),
        Index("ix_trips_tenant_status_team", "tenant_id", "operational_status", "team_id"),
    )

    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), nullable=False)
    trip_code: Mapped[str] = mapped_column(String(40), nullable=False)
    trip_type: Mapped[str] = mapped_column(String(32), nullable=False)
    booking_date: Mapped[date] = mapped_column(Date, nullable=False)
    truck_id: Mapped[str] = mapped_column(ForeignKey("trucks.id"), nullable=False)
    vendor_id: Mapped[str] = mapped_column(ForeignKey("vendors.id"), nullable=False)
    contract_id: Mapped[str | None] = mapped_column(ForeignKey("truck_contracts.id"))
    contract_version_no: Mapped[int | None] = mapped_column(SmallInteger)
    commercial_snapshot_json: Mapped[dict | None] = mapped_column(JSON)
    commercial_override_by: Mapped[str | None] = mapped_column(
        ForeignKey("users.id", name="fk_trips_commercial_override_by_users")
    )
    commercial_override_at: Mapped[datetime | None] = mapped_column(UTCDateTime())
    commercial_override_reason: Mapped[str | None] = mapped_column(Text)
    customer_id: Mapped[str | None] = mapped_column(ForeignKey("customers.id"))
    origin_warehouse_id: Mapped[str | None] = mapped_column(ForeignKey("warehouses.id"))
    origin_location: Mapped[str] = mapped_column(String(255), nullable=False)
    destination_location: Mapped[str] = mapped_column(String(255), nullable=False)
    loading_point: Mapped[str | None] = mapped_column(String(255))
    unloading_point: Mapped[str | None] = mapped_column(String(255))
    cargo_product: Mapped[str | None] = mapped_column(String(150))
    load_description: Mapped[str | None] = mapped_column(Text)
    cargo_load_type: Mapped[str | None] = mapped_column(String(64))
    planned_quantity: Mapped[Decimal | None] = mapped_column(Numeric(12, 3))
    tonnage: Mapped[Decimal | None] = mapped_column(Numeric(10, 3))
    quantity_unit: Mapped[str | None] = mapped_column(String(20), default="KG")
    loaded_quantity: Mapped[Decimal | None] = mapped_column(Numeric(12, 3))
    unloaded_quantity: Mapped[Decimal | None] = mapped_column(Numeric(12, 3))
    expected_distance_km: Mapped[Decimal | None] = mapped_column(Numeric(10, 2))
    starting_km: Mapped[Decimal | None] = mapped_column(Numeric(12, 2))
    ending_km: Mapped[Decimal | None] = mapped_column(Numeric(12, 2))
    total_km: Mapped[Decimal | None] = mapped_column(Numeric(10, 2))
    gps_verified_km: Mapped[Decimal | None] = mapped_column(Numeric(10, 2))
    empty_running_km: Mapped[Decimal] = mapped_column(Numeric(10, 2), default=Decimal("0.00"), nullable=False)
    primary_driver_id: Mapped[str | None] = mapped_column(ForeignKey("drivers.id"))
    load_arranger_emp_id: Mapped[str | None] = mapped_column(ForeignKey("employees.id"))
    responsible_emp_id: Mapped[str | None] = mapped_column(ForeignKey("employees.id"))
    team_id: Mapped[str | None] = mapped_column(ForeignKey("teams.id"))
    payment_terms: Mapped[str] = mapped_column(String(32), default="BILL_TO_PAY", nullable=False)
    collection_owner_party: Mapped[str] = mapped_column(String(32), default="COMPANY", nullable=False)
    sla_config_version_id: Mapped[str | None] = mapped_column(ForeignKey("system_config_versions.id"))
    sla_config_snapshot_json: Mapped[dict | None] = mapped_column(JSON)
    reported_at_loading_at: Mapped[datetime | None] = mapped_column(UTCDateTime())
    loading_started_at: Mapped[datetime | None] = mapped_column(UTCDateTime())
    loading_completed_at: Mapped[datetime | None] = mapped_column(UTCDateTime())
    vehicle_released_loading_at: Mapped[datetime | None] = mapped_column(UTCDateTime())
    in_transit_started_at: Mapped[datetime | None] = mapped_column(UTCDateTime())
    reported_at_unloading_at: Mapped[datetime | None] = mapped_column(UTCDateTime())
    unloading_started_at: Mapped[datetime | None] = mapped_column(UTCDateTime())
    unloading_completed_at: Mapped[datetime | None] = mapped_column(UTCDateTime())
    vehicle_released_unloading_at: Mapped[datetime | None] = mapped_column(UTCDateTime())
    expected_arrival_at: Mapped[datetime | None] = mapped_column(UTCDateTime())
    actual_arrival_at: Mapped[datetime | None] = mapped_column(UTCDateTime())
    last_known_location: Mapped[str | None] = mapped_column(String(255))
    last_known_lat: Mapped[Decimal | None] = mapped_column(Numeric(10, 6))
    last_known_lng: Mapped[Decimal | None] = mapped_column(Numeric(10, 6))
    last_location_source: Mapped[str] = mapped_column(String(16), default="MANUAL", nullable=False)
    last_location_at: Mapped[datetime | None] = mapped_column(UTCDateTime())
    expected_revenue_amt: Mapped[Decimal] = mapped_column(Numeric(14, 2), default=Decimal("0.00"), nullable=False)
    allocated_rent_amt: Mapped[Decimal] = mapped_column(Numeric(12, 2), default=Decimal("0.00"), nullable=False)
    operational_status: Mapped[str] = mapped_column(String(40), default="CREATED", nullable=False)
    current_lifecycle_step: Mapped[int] = mapped_column(SmallInteger, default=1, nullable=False)
    verification_status: Mapped[str] = mapped_column(String(32), default="NOT_SUBMITTED", nullable=False)
    financial_status: Mapped[str] = mapped_column(String(32), default="OPEN", nullable=False)
    pod_received: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    pod_verified: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    submitted_at: Mapped[datetime | None] = mapped_column(UTCDateTime())
    central_ops_verified_at: Mapped[datetime | None] = mapped_column(UTCDateTime())
    financially_closed_at: Mapped[datetime | None] = mapped_column(UTCDateTime())
    financially_closed_by: Mapped[str | None] = mapped_column(ForeignKey("users.id"))
    created_by: Mapped[str] = mapped_column(ForeignKey("users.id"), nullable=False)
    last_modified_by: Mapped[str | None] = mapped_column(ForeignKey("users.id"))


class TripMilestone(Base, UUIDPrimaryKeyMixin):
    __tablename__ = "trip_milestones"
    __table_args__ = (
        UniqueConstraint("trip_id", "milestone_code"),
        Index("ix_trip_milestones_trip_step", "trip_id", "milestone_step"),
    )

    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), nullable=False)
    trip_id: Mapped[str] = mapped_column(ForeignKey("trips.id", ondelete="CASCADE"), nullable=False)
    milestone_step: Mapped[int] = mapped_column(SmallInteger, nullable=False)
    milestone_code: Mapped[str] = mapped_column(String(48), nullable=False)
    occurred_at: Mapped[datetime] = mapped_column(UTCDateTime(), nullable=False)
    employee_id: Mapped[str | None] = mapped_column(ForeignKey("employees.id"))
    team_id: Mapped[str | None] = mapped_column(ForeignKey("teams.id"))
    odometer_km: Mapped[Decimal | None] = mapped_column(Numeric(12, 2))
    location_text: Mapped[str | None] = mapped_column(String(255))
    latitude: Mapped[Decimal | None] = mapped_column(Numeric(10, 6))
    longitude: Mapped[Decimal | None] = mapped_column(Numeric(10, 6))
    location_source: Mapped[str] = mapped_column(String(16), default="MANUAL", nullable=False)
    evidence_url: Mapped[str | None] = mapped_column(Text)
    remarks: Mapped[str | None] = mapped_column(Text)
    recorded_by: Mapped[str] = mapped_column(ForeignKey("users.id"), nullable=False)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=utc_now, nullable=False)


class SLABreach(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    __tablename__ = "sla_breaches"
    __table_args__ = (
        UniqueConstraint("tenant_id", "breach_code"),
        UniqueConstraint("tenant_id", "trip_id", "breach_type"),
        Index("ix_sla_breaches_status_team", "tenant_id", "status", "team_id"),
    )

    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), nullable=False)
    breach_code: Mapped[str] = mapped_column(String(40), nullable=False)
    trip_id: Mapped[str] = mapped_column(ForeignKey("trips.id", ondelete="CASCADE"), nullable=False)
    truck_id: Mapped[str] = mapped_column(ForeignKey("trucks.id"), nullable=False)
    breach_type: Mapped[str] = mapped_column(String(32), nullable=False)
    sla_config_version_id: Mapped[str | None] = mapped_column(ForeignKey("system_config_versions.id"))
    expected_by_at: Mapped[datetime] = mapped_column(UTCDateTime(), nullable=False)
    actual_at: Mapped[datetime | None] = mapped_column(UTCDateTime())
    hours_delayed: Mapped[Decimal] = mapped_column(Numeric(8, 2), default=Decimal("0.00"), nullable=False)
    responsible_employee_id: Mapped[str | None] = mapped_column(ForeignKey("employees.id"))
    team_id: Mapped[str | None] = mapped_column(ForeignKey("teams.id"))
    status: Mapped[str] = mapped_column(String(24), default="OPEN", nullable=False)
    details_json: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False)
    resolved_by: Mapped[str | None] = mapped_column(ForeignKey("users.id"))
    resolved_at: Mapped[datetime | None] = mapped_column(UTCDateTime())
    resolution_notes: Mapped[str | None] = mapped_column(Text)


class TripStop(Base, UUIDPrimaryKeyMixin):
    __tablename__ = "trip_stops"
    __table_args__ = (UniqueConstraint("trip_id", "stop_sequence"),)

    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), nullable=False)
    trip_id: Mapped[str] = mapped_column(ForeignKey("trips.id", ondelete="CASCADE"), nullable=False)
    stop_sequence: Mapped[int] = mapped_column(SmallInteger, nullable=False)
    stop_type: Mapped[str] = mapped_column(String(24), nullable=False)
    location_name: Mapped[str] = mapped_column(String(255), nullable=False)
    warehouse_id: Mapped[str | None] = mapped_column(ForeignKey("warehouses.id"))
    scheduled_at: Mapped[datetime | None] = mapped_column(UTCDateTime())
    arrived_at: Mapped[datetime | None] = mapped_column(UTCDateTime())
    departed_at: Mapped[datetime | None] = mapped_column(UTCDateTime())
    quantity_handled: Mapped[Decimal | None] = mapped_column(Numeric(12, 3))
    quantity_unit: Mapped[str | None] = mapped_column(String(20))
    odometer_km: Mapped[Decimal | None] = mapped_column(Numeric(12, 2))
    remarks: Mapped[str | None] = mapped_column(Text)


class TripDriver(Base, UUIDPrimaryKeyMixin):
    __tablename__ = "trip_drivers"

    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), nullable=False)
    trip_id: Mapped[str] = mapped_column(ForeignKey("trips.id", ondelete="CASCADE"), nullable=False)
    driver_id: Mapped[str] = mapped_column(ForeignKey("drivers.id"), nullable=False)
    is_primary: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    assigned_from: Mapped[datetime] = mapped_column(UTCDateTime(), default=utc_now, nullable=False)
    assigned_to: Mapped[datetime | None] = mapped_column(UTCDateTime())


class TripAssignment(Base, UUIDPrimaryKeyMixin):
    __tablename__ = "trip_assignments"

    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), nullable=False)
    trip_id: Mapped[str] = mapped_column(ForeignKey("trips.id", ondelete="CASCADE"), nullable=False)
    responsibility: Mapped[str] = mapped_column(String(40), nullable=False)
    employee_id: Mapped[str] = mapped_column(ForeignKey("employees.id"), nullable=False)
    assigned_by: Mapped[str] = mapped_column(ForeignKey("users.id"), nullable=False)
    assigned_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=utc_now, nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    completed_at: Mapped[datetime | None] = mapped_column(UTCDateTime())


class TripDocument(Base, UUIDPrimaryKeyMixin):
    __tablename__ = "trip_documents"

    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), nullable=False)
    trip_id: Mapped[str] = mapped_column(ForeignKey("trips.id", ondelete="CASCADE"), nullable=False)
    stop_id: Mapped[str | None] = mapped_column(ForeignKey("trip_stops.id"))
    document_type: Mapped[str] = mapped_column(String(24), nullable=False)
    document_number: Mapped[str | None] = mapped_column(String(100))
    file_url: Mapped[str] = mapped_column(Text, nullable=False)
    verification_status: Mapped[str] = mapped_column(String(24), default="PENDING", nullable=False)
    rejection_reason: Mapped[str | None] = mapped_column(Text)
    uploaded_by: Mapped[str] = mapped_column(ForeignKey("users.id"), nullable=False)
    verified_by: Mapped[str | None] = mapped_column(ForeignKey("users.id"))
    verified_at: Mapped[datetime | None] = mapped_column(UTCDateTime())
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=utc_now, nullable=False)
