from datetime import datetime, timezone
from decimal import Decimal
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.v1.expenses import _derive_classification, _validate_liability_party
from app.core.security import CurrentUser, require_permission
from app.db.session import get_db
from app.models.finance import ExpenseCategory, TripExpense, TripExpenseRevision
from app.models.fleet import Truck, Vendor
from app.models.ops import VerificationChecklist, VerificationItem
from app.models.trip import Trip
from app.services.calculation_engine import q2
from app.services.commercial_accounting import materialize_trip_commercial_obligations
from app.services.workflow_engine import (
    ensure_central_ops_checklist,
    materialize_expense_obligations,
    record_audit_log,
)

router = APIRouter(tags=["Central Ops"])


class ChecklistItemUpdate(BaseModel):
    status: str  # PENDING, PASSED, FAILED, NOT_APPLICABLE
    notes: str | None = None


class ExpenseVerifyRequest(BaseModel):
    decision: str  # APPROVED, REJECTED, CORRECTION_REQUIRED, ESCALATED
    approved_amount: Decimal | None = Field(default=None, ge=0)
    category_id: str | None = None
    responsible_party: str | None = None
    paid_by_type: str | None = None
    remarks: str | None = None


class FinalizeVerificationRequest(BaseModel):
    outcome: str  # APPROVED, PARTIALLY_APPROVED, REJECTED, CORRECTION_REQUIRED, ESCALATED
    remarks: str | None = None


@router.get("/central-ops/queue")
def central_ops_queue(
    user: CurrentUser = Depends(require_permission("central_ops.checklist")),
    db: Session = Depends(get_db),
) -> list[dict]:
    trips = db.scalars(
        select(Trip)
        .where(
            Trip.tenant_id == user.tenant_id,
            Trip.verification_status.in_(
                ["PENDING_CENTRAL_OPS", "IN_REVIEW", "PARTIALLY_APPROVED", "CORRECTION_REQUIRED", "ESCALATED"]
            ),
        )
        .order_by(Trip.submitted_at.asc().nulls_last(), Trip.booking_date.asc())
    ).all()
    if not trips:
        return []
    trucks = {t.id: t for t in db.scalars(select(Truck).where(Truck.tenant_id == user.tenant_id)).all()}
    vendors = {v.id: v for v in db.scalars(select(Vendor).where(Vendor.tenant_id == user.tenant_id)).all()}

    out = []
    for tr in trips:
        exps = db.scalars(select(TripExpense).where(TripExpense.trip_id == tr.id)).all()
        checklist = db.scalar(select(VerificationChecklist).where(VerificationChecklist.trip_id == tr.id))
        out.append({
            "trip_id": tr.id,
            "trip_code": tr.trip_code,
            "booking_date": tr.booking_date.isoformat(),
            "vehicle_number": trucks[tr.truck_id].vehicle_number if tr.truck_id in trucks else "",
            "vendor_name": vendors[tr.vendor_id].business_name if tr.vendor_id in vendors else "",
            "origin_location": tr.origin_location,
            "destination_location": tr.destination_location,
            "verification_status": tr.verification_status,
            "pod_received": tr.pod_received,
            "pod_verified": tr.pod_verified,
            "expense_count": len(exps),
            "pending_expense_count": sum(1 for e in exps if e.verification_status == "PENDING"),
            "approved_expense_count": sum(1 for e in exps if e.verification_status == "APPROVED"),
            "completed_checks": checklist.completed_checks if checklist else 0,
            "total_checks": checklist.total_checks if checklist else 11,
        })
    return out


@router.get("/central-ops/trips/{trip_id}/checklist")
def get_trip_checklist(
    trip_id: str,
    user: CurrentUser = Depends(require_permission("central_ops.checklist")),
    db: Session = Depends(get_db),
) -> dict:
    trip = db.get(Trip, trip_id)
    if not trip or trip.tenant_id != user.tenant_id:
        raise HTTPException(status_code=404, detail="Trip not found")

    checklist = ensure_central_ops_checklist(db, tenant_id=user.tenant_id, trip=trip, verifier_id=user.user_id)
    db.commit()
    items = db.scalars(select(VerificationItem).where(VerificationItem.checklist_id == checklist.id)).all()
    expenses = db.scalars(select(TripExpense).where(TripExpense.trip_id == trip.id)).all()
    cat_ids = list({e.category_id for e in expenses})
    cats = (
        {c.id: c.category_name for c in db.scalars(select(ExpenseCategory).where(ExpenseCategory.tenant_id == user.tenant_id, ExpenseCategory.id.in_(cat_ids))).all()}
        if cat_ids else {}
    )

    return {
        "checklist_id": checklist.id,
        "trip_id": trip.id,
        "trip_code": trip.trip_code,
        "overall_outcome": checklist.overall_outcome,
        "completed_checks": checklist.completed_checks,
        "total_checks": checklist.total_checks,
        "items": [
            {
                "id": it.id,
                "check_code": it.check_code,
                "check_label": it.check_label,
                "status": it.status,
                "notes": it.notes,
            }
            for it in items
        ],
        "expenses": [
            {
                "id": e.id,
                "expense_code": e.expense_code,
                "category_id": e.category_id,
                "category_name": cats.get(e.category_id, ""),
                "description": e.description,
                "amount": float(e.amount),
                "approved_amount": float(e.approved_amount) if e.approved_amount is not None else None,
                "paid_by_type": e.paid_by_type,
                "paid_to": e.paid_to,
                "responsible_party": e.responsible_party,
                "receipt_url": e.receipt_url,
                "verification_status": e.verification_status,
                "verification_remarks": e.verification_remarks,
            }
            for e in expenses
        ],
    }


@router.put("/central-ops/trips/{trip_id}/checklist/{check_code}")
def update_checklist_item(
    trip_id: str,
    check_code: str,
    payload: ChecklistItemUpdate,
    user: CurrentUser = Depends(require_permission("central_ops.checklist")),
    db: Session = Depends(get_db),
) -> dict:
    trip = db.get(Trip, trip_id)
    if not trip or trip.tenant_id != user.tenant_id:
        raise HTTPException(status_code=404, detail="Trip not found")

    checklist = ensure_central_ops_checklist(db, tenant_id=user.tenant_id, trip=trip, verifier_id=user.user_id)
    item = db.scalar(
        select(VerificationItem).where(
            VerificationItem.checklist_id == checklist.id,
            VerificationItem.check_code == check_code,
        )
    )
    if not item:
        raise HTTPException(status_code=404, detail="Checklist item not found")

    item.status = payload.status
    item.notes = payload.notes
    item.checked_by = user.user_id
    item.checked_at = datetime.now(timezone.utc)

    all_items = db.scalars(select(VerificationItem).where(VerificationItem.checklist_id == checklist.id)).all()
    checklist.completed_checks = sum(1 for i in all_items if i.status in ("PASSED", "NOT_APPLICABLE"))
    if trip.verification_status == "PENDING_CENTRAL_OPS":
        trip.verification_status = "IN_REVIEW"

    db.commit()
    return {"check_code": item.check_code, "status": item.status, "completed_checks": checklist.completed_checks}


@router.post("/central-ops/expenses/{expense_id}/verify")
def verify_expense_line(
    expense_id: str,
    payload: ExpenseVerifyRequest,
    user: CurrentUser = Depends(require_permission("expense.verify_line")),
    db: Session = Depends(get_db),
) -> dict:
    exp = db.get(TripExpense, expense_id)
    if not exp or exp.tenant_id != user.tenant_id:
        raise HTTPException(status_code=404, detail="Expense not found")

    latest_rev = db.scalar(
        select(TripExpenseRevision)
        .where(TripExpenseRevision.trip_expense_id == exp.id)
        .order_by(TripExpenseRevision.revision_no.desc())
        .limit(1)
    )
    effective_submitted_amt = Decimal(latest_rev.amount) if latest_rev else Decimal(exp.amount)

    old_values = {
        "verification_status": exp.verification_status,
        "category_id": exp.category_id,
        "responsible_party": exp.responsible_party,
        "paid_by_type": exp.paid_by_type,
    }

    if payload.category_id is not None:
        cat = db.get(ExpenseCategory, payload.category_id)
        if not cat or cat.tenant_id != user.tenant_id or not cat.is_active:
            raise HTTPException(status_code=404, detail="Active expense category not found")
        exp.category_id = cat.id
    if payload.responsible_party is not None:
        exp.responsible_party = _validate_liability_party(db, user.tenant_id, payload.responsible_party)
    if payload.paid_by_type is not None and payload.paid_by_type.strip():
        exp.paid_by_type = payload.paid_by_type.strip().upper()
        exp.classification_type = _derive_classification(exp.paid_by_type)
        if exp.paid_by_type in ("DRIVER", "EMPLOYEE") and exp.responsible_party != exp.paid_by_type:
            exp.reimbursement_beneficiary_type = exp.reimbursement_beneficiary_type or exp.paid_by_type
            exp.reimbursement_beneficiary_id = exp.reimbursement_beneficiary_id or exp.paid_by_id or exp.submitted_by

    now = datetime.now(timezone.utc)
    exp.verification_status = payload.decision
    exp.verification_remarks = payload.remarks
    exp.verified_by = user.user_id
    exp.verified_at = now
    exp.last_modified_by = user.user_id

    obligation = None
    if payload.decision == "APPROVED":
        amt = q2(payload.approved_amount if payload.approved_amount is not None else effective_submitted_amt)
        if amt > effective_submitted_amt:
            raise HTTPException(status_code=422, detail="approved_amount cannot exceed submitted amount")
        exp.approved_amount = amt
        obligation = materialize_expense_obligations(db, expense=exp, verifier_user_id=user.user_id)
    elif payload.decision == "REJECTED":
        exp.approved_amount = Decimal("0.00")
        exp.settlement_status = "NOT_APPLICABLE"
    else:
        exp.settlement_status = "PENDING_VERIFICATION"

    if exp.trip_id:
        trip = db.get(Trip, exp.trip_id)
        if trip:
            trip_exps = db.scalars(select(TripExpense).where(TripExpense.trip_id == trip.id)).all()
            statuses = {e.verification_status for e in trip_exps}
            if statuses == {"APPROVED"}:
                trip.verification_status = "APPROVED"
            elif "APPROVED" in statuses and len(statuses) > 1:
                trip.verification_status = "PARTIALLY_APPROVED"

    record_audit_log(
        db,
        tenant_id=user.tenant_id,
        actor_user_id=user.user_id,
        actor_role=",".join(user.roles),
        action="VERIFY_LINE",
        entity_type="TRIP_EXPENSE",
        entity_id=exp.id,
        old_values=old_values,
        new_values={
            "verification_status": exp.verification_status,
            "approved_amount": str(exp.approved_amount),
            "category_id": exp.category_id,
            "responsible_party": exp.responsible_party,
            "paid_by_type": exp.paid_by_type,
        },
        reason=payload.remarks,
    )
    db.commit()
    return {
        "expense_id": exp.id,
        "verification_status": exp.verification_status,
        "approved_amount": float(exp.approved_amount) if exp.approved_amount is not None else None,
        "category_id": exp.category_id,
        "responsible_party": exp.responsible_party,
        "paid_by_type": exp.paid_by_type,
        "obligation_code": obligation.obligation_code if obligation else None,
    }


@router.post("/central-ops/trips/{trip_id}/finalize-verification")
def finalize_trip_verification(
    trip_id: str,
    payload: FinalizeVerificationRequest,
    user: CurrentUser = Depends(require_permission("central_ops.checklist")),
    db: Session = Depends(get_db),
) -> dict:
    trip = db.get(Trip, trip_id)
    if not trip or trip.tenant_id != user.tenant_id:
        raise HTTPException(status_code=404, detail="Trip not found")

    checklist = ensure_central_ops_checklist(db, tenant_id=user.tenant_id, trip=trip, verifier_id=user.user_id)
    if payload.outcome == "APPROVED" and checklist.completed_checks < checklist.total_checks:
        raise HTTPException(
            status_code=422,
            detail=f"All {checklist.total_checks} checklist items must pass before full APPROVAL ({checklist.completed_checks} completed).",
        )

    trip.verification_status = payload.outcome
    trip.central_ops_verified_at = datetime.now(timezone.utc)
    checklist.overall_outcome = payload.outcome
    checklist.remarks = payload.remarks
    checklist.verified_at = datetime.now(timezone.utc)

    created_comm = []
    if payload.outcome in ("APPROVED", "PARTIALLY_APPROVED"):
        created_comm = materialize_trip_commercial_obligations(db, trip=trip, actor_user_id=user.user_id)

    db.commit()
    return {
        "trip_id": trip.id,
        "verification_status": trip.verification_status,
        "commercial_obligations_created": [o.obligation_code for o in created_comm],
    }
