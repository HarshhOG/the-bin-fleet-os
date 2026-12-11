from datetime import date, datetime, timezone
from decimal import Decimal
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.security import CurrentUser, require_permission
from app.db.session import get_db
from app.models.finance import (
    ExpenseCategory,
    FinancialObligation,
    LiabilityParty,
    TripExpense,
    TripExpenseRevision,
    TripReconciliation,
)
from app.models.fleet import Truck
from app.models.trip import Trip
from app.services.calculation_engine import q2
from app.services.workflow_engine import compute_expense_duplicate_hash, next_code, record_audit_log

router = APIRouter(tags=["Expenses & Reconciliation"])

LEGACY_RESPONSIBLE_ALIASES = frozenset({"VENDOR", "COMPANY", "NINJACART", "CUSTOMER", "EMPLOYEE", "DRIVER", "OTHER"})


def _validate_liability_party(db: Session, tenant_id: str, code: str) -> str:
    cleaned = (code or "").strip().upper()
    if not cleaned:
        raise HTTPException(status_code=422, detail="Financially responsible / liability party is required")
    has_table = db.scalar(select(LiabilityParty.id).where(LiabilityParty.tenant_id == tenant_id).limit(1))
    if has_table:
        lp = db.scalar(
            select(LiabilityParty).where(
                LiabilityParty.tenant_id == tenant_id,
                LiabilityParty.party_code == cleaned,
                LiabilityParty.is_active.is_(True),
            )
        )
        if not lp and cleaned != "NINJACART":
            raise HTTPException(status_code=422, detail=f"Invalid or inactive liability party: {cleaned}")
    elif cleaned not in LEGACY_RESPONSIBLE_ALIASES:
        raise HTTPException(status_code=422, detail=f"Invalid liability party: {cleaned}")
    return cleaned


class ExpenseCreate(BaseModel):
    trip_id: str | None = None
    truck_id: str | None = None
    vendor_id: str | None = None
    team_id: str | None = None
    non_trip_auth_ref: str | None = None
    category_id: str
    subcategory_id: str | None = None
    description: str
    notes: str | None = None
    is_estimated: bool = False
    amount: Decimal = Field(gt=0)
    expense_date: date
    incurred_by_type: str = "DRIVER"
    incurred_by_id: str | None = None
    paid_by_type: str
    paid_by_id: str | None = None
    paid_to: str
    payment_mode_id: str | None = None
    transaction_ref: str | None = None
    responsible_party: str
    payable_or_receivable: str = "PAYABLE"
    reimbursement_beneficiary_type: str | None = None
    reimbursement_beneficiary_id: str | None = None
    receipt_url: str | None = None
    allow_duplicate_override: bool = False


class ExpenseRevisionCreate(BaseModel):
    revision_type: str = "ACTUAL"  # ACTUAL, CORRECTION
    amount: Decimal = Field(gt=0)
    category_id: str | None = None
    paid_by_type: str | None = None
    responsible_party: str | None = None
    receipt_url: str | None = None
    notes: str | None = None


class ReconciliationExpenseOverride(BaseModel):
    expense_id: str
    category_id: str | None = None
    responsible_party: str | None = None
    paid_by_type: str | None = None


class TripReconciliationCreate(BaseModel):
    loading_started_at: datetime | None = None
    loading_completed_at: datetime | None = None
    vehicle_released_loading_at: datetime | None = None
    reported_at_unloading_at: datetime | None = None
    unloading_completed_at: datetime | None = None
    vehicle_released_unloading_at: datetime | None = None
    final_odometer_km: Decimal | None = Field(default=None, ge=0)
    actual_distance_km: Decimal | None = Field(default=None, ge=0)
    notes: str | None = None
    expense_overrides: list[ReconciliationExpenseOverride] = []


def _derive_classification(paid_by_type: str) -> str:
    return {
        "NINJACART": "NINJACART_DIRECT",
        "COMPANY": "COMPANY_DIRECT",
        "VENDOR": "VENDOR_DIRECT",
        "DRIVER": "DRIVER_PAID",
        "EMPLOYEE": "EMPLOYEE_PAID",
    }.get(paid_by_type, "OTHER_PAID")


@router.get("/expenses")
def list_expenses(
    trip_id: str | None = None,
    verification_status: str | None = None,
    team_id: str | None = None,
    user: CurrentUser = Depends(require_permission("fleet.truck.view")),
    db: Session = Depends(get_db),
) -> list[dict]:
    stmt = select(TripExpense).where(TripExpense.tenant_id == user.tenant_id)
    if user.is_vendor and user.vendor_id:
        stmt = stmt.where(TripExpense.vendor_id == user.vendor_id)
    if trip_id:
        stmt = stmt.where(TripExpense.trip_id == trip_id)
    if verification_status:
        stmt = stmt.where(TripExpense.verification_status == verification_status)
    if team_id:
        stmt = stmt.where(TripExpense.team_id == team_id)

    rows = db.scalars(stmt.order_by(TripExpense.expense_date.desc(), TripExpense.created_at.desc())).all()
    if not rows:
        return []
    cats = {c.id: c.category_name for c in db.scalars(select(ExpenseCategory).where(ExpenseCategory.tenant_id == user.tenant_id)).all()}
    trip_ids = list({e.trip_id for e in rows if e.trip_id})
    truck_ids = list({e.truck_id for e in rows if e.truck_id})
    trips = (
        {t.id: t.trip_code for t in db.scalars(select(Trip).where(Trip.tenant_id == user.tenant_id, Trip.id.in_(trip_ids))).all()}
        if trip_ids else {}
    )
    trucks = (
        {tr.id: tr.vehicle_number for tr in db.scalars(select(Truck).where(Truck.tenant_id == user.tenant_id, Truck.id.in_(truck_ids))).all()}
        if truck_ids else {}
    )
    exp_ids = [e.id for e in rows]
    obls = (
        {
            o.source_entity_id: o
            for o in db.scalars(
                select(FinancialObligation).where(
                    FinancialObligation.tenant_id == user.tenant_id,
                    FinancialObligation.source_entity_type == "TRIP_EXPENSE",
                    FinancialObligation.source_entity_id.in_(exp_ids),
                )
            ).all()
        }
        if exp_ids else {}
    )
    revs_by_exp: dict[str, list[dict]] = {}
    revs = db.scalars(
        select(TripExpenseRevision)
        .where(TripExpenseRevision.trip_expense_id.in_(exp_ids))
        .order_by(TripExpenseRevision.revision_no.asc())
    ).all()
    for r in revs:
        revs_by_exp.setdefault(r.trip_expense_id, []).append(
            {
                "revision_no": r.revision_no,
                "revision_type": r.revision_type,
                "amount": float(r.amount),
                "paid_by_type": r.paid_by_type,
                "responsible_party": r.responsible_party,
                "notes": r.notes,
                "created_at": r.created_at.isoformat(),
            }
        )

    return [
        {
            "id": e.id,
            "expense_code": e.expense_code,
            "trip_id": e.trip_id,
            "trip_code": trips.get(e.trip_id) if e.trip_id else None,
            "truck_id": e.truck_id,
            "vehicle_number": trucks.get(e.truck_id) if e.truck_id else None,
            "vendor_id": e.vendor_id,
            "team_id": e.team_id,
            "non_trip_auth_ref": e.non_trip_auth_ref,
            "category_id": e.category_id,
            "category_name": cats.get(e.category_id, ""),
            "description": e.description,
            "notes": e.notes,
            "is_estimated": e.is_estimated,
            "amount": float(e.amount),
            "approved_amount": float(e.approved_amount) if e.approved_amount is not None else None,
            "expense_date": e.expense_date.isoformat(),
            "incurred_by_type": e.incurred_by_type,
            "paid_by_type": e.paid_by_type,
            "paid_to": e.paid_to,
            "responsible_party": e.responsible_party,
            "payable_or_receivable": e.payable_or_receivable,
            "reimbursement_beneficiary_type": e.reimbursement_beneficiary_type,
            "classification_type": e.classification_type,
            "receipt_url": e.receipt_url,
            "verification_status": e.verification_status,
            "verification_remarks": e.verification_remarks,
            "settlement_status": e.settlement_status,
            "obligation_id": obls[e.id].id if e.id in obls else None,
            "obligation_code": obls[e.id].obligation_code if e.id in obls else None,
            "obligation_direction": obls[e.id].direction if e.id in obls else None,
            "obligation_status": obls[e.id].status if e.id in obls else None,
            "revisions": revs_by_exp.get(e.id, []),
        }
        for e in rows
    ]


@router.post("/expenses", status_code=201)
def create_expense(
    payload: ExpenseCreate,
    user: CurrentUser = Depends(require_permission("expense.submit")),
    db: Session = Depends(get_db),
) -> dict:
    if not payload.trip_id and not payload.truck_id and not payload.non_trip_auth_ref:
        raise HTTPException(
            status_code=422,
            detail="Golden Rule violation: Expense must link to trip_id, truck_id, or non_trip_auth_ref",
        )

    responsible_party = _validate_liability_party(db, user.tenant_id, payload.responsible_party)
    paid_by_type = (payload.paid_by_type or "").strip().upper()
    if not paid_by_type:
        raise HTTPException(status_code=422, detail="Actual payer (paid_by_type) is required")

    truck_id = payload.truck_id
    vendor_id = payload.vendor_id
    team_id = payload.team_id or user.team_id
    if payload.trip_id:
        trip = db.get(Trip, payload.trip_id)
        if not trip or trip.tenant_id != user.tenant_id:
            raise HTTPException(status_code=404, detail="Linked trip not found")
        truck_id = truck_id or trip.truck_id
        vendor_id = vendor_id or trip.vendor_id
        team_id = team_id or trip.team_id

    cat = db.get(ExpenseCategory, payload.category_id)
    if not cat or cat.tenant_id != user.tenant_id or not cat.is_active:
        raise HTTPException(status_code=404, detail="Active expense category not found")

    dup_hash = compute_expense_duplicate_hash(
        tenant_id=user.tenant_id,
        trip_id=payload.trip_id,
        truck_id=truck_id,
        category_id=payload.category_id,
        expense_date=payload.expense_date,
        amount=payload.amount,
    )
    existing_dup = db.scalar(
        select(TripExpense).where(
            TripExpense.tenant_id == user.tenant_id,
            TripExpense.duplicate_hash == dup_hash,
            TripExpense.verification_status != "REJECTED",
            TripExpense.is_estimated == payload.is_estimated,
        )
    )
    if existing_dup and not payload.allow_duplicate_override:
        raise HTTPException(
            status_code=409,
            detail=f"Duplicate expense detected (matches {existing_dup.expense_code}). Set allow_duplicate_override=true to submit with review flag.",
        )

    beneficiary_type = payload.reimbursement_beneficiary_type
    beneficiary_id = payload.reimbursement_beneficiary_id
    if paid_by_type in ("DRIVER", "EMPLOYEE") and responsible_party != paid_by_type:
        beneficiary_type = beneficiary_type or paid_by_type
        beneficiary_id = beneficiary_id or payload.paid_by_id or user.employee_id

    exp = TripExpense(
        tenant_id=user.tenant_id,
        expense_code=next_code(db, TripExpense, user.tenant_id, "EXP"),
        trip_id=payload.trip_id,
        truck_id=truck_id,
        vendor_id=vendor_id,
        team_id=team_id,
        non_trip_auth_ref=payload.non_trip_auth_ref,
        category_id=payload.category_id,
        subcategory_id=payload.subcategory_id,
        description=payload.description,
        notes=payload.notes,
        is_estimated=payload.is_estimated,
        amount=q2(payload.amount),
        expense_date=payload.expense_date,
        incurred_by_type=payload.incurred_by_type,
        incurred_by_id=payload.incurred_by_id,
        paid_by_type=paid_by_type,
        paid_by_id=payload.paid_by_id,
        paid_to=payload.paid_to,
        payment_mode_id=payload.payment_mode_id,
        transaction_ref=payload.transaction_ref,
        responsible_party=responsible_party,
        payable_or_receivable=payload.payable_or_receivable,
        reimbursement_beneficiary_type=beneficiary_type,
        reimbursement_beneficiary_id=beneficiary_id,
        classification_type=_derive_classification(paid_by_type),
        receipt_url=payload.receipt_url,
        duplicate_hash=dup_hash,
        submitted_by=user.user_id,
        verification_status="PENDING",
        settlement_status="PENDING_VERIFICATION",
        last_modified_by=user.user_id,
    )
    db.add(exp)
    db.flush()

    db.add(
        TripExpenseRevision(
            tenant_id=user.tenant_id,
            trip_expense_id=exp.id,
            revision_no=1,
            revision_type="ESTIMATED" if payload.is_estimated else "ACTUAL",
            amount=q2(payload.amount),
            paid_by_type=paid_by_type,
            responsible_party=responsible_party,
            notes=payload.notes,
            created_by=user.user_id,
        )
    )

    record_audit_log(
        db,
        tenant_id=user.tenant_id,
        actor_user_id=user.user_id,
        actor_role=",".join(user.roles),
        action="CREATE",
        entity_type="TRIP_EXPENSE",
        entity_id=exp.id,
        new_values={
            "expense_code": exp.expense_code,
            "category_id": exp.category_id,
            "amount": str(exp.amount),
            "is_estimated": exp.is_estimated,
            "paid_by": exp.paid_by_type,
            "liable": exp.responsible_party,
        },
    )
    db.commit()
    return {
        "id": exp.id,
        "expense_code": exp.expense_code,
        "category_id": exp.category_id,
        "responsible_party": exp.responsible_party,
        "paid_by_type": exp.paid_by_type,
        "is_estimated": exp.is_estimated,
        "verification_status": exp.verification_status,
        "reimbursement_beneficiary_type": exp.reimbursement_beneficiary_type,
    }


@router.post("/expenses/{expense_id}/revisions", status_code=201)
def add_expense_revision(
    expense_id: str,
    payload: ExpenseRevisionCreate,
    user: CurrentUser = Depends(require_permission("expense.submit")),
    db: Session = Depends(get_db),
) -> dict:
    """Preserves original estimated expense in revision 1 and records actual/correction revisions separately."""
    exp = db.get(TripExpense, expense_id)
    if not exp or exp.tenant_id != user.tenant_id:
        raise HTTPException(status_code=404, detail="Expense not found")

    old_values = {
        "category_id": exp.category_id,
        "paid_by_type": exp.paid_by_type,
        "responsible_party": exp.responsible_party,
    }

    next_category_id = exp.category_id
    if payload.category_id is not None:
        cat = db.get(ExpenseCategory, payload.category_id)
        if not cat or cat.tenant_id != user.tenant_id or not cat.is_active:
            raise HTTPException(status_code=404, detail="Active expense category not found")
        next_category_id = cat.id

    next_paid_by = (payload.paid_by_type or exp.paid_by_type).strip().upper()
    next_liable = (
        _validate_liability_party(db, user.tenant_id, payload.responsible_party)
        if payload.responsible_party is not None
        else exp.responsible_party
    )

    revs = db.scalars(
        select(TripExpenseRevision)
        .where(TripExpenseRevision.trip_expense_id == exp.id)
        .order_by(TripExpenseRevision.revision_no.desc())
    ).all()
    next_rev_no = (revs[0].revision_no + 1) if revs else 1

    rev = TripExpenseRevision(
        tenant_id=user.tenant_id,
        trip_expense_id=exp.id,
        revision_no=next_rev_no,
        revision_type=payload.revision_type,
        amount=q2(payload.amount),
        paid_by_type=next_paid_by,
        responsible_party=next_liable,
        notes=payload.notes,
        created_by=user.user_id,
    )
    db.add(rev)

    if exp.verification_status != "APPROVED":
        exp.category_id = next_category_id
        exp.paid_by_type = next_paid_by
        exp.responsible_party = next_liable
        exp.classification_type = _derive_classification(next_paid_by)
    if payload.receipt_url:
        exp.receipt_url = payload.receipt_url
    exp.last_modified_by = user.user_id

    record_audit_log(
        db,
        tenant_id=user.tenant_id,
        actor_user_id=user.user_id,
        actor_role=",".join(user.roles),
        action="REVISE",
        entity_type="TRIP_EXPENSE",
        entity_id=exp.id,
        old_values=old_values,
        new_values={
            "revision_no": rev.revision_no,
            "category_id": next_category_id,
            "paid_by_type": next_paid_by,
            "responsible_party": next_liable,
            "revised_amount": str(rev.amount),
        },
        reason=payload.notes,
    )
    db.commit()
    return {
        "expense_id": exp.id,
        "original_amount": float(exp.amount),
        "revision_no": rev.revision_no,
        "revision_type": rev.revision_type,
        "revised_amount": float(rev.amount),
        "category_id": exp.category_id,
        "paid_by_type": rev.paid_by_type,
        "responsible_party": rev.responsible_party,
    }


@router.post("/trips/{trip_id}/reconciliation", status_code=201)
def generate_trip_reconciliation(
    trip_id: str,
    payload: TripReconciliationCreate,
    user: CurrentUser = Depends(require_permission("trip.create_execute")),
    db: Session = Depends(get_db),
) -> dict:
    trip = db.get(Trip, trip_id)
    if not trip or trip.tenant_id != user.tenant_id:
        raise HTTPException(status_code=404, detail="Trip not found")

    if payload.loading_started_at:
        trip.loading_started_at = payload.loading_started_at
    if payload.loading_completed_at:
        trip.loading_completed_at = payload.loading_completed_at
    if payload.vehicle_released_loading_at:
        trip.vehicle_released_loading_at = payload.vehicle_released_loading_at
    if payload.reported_at_unloading_at:
        trip.reported_at_unloading_at = payload.reported_at_unloading_at
    if payload.unloading_completed_at:
        trip.unloading_completed_at = payload.unloading_completed_at
    if payload.vehicle_released_unloading_at:
        trip.vehicle_released_unloading_at = payload.vehicle_released_unloading_at
    if payload.final_odometer_km is not None:
        if trip.starting_km is not None and payload.final_odometer_km < trip.starting_km:
            raise HTTPException(status_code=422, detail="final_odometer_km cannot be less than starting_km")
        trip.ending_km = payload.final_odometer_km
        if trip.starting_km is not None:
            trip.total_km = q2(Decimal(trip.ending_km) - Decimal(trip.starting_km))
    if payload.actual_distance_km is not None:
        trip.total_km = q2(payload.actual_distance_km)

    exps = db.scalars(
        select(TripExpense).where(
            TripExpense.tenant_id == user.tenant_id,
            TripExpense.trip_id == trip.id,
            TripExpense.verification_status != "REJECTED",
        )
    ).all()
    exp_by_id = {e.id: e for e in exps}

    for ov in payload.expense_overrides:
        exp = exp_by_id.get(ov.expense_id)
        if not exp:
            raise HTTPException(status_code=404, detail=f"Expense {ov.expense_id} not found on trip")
        if exp.verification_status == "APPROVED":
            continue
        if ov.category_id is not None:
            cat = db.get(ExpenseCategory, ov.category_id)
            if not cat or cat.tenant_id != user.tenant_id or not cat.is_active:
                raise HTTPException(status_code=404, detail="Active expense category not found")
            exp.category_id = cat.id
        if ov.responsible_party is not None:
            exp.responsible_party = _validate_liability_party(db, user.tenant_id, ov.responsible_party)
        if ov.paid_by_type is not None and ov.paid_by_type.strip():
            exp.paid_by_type = ov.paid_by_type.strip().upper()
            exp.classification_type = _derive_classification(exp.paid_by_type)
        exp.last_modified_by = user.user_id

    cats = {c.id: c.category_name for c in db.scalars(select(ExpenseCategory).where(ExpenseCategory.tenant_id == user.tenant_id)).all()}

    est_total = Decimal("0.00")
    act_total = Decimal("0.00")
    vendor_payable = Decimal("0.00")
    company_payable = Decimal("0.00")
    emp_reimbursement = Decimal("0.00")
    lines: list[dict] = []

    for e in exps:
        revs = db.scalars(
            select(TripExpenseRevision)
            .where(TripExpenseRevision.trip_expense_id == e.id)
            .order_by(TripExpenseRevision.revision_no.asc())
        ).all()
        est_amt = Decimal(e.amount) if e.is_estimated else Decimal("0.00")
        if revs and revs[0].revision_type == "ESTIMATED":
            est_amt = Decimal(revs[0].amount)

        actual_revs = [r for r in revs if r.revision_type in ("ACTUAL", "CORRECTION")]
        if e.verification_status == "APPROVED":
            act_amt = Decimal(
                e.approved_amount
                if e.approved_amount is not None
                else (actual_revs[-1].amount if actual_revs else e.amount)
            )
        elif actual_revs:
            act_amt = Decimal(actual_revs[-1].amount)
        elif not e.is_estimated:
            act_amt = Decimal(e.approved_amount if e.approved_amount is not None else e.amount)
        else:
            act_amt = Decimal("0.00")

        paid_by = e.paid_by_type
        liable = e.responsible_party

        est_total += est_amt
        act_total += act_amt

        if liable in ("COMPANY", "NINJACART"):
            if paid_by == "VENDOR":
                vendor_payable += act_amt
            elif paid_by in ("EMPLOYEE", "DRIVER"):
                emp_reimbursement += act_amt
            elif paid_by in ("COMPANY", "NINJACART"):
                company_payable += act_amt

        lines.append(
            {
                "expense_id": e.id,
                "expense_code": e.expense_code,
                "category_id": e.category_id,
                "category_name": cats.get(e.category_id, ""),
                "description": e.description,
                "estimated": float(q2(est_amt)),
                "actual": float(q2(act_amt)),
                "difference": float(q2(act_amt - est_amt)),
                "paid_by": paid_by,
                "responsible_party": liable,
                "receipt_url": e.receipt_url,
                "verification_status": e.verification_status,
            }
        )

    diff_amt = q2(act_total - est_total)
    diff_pct = q2((diff_amt / est_total) * Decimal("100")) if est_total > Decimal("0.00") else Decimal("0.00")

    rec = TripReconciliation(
        tenant_id=user.tenant_id,
        reconciliation_code=next_code(db, TripReconciliation, user.tenant_id, "REC"),
        trip_id=trip.id,
        estimated_expense_total=q2(est_total),
        actual_expense_total=q2(act_total),
        difference_amt=diff_amt,
        difference_pct=diff_pct,
        vendor_payable_amt=q2(vendor_payable),
        company_payable_amt=q2(company_payable),
        employee_reimbursement_amt=q2(emp_reimbursement),
        final_odometer_km=trip.ending_km,
        actual_distance_km=trip.total_km,
        breakdown_json={"lines": lines},
        verification_status="PENDING",
        reconciled_by=user.user_id,
        notes=payload.notes,
    )
    db.add(rec)
    db.commit()
    return {
        "id": rec.id,
        "reconciliation_code": rec.reconciliation_code,
        "trip_id": trip.id,
        "estimated_expense_total": float(rec.estimated_expense_total),
        "actual_expense_total": float(rec.actual_expense_total),
        "difference_amt": float(rec.difference_amt),
        "difference_pct": float(rec.difference_pct),
        "vendor_payable_amt": float(rec.vendor_payable_amt),
        "company_payable_amt": float(rec.company_payable_amt),
        "employee_reimbursement_amt": float(rec.employee_reimbursement_amt),
        "actual_distance_km": float(rec.actual_distance_km) if rec.actual_distance_km is not None else None,
        "verification_status": rec.verification_status,
        "lines": lines,
    }


@router.get("/trips/{trip_id}/reconciliation")
def get_trip_reconciliation(
    trip_id: str,
    user: CurrentUser = Depends(require_permission("fleet.truck.view")),
    db: Session = Depends(get_db),
) -> list[dict]:
    recs = db.scalars(
        select(TripReconciliation)
        .where(TripReconciliation.tenant_id == user.tenant_id, TripReconciliation.trip_id == trip_id)
        .order_by(TripReconciliation.created_at.desc())
    ).all()
    return [
        {
            "id": r.id,
            "reconciliation_code": r.reconciliation_code,
            "estimated_expense_total": float(r.estimated_expense_total),
            "actual_expense_total": float(r.actual_expense_total),
            "difference_amt": float(r.difference_amt),
            "difference_pct": float(r.difference_pct),
            "vendor_payable_amt": float(r.vendor_payable_amt),
            "company_payable_amt": float(r.company_payable_amt),
            "employee_reimbursement_amt": float(r.employee_reimbursement_amt),
            "final_odometer_km": float(r.final_odometer_km) if r.final_odometer_km is not None else None,
            "actual_distance_km": float(r.actual_distance_km) if r.actual_distance_km is not None else None,
            "verification_status": r.verification_status,
            "lines": r.breakdown_json.get("lines", []),
            "created_at": r.created_at.isoformat(),
        }
        for r in recs
    ]


@router.post("/trips/{trip_id}/reconciliation/{rec_id}/verify")
def verify_trip_reconciliation(
    trip_id: str,
    rec_id: str,
    approved: bool = True,
    user: CurrentUser = Depends(require_permission("central_ops.checklist")),
    db: Session = Depends(get_db),
) -> dict:
    rec = db.get(TripReconciliation, rec_id)
    if not rec or rec.tenant_id != user.tenant_id or rec.trip_id != trip_id:
        raise HTTPException(status_code=404, detail="Reconciliation record not found")
    rec.verification_status = "VERIFIED" if approved else "DISPUTED"
    rec.verified_by = user.user_id
    rec.verified_at = datetime.now(timezone.utc)
    db.commit()
    return {"id": rec.id, "verification_status": rec.verification_status}
