from datetime import date, datetime, timezone
from decimal import Decimal
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.security import CurrentUser, require_permission
from app.db.session import get_db
from app.models.finance import Collection, FinancialObligation, Payment, PaymentAllocation, PaymentMode, Reconciliation
from app.models.fleet import Customer, Driver, Vendor
from app.models.tenant import Employee
from app.models.trip import Trip
from app.services.calculation_engine import q2
from app.services.commercial_accounting import create_obligation_adjustment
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


class ObligationAdjustmentRequest(BaseModel):
    adjustment_type: str  # ADDITIONAL_CHARGE, CREDIT_OR_WAIVER
    amount: Decimal = Field(gt=0)
    reason: str


class CollectionExceptionRequest(BaseModel):
    reason: str


@router.get("/accounts/queues/{queue_type}")
def get_accounts_queue(
    queue_type: str,
    status: str | None = None,
    vendor_id: str | None = None,
    user: CurrentUser = Depends(require_permission("accounts.payment.create")),
    db: Session = Depends(get_db),
) -> list[dict]:
    if queue_type not in (
        "VENDOR_PAYABLE",
        "VENDOR_RECEIVABLE",
        "REIMBURSEMENT",
        "CUSTOMER_RECEIVABLE",
        "COMPANY_EXPENSE",
        "OTHER_RECEIVABLE",
    ):
        raise HTTPException(status_code=422, detail="Invalid queue_type")

    stmt = select(FinancialObligation).where(
        FinancialObligation.tenant_id == user.tenant_id,
        FinancialObligation.queue_type == queue_type,
        FinancialObligation.status != "REVERSED",
    )
    if status:
        stmt = stmt.where(FinancialObligation.status == status)
    if vendor_id:
        stmt = stmt.where(FinancialObligation.vendor_id == vendor_id)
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

    today = date.today()
    out = []
    for o in obls:
        ref_date = o.due_date or o.created_at.date()
        age_days = max(0, (today - ref_date).days) if float(o.outstanding_amount) > 0 else 0
        out.append(
            {
                "id": o.id,
                "obligation_code": o.obligation_code,
                "queue_type": o.queue_type,
                "obligation_type": o.obligation_type,
                "direction": o.direction,
                "party_type": o.party_type,
                "party_name": _party_name(o),
                "vendor_id": o.vendor_id,
                "trip_id": o.trip_id,
                "trip_code": trips.get(o.trip_id) if o.trip_id else None,
                "amount_due": float(o.amount_due),
                "amount_settled": float(o.amount_settled),
                "outstanding_amount": float(o.outstanding_amount),
                "due_date": o.due_date.isoformat() if o.due_date else None,
                "ageing_days": age_days,
                "status": o.status,
                "verification_status": o.verification_status,
                "adjusted_from_obligation_id": o.adjusted_from_obligation_id,
                "created_at": o.created_at.isoformat(),
            }
        )
    return out


@router.get("/accounts/vendor-gross-summary")
def vendor_gross_summary(
    user: CurrentUser = Depends(require_permission("accounts.payment.create")),
    db: Session = Depends(get_db),
) -> list[dict]:
    """Return gross receivables and gross payables per vendor separately without silent netting."""
    vendors = db.scalars(select(Vendor).where(Vendor.tenant_id == user.tenant_id).order_by(Vendor.business_name)).all()
    if not vendors:
        return []
    obls = db.scalars(
        select(FinancialObligation).where(
            FinancialObligation.tenant_id == user.tenant_id,
            FinancialObligation.vendor_id.is_not(None),
            FinancialObligation.status != "REVERSED",
        )
    ).all()
    pays = db.scalars(
        select(Payment).where(
            Payment.tenant_id == user.tenant_id,
            Payment.linked_vendor_id.is_not(None),
            Payment.status.notin_(["REVERSED", "CANCELLED", "DRAFT"]),
        )
    ).all()

    out = []
    for v in vendors:
        v_obls = [o for o in obls if o.vendor_id == v.id]
        v_pays = [p for p in pays if p.linked_vendor_id == v.id]
        recv_out = q2(sum((Decimal(o.outstanding_amount) for o in v_obls if o.direction == "RECEIVABLE"), Decimal("0.00")))
        pay_out = q2(sum((Decimal(o.outstanding_amount) for o in v_obls if o.direction == "PAYABLE"), Decimal("0.00")))
        recv_adv = q2(sum((Decimal(p.unallocated_amount) for p in v_pays if p.direction == "RECEIVABLE"), Decimal("0.00")))
        pay_adv = q2(sum((Decimal(p.unallocated_amount) for p in v_pays if p.direction == "PAYABLE"), Decimal("0.00")))
        out.append(
            {
                "vendor_id": v.id,
                "vendor_code": v.vendor_code,
                "business_name": v.business_name,
                "gross_receivable_outstanding": float(recv_out),
                "gross_payable_outstanding": float(pay_out),
                "unallocated_receivable_advances": float(recv_adv),
                "unallocated_payable_advances": float(pay_adv),
            }
        )
    return out


@router.get("/payments")
def list_payments(
    vendor_id: str | None = None,
    direction: str | None = None,
    user: CurrentUser = Depends(require_permission("accounts.payment.create")),
    db: Session = Depends(get_db),
) -> list[dict]:
    stmt = select(Payment).where(Payment.tenant_id == user.tenant_id)
    if vendor_id:
        stmt = stmt.where(Payment.linked_vendor_id == vendor_id)
    if direction:
        stmt = stmt.where(Payment.direction == direction)
    rows = db.scalars(stmt.order_by(Payment.payment_date.desc(), Payment.created_at.desc())).all()
    if not rows:
        return []
    mode_ids = list({p.payment_mode_id for p in rows if p.payment_mode_id})
    modes = (
        {m.id: m.mode_name for m in db.scalars(select(PaymentMode).where(PaymentMode.tenant_id == user.tenant_id, PaymentMode.id.in_(mode_ids))).all()}
        if mode_ids else {}
    )
    pay_ids = [p.id for p in rows]
    allocs = db.scalars(select(PaymentAllocation).where(PaymentAllocation.payment_id.in_(pay_ids))).all()
    obl_ids = list({a.obligation_id for a in allocs})
    obls = (
        {o.id: o for o in db.scalars(select(FinancialObligation).where(FinancialObligation.id.in_(obl_ids))).all()}
        if obl_ids else {}
    )
    allocs_by_pay: dict[str, list[dict]] = {}
    for a in allocs:
        obl = obls.get(a.obligation_id)
        allocs_by_pay.setdefault(a.payment_id, []).append(
            {
                "id": a.id,
                "obligation_id": a.obligation_id,
                "obligation_code": obl.obligation_code if obl else None,
                "trip_id": obl.trip_id if obl else None,
                "allocated_amount": float(a.allocated_amount),
                "is_reversed": a.is_reversed,
            }
        )
    return [
        {
            "id": p.id,
            "payment_code": p.payment_code,
            "classification_type": p.classification_type,
            "direction": p.direction,
            "payer_type": p.payer_type,
            "recipient_type": p.recipient_type,
            "linked_vendor_id": p.linked_vendor_id,
            "linked_trip_id": p.linked_trip_id,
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
            "allocations": allocs_by_pay.get(p.id, []),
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

    linked_vendor_id = payload.linked_vendor_id
    if not linked_vendor_id and payload.linked_trip_id and ("VENDOR" in (payload.payer_type, payload.recipient_type)):
        tr = db.get(Trip, payload.linked_trip_id)
        if tr and tr.tenant_id == user.tenant_id:
            linked_vendor_id = tr.vendor_id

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
        linked_vendor_id=linked_vendor_id,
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

    record_audit_log(
        db,
        tenant_id=user.tenant_id,
        actor_user_id=user.user_id,
        actor_role=",".join(user.roles),
        action="CREATE",
        entity_type="PAYMENT",
        entity_id=pay.id,
        new_values={
            "payment_code": pay.payment_code,
            "direction": pay.direction,
            "amount": str(pay.amount),
            "is_advance": pay.is_advance,
            "linked_vendor_id": pay.linked_vendor_id,
        },
    )
    db.commit()
    return {"id": pay.id, "payment_code": pay.payment_code, "status": pay.status, "direction": pay.direction}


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

    if pay.is_advance and pay.linked_vendor_id:
        if pay.direction == "PAYABLE":
            post_vendor_ledger_entry(
                db,
                tenant_id=user.tenant_id,
                vendor_id=pay.linked_vendor_id,
                entry_date=pay.payment_date,
                entry_type="ADVANCE_ISSUED",
                ledger_bucket="PAYABLE",
                reference_type="PAYMENT",
                reference_id=pay.id,
                trip_id=pay.linked_trip_id,
                debit_amount=Decimal(pay.amount),
                description=f"Advance issued ({pay.payment_code}, UTR: {pay.utr_number or 'N/A'})",
                created_by=user.user_id,
            )
        elif pay.direction == "RECEIVABLE":
            post_vendor_ledger_entry(
                db,
                tenant_id=user.tenant_id,
                vendor_id=pay.linked_vendor_id,
                entry_date=pay.payment_date,
                entry_type="ADVANCE_RECEIVED",
                ledger_bucket="RECEIVABLE",
                reference_type="PAYMENT",
                reference_id=pay.id,
                trip_id=pay.linked_trip_id,
                credit_amount=Decimal(pay.amount),
                description=f"Unallocated advance received from vendor ({pay.payment_code}, UTR: {pay.utr_number or 'N/A'})",
                created_by=user.user_id,
            )

    record_audit_log(
        db,
        tenant_id=user.tenant_id,
        actor_user_id=user.user_id,
        actor_role=",".join(user.roles),
        action="APPROVE",
        entity_type="PAYMENT",
        entity_id=pay.id,
        new_values={"status": "POSTED", "payment_code": pay.payment_code},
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


@router.post("/obligations/{obligation_id}/adjustments", status_code=201)
def adjust_obligation(
    obligation_id: str,
    payload: ObligationAdjustmentRequest,
    user: CurrentUser = Depends(require_permission("accounts.payment.approve")),
    db: Session = Depends(get_db),
) -> dict:
    obl = db.get(FinancialObligation, obligation_id)
    if not obl or obl.tenant_id != user.tenant_id:
        raise HTTPException(status_code=404, detail="Obligation not found")
    try:
        adj = create_obligation_adjustment(
            db,
            obligation=obl,
            adjustment_type=payload.adjustment_type,
            amount=payload.amount,
            reason=payload.reason,
            actor_user_id=user.user_id,
            actor_roles=",".join(user.roles),
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    db.commit()
    return {
        "adjustment_id": adj.id,
        "adjustment_code": adj.obligation_code,
        "target_obligation_id": obl.id,
        "target_outstanding_amount": float(obl.outstanding_amount),
        "target_status": obl.status,
    }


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
