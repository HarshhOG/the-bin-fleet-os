from datetime import date, timedelta
from decimal import Decimal
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.security import CurrentUser, assert_vendor_scope, require_permission
from app.db.session import get_db
from app.models.finance import TripExpense
from app.models.fleet import Attendance, IdleIncident, Truck, TruckContract, TruckDocument, Vendor
from app.models.tenant import Team
from app.models.trip import Trip
from app.services.calculation_engine import calculate_truck_monthly_payout
from app.services.workflow_engine import record_audit_log

router = APIRouter(tags=["Fleet & Contracts"])


class ContractChargeItem(BaseModel):
    code: str
    label: str
    amount: Decimal = Field(ge=0)
    direction: str = "VENDOR_OWES_BIN"  # VENDOR_OWES_BIN, BIN_OWES_VENDOR
    category: str = "CHARGE"  # CHARGE, DEDUCTION, CONTRACTUAL_OBLIGATION
    active: bool = True


class ContractStatusUpdate(BaseModel):
    status: str  # ACTIVE, INACTIVE, EXPIRED
    reason: str | None = None


class VendorCreate(BaseModel):
    vendor_code: str
    business_name: str
    owner_name: str | None = None
    contact_phone: str
    contact_email: str | None = None
    pan_number: str | None = None
    gstin: str | None = None
    bank_account_name: str | None = None
    bank_account_no: str | None = None
    bank_ifsc: str | None = None
    bank_name: str | None = None
    registered_address: str | None = None
    credit_period_days: int = Field(default=30, ge=0)
    tds_rate_pct: Decimal = Field(default=Decimal("1.00"), ge=0, le=100)
    opening_balance: Decimal = Decimal("0.00")
    payment_terms_default: str | None = None


class TruckCreate(BaseModel):
    vehicle_number: str
    vehicle_type: str
    tonnage_capacity: Decimal = Field(gt=0)
    ownership: str = "VENDOR_OWNED"
    vendor_id: str
    home_warehouse_id: str | None = None
    team_id: str | None = None
    assigned_employee_id: str | None = None
    gps_device_id: str | None = None
    joining_date: date
    current_odometer_km: Decimal = Field(default=Decimal("0.00"), ge=0)


class ContractCreate(BaseModel):
    contract_code: str
    effective_from: date
    effective_to: date | None = None
    rental_model: str = "PRORATED_MONTHLY"
    rental_charging_basis: str = "MONTHLY_PRORATED"  # PER_TRIP, DAILY, MONTHLY_PRORATED, NONE
    monthly_rent: Decimal = Field(default=Decimal("0.00"), ge=0)
    daily_rent: Decimal = Field(default=Decimal("0.00"), ge=0)
    fixed_trip_rental_amt: Decimal = Field(default=Decimal("0.00"), ge=0)
    fixed_profit_share_amt: Decimal = Field(default=Decimal("0.00"), ge=0)
    contract_period_days: int = Field(default=30, gt=0)
    included_km: Decimal = Field(default=Decimal("0.00"), ge=0)
    extra_km_rate: Decimal = Field(default=Decimal("0.00"), ge=0)
    prorate_included_km: bool = True
    idle_treatment: str = "BILLABLE_FULL"
    idle_billable_pct: Decimal = Field(default=Decimal("100.00"), ge=0, le=100)
    free_idle_days_per_month: int = Field(default=0, ge=0)
    absent_treatment: str = "PRO_RATA_DEDUCTION"
    absent_penalty_amount: Decimal = Field(default=Decimal("0.00"), ge=0)
    absent_penalty_multiplier: Decimal = Field(default=Decimal("1.00"), ge=0)
    maintenance_billable: bool = False
    maintenance_treatment: str = "PRO_RATA_DEDUCTION"
    maintenance_penalty_amount: Decimal = Field(default=Decimal("0.00"), ge=0)
    breakdown_billable: bool = False
    breakdown_treatment: str = "PRO_RATA_DEDUCTION"
    breakdown_penalty_amount: Decimal = Field(default=Decimal("0.00"), ge=0)
    standby_billable: bool = True
    expense_recovery_rules: dict = Field(default_factory=dict)
    other_charges: list[ContractChargeItem] = Field(default_factory=list)
    deductions: list[ContractChargeItem] = Field(default_factory=list)
    status: str = "ACTIVE"
    amendment_reason: str | None = None


def _serialize_contract(c: TruckContract) -> dict:
    terms = c.commercial_terms_json or {}
    return {
        "id": c.id,
        "contract_code": c.contract_code,
        "version_no": c.version_no,
        "truck_id": c.truck_id,
        "vendor_id": c.vendor_id,
        "effective_from": c.effective_from.isoformat(),
        "effective_to": c.effective_to.isoformat() if c.effective_to else None,
        "rental_model": c.rental_model,
        "rental_charging_basis": c.rental_charging_basis,
        "monthly_rent": float(c.monthly_rent),
        "daily_rent": float(c.daily_rent),
        "fixed_trip_rental_amt": float(c.fixed_trip_rental_amt),
        "fixed_profit_share_amt": float(c.fixed_profit_share_amt),
        "contract_period_days": c.contract_period_days,
        "included_km": float(c.included_km),
        "extra_km_rate": float(c.extra_km_rate),
        "idle_treatment": c.idle_treatment,
        "idle_billable_pct": float(c.idle_billable_pct),
        "absent_treatment": c.absent_treatment,
        "expense_recovery_rules": c.expense_recovery_rules_json or {},
        "other_charges": terms.get("other_charges", []),
        "deductions": terms.get("deductions", []),
        "status": c.status,
        "amendment_reason": c.amendment_reason,
    }


@router.get("/vendors")
def list_vendors(
    user: CurrentUser = Depends(require_permission("fleet.truck.view")),
    db: Session = Depends(get_db),
) -> list[dict]:
    stmt = select(Vendor).where(Vendor.tenant_id == user.tenant_id)
    if user.is_vendor and user.vendor_id:
        stmt = stmt.where(Vendor.id == user.vendor_id)
    vendors = db.scalars(stmt.order_by(Vendor.business_name)).all()
    return [
        {
            "id": v.id,
            "vendor_code": v.vendor_code,
            "business_name": v.business_name,
            "owner_name": v.owner_name,
            "contact_phone": v.contact_phone,
            "contact_email": v.contact_email,
            "pan_number": v.pan_number,
            "gstin": v.gstin,
            "credit_period_days": v.credit_period_days,
            "tds_rate_pct": float(v.tds_rate_pct),
            "opening_balance": float(v.opening_balance),
            "payment_terms_default": v.payment_terms_default,
            "status": v.status,
        }
        for v in vendors
    ]


@router.post("/vendors", status_code=201)
def create_vendor(
    payload: VendorCreate,
    user: CurrentUser = Depends(require_permission("fleet.truck.manage")),
    db: Session = Depends(get_db),
) -> dict:
    vendor_code = payload.vendor_code.strip().upper()
    business_name = payload.business_name.strip()
    contact_phone = payload.contact_phone.strip()
    if not vendor_code:
        raise HTTPException(status_code=422, detail="vendor_code is required")
    if not business_name:
        raise HTTPException(status_code=422, detail="business_name is required")
    if not contact_phone:
        raise HTTPException(status_code=422, detail="contact_phone is required")

    if db.scalar(select(Vendor).where(Vendor.tenant_id == user.tenant_id, Vendor.vendor_code == vendor_code)):
        raise HTTPException(status_code=409, detail=f"Vendor code {vendor_code} already exists")

    def _opt(val: str | None, upper: bool = False) -> str | None:
        if not val or not val.strip():
            return None
        cleaned = val.strip()
        return cleaned.upper() if upper else cleaned

    vendor = Vendor(
        tenant_id=user.tenant_id,
        vendor_code=vendor_code,
        business_name=business_name,
        owner_name=_opt(payload.owner_name),
        contact_phone=contact_phone,
        contact_email=_opt(payload.contact_email.lower() if payload.contact_email else None),
        pan_number=_opt(payload.pan_number, upper=True),
        gstin=_opt(payload.gstin, upper=True),
        bank_account_name=_opt(payload.bank_account_name),
        bank_account_no=_opt(payload.bank_account_no),
        bank_ifsc=_opt(payload.bank_ifsc, upper=True),
        bank_name=_opt(payload.bank_name),
        registered_address=_opt(payload.registered_address),
        credit_period_days=payload.credit_period_days,
        tds_rate_pct=payload.tds_rate_pct,
        opening_balance=payload.opening_balance,
        payment_terms_default=_opt(payload.payment_terms_default, upper=True),
        status="ACTIVE",
        created_by=user.user_id,
        last_modified_by=user.user_id,
    )
    db.add(vendor)
    db.flush()
    record_audit_log(
        db,
        tenant_id=user.tenant_id,
        actor_user_id=user.user_id,
        actor_role=",".join(user.roles),
        action="CREATE",
        entity_type="VENDOR",
        entity_id=vendor.id,
        new_values={
            "vendor_code": vendor.vendor_code,
            "business_name": vendor.business_name,
            "contact_phone": vendor.contact_phone,
        },
    )
    db.commit()
    return {
        "id": vendor.id,
        "vendor_code": vendor.vendor_code,
        "business_name": vendor.business_name,
        "status": vendor.status,
    }


@router.get("/vendors/{vendor_id}/contracts")
def list_vendor_contracts(
    vendor_id: str,
    user: CurrentUser = Depends(require_permission("fleet.truck.view")),
    db: Session = Depends(get_db),
) -> list[dict]:
    assert_vendor_scope(user, vendor_id)
    vendor = db.get(Vendor, vendor_id)
    if not vendor or vendor.tenant_id != user.tenant_id:
        raise HTTPException(status_code=404, detail="Vendor not found")
    contracts = db.scalars(
        select(TruckContract)
        .where(TruckContract.tenant_id == user.tenant_id, TruckContract.vendor_id == vendor.id)
        .order_by(TruckContract.effective_from.desc(), TruckContract.version_no.desc())
    ).all()
    trucks = {t.id: t.vehicle_number for t in db.scalars(select(Truck).where(Truck.tenant_id == user.tenant_id, Truck.vendor_id == vendor.id)).all()}
    return [{**_serialize_contract(c), "vehicle_number": trucks.get(c.truck_id, "")} for c in contracts]


@router.get("/trucks")
def list_trucks(
    team_id: str | None = None,
    vendor_id: str | None = None,
    user: CurrentUser = Depends(require_permission("fleet.truck.view")),
    db: Session = Depends(get_db),
) -> list[dict]:
    stmt = select(Truck).where(Truck.tenant_id == user.tenant_id)
    if user.is_vendor and user.vendor_id:
        stmt = stmt.where(Truck.vendor_id == user.vendor_id)
    elif vendor_id:
        stmt = stmt.where(Truck.vendor_id == vendor_id)
    if team_id:
        stmt = stmt.where(Truck.team_id == team_id)
    trucks = db.scalars(stmt.order_by(Truck.vehicle_number)).all()
    if not trucks:
        return []

    vendor_ids = list({t.vendor_id for t in trucks})
    team_ids = list({t.team_id for t in trucks if t.team_id})
    truck_ids = [t.id for t in trucks]

    vendors = {
        v.id: v
        for v in db.scalars(
            select(Vendor).where(Vendor.tenant_id == user.tenant_id, Vendor.id.in_(vendor_ids))
        ).all()
    }
    teams = (
        {
            tm.id: tm.name
            for tm in db.scalars(
                select(Team).where(Team.tenant_id == user.tenant_id, Team.id.in_(team_ids))
            ).all()
        }
        if team_ids
        else {}
    )
    contracts = db.scalars(
        select(TruckContract).where(
            TruckContract.tenant_id == user.tenant_id,
            TruckContract.truck_id.in_(truck_ids),
            TruckContract.status == "ACTIVE",
        )
    ).all()
    contract_by_truck = {c.truck_id: c for c in contracts}

    out = []
    for t in trucks:
        v = vendors.get(t.vendor_id)
        c = contract_by_truck.get(t.id)
        out.append({
            "id": t.id,
            "vehicle_number": t.vehicle_number,
            "vehicle_type": t.vehicle_type,
            "tonnage_capacity": float(t.tonnage_capacity),
            "ownership": t.ownership,
            "vendor_id": t.vendor_id,
            "vendor_name": v.business_name if v else "",
            "home_warehouse_id": t.home_warehouse_id,
            "team_id": t.team_id,
            "team_name": teams.get(t.team_id, "") if t.team_id else "",
            "assigned_employee_id": t.assigned_employee_id,
            "joining_date": t.joining_date.isoformat(),
            "current_odometer_km": float(t.current_odometer_km),
            "status": t.status,
            "active_contract": _serialize_contract(c) if c else None,
        })
    return out


@router.post("/trucks", status_code=201)
def create_truck(
    payload: TruckCreate,
    user: CurrentUser = Depends(require_permission("fleet.truck.manage")),
    db: Session = Depends(get_db),
) -> dict:
    vendor = db.get(Vendor, payload.vendor_id)
    if not vendor or vendor.tenant_id != user.tenant_id:
        raise HTTPException(status_code=404, detail="Vendor not found")
    if vendor.status != "ACTIVE":
        raise HTTPException(status_code=422, detail=f"Cannot assign truck to {vendor.status} vendor")

    truck = Truck(
        tenant_id=user.tenant_id,
        vehicle_number=payload.vehicle_number.strip().upper(),
        vehicle_type=payload.vehicle_type,
        tonnage_capacity=payload.tonnage_capacity,
        ownership=payload.ownership,
        vendor_id=payload.vendor_id,
        home_warehouse_id=payload.home_warehouse_id,
        team_id=payload.team_id or user.team_id,
        assigned_employee_id=payload.assigned_employee_id or user.employee_id,
        gps_device_id=payload.gps_device_id,
        joining_date=payload.joining_date,
        current_odometer_km=payload.current_odometer_km,
        status="ACTIVE",
        created_by=user.user_id,
        last_modified_by=user.user_id,
    )
    db.add(truck)
    db.flush()
    record_audit_log(
        db,
        tenant_id=user.tenant_id,
        actor_user_id=user.user_id,
        actor_role=",".join(user.roles),
        action="CREATE",
        entity_type="TRUCK",
        entity_id=truck.id,
        new_values={"vehicle_number": truck.vehicle_number, "vendor_id": truck.vendor_id},
    )
    db.commit()
    return {"id": truck.id, "vehicle_number": truck.vehicle_number, "status": truck.status}


@router.get("/trucks/{truck_id}/overview")
def get_truck_overview(
    truck_id: str,
    year: int | None = None,
    month: int | None = None,
    user: CurrentUser = Depends(require_permission("fleet.truck.view")),
    db: Session = Depends(get_db),
) -> dict:
    truck = db.get(Truck, truck_id)
    if not truck or truck.tenant_id != user.tenant_id:
        raise HTTPException(status_code=404, detail="Truck not found")
    assert_vendor_scope(user, truck.vendor_id)

    today = date.today()
    y = year or today.year
    m = month or today.month
    vendor = db.get(Vendor, truck.vendor_id)
    contracts = db.scalars(
        select(TruckContract)
        .where(TruckContract.tenant_id == user.tenant_id, TruckContract.truck_id == truck.id)
        .order_by(TruckContract.version_no.desc())
    ).all()
    docs = db.scalars(select(TruckDocument).where(TruckDocument.truck_id == truck.id)).all()
    att = db.scalars(
        select(Attendance)
        .where(Attendance.truck_id == truck.id)
        .order_by(Attendance.attendance_date.desc())
        .limit(31)
    ).all()
    trips = db.scalars(
        select(Trip).where(Trip.truck_id == truck.id).order_by(Trip.booking_date.desc()).limit(20)
    ).all()
    expenses = db.scalars(
        select(TripExpense).where(TripExpense.truck_id == truck.id).order_by(TripExpense.expense_date.desc()).limit(20)
    ).all()
    idle_history = db.scalars(
        select(IdleIncident).where(IdleIncident.truck_id == truck.id).order_by(IdleIncident.idle_started_at.desc()).limit(20)
    ).all()
    payout_breakdown = calculate_truck_monthly_payout(db, tenant_id=user.tenant_id, truck=truck, year=y, month=m)

    return {
        "truck": {
            "id": truck.id,
            "vehicle_number": truck.vehicle_number,
            "vehicle_type": truck.vehicle_type,
            "tonnage_capacity": float(truck.tonnage_capacity),
            "ownership": truck.ownership,
            "joining_date": truck.joining_date.isoformat(),
            "current_odometer_km": float(truck.current_odometer_km),
            "status": truck.status,
        },
        "vendor": {
            "id": vendor.id,
            "vendor_code": vendor.vendor_code,
            "business_name": vendor.business_name,
            "status": vendor.status,
        } if vendor else None,
        "contracts": [_serialize_contract(c) for c in contracts],
        "documents": [
            {
                "id": d.id,
                "document_type": d.document_type,
                "document_number": d.document_number,
                "expiry_date": d.expiry_date.isoformat() if d.expiry_date else None,
                "verification_status": d.verification_status,
            }
            for d in docs
        ],
        "attendance": [
            {
                "id": a.id,
                "attendance_date": a.attendance_date.isoformat(),
                "status": a.status,
                "opening_odometer_km": float(a.opening_odometer_km) if a.opening_odometer_km is not None else None,
                "closing_odometer_km": float(a.closing_odometer_km) if a.closing_odometer_km is not None else None,
                "daily_km": float(a.daily_km) if a.daily_km is not None else None,
                "consecutive_idle_days": a.consecutive_idle_days,
                "idle_or_absent_reason": a.idle_or_absent_reason,
            }
            for a in att
        ],
        "trips": [
            {
                "id": tr.id,
                "trip_code": tr.trip_code,
                "booking_date": tr.booking_date.isoformat(),
                "origin_location": tr.origin_location,
                "destination_location": tr.destination_location,
                "total_km": float(tr.total_km) if tr.total_km is not None else None,
                "operational_status": tr.operational_status,
                "verification_status": tr.verification_status,
                "financial_status": tr.financial_status,
            }
            for tr in trips
        ],
        "expenses": [
            {
                "id": e.id,
                "expense_code": e.expense_code,
                "expense_date": e.expense_date.isoformat(),
                "description": e.description,
                "amount": float(e.amount),
                "paid_by_type": e.paid_by_type,
                "responsible_party": e.responsible_party,
                "verification_status": e.verification_status,
            }
            for e in expenses
        ],
        "idle_history": [
            {
                "id": i.id,
                "incident_code": i.incident_code,
                "idle_started_at": i.idle_started_at.isoformat(),
                "idle_ended_at": i.idle_ended_at.isoformat() if i.idle_ended_at else None,
                "duration_hours": float(i.duration_hours),
                "alert_status": i.alert_status,
                "idle_reason_code": i.idle_reason_code,
                "idle_reason_description": i.idle_reason_description,
            }
            for i in idle_history
        ],
        "monthly_payout_preview": {
            "year": y,
            "month": m,
            "sub_periods": [
                {
                    "contract_code": p.contract_code,
                    "version_no": p.version_no,
                    "period_start": p.period_start.isoformat(),
                    "period_end": p.period_end.isoformat(),
                    "present_working_days": p.present_working_days,
                    "present_idle_days": p.present_idle_days,
                    "absent_days": p.absent_days,
                    "billable_days": float(p.billable_days),
                    "base_rental_amt": float(p.base_rental_amt),
                    "actual_km": float(p.actual_km),
                    "included_km": float(p.included_km),
                    "extra_km": float(p.extra_km),
                    "extra_km_amt": float(p.extra_km_amt),
                    "absent_penalty_amt": float(p.absent_penalty_amt),
                }
                for p in payout_breakdown
            ],
            "total_estimated_payable": float(
                sum((p.base_rental_amt + p.extra_km_amt - p.absent_penalty_amt for p in payout_breakdown), Decimal("0.00"))
            ),
        },
    }


@router.post("/trucks/{truck_id}/contracts", status_code=201)
def create_truck_contract(
    truck_id: str,
    payload: ContractCreate,
    user: CurrentUser = Depends(require_permission("fleet.contract.manage")),
    db: Session = Depends(get_db),
) -> dict:
    truck = db.get(Truck, truck_id)
    if not truck or truck.tenant_id != user.tenant_id:
        raise HTTPException(status_code=404, detail="Truck not found")
    assert_vendor_scope(user, truck.vendor_id)
    if payload.effective_to and payload.effective_to < payload.effective_from:
        raise HTTPException(status_code=422, detail="effective_to cannot precede effective_from")

    next_status = (payload.status or "ACTIVE").strip().upper()
    if next_status not in ("ACTIVE", "DRAFT", "INACTIVE", "EXPIRED"):
        raise HTTPException(status_code=422, detail="Invalid contract status")

    all_existing = db.scalars(
        select(TruckContract).where(
            TruckContract.tenant_id == user.tenant_id,
            TruckContract.truck_id == truck.id,
        )
    ).all()
    max_ver = max((c.version_no for c in all_existing), default=0)
    supersedes_id = None
    if next_status == "ACTIVE":
        for old in all_existing:
            if old.status == "ACTIVE":
                if old.effective_to is None or old.effective_to >= payload.effective_from:
                    old.effective_to = payload.effective_from - timedelta(days=1)
                    old.status = "SUPERSEDED"
                    supersedes_id = old.id

    other_charges = [
        {
            "code": chg.code.strip().upper(),
            "label": chg.label.strip(),
            "amount": float(chg.amount),
            "direction": chg.direction.strip().upper(),
            "category": chg.category.strip().upper(),
            "active": chg.active,
        }
        for chg in payload.other_charges
    ]
    deductions = [
        {
            "code": d.code.strip().upper(),
            "label": d.label.strip(),
            "amount": float(d.amount),
            "direction": "BIN_OWES_VENDOR",
            "category": d.category.strip().upper(),
            "active": d.active,
        }
        for d in payload.deductions
    ]

    model_fields = payload.model_dump(exclude={"expense_recovery_rules", "other_charges", "deductions", "status"})
    model_fields["rental_charging_basis"] = payload.rental_charging_basis.strip().upper()

    contract = TruckContract(
        tenant_id=user.tenant_id,
        truck_id=truck.id,
        vendor_id=truck.vendor_id,
        version_no=max_ver + 1,
        supersedes_contract_id=supersedes_id,
        status=next_status,
        expense_recovery_rules_json=payload.expense_recovery_rules,
        commercial_terms_json={"other_charges": other_charges, "deductions": deductions},
        created_by=user.user_id,
        approved_by=user.user_id,
        **model_fields,
    )
    db.add(contract)
    db.flush()
    record_audit_log(
        db,
        tenant_id=user.tenant_id,
        actor_user_id=user.user_id,
        actor_role=",".join(user.roles),
        action="CREATE",
        entity_type="TRUCK_CONTRACT",
        entity_id=contract.id,
        new_values={
            "contract_code": contract.contract_code,
            "version_no": contract.version_no,
            "fixed_trip_rental_amt": str(contract.fixed_trip_rental_amt),
            "fixed_profit_share_amt": str(contract.fixed_profit_share_amt),
            "status": contract.status,
        },
        reason=payload.amendment_reason,
    )
    db.commit()
    return _serialize_contract(contract)


@router.patch("/contracts/{contract_id}/status")
def update_contract_status(
    contract_id: str,
    payload: ContractStatusUpdate,
    user: CurrentUser = Depends(require_permission("fleet.contract.manage")),
    db: Session = Depends(get_db),
) -> dict:
    contract = db.get(TruckContract, contract_id)
    if not contract or contract.tenant_id != user.tenant_id:
        raise HTTPException(status_code=404, detail="Contract not found")
    assert_vendor_scope(user, contract.vendor_id)
    next_status = (payload.status or "").strip().upper()
    if next_status not in ("ACTIVE", "INACTIVE", "EXPIRED", "DRAFT"):
        raise HTTPException(status_code=422, detail="Invalid contract status")

    old_status = contract.status
    contract.status = next_status
    contract.last_modified_by = user.user_id
    record_audit_log(
        db,
        tenant_id=user.tenant_id,
        actor_user_id=user.user_id,
        actor_role=",".join(user.roles),
        action="STATUS_CHANGE",
        entity_type="TRUCK_CONTRACT",
        entity_id=contract.id,
        old_values={"status": old_status},
        new_values={"status": next_status},
        reason=payload.reason,
    )
    db.commit()
    return _serialize_contract(contract)
