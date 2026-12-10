from datetime import date, datetime, timezone
from decimal import Decimal
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.security import CurrentUser, require_permission
from app.db.session import get_db
from app.models.finance import Collection, FinancialObligation, Payment, PaymentMode, Reconciliation
from app.models.fleet import Customer, Driver, Vendor
from app.models.tenant import Employee
from app.models.trip import Trip
from app.services.calculation_engine import q2
from app.services.workflow_engine import (
    allocate_payment_to_obligations,
    close_trip_financially,
    evaluate_trip_closure_gates,
    next_code,
    post_vendor_ledger_entry,
    record_audit_log,
    reverse_payment,
)

router = APIRouter(tags=["Accounts & Reconciliation"])


class PaymentCreate(BaseModel):
    classification_type: str
    direction: str  # PAYABLE, RECEIVABLE, INTERNAL_ADJUSTMENT
    payer_type: str
    payer_id: str | None = None
    recipient_type: str
    recipient_id: str | None = None
    linked_trip_id: str | None = None
    linked_vendor_id: str | None = None
    linked_customer_id: str | None = None
    linked_employee_id: str | None = None
    linked_driver_id: str | None = None
    amount: Decimal = Field(gt=0)
    payment_date: date
    payment_mode_id: str
    utr_number: str | None = None
    bank_reference: str | None = None
    proof_url: str | None = None
    is_advance: bool = False
    remarks: str | None = None


class AllocationItem(BaseModel):
    obligation_id: str
    allocated_amount: Decimal = Field(gt=0)


class AllocateRequest(BaseModel):
    allocations: list[AllocationItem]


class ReverseRequest(BaseModel):
    reason: str


class CollectionExceptionRequest(BaseModel):
    reason: str


@router.get("/accounts/queues/{queue_type}")
def get_accounts_queue(
    queue_type: str,
    status: str | None = None,
    user: CurrentUser = Depends(require_permission("accounts.payment.create")),
    db: Session = Depends(get_db),
) -> list[dict]:
    if queue_type not in ("VENDOR_PAYABLE", "VENDOR_RECEIVABLE", "REIMBURSEMENT", "CUSTOMER_RECEIVABLE", "COMPANY_EXPENSE"):
        raise HTTPException(status_code=422, detail="Invalid queue_type")

    stmt = select(FinancialObligation).where(
        FinancialObligation.tenant_id == user.tenant_id,
        FinancialObligation.queue_type == queue_type,
    )
    if status:
        stmt = stmt.where(FinancialObligation.status == status)
    obls = db.scalars(stmt.order_by(FinancialObligation.created_at.desc())).all()
    if not obls:
        return []

    vendor_ids = list({o.vendor_id for o in obls if o.vendor_id})
    customer_ids = list({o.customer_id for o in obls if o.customer_id})
    employee_ids = list({o.employee_id for o in obls if o.employee_id})
    driver_ids = list({o.driver_id for o in obls if o.driver_id})
    trip_ids = list({o.trip_id for o in obls if o.trip_id})

    vendors = (
        {v.id: v.business_name for v in db.scalars(select(Vendor).where(Vendor.tenant_id == user.tenant_id, Vendor.id.in_(vendor_ids))).all()}
        if vendor_ids else {}
    )
    customers = (
        {c.id: c.legal_name for c in db.scalars(select(Customer).where(Customer.tenant_id == user.tenant_id, Customer.id.in_(customer_ids))).all()}
        if customer_ids else {}
    )
    employees = (
        {e.id: e.full_name for e in db.scalars(select(Employee).where(Employee.tenant_id == user.tenant_id, Employee.id.in_(employee_ids))).all()}
        if employee_ids else {}
    )
    drivers = (
        {d.id: d.full_name for d in db.scalars(select(Driver).where(Driver.tenant_id == user.tenant_id, Driver.id.in_(driver_ids))).all()}
        if driver_ids else {}
    )
    trips = (
        {t.id: t.trip_code for t in db.scalars(select(Trip).where(Trip.tenant_id == user.tenant_id, Trip.id.in_(trip_ids))).all()}
        if trip_ids else {}
    )

    def _party_name(o: FinancialObligation) -> str:
        if o.vendor_id and o.vendor_id in vendors:
            return vendors[o.vendor_id]
        if o.customer_id and o.customer_id in customers:
            return customers[o.customer_id]
        if o.employee_id and o.employee_id in employees:
            return employees[o.employee_id]
        if o.driver_id and o.driver_id in drivers:
            return drivers[o.driver_id]
        return o.party_type

    return [
        {
            "id": o.id,
            "obligation_code": o.obligation_code,
            "queue_type": o.queue_type,
            "obligation_type": o.obligation_type,
            "direction": o.direction,
            "party_type": o.party_type,
            "party_name": _party_name(o),
            "trip_id": o.trip_id,
            "trip_code": trips.get(o.trip_id) if o.trip_id else None,
            "amount_due": float(o.amount_due),
            "amount_settled": float(o.amount_settled),
            "outstanding_amount": float(o.outstanding_amount),
            "status": o.status,
            "created_at": o.created_at.isoformat(),
        }
        for o in obls
    ]


@router.get("/payments")
def list_payments(
    user: CurrentUser = Depends(require_permission("accounts.payment.create")),
    db: Session = Depends(get_db),
) -> list[dict]:
    rows = db.scalars(
        select(Payment).where(Payment.tenant_id == user.tenant_id).order_by(Payment.payment_date.desc(), Payment.created_at.desc())
    ).all()
    if not rows:
        return []
    mode_ids = list({p.payment_mode_id for p in rows if p.payment_mode_id})
    modes = (
        {m.id: m.mode_name for m in db.scalars(select(PaymentMode).where(PaymentMode.tenant_id == user.tenant_id, PaymentMode.id.in_(mode_ids))).all()}
        if mode_ids else {}
    )
    return [
        {
            "id": p.id,
            "payment_code": p.payment_code,
            "classification_type": p.classification_type,
            "direction": p.direction,
            "payer_type": p.payer_type,
            "recipient_type": p.recipient_type,
            "amount": float(p.amount),
            "allocated_amount": float(p.allocated_amount),
            "unallocated_amount": float(p.unallocated_amount),
            "payment_date": p.payment_date.isoformat(),
            "payment_mode": modes.get(p.payment_mode_id, ""),
            "utr_number": p.utr_number,
            "status": p.status,
            "is_advance": p.is_advance,
            "reversal_of_payment_id": p.reversal_of_payment_id,
            "processed_by": p.processed_by,
            "approved_by": p.approved_by,
        }
        for p in rows
    ]


@router.post("/payments", status_code=201)
def create_payment(
    payload: PaymentCreate,
    user: CurrentUser = Depends(require_permission("accounts.payment.create")),
    db: Session = Depends(get_db),
) -> dict:
    if not any([
        payload.linked_trip_id,
        payload.linked_vendor_id,
        payload.linked_customer_id,
        payload.linked_employee_id,
        payload.linked_driver_id,
    ]):
        raise HTTPException(status_code=422, detail="Golden Rule violation: Payment must reference a trip, vendor, customer, employee, or driver.")

    amt = q2(payload.amount)
    pay = Payment(
        tenant_id=user.tenant_id,
        payment_code=next_code(db, Payment, user.tenant_id, "PAY"),
        classification_type=payload.classification_type,
        direction=payload.direction,
        payer_type=payload.payer_type,
        payer_id=payload.payer_id,
        recipient_type=payload.recipient_type,
        recipient_id=payload.recipient_id,
        linked_trip_id=payload.linked_trip_id,
        linked_vendor_id=payload.linked_vendor_id,
        linked_customer_id=payload.linked_customer_id,
        linked_employee_id=payload.linked_employee_id,
        linked_driver_id=payload.linked_driver_id,
        amount=amt,
        allocated_amount=Decimal("0.00"),
        unallocated_amount=amt,
        payment_date=payload.payment_date,
        payment_mode_id=payload.payment_mode_id,
        utr_number=payload.utr_number,
        bank_reference=payload.bank_reference,
        proof_url=payload.proof_url,
        is_advance=payload.is_advance,
        remarks=payload.remarks,
        status="PENDING_APPROVAL",
        processed_by=user.user_id,
    )
    db.add(pay)
    db.flush()

    # If advance to vendor is immediately posted/approved later, ledger gets updated on approval/allocation
    record_audit_log(
        db,
        tenant_id=user.tenant_id,
        actor_user_id=user.user_id,
        actor_role=",".join(user.roles),
        action="CREATE",
        entity_type="PAYMENT",
        entity_id=pay.id,
        new_values={"payment_code": pay.payment_code, "amount": str(pay.amount), "is_advance": pay.is_advance},
    )
    db.commit()
    return {"id": pay.id, "payment_code": pay.payment_code, "status": pay.status}


@router.post("/payments/{payment_id}/approve")
def approve_payment(
    payment_id: str,
    user: CurrentUser = Depends(require_permission("accounts.payment.approve")),
    db: Session = Depends(get_db),
) -> dict:
    pay = db.get(Payment, payment_id)
    if not pay or pay.tenant_id != user.tenant_id:
        raise HTTPException(status_code=404, detail="Payment not found")
    if pay.processed_by == user.user_id and not user.is_admin:
        raise HTTPException(status_code=403, detail="Maker-checker violation: payment creator cannot approve their own payment")
    if pay.status != "PENDING_APPROVAL":
        raise HTTPException(status_code=422, detail=f"Payment in status {pay.status} cannot be approved")

    pay.status = "POSTED"
    pay.approved_by = user.user_id
    pay.reconciled_by = user.user_id
    pay.reconciled_at = datetime.now(timezone.utc)

    # Advance to vendor immediately records ADVANCE_ISSUED in vendor ledger (NOT an expense!)
    if pay.is_advance and pay.linked_vendor_id:
        post_vendor_ledger_entry(
            db,
            tenant_id=user.tenant_id,
            vendor_id=pay.linked_vendor_id,
            entry_date=pay.payment_date,
            entry_type="ADVANCE_ISSUED",
            reference_type="PAYMENT",
            reference_id=pay.id,
            trip_id=pay.linked_trip_id,
            debit_amount=Decimal(pay.amount),
            description=f"Advance issued ({pay.payment_code}, UTR: {pay.utr_number or 'N/A'})",
            created_by=user.user_id,
        )

    db.commit()
    return {"id": pay.id, "status": pay.status}


@router.post("/payments/{payment_id}/allocations", status_code=201)
def allocate_payment(
    payment_id: str,
    payload: AllocateRequest,
    user: CurrentUser = Depends(require_permission("accounts.payment.create")),
    db: Session = Depends(get_db),
) -> dict:
    pay = db.get(Payment, payment_id)
    if not pay or pay.tenant_id != user.tenant_id:
        raise HTTPException(status_code=404, detail="Payment not found")

    try:
        allocs = allocate_payment_to_obligations(
            db,
            payment=pay,
            allocations=[(a.obligation_id, a.allocated_amount) for a in payload.allocations],
            allocated_by=user.user_id,
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    for a in allocs:
        obl = db.get(FinancialObligation, a.obligation_id)
        if obl:
            db.add(
                Reconciliation(
                    tenant_id=user.tenant_id,
                    queue_type=obl.queue_type,
                    obligation_id=obl.id,
                    payment_id=pay.id,
                    statement_ref=pay.utr_number,
                    reconciled_amount=a.allocated_amount,
                    status="MATCHED" if Decimal(obl.outstanding_amount) == Decimal("0.00") else "PARTIAL",
                    reconciled_by=user.user_id,
                )
            )
    db.commit()
    return {
        "payment_id": pay.id,
        "status": pay.status,
        "allocated_amount": float(pay.allocated_amount),
        "unallocated_amount": float(pay.unallocated_amount),
    }


@router.post("/payments/{payment_id}/reverse")
def reverse_payment_endpoint(
    payment_id: str,
    payload: ReverseRequest,
    user: CurrentUser = Depends(require_permission("accounts.payment.reverse")),
    db: Session = Depends(get_db),
) -> dict:
    pay = db.get(Payment, payment_id)
    if not pay or pay.tenant_id != user.tenant_id:
        raise HTTPException(status_code=404, detail="Payment not found")
    try:
        counter = reverse_payment(db, original_payment=pay, reason=payload.reason, reversed_by=user.user_id)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    db.commit()
    return {"original_status": pay.status, "counter_payment_id": counter.id, "counter_payment_code": counter.payment_code}


@router.get("/collections")
def list_collections(
    user: CurrentUser = Depends(require_permission("accounts.collection.update")),
    db: Session = Depends(get_db),
) -> list[dict]:
    cols = db.scalars(select(Collection).where(Collection.tenant_id == user.tenant_id)).all()
    if not cols:
        return []
    trip_ids = list({c.trip_id for c in cols if c.trip_id})
    customer_ids = list({c.customer_id for c in cols if c.customer_id})
    trips = (
        {t.id: t.trip_code for t in db.scalars(select(Trip).where(Trip.tenant_id == user.tenant_id, Trip.id.in_(trip_ids))).all()}
        if trip_ids else {}
    )
    customers = (
        {c.id: c.legal_name for c in db.scalars(select(Customer).where(Customer.tenant_id == user.tenant_id, Customer.id.in_(customer_ids))).all()}
        if customer_ids else {}
    )
    return [
        {
            "id": c.id,
            "collection_code": c.collection_code,
            "trip_id": c.trip_id,
            "trip_code": trips.get(c.trip_id, ""),
            "customer_name": customers.get(c.customer_id, ""),
            "obligation_id": c.obligation_id,
            "expected_amount": float(c.expected_amount),
            "collected_amount": float(c.collected_amount),
            "credit_note_amount": float(c.credit_note_amount),
            "outstanding_amount": float(c.outstanding_amount),
            "status": c.status,
            "exception_approved": c.exception_approved_by is not None,
        }
        for c in cols
    ]


@router.post("/collections/{collection_id}/exception")
def approve_collection_exception(
    collection_id: str,
    payload: CollectionExceptionRequest,
    user: CurrentUser = Depends(require_permission("accounts.payment.approve")),
    db: Session = Depends(get_db),
) -> dict:
    col = db.get(Collection, collection_id)
    if not col or col.tenant_id != user.tenant_id:
        raise HTTPException(status_code=404, detail="Collection not found")
    col.exception_approved_by = user.user_id
    col.exception_reason = payload.reason
    if col.obligation_id:
        obl = db.get(FinancialObligation, col.obligation_id)
        if obl:
            obl.status = "EXCEPTION_APPROVED"
            obl.exception_reason = payload.reason
            obl.exception_approved_by = user.user_id
    db.commit()
    return {"id": col.id, "exception_approved": True}


@router.get("/trips/{trip_id}/closure-eligibility")
def check_trip_closure(
    trip_id: str,
    user: CurrentUser = Depends(require_permission("accounts.payment.create")),
    db: Session = Depends(get_db),
) -> dict:
    trip = db.get(Trip, trip_id)
    if not trip or trip.tenant_id != user.tenant_id:
        raise HTTPException(status_code=404, detail="Trip not found")
    return evaluate_trip_closure_gates(db, trip=trip)


@router.post("/trips/{trip_id}/financial-close")
def financially_close_trip(
    trip_id: str,
    user: CurrentUser = Depends(require_permission("trip.financial_close")),
    db: Session = Depends(get_db),
) -> dict:
    trip = db.get(Trip, trip_id)
    if not trip or trip.tenant_id != user.tenant_id:
        raise HTTPException(status_code=404, detail="Trip not found")
    try:
        close_trip_financially(db, trip=trip, closed_by=user.user_id)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    db.commit()
    return {"trip_id": trip.id, "trip_code": trip.trip_code, "financial_status": trip.financial_status}
