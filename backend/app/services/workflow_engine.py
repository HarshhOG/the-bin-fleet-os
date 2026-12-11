from datetime import date, datetime, timezone
from decimal import Decimal
import hashlib
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models.finance import (
    Collection,
    EmployeeReimbursement,
    FinancialObligation,
    Payment,
    PaymentAllocation,
    TripExpense,
    VendorLedger,
)
from app.models.fleet import Vendor
from app.models.ops import (
    AuditLog,
    OperationalException,
    VerificationChecklist,
    VerificationItem,
)
from app.models.trip import Trip, TripDocument
from app.services.calculation_engine import q2

ELEVEN_POINT_CHECKS = [
    ("TRUCK_VENDOR_VERIFIED", "Truck and vendor details verified"),
    ("LOADING_UNLOADING_VERIFIED", "Loading and unloading details verified"),
    ("ODOMETER_KM_VERIFIED", "Starting and ending KM verified"),
    ("RENTAL_CALC_VERIFIED", "Rental calculation verified"),
    ("EXPENSE_LINES_REVIEWED", "All expense line items reviewed"),
    ("PAYER_LIABILITY_CHECKED", "Payer and responsible party checked"),
    ("BILLS_UPLOADED", "Supporting bills uploaded"),
    ("POD_VALIDATED", "POD received and validated"),
    ("COLLECTION_UPDATED", "Collection details updated"),
    ("DUPLICATES_CHECKED", "Duplicate expenses checked"),
    ("RESPONSIBILITIES_ASSIGNED", "Trip responsibilities assigned"),
]

RECEIVABLE_LEDGER_ENTRY_TYPES = frozenset(
    {
        "DEBIT_NOTE",
        "VEHICLE_RENTAL",
        "PROFIT_SHARE",
        "OTHER_VENDOR_CHARGE",
        "RECEIPT_RECEIVED",
        "ADVANCE_RECEIVED",
        "VENDOR_RECOVERY",
        "RECEIVABLE_ADJUSTMENT",
    }
)


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def record_audit_log(
    db: Session,
    *,
    tenant_id: str,
    actor_user_id: str | None,
    actor_role: str | None,
    action: str,
    entity_type: str,
    entity_id: str,
    old_values: dict | None = None,
    new_values: dict | None = None,
    reason: str | None = None,
    approved_by: str | None = None,
) -> AuditLog:
    entry = AuditLog(
        tenant_id=tenant_id,
        actor_user_id=actor_user_id,
        actor_role=actor_role,
        action=action,
        entity_type=entity_type,
        entity_id=entity_id,
        old_values=old_values,
        new_values=new_values,
        reason=reason,
        approved_by=approved_by,
    )
    db.add(entry)
    return entry


def next_code(db: Session, model_cls, tenant_id: str, prefix: str) -> str:  # type: ignore[no-untyped-def]
    count = db.scalar(select(func.count()).select_from(model_cls).where(model_cls.tenant_id == tenant_id)) or 0
    year = date.today().year
    return f"{prefix}-{year}-{count + 1:05d}"


def compute_expense_duplicate_hash(
    *,
    tenant_id: str,
    trip_id: str | None,
    truck_id: str | None,
    category_id: str,
    expense_date: date,
    amount: Decimal,
) -> str:
    raw = f"{tenant_id}|{trip_id or ''}|{truck_id or ''}|{category_id}|{expense_date.isoformat()}|{q2(amount)}"
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def post_vendor_ledger_entry(
    db: Session,
    *,
    tenant_id: str,
    vendor_id: str,
    entry_date: date,
    entry_type: str,
    reference_type: str,
    reference_id: str,
    description: str,
    created_by: str,
    debit_amount: Decimal = Decimal("0.00"),
    credit_amount: Decimal = Decimal("0.00"),
    ledger_bucket: str | None = None,
    trip_id: str | None = None,
    truck_id: str | None = None,
    team_id: str | None = None,
    employee_id: str | None = None,
    reversal_of_id: str | None = None,
) -> VendorLedger:
    debit = q2(debit_amount)
    credit = q2(credit_amount)
    if (debit > 0 and credit > 0) or (debit == 0 and credit == 0):
        raise ValueError("Vendor ledger entry must have strictly one non-zero side (debit OR credit).")

    vendor = db.get(Vendor, vendor_id)
    if not vendor:
        raise ValueError("Vendor not found")

    bucket = (
        ledger_bucket.strip().upper()
        if ledger_bucket
        else ("RECEIVABLE" if entry_type in RECEIVABLE_LEDGER_ENTRY_TYPES else "PAYABLE")
    )

    prev = db.scalar(
        select(VendorLedger)
        .where(VendorLedger.tenant_id == tenant_id, VendorLedger.vendor_id == vendor_id)
        .order_by(VendorLedger.entry_date.desc(), VendorLedger.created_at.desc())
    )
    prev_bal = Decimal(prev.running_balance) if prev else Decimal(vendor.opening_balance)
    new_bal = q2(prev_bal + credit - debit)

    row = VendorLedger(
        tenant_id=tenant_id,
        vendor_id=vendor_id,
        entry_date=entry_date,
        entry_type=entry_type,
        ledger_bucket=bucket,
        reference_type=reference_type,
        reference_id=reference_id,
        trip_id=trip_id,
        truck_id=truck_id,
        team_id=team_id,
        employee_id=employee_id,
        debit_amount=debit,
        credit_amount=credit,
        running_balance=new_bal,
        description=description,
        reversal_of_id=reversal_of_id,
        created_by=created_by,
    )
    db.add(row)
    db.flush()
    return row


def ensure_central_ops_checklist(db: Session, *, tenant_id: str, trip: Trip, verifier_id: str) -> VerificationChecklist:
    existing = db.scalar(
        select(VerificationChecklist).where(
            VerificationChecklist.tenant_id == tenant_id,
            VerificationChecklist.trip_id == trip.id,
        )
    )
    if existing:
        return existing

    checklist = VerificationChecklist(
        tenant_id=tenant_id,
        trip_id=trip.id,
        verifier_id=verifier_id,
        overall_outcome="IN_REVIEW",
        completed_checks=0,
        total_checks=len(ELEVEN_POINT_CHECKS),
    )
    db.add(checklist)
    db.flush()

    for code, label in ELEVEN_POINT_CHECKS:
        db.add(
            VerificationItem(
                checklist_id=checklist.id,
                check_code=code,
                check_label=label,
                status="PENDING",
            )
        )
    db.flush()
    return checklist


def materialize_expense_obligations(db: Session, *, expense: TripExpense, verifier_user_id: str) -> FinancialObligation | None:
    """Called when Central Ops marks an expense APPROVED. Enforces single-obligation idempotency."""
    approved_amt = q2(expense.approved_amount if expense.approved_amount is not None else expense.amount)
    if approved_amt <= Decimal("0.00"):
        return None

    existing = db.scalar(
        select(FinancialObligation).where(
            FinancialObligation.tenant_id == expense.tenant_id,
            FinancialObligation.source_entity_type == "TRIP_EXPENSE",
            FinancialObligation.source_entity_id == expense.id,
        )
    )
    if existing:
        return existing

    paid_by = expense.paid_by_type
    liable = expense.responsible_party
    company_names = ("NINJACART", "COMPANY")
    snapshot = {
        "expense_code": expense.expense_code,
        "category_id": expense.category_id,
        "paid_by_type": paid_by,
        "responsible_party": liable,
        "receipt_url": expense.receipt_url,
    }

    if paid_by == "VENDOR" and liable == "VENDOR":
        expense.settlement_status = "NOT_APPLICABLE"
        return None

    if paid_by in ("DRIVER", "EMPLOYEE") and liable in company_names:
        beneficiary_id = expense.reimbursement_beneficiary_id or expense.paid_by_id or expense.submitted_by
        obl = FinancialObligation(
            tenant_id=expense.tenant_id,
            obligation_code=next_code(db, FinancialObligation, expense.tenant_id, "OBL"),
            queue_type="REIMBURSEMENT",
            obligation_type=f"{paid_by}_REIMBURSEMENT",
            direction="PAYABLE",
            party_type=paid_by,
            party_id=beneficiary_id,
            source_entity_type="TRIP_EXPENSE",
            source_entity_id=expense.id,
            trip_id=expense.trip_id,
            truck_id=expense.truck_id,
            vendor_id=expense.vendor_id,
            team_id=expense.team_id,
            employee_id=beneficiary_id if paid_by == "EMPLOYEE" else None,
            driver_id=beneficiary_id if paid_by == "DRIVER" else None,
            amount_due=approved_amt,
            amount_settled=Decimal("0.00"),
            outstanding_amount=approved_amt,
            status="OPEN",
            verification_status="VERIFIED",
            source_snapshot_json=snapshot,
        )
        db.add(obl)
        db.flush()

        claim = EmployeeReimbursement(
            tenant_id=expense.tenant_id,
            claim_code=next_code(db, EmployeeReimbursement, expense.tenant_id, "CLM"),
            beneficiary_type=paid_by,
            beneficiary_id=beneficiary_id,
            trip_expense_id=expense.id,
            obligation_id=obl.id,
            claim_amount=approved_amt,
            settled_amount=Decimal("0.00"),
            status="OPEN",
        )
        db.add(claim)
        expense.settlement_status = "QUEUED_FOR_SETTLEMENT"
        return obl

    if paid_by == "VENDOR" and liable in company_names and expense.vendor_id:
        obl = FinancialObligation(
            tenant_id=expense.tenant_id,
            obligation_code=next_code(db, FinancialObligation, expense.tenant_id, "OBL"),
            queue_type="VENDOR_PAYABLE",
            obligation_type="VENDOR_TRIP_EXPENSE",
            direction="PAYABLE",
            party_type="VENDOR",
            party_id=expense.vendor_id,
            source_entity_type="TRIP_EXPENSE",
            source_entity_id=expense.id,
            trip_id=expense.trip_id,
            truck_id=expense.truck_id,
            vendor_id=expense.vendor_id,
            team_id=expense.team_id,
            amount_due=approved_amt,
            amount_settled=Decimal("0.00"),
            outstanding_amount=approved_amt,
            status="OPEN",
            verification_status="VERIFIED",
            source_snapshot_json=snapshot,
        )
        db.add(obl)
        db.flush()
        post_vendor_ledger_entry(
            db,
            tenant_id=expense.tenant_id,
            vendor_id=expense.vendor_id,
            entry_date=expense.expense_date,
            entry_type="APPROVED_TRIP_EXPENSE",
            ledger_bucket="PAYABLE",
            reference_type="TRIP_EXPENSE",
            reference_id=expense.id,
            trip_id=expense.trip_id,
            truck_id=expense.truck_id,
            team_id=expense.team_id,
            credit_amount=approved_amt,
            description=f"Approved vendor-funded expense {expense.expense_code}: {expense.description}",
            created_by=verifier_user_id,
        )
        expense.settlement_status = "QUEUED_FOR_SETTLEMENT"
        return obl

    if paid_by in company_names and liable in company_names:
        obl = FinancialObligation(
            tenant_id=expense.tenant_id,
            obligation_code=next_code(db, FinancialObligation, expense.tenant_id, "OBL"),
            queue_type="COMPANY_EXPENSE",
            obligation_type="COMPANY_DIRECT_EXPENSE",
            direction="PAYABLE",
            party_type=paid_by,
            party_id=expense.tenant_id,
            source_entity_type="TRIP_EXPENSE",
            source_entity_id=expense.id,
            trip_id=expense.trip_id,
            truck_id=expense.truck_id,
            vendor_id=expense.vendor_id,
            team_id=expense.team_id,
            amount_due=approved_amt,
            amount_settled=approved_amt,
            outstanding_amount=Decimal("0.00"),
            status="SETTLED",
            verification_status="VERIFIED",
            source_snapshot_json=snapshot,
        )
        db.add(obl)
        expense.settlement_status = "SETTLED"
        return obl

    if paid_by in (*company_names, "EMPLOYEE", "DRIVER") and liable == "VENDOR" and expense.vendor_id:
        obl = FinancialObligation(
            tenant_id=expense.tenant_id,
            obligation_code=next_code(db, FinancialObligation, expense.tenant_id, "OBL"),
            queue_type="VENDOR_RECEIVABLE",
            obligation_type="VENDOR_RECOVERY",
            direction="RECEIVABLE",
            party_type="VENDOR",
            party_id=expense.vendor_id,
            source_entity_type="TRIP_EXPENSE",
            source_entity_id=expense.id,
            trip_id=expense.trip_id,
            truck_id=expense.truck_id,
            vendor_id=expense.vendor_id,
            team_id=expense.team_id,
            amount_due=approved_amt,
            amount_settled=Decimal("0.00"),
            outstanding_amount=approved_amt,
            status="OPEN",
            verification_status="VERIFIED",
            source_snapshot_json=snapshot,
        )
        db.add(obl)
        db.flush()
        post_vendor_ledger_entry(
            db,
            tenant_id=expense.tenant_id,
            vendor_id=expense.vendor_id,
            entry_date=expense.expense_date,
            entry_type="DEBIT_NOTE",
            ledger_bucket="RECEIVABLE",
            reference_type="TRIP_EXPENSE",
            reference_id=expense.id,
            trip_id=expense.trip_id,
            truck_id=expense.truck_id,
            team_id=expense.team_id,
            debit_amount=approved_amt,
            description=f"Vendor-liable expense paid by {paid_by} ({expense.expense_code})",
            created_by=verifier_user_id,
        )
        expense.settlement_status = "QUEUED_FOR_SETTLEMENT"
        return obl

    if paid_by == liable:
        expense.settlement_status = "NOT_APPLICABLE"
        return None

    trip_customer_id = None
    if expense.trip_id:
        linked_trip = db.get(Trip, expense.trip_id)
        if linked_trip:
            trip_customer_id = linked_trip.customer_id
    obl = FinancialObligation(
        tenant_id=expense.tenant_id,
        obligation_code=next_code(db, FinancialObligation, expense.tenant_id, "OBL"),
        queue_type="CUSTOMER_RECEIVABLE" if liable == "CUSTOMER" else "OTHER_RECEIVABLE",
        obligation_type=f"{liable}_LIABILITY_RECOVERY",
        direction="RECEIVABLE",
        party_type=liable,
        party_id=trip_customer_id or expense.tenant_id,
        source_entity_type="TRIP_EXPENSE",
        source_entity_id=expense.id,
        trip_id=expense.trip_id,
        truck_id=expense.truck_id,
        vendor_id=expense.vendor_id,
        customer_id=trip_customer_id if liable == "CUSTOMER" else None,
        team_id=expense.team_id,
        amount_due=approved_amt,
        amount_settled=Decimal("0.00"),
        outstanding_amount=approved_amt,
        status="OPEN",
        verification_status="VERIFIED",
        source_snapshot_json=snapshot,
    )
    db.add(obl)
    expense.settlement_status = "QUEUED_FOR_SETTLEMENT"
    return obl


def allocate_payment_to_obligations(
    db: Session,
    *,
    payment: Payment,
    allocations: list[tuple[str, Decimal]],
    allocated_by: str,
) -> list[PaymentAllocation]:
    if payment.status in ("REVERSED", "CANCELLED", "DRAFT"):
        raise ValueError(f"Cannot allocate payment in status {payment.status}")

    total_requested = sum((q2(amt) for _, amt in allocations), Decimal("0.00"))
    if total_requested <= Decimal("0.00"):
        raise ValueError("Allocation total must be positive")
    if total_requested > Decimal(payment.unallocated_amount):
        raise ValueError(
            f"Over-allocation blocked: requested {total_requested} exceeds available unallocated amount {payment.unallocated_amount}"
        )

    created_allocs: list[PaymentAllocation] = []
    for obligation_id, raw_amt in allocations:
        amt = q2(raw_amt)
        if amt <= Decimal("0.00"):
            raise ValueError("Allocated amount must be greater than zero")

        obl = db.get(FinancialObligation, obligation_id)
        if not obl or obl.tenant_id != payment.tenant_id:
            raise ValueError(f"Obligation {obligation_id} not found")
        if payment.direction in ("PAYABLE", "RECEIVABLE") and payment.direction != obl.direction:
            raise ValueError(
                f"Gross separation blocked: cannot allocate {payment.direction} payment {payment.payment_code} to {obl.direction} obligation {obl.obligation_code}"
            )
        if obl.status == "REVERSED":
            raise ValueError(f"Cannot allocate to reversed obligation {obl.obligation_code}")
        if amt > Decimal(obl.outstanding_amount):
            raise ValueError(
                f"Over-allocation blocked for {obl.obligation_code}: {amt} exceeds outstanding {obl.outstanding_amount}"
            )

        alloc = PaymentAllocation(
            tenant_id=payment.tenant_id,
            payment_id=payment.id,
            obligation_id=obl.id,
            allocated_amount=amt,
            allocation_date=payment.payment_date,
            allocated_by=allocated_by,
        )
        db.add(alloc)
        created_allocs.append(alloc)

        obl.amount_settled = q2(Decimal(obl.amount_settled) + amt)
        obl.outstanding_amount = q2(Decimal(obl.amount_due) - Decimal(obl.amount_settled))
        obl.status = "SETTLED" if obl.outstanding_amount == Decimal("0.00") else "PARTIALLY_SETTLED"

        if obl.source_entity_type == "TRIP_COLLECTION":
            col = db.get(Collection, obl.source_entity_id)
            if col:
                col.collected_amount = q2(Decimal(col.collected_amount) + amt)
                col.outstanding_amount = q2(
                    Decimal(col.expected_amount) - Decimal(col.collected_amount) - Decimal(col.credit_note_amount)
                )
                col.status = "COLLECTED" if col.outstanding_amount <= Decimal("0.00") else "PARTIALLY_COLLECTED"

        if obl.source_entity_type == "TRIP_EXPENSE":
            claim = db.scalar(select(EmployeeReimbursement).where(EmployeeReimbursement.obligation_id == obl.id))
            if claim:
                claim.settled_amount = obl.amount_settled
                claim.status = obl.status

        target_vendor_id = payment.linked_vendor_id or (obl.vendor_id if obl.party_type == "VENDOR" else None)
        if target_vendor_id and not payment.is_advance:
            if payment.direction == "PAYABLE":
                post_vendor_ledger_entry(
                    db,
                    tenant_id=payment.tenant_id,
                    vendor_id=target_vendor_id,
                    entry_date=payment.payment_date,
                    entry_type="PAYMENT_MADE",
                    ledger_bucket="PAYABLE",
                    reference_type="PAYMENT",
                    reference_id=payment.id,
                    trip_id=obl.trip_id or payment.linked_trip_id,
                    truck_id=obl.truck_id,
                    debit_amount=amt,
                    description=f"Payment {payment.payment_code} allocated to {obl.obligation_code} (UTR: {payment.utr_number or 'N/A'})",
                    created_by=allocated_by,
                )
            elif payment.direction == "RECEIVABLE":
                post_vendor_ledger_entry(
                    db,
                    tenant_id=payment.tenant_id,
                    vendor_id=target_vendor_id,
                    entry_date=payment.payment_date,
                    entry_type="RECEIPT_RECEIVED",
                    ledger_bucket="RECEIVABLE",
                    reference_type="PAYMENT",
                    reference_id=payment.id,
                    trip_id=obl.trip_id or payment.linked_trip_id,
                    truck_id=obl.truck_id,
                    credit_amount=amt,
                    description=f"Receipt {payment.payment_code} allocated to {obl.obligation_code} (UTR: {payment.utr_number or 'N/A'})",
                    created_by=allocated_by,
                )

    payment.allocated_amount = q2(Decimal(payment.allocated_amount) + total_requested)
    payment.unallocated_amount = q2(Decimal(payment.amount) - Decimal(payment.allocated_amount))
    payment.status = "ALLOCATED" if payment.unallocated_amount == Decimal("0.00") else "PARTIALLY_ALLOCATED"

    record_audit_log(
        db,
        tenant_id=payment.tenant_id,
        actor_user_id=allocated_by,
        actor_role=None,
        action="PAYMENT_ALLOCATE",
        entity_type="PAYMENT",
        entity_id=payment.id,
        new_values={
            "payment_code": payment.payment_code,
            "total_allocated_now": str(total_requested),
            "unallocated_amount": str(payment.unallocated_amount),
            "obligations": [{"obligation_id": oid, "amount": str(q2(a))} for oid, a in allocations],
        },
    )
    db.flush()
    return created_allocs


def reverse_payment(
    db: Session,
    *,
    original_payment: Payment,
    reason: str,
    reversed_by: str,
) -> Payment:
    if original_payment.status == "REVERSED":
        raise ValueError("Payment is already reversed")
    if not reason or not reason.strip():
        raise ValueError("Mandatory reason required for payment reversal")

    active_allocs = db.scalars(
        select(PaymentAllocation).where(
            PaymentAllocation.payment_id == original_payment.id,
            PaymentAllocation.is_reversed.is_(False),
        )
    ).all()

    for alloc in active_allocs:
        alloc.is_reversed = True
        alloc.reversal_reason = reason
        obl = db.get(FinancialObligation, alloc.obligation_id)
        if obl:
            obl.amount_settled = q2(max(Decimal("0.00"), Decimal(obl.amount_settled) - Decimal(alloc.allocated_amount)))
            obl.outstanding_amount = q2(Decimal(obl.amount_due) - Decimal(obl.amount_settled))
            obl.status = "OPEN" if obl.amount_settled == Decimal("0.00") else "PARTIALLY_SETTLED"

            if obl.source_entity_type == "TRIP_COLLECTION":
                col = db.get(Collection, obl.source_entity_id)
                if col:
                    col.collected_amount = q2(max(Decimal("0.00"), Decimal(col.collected_amount) - Decimal(alloc.allocated_amount)))
                    col.outstanding_amount = q2(
                        Decimal(col.expected_amount) - Decimal(col.collected_amount) - Decimal(col.credit_note_amount)
                    )
                    col.status = "PENDING" if col.collected_amount == Decimal("0.00") else "PARTIALLY_COLLECTED"

            if obl.source_entity_type == "TRIP_EXPENSE":
                claim = db.scalar(select(EmployeeReimbursement).where(EmployeeReimbursement.obligation_id == obl.id))
                if claim:
                    claim.settled_amount = obl.amount_settled
                    claim.status = obl.status

    prev_status = original_payment.status
    original_payment.status = "REVERSED"
    counter_payment = Payment(
        tenant_id=original_payment.tenant_id,
        payment_code=f"{original_payment.payment_code}-REV",
        classification_type="REVERSAL",
        direction="INTERNAL_ADJUSTMENT",
        payer_type=original_payment.recipient_type,
        payer_id=original_payment.recipient_id,
        recipient_type=original_payment.payer_type,
        recipient_id=original_payment.payer_id,
        linked_trip_id=original_payment.linked_trip_id,
        linked_vendor_id=original_payment.linked_vendor_id,
        linked_customer_id=original_payment.linked_customer_id,
        linked_employee_id=original_payment.linked_employee_id,
        linked_driver_id=original_payment.linked_driver_id,
        amount=original_payment.amount,
        allocated_amount=Decimal("0.00"),
        unallocated_amount=Decimal("0.00"),
        payment_date=date.today(),
        payment_mode_id=original_payment.payment_mode_id,
        remarks=f"Reversal of {original_payment.payment_code}: {reason}",
        status="POSTED",
        reversal_of_payment_id=original_payment.id,
        processed_by=reversed_by,
        approved_by=reversed_by,
    )
    db.add(counter_payment)

    reversal_amt = (
        Decimal(original_payment.amount)
        if (original_payment.is_advance and prev_status != "PENDING_APPROVAL")
        else Decimal(original_payment.allocated_amount)
    )
    if original_payment.linked_vendor_id and reversal_amt > Decimal("0.00"):
        if original_payment.direction == "RECEIVABLE":
            post_vendor_ledger_entry(
                db,
                tenant_id=original_payment.tenant_id,
                vendor_id=original_payment.linked_vendor_id,
                entry_date=date.today(),
                entry_type="REVERSAL",
                ledger_bucket="RECEIVABLE",
                reference_type="PAYMENT",
                reference_id=counter_payment.id,
                trip_id=original_payment.linked_trip_id,
                debit_amount=reversal_amt,
                description=f"Reversal of receipt {original_payment.payment_code}: {reason}",
                created_by=reversed_by,
            )
        else:
            post_vendor_ledger_entry(
                db,
                tenant_id=original_payment.tenant_id,
                vendor_id=original_payment.linked_vendor_id,
                entry_date=date.today(),
                entry_type="REVERSAL",
                ledger_bucket="PAYABLE",
                reference_type="PAYMENT",
                reference_id=counter_payment.id,
                trip_id=original_payment.linked_trip_id,
                credit_amount=reversal_amt,
                description=f"Reversal of payment {original_payment.payment_code}: {reason}",
                created_by=reversed_by,
            )

    record_audit_log(
        db,
        tenant_id=original_payment.tenant_id,
        actor_user_id=reversed_by,
        actor_role=None,
        action="REVERSE",
        entity_type="PAYMENT",
        entity_id=original_payment.id,
        old_values={"status": prev_status, "amount": str(original_payment.amount)},
        new_values={"status": "REVERSED", "counter_payment_code": counter_payment.payment_code},
        reason=reason,
    )
    db.flush()
    return counter_payment


def evaluate_trip_closure_gates(db: Session, *, trip: Trip) -> dict:
    gates: list[dict] = []

    g1 = trip.operational_status in ("UNLOADED", "SUBMITTED", "OPERATIONALLY_COMPLETED") and trip.unloading_completed_at is not None
    gates.append({"code": "UNLOADING_CONFIRMED", "passed": g1, "detail": f"Operational status: {trip.operational_status}"})

    verified_pod = db.scalar(
        select(TripDocument).where(
            TripDocument.trip_id == trip.id,
            TripDocument.document_type == "POD",
            TripDocument.verification_status == "VERIFIED",
        )
    )
    g2 = bool(trip.pod_received and (trip.pod_verified or verified_pod is not None))
    gates.append({"code": "POD_VERIFIED", "passed": g2, "detail": "POD verified" if g2 else "POD pending upload/verification"})

    collections = db.scalars(select(Collection).where(Collection.trip_id == trip.id)).all()
    if not collections and Decimal(trip.expected_revenue_amt) == Decimal("0.00"):
        g3 = True
        g3_detail = "Non-revenue trip"
    elif not collections and Decimal(trip.expected_revenue_amt) > Decimal("0.00"):
        g3 = False
        g3_detail = "Collection record missing"
    else:
        unapproved = [c for c in collections if c.status != "COLLECTED" and c.exception_approved_by is None]
        g3 = len(unapproved) == 0
        outstanding_sum = sum((Decimal(c.outstanding_amount) for c in unapproved), Decimal("0.00"))
        g3_detail = "All collections received or exception-approved" if g3 else f"Outstanding ₹{q2(outstanding_sum)} without approved exception"
    gates.append({"code": "COLLECTION_SATISFIED", "passed": g3, "detail": g3_detail})

    unreviewed_exps = db.scalars(
        select(TripExpense).where(
            TripExpense.trip_id == trip.id,
            TripExpense.verification_status.in_(["PENDING", "CORRECTION_REQUIRED", "ESCALATED"]),
        )
    ).all()
    g4 = len(unreviewed_exps) == 0
    gates.append({"code": "ALL_EXPENSES_REVIEWED", "passed": g4, "detail": f"{len(unreviewed_exps)} unreviewed expense line(s)"})

    obligations = db.scalars(
        select(FinancialObligation).where(
            FinancialObligation.trip_id == trip.id,
            FinancialObligation.status != "REVERSED",
        )
    ).all()
    open_obls = [o for o in obligations if o.status not in ("SETTLED", "EXCEPTION_APPROVED")]
    g5 = len(open_obls) == 0
    gates.append({"code": "OBLIGATIONS_RECONCILED", "passed": g5, "detail": f"{len(open_obls)} unreconciled/open obligation(s)"})
    gates.append({"code": "PAYMENTS_SETTLED", "passed": g5, "detail": "All obligations settled or exception-approved" if g5 else "Pending payouts/receipts"})

    open_excs = db.scalars(
        select(OperationalException).where(
            OperationalException.tenant_id == trip.tenant_id,
            OperationalException.entity_id == trip.id,
            OperationalException.status.in_(["OPEN", "ACKNOWLEDGED", "IN_PROGRESS", "ESCALATED"]),
        )
    ).all()
    g7 = len(open_excs) == 0
    gates.append({"code": "ZERO_OPEN_EXCEPTIONS", "passed": g7, "detail": f"{len(open_excs)} open exception(s)"})

    return {
        "trip_id": trip.id,
        "trip_code": trip.trip_code,
        "eligible_for_closure": all(g["passed"] for g in gates),
        "gates": gates,
    }


def close_trip_financially(db: Session, *, trip: Trip, closed_by: str) -> Trip:
    evaluation = evaluate_trip_closure_gates(db, trip=trip)
    if not evaluation["eligible_for_closure"]:
        failed = [g["code"] for g in evaluation["gates"] if not g["passed"]]
        raise ValueError(f"Trip {trip.trip_code} failed financial closure gates: {', '.join(failed)}")

    old_status = trip.financial_status
    trip.financial_status = "CLOSED"
    trip.financially_closed_at = utc_now()
    trip.financially_closed_by = closed_by
    record_audit_log(
        db,
        tenant_id=trip.tenant_id,
        actor_user_id=closed_by,
        actor_role=None,
        action="STATUS_CHANGE",
        entity_type="TRIP",
        entity_id=trip.id,
        old_values={"financial_status": old_status},
        new_values={"financial_status": "CLOSED"},
        reason="All 7 financial closure gates verified",
    )
    db.flush()
    return trip
