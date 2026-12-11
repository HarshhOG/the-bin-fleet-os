from datetime import date, datetime, timezone
from decimal import Decimal
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.security import CurrentUser, get_current_user, require_permission
from app.db.session import get_db
from app.models.finance import Collection, FinancialObligation, TripExpense
from app.models.fleet import Attendance, Customer, Driver, OdometerLog, Truck, Vendor
from app.models.tenant import Employee, Team
from app.models.trip import SLABreach, Trip, TripAssignment, TripDocument, TripDriver, TripMilestone, TripStop
from app.services.calculation_engine import compute_and_upsert_daily_rental, q2
from app.services.commercial_accounting import (
    build_trip_commercial_snapshot,
    materialize_trip_commercial_obligations,
    override_trip_commercial_snapshot,
    resolve_active_contract_for_trip,
)
from app.services.config_service import get_effective_config
from app.services.sla_engine import compute_transit_eta, evaluate_trip_slas, resolve_trip_sla_and_transit_config
from app.services.workflow_engine import (
    ensure_central_ops_checklist,
    evaluate_trip_closure_gates,
    next_code,
    record_audit_log,
)

router = APIRouter(tags=["Trips & SLA Engine"])

LIFECYCLE_STEPS: list[tuple[int, str, str]] = [
    (1, "TRIP_CREATED", "Trip Created"),
    (2, "VEHICLE_REPORTED_AT_LOADING", "Vehicle Reported at Loading"),
    (3, "LOADING_STARTED", "Loading Started"),
    (4, "LOADING_COMPLETED", "Loading Completed"),
    (5, "VEHICLE_RELEASED_LOADING", "Vehicle Released (Loading)"),
    (6, "IN_TRANSIT", "In Transit"),
    (7, "VEHICLE_REPORTED_AT_UNLOADING", "Vehicle Reported at Unloading"),
    (8, "UNLOADING_STARTED", "Unloading Started"),
    (9, "UNLOADING_COMPLETED", "Unloading Completed"),
    (10, "VEHICLE_RELEASED_UNLOADING", "Vehicle Released (Unloading)"),
    (11, "COLLECTION_AND_RECONCILIATION", "Collection and Reconciliation"),
    (12, "OPERATIONAL_COMPLETION", "Operational Completion"),
    (13, "FINANCIAL_CLOSURE", "Financial Closure"),
]
STEP_BY_CODE = {code: step for step, code, _ in LIFECYCLE_STEPS}


class TripStopIn(BaseModel):
    stop_sequence: int = Field(gt=0)
    stop_type: str
    location_name: str
    warehouse_id: str | None = None
    quantity_handled: Decimal | None = None
    quantity_unit: str = "KG"
    odometer_km: Decimal | None = Field(default=None, ge=0)
    remarks: str | None = None


class AssignmentIn(BaseModel):
    responsibility: str
    employee_id: str


class TripCreate(BaseModel):
    trip_type: str = "CUSTOMER_DELIVERY"
    booking_date: date
    trip_created_at: datetime | None = None
    truck_id: str
    customer_id: str | None = None
    origin_warehouse_id: str | None = None
    origin_location: str
    destination_location: str
    loading_point: str | None = None
    unloading_point: str | None = None
    cargo_product: str | None = None
    load_description: str | None = None
    cargo_load_type: str = "FTL"
    planned_quantity: Decimal | None = Field(default=None, gt=0)
    tonnage: Decimal | None = Field(default=None, gt=0)
    quantity_unit: str = "KG"
    expected_distance_km: Decimal | None = Field(default=None, gt=0)
    starting_km: Decimal | None = Field(default=None, ge=0)
    primary_driver_id: str | None = None
    expected_revenue_amt: Decimal = Field(default=Decimal("0.00"), ge=0)
    payment_terms: str = "BILL_TO_PAY"
    collection_owner_party: str = "COMPANY"
    collection_owner_id: str | None = None
    load_arranger_emp_id: str | None = None
    responsible_emp_id: str | None = None
    team_id: str | None = None
    stops: list[TripStopIn] = []
    assignments: list[AssignmentIn] = []


class TripCommercialOverrideRequest(BaseModel):
    rental_charging_basis: str | None = None
    vehicle_rental_amount: Decimal | None = Field(default=None, ge=0)
    fixed_profit_share_amt: Decimal | None = Field(default=None, ge=0)
    expense_recovery_rules: dict | None = None
    other_charges: list[dict] | None = None
    deductions: list[dict] | None = None
    reason: str


class TripStageTransition(BaseModel):
    target_status: str
    starting_km: Decimal | None = Field(default=None, ge=0)
    ending_km: Decimal | None = Field(default=None, ge=0)
    gps_verified_km: Decimal | None = Field(default=None, ge=0)
    empty_running_km: Decimal | None = Field(default=None, ge=0)
    loaded_quantity: Decimal | None = Field(default=None, ge=0)
    unloaded_quantity: Decimal | None = Field(default=None, ge=0)
    remarks: str | None = None


class MilestoneRecordIn(BaseModel):
    milestone_code: str
    occurred_at: datetime | None = None
    employee_id: str | None = None
    team_id: str | None = None
    odometer_km: Decimal | None = Field(default=None, ge=0)
    location_text: str | None = None
    latitude: Decimal | None = None
    longitude: Decimal | None = None
    location_source: str = "MANUAL"  # MANUAL, GPS
    evidence_url: str | None = None
    remarks: str | None = None


class LocationUpdateIn(BaseModel):
    location_text: str
    latitude: Decimal | None = None
    longitude: Decimal | None = None
    odometer_km: Decimal | None = Field(default=None, ge=0)
    location_source: str = "MANUAL"
    reported_at: datetime | None = None


class TripDocIn(BaseModel):
    document_type: str
    document_number: str | None = None
    file_url: str


def _sync_attendance_for_milestone(
    db: Session,
    *,
    trip: Trip,
    att_status: str,
    occurred_at: datetime,
    odometer_km: Decimal | None,
    user_id: str,
) -> None:
    att_date = occurred_at.date()
    truck = db.get(Truck, trip.truck_id)
    if not truck:
        return
    existing = db.scalar(
        select(Attendance).where(
            Attendance.tenant_id == trip.tenant_id,
            Attendance.truck_id == truck.id,
            Attendance.attendance_date == att_date,
        )
    )
    if existing:
        existing.status = att_status
        existing.linked_trip_id = trip.id
        existing.team_id = trip.team_id or existing.team_id
        if odometer_km is not None:
            existing.closing_odometer_km = odometer_km
            if existing.opening_odometer_km is not None and odometer_km >= existing.opening_odometer_km:
                existing.daily_km = q2(odometer_km - existing.opening_odometer_km)
        existing.last_modified_by = user_id
        att = existing
    else:
        att = Attendance(
            tenant_id=trip.tenant_id,
            attendance_date=att_date,
            truck_id=truck.id,
            warehouse_id=trip.origin_warehouse_id or truck.home_warehouse_id,
            team_id=trip.team_id or truck.team_id,
            linked_trip_id=trip.id,
            status=att_status,
            opening_odometer_km=odometer_km,
            closing_odometer_km=odometer_km,
            assigned_employee_id=trip.responsible_emp_id or truck.assigned_employee_id,
            approval_status="APPROVED",
            submitted_by=user_id,
            approved_by=user_id,
            last_modified_by=user_id,
        )
        db.add(att)
        db.flush()
    compute_and_upsert_daily_rental(
        db,
        tenant_id=trip.tenant_id,
        attendance=att,
        truck=truck,
        actor_user_id=user_id,
    )


@router.get("/trips")
def list_trips(
    operational_status: str | None = None,
    verification_status: str | None = None,
    financial_status: str | None = None,
    team_id: str | None = None,
    vendor_id: str | None = None,
    user: CurrentUser = Depends(require_permission("fleet.truck.view")),
    db: Session = Depends(get_db),
) -> list[dict]:
    stmt = select(Trip).where(Trip.tenant_id == user.tenant_id)
    if user.is_vendor and user.vendor_id:
        stmt = stmt.where(Trip.vendor_id == user.vendor_id)
    elif vendor_id:
        stmt = stmt.where(Trip.vendor_id == vendor_id)
    if operational_status:
        stmt = stmt.where(Trip.operational_status == operational_status)
    if verification_status:
        stmt = stmt.where(Trip.verification_status == verification_status)
    if financial_status:
        stmt = stmt.where(Trip.financial_status == financial_status)
    if team_id:
        stmt = stmt.where(Trip.team_id == team_id)

    trips = db.scalars(stmt.order_by(Trip.booking_date.desc(), Trip.created_at.desc())).all()
    trucks = {t.id: t for t in db.scalars(select(Truck).where(Truck.tenant_id == user.tenant_id)).all()}
    vendors = {v.id: v for v in db.scalars(select(Vendor).where(Vendor.tenant_id == user.tenant_id)).all()}
    customers = {c.id: c for c in db.scalars(select(Customer).where(Customer.tenant_id == user.tenant_id)).all()}
    teams = {t.id: t.name for t in db.scalars(select(Team).where(Team.tenant_id == user.tenant_id)).all()}
    emps = {e.id: e.full_name for e in db.scalars(select(Employee).where(Employee.tenant_id == user.tenant_id)).all()}

    return [
        {
            "id": tr.id,
            "trip_code": tr.trip_code,
            "trip_type": tr.trip_type,
            "booking_date": tr.booking_date.isoformat(),
            "truck_id": tr.truck_id,
            "vendor_id": tr.vendor_id,
            "vehicle_number": trucks[tr.truck_id].vehicle_number if tr.truck_id in trucks else "",
            "vendor_name": vendors[tr.vendor_id].business_name if tr.vendor_id in vendors else "",
            "customer_name": customers[tr.customer_id].legal_name if tr.customer_id and tr.customer_id in customers else None,
            "team_id": tr.team_id,
            "team_name": teams.get(tr.team_id, "") if tr.team_id else "",
            "load_arranger_name": emps.get(tr.load_arranger_emp_id, "") if tr.load_arranger_emp_id else "",
            "responsible_emp_name": emps.get(tr.responsible_emp_id, "") if tr.responsible_emp_id else "",
            "origin_location": tr.origin_location,
            "destination_location": tr.destination_location,
            "expected_distance_km": float(tr.expected_distance_km) if tr.expected_distance_km is not None else None,
            "total_km": float(tr.total_km) if tr.total_km is not None else None,
            "expected_revenue_amt": float(tr.expected_revenue_amt),
            "payment_terms": tr.payment_terms,
            "collection_owner_party": tr.collection_owner_party,
            "expected_arrival_at": tr.expected_arrival_at.isoformat() if tr.expected_arrival_at else None,
            "current_lifecycle_step": tr.current_lifecycle_step,
            "operational_status": tr.operational_status,
            "verification_status": tr.verification_status,
            "financial_status": tr.financial_status,
            "pod_received": tr.pod_received,
            "pod_verified": tr.pod_verified,
            "contract_version_no": tr.contract_version_no,
            "commercial_snapshot": tr.commercial_snapshot_json,
        }
        for tr in trips
    ]


@router.post("/trips", status_code=201)
def create_trip(
    payload: TripCreate,
    user: CurrentUser = Depends(require_permission("trip.create_execute")),
    db: Session = Depends(get_db),
) -> dict:
    truck = db.get(Truck, payload.truck_id)
    if not truck or truck.tenant_id != user.tenant_id:
        raise HTTPException(status_code=404, detail="Truck not found")
    if truck.status != "ACTIVE":
        raise HTTPException(status_code=422, detail=f"Cannot create trip for {truck.status} truck")

    vendor = db.get(Vendor, truck.vendor_id)
    if not vendor or vendor.status != "ACTIVE":
        raise HTTPException(status_code=422, detail="Cannot create trip for inactive vendor")

    if payload.load_arranger_emp_id:
        arranger = db.get(Employee, payload.load_arranger_emp_id)
        if not arranger or arranger.tenant_id != user.tenant_id:
            raise HTTPException(status_code=422, detail="load_arranger_emp_id must reference a valid employee")

    pay_terms_cfg, _ = get_effective_config(
        db, tenant_id=user.tenant_id, config_group="PAYMENT_TERMS", config_key="payment_terms"
    )
    valid_terms = {i["code"] for i in pay_terms_cfg.get("items", []) if i.get("active", True)}
    if valid_terms and payload.payment_terms not in valid_terms:
        raise HTTPException(status_code=422, detail=f"Invalid payment_terms: {payload.payment_terms}")

    created_ts = payload.trip_created_at or datetime.now(timezone.utc)
    if created_ts.tzinfo is None:
        created_ts = created_ts.replace(tzinfo=timezone.utc)
    else:
        created_ts = created_ts.astimezone(timezone.utc)

    sla_cfg, sla_cfg_id = resolve_trip_sla_and_transit_config(
        db,
        tenant_id=user.tenant_id,
        as_of=created_ts,
    )

    contract = resolve_active_contract_for_trip(
        db,
        tenant_id=user.tenant_id,
        truck_id=truck.id,
        booking_date=payload.booking_date,
    )
    commercial_snapshot = build_trip_commercial_snapshot(contract)

    eff_team_id = payload.team_id or truck.team_id or user.team_id
    eff_resp_emp_id = payload.responsible_emp_id or truck.assigned_employee_id or user.employee_id
    eff_arranger_id = payload.load_arranger_emp_id or user.employee_id

    trip_code = next_code(db, Trip, user.tenant_id, "BIN-TRP")
    trip = Trip(
        tenant_id=user.tenant_id,
        trip_code=trip_code,
        trip_type=payload.trip_type,
        booking_date=payload.booking_date,
        truck_id=truck.id,
        vendor_id=vendor.id,
        contract_id=contract.id if contract else None,
        contract_version_no=contract.version_no if contract else None,
        commercial_snapshot_json=commercial_snapshot,
        customer_id=payload.customer_id,
        origin_warehouse_id=payload.origin_warehouse_id or truck.home_warehouse_id,
        origin_location=payload.origin_location,
        destination_location=payload.destination_location,
        loading_point=payload.loading_point or payload.origin_location,
        unloading_point=payload.unloading_point or payload.destination_location,
        cargo_product=payload.cargo_product,
        load_description=payload.load_description or payload.cargo_product,
        cargo_load_type=payload.cargo_load_type,
        planned_quantity=payload.planned_quantity,
        tonnage=payload.tonnage,
        quantity_unit=payload.quantity_unit,
        expected_distance_km=payload.expected_distance_km,
        starting_km=payload.starting_km,
        primary_driver_id=payload.primary_driver_id,
        load_arranger_emp_id=eff_arranger_id,
        responsible_emp_id=eff_resp_emp_id,
        team_id=eff_team_id,
        payment_terms=payload.payment_terms,
        collection_owner_party=payload.collection_owner_party,
        sla_config_version_id=sla_cfg_id,
        sla_config_snapshot_json=sla_cfg,
        expected_revenue_amt=q2(payload.expected_revenue_amt),
        operational_status="CREATED",
        current_lifecycle_step=1,
        verification_status="NOT_SUBMITTED",
        financial_status="OPEN",
        created_by=user.user_id,
        last_modified_by=user.user_id,
    )
    if payload.expected_distance_km:
        trip.expected_arrival_at = compute_transit_eta(
            transit_start=created_ts,
            expected_distance_km=payload.expected_distance_km,
            sla_cfg=sla_cfg,
        )
    db.add(trip)
    db.flush()

    db.add(
        TripMilestone(
            tenant_id=user.tenant_id,
            trip_id=trip.id,
            milestone_step=1,
            milestone_code="TRIP_CREATED",
            occurred_at=created_ts,
            employee_id=eff_resp_emp_id,
            team_id=eff_team_id,
            odometer_km=payload.starting_km,
            location_text=payload.origin_location,
            location_source="MANUAL",
            recorded_by=user.user_id,
        )
    )

    if payload.primary_driver_id:
        db.add(
            TripDriver(
                tenant_id=user.tenant_id,
                trip_id=trip.id,
                driver_id=payload.primary_driver_id,
                is_primary=True,
            )
        )

    for s in payload.stops:
        db.add(TripStop(tenant_id=user.tenant_id, trip_id=trip.id, **s.model_dump()))

    assigned_roles = {a.responsibility for a in payload.assignments}
    for a in payload.assignments:
        db.add(
            TripAssignment(
                tenant_id=user.tenant_id,
                trip_id=trip.id,
                responsibility=a.responsibility,
                employee_id=a.employee_id,
                assigned_by=user.user_id,
                is_active=True,
            )
        )
    if "TRIP_CREATION" not in assigned_roles and user.employee_id:
        db.add(
            TripAssignment(
                tenant_id=user.tenant_id,
                trip_id=trip.id,
                responsibility="TRIP_CREATION",
                employee_id=user.employee_id,
                assigned_by=user.user_id,
                is_active=True,
            )
        )
    if "LOAD_ARRANGEMENT" not in assigned_roles and eff_arranger_id:
        db.add(
            TripAssignment(
                tenant_id=user.tenant_id,
                trip_id=trip.id,
                responsibility="LOAD_ARRANGEMENT",
                employee_id=eff_arranger_id,
                assigned_by=user.user_id,
                is_active=True,
            )
        )

    if Decimal(payload.expected_revenue_amt) > Decimal("0.00") and payload.customer_id:
        owner_id = payload.collection_owner_id or eff_resp_emp_id or user.employee_id
        if owner_id:
            obl = FinancialObligation(
                tenant_id=user.tenant_id,
                obligation_code=next_code(db, FinancialObligation, user.tenant_id, "OBL"),
                queue_type="CUSTOMER_RECEIVABLE",
                obligation_type="CUSTOMER_RECEIVABLE",
                direction="RECEIVABLE",
                party_type="CUSTOMER",
                party_id=payload.customer_id,
                source_entity_type="TRIP_COLLECTION",
                source_entity_id=trip.id,
                trip_id=trip.id,
                truck_id=truck.id,
                customer_id=payload.customer_id,
                team_id=eff_team_id,
                amount_due=q2(payload.expected_revenue_amt),
                amount_settled=Decimal("0.00"),
                outstanding_amount=q2(payload.expected_revenue_amt),
                status="OPEN",
                verification_status="VERIFIED",
            )
            db.add(obl)
            db.flush()

            col = Collection(
                tenant_id=user.tenant_id,
                collection_code=next_code(db, Collection, user.tenant_id, "COL"),
                trip_id=trip.id,
                customer_id=payload.customer_id,
                collection_owner_id=owner_id,
                collection_owner_party=payload.collection_owner_party,
                obligation_id=obl.id,
                expected_amount=q2(payload.expected_revenue_amt),
                collected_amount=Decimal("0.00"),
                credit_note_amount=Decimal("0.00"),
                outstanding_amount=q2(payload.expected_revenue_amt),
                status="PENDING",
            )
            db.add(col)
            db.flush()
            obl.source_entity_id = col.id

    record_audit_log(
        db,
        tenant_id=user.tenant_id,
        actor_user_id=user.user_id,
        actor_role=",".join(user.roles),
        action="CREATE",
        entity_type="TRIP",
        entity_id=trip.id,
        new_values={
            "trip_code": trip.trip_code,
            "truck_id": truck.id,
            "sla_config_version_id": sla_cfg_id,
            "contract_id": trip.contract_id,
            "contract_version_no": trip.contract_version_no,
        },
    )
    db.commit()
    return {
        "id": trip.id,
        "trip_code": trip.trip_code,
        "operational_status": trip.operational_status,
        "sla_config_version_id": trip.sla_config_version_id,
        "contract_id": trip.contract_id,
        "contract_version_no": trip.contract_version_no,
        "commercial_snapshot": trip.commercial_snapshot_json,
        "expected_arrival_at": trip.expected_arrival_at.isoformat() if trip.expected_arrival_at else None,
    }


@router.put("/trips/{trip_id}/commercial-snapshot/override")
def override_trip_commercial_terms(
    trip_id: str,
    payload: TripCommercialOverrideRequest,
    user: CurrentUser = Depends(require_permission("fleet.contract.manage")),
    db: Session = Depends(get_db),
) -> dict:
    if user.is_vendor:
        raise HTTPException(status_code=403, detail="Vendor users cannot override trip commercial terms")
    trip = db.get(Trip, trip_id)
    if not trip or trip.tenant_id != user.tenant_id:
        raise HTTPException(status_code=404, detail="Trip not found")

    emp = db.get(Employee, user.employee_id) if user.employee_id else None
    actor_name = emp.full_name if emp else user.email
    try:
        updated = override_trip_commercial_snapshot(
            db,
            trip=trip,
            updates=payload.model_dump(exclude={"reason"}),
            actor_user_id=user.user_id,
            actor_name=actor_name,
            actor_roles=",".join(user.roles),
            reason=payload.reason,
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    db.commit()
    return {
        "trip_id": trip.id,
        "trip_code": trip.trip_code,
        "commercial_snapshot": updated,
        "commercial_override_at": trip.commercial_override_at.isoformat() if trip.commercial_override_at else None,
        "commercial_override_reason": trip.commercial_override_reason,
    }


@router.post("/trips/{trip_id}/commercial-obligations/materialize")
def materialize_trip_commercial_endpoint(
    trip_id: str,
    user: CurrentUser = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    if user.is_vendor or not (
        user.has_permission("central_ops.checklist")
        or user.has_permission("fleet.contract.manage")
        or user.has_permission("accounts.payment.create")
    ):
        raise HTTPException(status_code=403, detail="Insufficient permissions to materialize commercial obligations")

    trip = db.get(Trip, trip_id)
    if not trip or trip.tenant_id != user.tenant_id:
        raise HTTPException(status_code=404, detail="Trip not found")

    created = materialize_trip_commercial_obligations(db, trip=trip, actor_user_id=user.user_id)
    db.commit()
    all_obls = db.scalars(
        select(FinancialObligation).where(
            FinancialObligation.tenant_id == user.tenant_id,
            FinancialObligation.trip_id == trip.id,
            FinancialObligation.status != "REVERSED",
        )
    ).all()
    return {
        "trip_id": trip.id,
        "created_count": len(created),
        "obligations": [
            {
                "id": o.id,
                "obligation_code": o.obligation_code,
                "queue_type": o.queue_type,
                "obligation_type": o.obligation_type,
                "direction": o.direction,
                "amount_due": float(o.amount_due),
                "outstanding_amount": float(o.outstanding_amount),
                "status": o.status,
            }
            for o in all_obls
        ],
    }


@router.get("/trips/{trip_id}")
def get_trip_detail(
    trip_id: str,
    user: CurrentUser = Depends(require_permission("fleet.truck.view")),
    db: Session = Depends(get_db),
) -> dict:
    trip = db.get(Trip, trip_id)
    if not trip or trip.tenant_id != user.tenant_id:
        raise HTTPException(status_code=404, detail="Trip not found")
    if user.is_vendor and user.vendor_id != trip.vendor_id:
        raise HTTPException(status_code=403, detail="Vendor access restricted to own trips")

    truck = db.get(Truck, trip.truck_id)
    vendor = db.get(Vendor, trip.vendor_id)
    customer = db.get(Customer, trip.customer_id) if trip.customer_id else None
    driver = db.get(Driver, trip.primary_driver_id) if trip.primary_driver_id else None
    team = db.get(Team, trip.team_id) if trip.team_id else None
    stops = db.scalars(select(TripStop).where(TripStop.trip_id == trip.id).order_by(TripStop.stop_sequence)).all()
    milestones = db.scalars(
        select(TripMilestone).where(TripMilestone.trip_id == trip.id).order_by(TripMilestone.milestone_step.asc())
    ).all()
    breaches = db.scalars(select(SLABreach).where(SLABreach.trip_id == trip.id)).all()
    assigns = db.scalars(
        select(TripAssignment).where(TripAssignment.trip_id == trip.id, TripAssignment.is_active.is_(True))
    ).all()
    emp_ids = list({a.employee_id for a in assigns} | {m.employee_id for m in milestones if m.employee_id})
    emps = {e.id: e for e in db.scalars(select(Employee).where(Employee.id.in_(emp_ids))).all()} if emp_ids else {}
    docs = db.scalars(select(TripDocument).where(TripDocument.trip_id == trip.id)).all()
    expenses = db.scalars(select(TripExpense).where(TripExpense.trip_id == trip.id)).all()
    obligations = db.scalars(
        select(FinancialObligation)
        .where(FinancialObligation.tenant_id == user.tenant_id, FinancialObligation.trip_id == trip.id)
        .order_by(FinancialObligation.created_at.asc())
    ).all()
    exp_obl_map = {o.source_entity_id: o for o in obligations if o.source_entity_type == "TRIP_EXPENSE"}
    col = db.scalar(select(Collection).where(Collection.trip_id == trip.id))
    closure = evaluate_trip_closure_gates(db, trip=trip)

    return {
        "trip": {
            "id": trip.id,
            "trip_code": trip.trip_code,
            "trip_type": trip.trip_type,
            "booking_date": trip.booking_date.isoformat(),
            "origin_location": trip.origin_location,
            "destination_location": trip.destination_location,
            "loading_point": trip.loading_point,
            "unloading_point": trip.unloading_point,
            "cargo_product": trip.cargo_product,
            "load_description": trip.load_description,
            "cargo_load_type": trip.cargo_load_type,
            "planned_quantity": float(trip.planned_quantity) if trip.planned_quantity else None,
            "tonnage": float(trip.tonnage) if trip.tonnage else None,
            "loaded_quantity": float(trip.loaded_quantity) if trip.loaded_quantity else None,
            "unloaded_quantity": float(trip.unloaded_quantity) if trip.unloaded_quantity else None,
            "quantity_unit": trip.quantity_unit,
            "expected_distance_km": float(trip.expected_distance_km) if trip.expected_distance_km is not None else None,
            "starting_km": float(trip.starting_km) if trip.starting_km is not None else None,
            "ending_km": float(trip.ending_km) if trip.ending_km is not None else None,
            "total_km": float(trip.total_km) if trip.total_km is not None else None,
            "gps_verified_km": float(trip.gps_verified_km) if trip.gps_verified_km is not None else None,
            "payment_terms": trip.payment_terms,
            "collection_owner_party": trip.collection_owner_party,
            "expected_revenue_amt": float(trip.expected_revenue_amt),
            "expected_arrival_at": trip.expected_arrival_at.isoformat() if trip.expected_arrival_at else None,
            "actual_arrival_at": trip.actual_arrival_at.isoformat() if trip.actual_arrival_at else None,
            "last_known_location": trip.last_known_location,
            "last_location_source": trip.last_location_source,
            "last_location_at": trip.last_location_at.isoformat() if trip.last_location_at else None,
            "current_lifecycle_step": trip.current_lifecycle_step,
            "operational_status": trip.operational_status,
            "verification_status": trip.verification_status,
            "financial_status": trip.financial_status,
            "pod_received": trip.pod_received,
            "pod_verified": trip.pod_verified,
            "sla_config_version_id": trip.sla_config_version_id,
            "sla_config_snapshot": trip.sla_config_snapshot_json,
            "contract_id": trip.contract_id,
            "contract_version_no": trip.contract_version_no,
            "commercial_snapshot": trip.commercial_snapshot_json,
            "commercial_override_at": trip.commercial_override_at.isoformat() if trip.commercial_override_at else None,
            "commercial_override_reason": trip.commercial_override_reason,
        },
        "truck": {"id": truck.id, "vehicle_number": truck.vehicle_number, "vehicle_type": truck.vehicle_type} if truck else None,
        "vendor": {"id": vendor.id, "business_name": vendor.business_name} if vendor else None,
        "customer": {"id": customer.id, "legal_name": customer.legal_name} if customer else None,
        "driver": {"id": driver.id, "full_name": driver.full_name, "mobile": driver.mobile} if driver else None,
        "team": {"id": team.id, "name": team.name} if team else None,
        "lifecycle_steps": [{"step": s, "code": c, "label": l} for s, c, l in LIFECYCLE_STEPS],
        "milestones": [
            {
                "id": m.id,
                "milestone_step": m.milestone_step,
                "milestone_code": m.milestone_code,
                "occurred_at": m.occurred_at.isoformat(),
                "employee_name": emps[m.employee_id].full_name if m.employee_id and m.employee_id in emps else "",
                "odometer_km": float(m.odometer_km) if m.odometer_km is not None else None,
                "location_text": m.location_text,
                "location_source": m.location_source,
                "evidence_url": m.evidence_url,
                "remarks": m.remarks,
            }
            for m in milestones
        ],
        "sla_breaches": [
            {
                "id": b.id,
                "breach_code": b.breach_code,
                "breach_type": b.breach_type,
                "expected_by_at": b.expected_by_at.isoformat(),
                "actual_at": b.actual_at.isoformat() if b.actual_at else None,
                "hours_delayed": float(b.hours_delayed),
                "status": b.status,
            }
            for b in breaches
        ],
        "stops": [
            {
                "id": s.id,
                "stop_sequence": s.stop_sequence,
                "stop_type": s.stop_type,
                "location_name": s.location_name,
                "quantity_handled": float(s.quantity_handled) if s.quantity_handled else None,
                "odometer_km": float(s.odometer_km) if s.odometer_km else None,
            }
            for s in stops
        ],
        "assignments": [
            {
                "responsibility": a.responsibility,
                "employee_id": a.employee_id,
                "employee_name": emps[a.employee_id].full_name if a.employee_id in emps else "",
            }
            for a in assigns
        ],
        "documents": [
            {
                "id": d.id,
                "document_type": d.document_type,
                "document_number": d.document_number,
                "file_url": d.file_url,
                "verification_status": d.verification_status,
            }
            for d in docs
        ],
        "expenses": [
            {
                "id": e.id,
                "expense_code": e.expense_code,
                "category_id": e.category_id,
                "description": e.description,
                "is_estimated": e.is_estimated,
                "amount": float(e.amount),
                "approved_amount": float(e.approved_amount) if e.approved_amount is not None else None,
                "paid_by_type": e.paid_by_type,
                "responsible_party": e.responsible_party,
                "verification_status": e.verification_status,
                "settlement_status": e.settlement_status,
                "obligation_id": exp_obl_map[e.id].id if e.id in exp_obl_map else None,
                "obligation_code": exp_obl_map[e.id].obligation_code if e.id in exp_obl_map else None,
                "obligation_direction": exp_obl_map[e.id].direction if e.id in exp_obl_map else None,
            }
            for e in expenses
        ],
        "obligations": [
            {
                "id": o.id,
                "obligation_code": o.obligation_code,
                "queue_type": o.queue_type,
                "obligation_type": o.obligation_type,
                "direction": o.direction,
                "party_type": o.party_type,
                "amount_due": float(o.amount_due),
                "amount_settled": float(o.amount_settled),
                "outstanding_amount": float(o.outstanding_amount),
                "status": o.status,
                "verification_status": o.verification_status,
                "adjusted_from_obligation_id": o.adjusted_from_obligation_id,
            }
            for o in obligations
        ],
        "collection": {
            "id": col.id,
            "collection_code": col.collection_code,
            "expected_amount": float(col.expected_amount),
            "collected_amount": float(col.collected_amount),
            "outstanding_amount": float(col.outstanding_amount),
            "status": col.status,
            "exception_approved": col.exception_approved_by is not None,
        } if col else None,
        "closure_eligibility": closure,
    }


@router.post("/trips/{trip_id}/milestones", status_code=201)
def record_trip_milestone(
    trip_id: str,
    payload: MilestoneRecordIn,
    user: CurrentUser = Depends(require_permission("trip.create_execute")),
    db: Session = Depends(get_db),
) -> dict:
    trip = db.get(Trip, trip_id)
    if not trip or trip.tenant_id != user.tenant_id:
        raise HTTPException(status_code=404, detail="Trip not found")
    if payload.milestone_code not in STEP_BY_CODE:
        raise HTTPException(status_code=422, detail=f"Invalid milestone_code: {payload.milestone_code}")

    step_no = STEP_BY_CODE[payload.milestone_code]
    occ = payload.occurred_at or datetime.now(timezone.utc)
    if occ.tzinfo is None:
        occ = occ.replace(tzinfo=timezone.utc)
    else:
        occ = occ.astimezone(timezone.utc)

    if payload.odometer_km is not None and trip.starting_km is not None and payload.odometer_km < trip.starting_km:
        raise HTTPException(status_code=422, detail="Odometer reading cannot be less than starting_km")

    existing = db.scalar(
        select(TripMilestone).where(TripMilestone.trip_id == trip.id, TripMilestone.milestone_code == payload.milestone_code)
    )
    if existing:
        existing.occurred_at = occ
        existing.odometer_km = payload.odometer_km
        existing.location_text = payload.location_text
        existing.latitude = payload.latitude
        existing.longitude = payload.longitude
        existing.location_source = payload.location_source
        existing.evidence_url = payload.evidence_url
        existing.remarks = payload.remarks
        ms = existing
    else:
        ms = TripMilestone(
            tenant_id=user.tenant_id,
            trip_id=trip.id,
            milestone_step=step_no,
            milestone_code=payload.milestone_code,
            occurred_at=occ,
            employee_id=payload.employee_id or user.employee_id,
            team_id=payload.team_id or trip.team_id or user.team_id,
            odometer_km=payload.odometer_km,
            location_text=payload.location_text,
            latitude=payload.latitude,
            longitude=payload.longitude,
            location_source=payload.location_source,
            evidence_url=payload.evidence_url,
            remarks=payload.remarks,
            recorded_by=user.user_id,
        )
        db.add(ms)

    code = payload.milestone_code
    if code == "VEHICLE_REPORTED_AT_LOADING":
        trip.reported_at_loading_at = occ
        trip.operational_status = "UNDER_LOADING"
    elif code == "LOADING_STARTED":
        trip.loading_started_at = occ
        trip.operational_status = "LOADING"
        _sync_attendance_for_milestone(db, trip=trip, att_status="UNDER_LOADING", occurred_at=occ, odometer_km=payload.odometer_km, user_id=user.user_id)
    elif code == "LOADING_COMPLETED":
        trip.loading_completed_at = occ
    elif code == "VEHICLE_RELEASED_LOADING":
        trip.vehicle_released_loading_at = occ
    elif code == "IN_TRANSIT":
        trip.in_transit_started_at = occ
        trip.operational_status = "IN_TRANSIT"
        _sync_attendance_for_milestone(db, trip=trip, att_status="IN_TRANSIT", occurred_at=occ, odometer_km=payload.odometer_km, user_id=user.user_id)
    elif code == "VEHICLE_REPORTED_AT_UNLOADING":
        trip.reported_at_unloading_at = occ
        trip.actual_arrival_at = occ
        trip.operational_status = "UNDER_UNLOADING"
    elif code == "UNLOADING_STARTED":
        trip.unloading_started_at = occ
        _sync_attendance_for_milestone(db, trip=trip, att_status="UNDER_UNLOADING", occurred_at=occ, odometer_km=payload.odometer_km, user_id=user.user_id)
    elif code == "UNLOADING_COMPLETED":
        trip.unloading_completed_at = occ
        trip.operational_status = "UNLOADED"
    elif code == "VEHICLE_RELEASED_UNLOADING":
        trip.vehicle_released_unloading_at = occ
        if payload.odometer_km is not None:
            trip.ending_km = payload.odometer_km
            if trip.starting_km is not None:
                trip.total_km = q2(Decimal(trip.ending_km) - Decimal(trip.starting_km))
    elif code == "COLLECTION_AND_RECONCILIATION":
        trip.operational_status = "SUBMITTED"
        trip.submitted_at = occ
        trip.verification_status = "PENDING_CENTRAL_OPS"
        ensure_central_ops_checklist(db, tenant_id=user.tenant_id, trip=trip, verifier_id=user.user_id)
    elif code == "OPERATIONAL_COMPLETION":
        trip.operational_status = "OPERATIONALLY_COMPLETED"
    elif code == "FINANCIAL_CLOSURE":
        trip.operational_status = "OPERATIONALLY_COMPLETED"

    trip.current_lifecycle_step = max(trip.current_lifecycle_step, step_no)
    trip.last_modified_by = user.user_id
    if payload.location_text:
        trip.last_known_location = payload.location_text
        trip.last_known_lat = payload.latitude
        trip.last_known_lng = payload.longitude
        trip.last_location_source = payload.location_source
        trip.last_location_at = occ
    if payload.odometer_km is not None:
        db.add(
            OdometerLog(
                tenant_id=user.tenant_id,
                truck_id=trip.truck_id,
                trip_id=trip.id,
                reading_km=payload.odometer_km,
                source=f"MILESTONE_{code}"[:32],
                recorded_by=user.user_id,
            )
        )

    sla_result = evaluate_trip_slas(db, trip=trip, as_of=occ)
    record_audit_log(
        db,
        tenant_id=user.tenant_id,
        actor_user_id=user.user_id,
        actor_role=",".join(user.roles),
        action="MILESTONE_RECORD",
        entity_type="TRIP",
        entity_id=trip.id,
        new_values={"milestone_code": code, "step": step_no, "occurred_at": occ.isoformat()},
    )
    db.commit()
    return {
        "trip_id": trip.id,
        "milestone_code": code,
        "current_lifecycle_step": trip.current_lifecycle_step,
        "operational_status": trip.operational_status,
        "sla_evaluation": sla_result,
    }


@router.post("/trips/{trip_id}/location-update")
def update_trip_location(
    trip_id: str,
    payload: LocationUpdateIn,
    user: CurrentUser = Depends(require_permission("trip.create_execute")),
    db: Session = Depends(get_db),
) -> dict:
    trip = db.get(Trip, trip_id)
    if not trip or trip.tenant_id != user.tenant_id:
        raise HTTPException(status_code=404, detail="Trip not found")
    occ = payload.reported_at or datetime.now(timezone.utc)
    if occ.tzinfo is None:
        occ = occ.replace(tzinfo=timezone.utc)
    else:
        occ = occ.astimezone(timezone.utc)

    trip.last_known_location = payload.location_text
    trip.last_known_lat = payload.latitude
    trip.last_known_lng = payload.longitude
    trip.last_location_source = payload.location_source
    trip.last_location_at = occ
    trip.last_modified_by = user.user_id
    if payload.odometer_km is not None:
        if trip.starting_km is not None and payload.odometer_km < trip.starting_km:
            raise HTTPException(status_code=422, detail="Odometer cannot be less than starting_km")
        db.add(
            OdometerLog(
                tenant_id=user.tenant_id,
                truck_id=trip.truck_id,
                trip_id=trip.id,
                reading_km=payload.odometer_km,
                source=f"TRIP_{payload.location_source}",
                recorded_at=occ,
                recorded_by=user.user_id,
            )
        )
    sla_res = evaluate_trip_slas(db, trip=trip, as_of=occ)
    db.commit()
    return {
        "trip_id": trip.id,
        "last_known_location": trip.last_known_location,
        "last_location_source": trip.last_location_source,
        "expected_arrival_at": trip.expected_arrival_at.isoformat() if trip.expected_arrival_at else None,
        "sla_evaluation": sla_res,
    }


@router.get("/sla/dashboard")
def sla_monitoring_dashboard(
    evaluate_now: bool = True,
    team_id: str | None = None,
    user: CurrentUser = Depends(require_permission("fleet.truck.view")),
    db: Session = Depends(get_db),
) -> dict:
    stmt = select(Trip).where(Trip.tenant_id == user.tenant_id, Trip.operational_status != "CANCELLED")
    if team_id:
        stmt = stmt.where(Trip.team_id == team_id)
    trips = db.scalars(stmt.order_by(Trip.created_at.desc())).all()
    if evaluate_now:
        for tr in trips:
            evaluate_trip_slas(db, trip=tr)
        db.commit()

    trucks = {t.id: t.vehicle_number for t in db.scalars(select(Truck).where(Truck.tenant_id == user.tenant_id)).all()}
    emps = {e.id: e.full_name for e in db.scalars(select(Employee).where(Employee.tenant_id == user.tenant_id)).all()}
    teams = {t.id: t.name for t in db.scalars(select(Team).where(Team.tenant_id == user.tenant_id)).all()}

    breach_stmt = select(SLABreach).where(SLABreach.tenant_id == user.tenant_id)
    if team_id:
        breach_stmt = breach_stmt.where(SLABreach.team_id == team_id)
    breaches = db.scalars(breach_stmt.order_by(SLABreach.created_at.desc())).all()
    trip_map = {t.id: t for t in trips}

    in_transit = [
        {
            "trip_id": tr.id,
            "trip_code": tr.trip_code,
            "vehicle_number": trucks.get(tr.truck_id, ""),
            "origin_location": tr.origin_location,
            "destination_location": tr.destination_location,
            "expected_distance_km": float(tr.expected_distance_km) if tr.expected_distance_km else None,
            "expected_arrival_at": tr.expected_arrival_at.isoformat() if tr.expected_arrival_at else None,
            "last_known_location": tr.last_known_location,
            "responsible_employee": emps.get(tr.responsible_emp_id or "", ""),
            "team_name": teams.get(tr.team_id or "", ""),
            "is_delayed": bool(tr.expected_arrival_at and datetime.now(timezone.utc) > (tr.expected_arrival_at if tr.expected_arrival_at.tzinfo else tr.expected_arrival_at.replace(tzinfo=timezone.utc))),
        }
        for tr in trips
        if tr.operational_status in ("IN_TRANSIT", "LOADING", "UNDER_LOADING")
    ]

    breach_rows = [
        {
            "id": b.id,
            "breach_code": b.breach_code,
            "trip_id": b.trip_id,
            "trip_code": trip_map[b.trip_id].trip_code if b.trip_id in trip_map else "",
            "vehicle_number": trucks.get(b.truck_id, ""),
            "breach_type": b.breach_type,
            "expected_by_at": b.expected_by_at.isoformat(),
            "actual_at": b.actual_at.isoformat() if b.actual_at else None,
            "hours_delayed": float(b.hours_delayed),
            "responsible_employee": emps.get(b.responsible_employee_id or "", ""),
            "team_name": teams.get(b.team_id or "", ""),
            "status": b.status,
        }
        for b in breaches
    ]

    counts = {
        "in_transit_count": len(in_transit),
        "delayed_vehicles_count": sum(1 for x in in_transit if x["is_delayed"]),
        "loading_sla_breached": sum(1 for b in breach_rows if b["breach_type"] == "LOADING_SLA"),
        "unloading_sla_breached": sum(1 for b in breach_rows if b["breach_type"] == "UNLOADING_SLA"),
        "next_load_sla_breached": sum(1 for b in breach_rows if b["breach_type"] == "NEXT_LOAD_SLA"),
        "transit_sla_breached": sum(1 for b in breach_rows if b["breach_type"] == "TRANSIT_SLA"),
    }
    return {"summary": counts, "in_transit_trips": in_transit, "breaches": breach_rows}


@router.put("/trips/{trip_id}/assignments")
def update_trip_assignments(
    trip_id: str,
    assignments: list[AssignmentIn],
    user: CurrentUser = Depends(require_permission("trip.assign_roles")),
    db: Session = Depends(get_db),
) -> dict:
    trip = db.get(Trip, trip_id)
    if not trip or trip.tenant_id != user.tenant_id:
        raise HTTPException(status_code=404, detail="Trip not found")

    for item in assignments:
        existing = db.scalar(
            select(TripAssignment).where(
                TripAssignment.trip_id == trip.id,
                TripAssignment.responsibility == item.responsibility,
                TripAssignment.is_active.is_(True),
            )
        )
        if existing:
            if existing.employee_id == item.employee_id:
                continue
            existing.is_active = False
        db.add(
            TripAssignment(
                tenant_id=user.tenant_id,
                trip_id=trip.id,
                responsibility=item.responsibility,
                employee_id=item.employee_id,
                assigned_by=user.user_id,
                is_active=True,
            )
        )
    db.commit()
    return {"status": "updated"}


@router.post("/trips/{trip_id}/stage-transition")
def transition_trip_stage(
    trip_id: str,
    payload: TripStageTransition,
    user: CurrentUser = Depends(require_permission("trip.create_execute")),
    db: Session = Depends(get_db),
) -> dict:
    trip = db.get(Trip, trip_id)
    if not trip or trip.tenant_id != user.tenant_id:
        raise HTTPException(status_code=404, detail="Trip not found")

    now = datetime.now(timezone.utc)
    if payload.starting_km is not None:
        trip.starting_km = payload.starting_km
    if payload.ending_km is not None:
        trip.ending_km = payload.ending_km
    if payload.gps_verified_km is not None:
        trip.gps_verified_km = payload.gps_verified_km
    if payload.empty_running_km is not None:
        trip.empty_running_km = payload.empty_running_km
    if payload.loaded_quantity is not None:
        trip.loaded_quantity = payload.loaded_quantity
    if payload.unloaded_quantity is not None:
        trip.unloaded_quantity = payload.unloaded_quantity

    if trip.starting_km is not None and trip.ending_km is not None:
        if trip.ending_km < trip.starting_km:
            raise HTTPException(status_code=422, detail="Trip cannot have negative distance (ending_km < starting_km)")
        trip.total_km = q2(Decimal(trip.ending_km) - Decimal(trip.starting_km))

    target = payload.target_status
    if target == "LOADING":
        trip.loading_started_at = trip.loading_started_at or now
    elif target == "IN_TRANSIT":
        trip.in_transit_started_at = trip.in_transit_started_at or now
    elif target == "UNLOADED":
        if trip.ending_km is None or trip.starting_km is None:
            raise HTTPException(status_code=422, detail="Starting and ending KM are required before marking UNLOADED")
        trip.unloading_completed_at = now
    elif target == "SUBMITTED":
        if not trip.pod_received:
            raise HTTPException(status_code=422, detail="POD must be uploaded before submitting trip to Central Ops")
        trip.submitted_at = now
        trip.verification_status = "PENDING_CENTRAL_OPS"
        ensure_central_ops_checklist(db, tenant_id=user.tenant_id, trip=trip, verifier_id=user.user_id)

    old_status = trip.operational_status
    trip.operational_status = target
    trip.last_modified_by = user.user_id
    evaluate_trip_slas(db, trip=trip, as_of=now)

    record_audit_log(
        db,
        tenant_id=user.tenant_id,
        actor_user_id=user.user_id,
        actor_role=",".join(user.roles),
        action="STATUS_CHANGE",
        entity_type="TRIP",
        entity_id=trip.id,
        old_values={"operational_status": old_status},
        new_values={"operational_status": target},
        reason=payload.remarks,
    )
    db.commit()
    return {
        "id": trip.id,
        "operational_status": trip.operational_status,
        "verification_status": trip.verification_status,
        "financial_status": trip.financial_status,
    }


@router.post("/trips/{trip_id}/documents", status_code=201)
def upload_trip_document(
    trip_id: str,
    payload: TripDocIn,
    user: CurrentUser = Depends(require_permission("trip.create_execute")),
    db: Session = Depends(get_db),
) -> dict:
    trip = db.get(Trip, trip_id)
    if not trip or trip.tenant_id != user.tenant_id:
        raise HTTPException(status_code=404, detail="Trip not found")

    doc = TripDocument(
        tenant_id=user.tenant_id,
        trip_id=trip.id,
        document_type=payload.document_type,
        document_number=payload.document_number,
        file_url=payload.file_url,
        verification_status="PENDING",
        uploaded_by=user.user_id,
    )
    db.add(doc)
    if payload.document_type == "POD":
        trip.pod_received = True
    db.commit()
    return {"id": doc.id, "document_type": doc.document_type, "pod_received": trip.pod_received}


@router.post("/trips/{trip_id}/documents/{doc_id}/verify")
def verify_trip_document(
    trip_id: str,
    doc_id: str,
    approved: bool = True,
    rejection_reason: str | None = None,
    user: CurrentUser = Depends(require_permission("central_ops.checklist")),
    db: Session = Depends(get_db),
) -> dict:
    trip = db.get(Trip, trip_id)
    doc = db.get(TripDocument, doc_id)
    if not trip or not doc or doc.trip_id != trip.id or trip.tenant_id != user.tenant_id:
        raise HTTPException(status_code=404, detail="Document not found")

    doc.verification_status = "VERIFIED" if approved else "REJECTED"
    doc.rejection_reason = rejection_reason
    doc.verified_by = user.user_id
    doc.verified_at = datetime.now(timezone.utc)
    if doc.document_type == "POD" and approved:
        trip.pod_verified = True
    db.commit()
    return {"id": doc.id, "verification_status": doc.verification_status, "pod_verified": trip.pod_verified}
