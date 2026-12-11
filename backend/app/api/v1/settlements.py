from datetime import date, datetime, timezone
from decimal import Decimal
from fastapi import APIRouter, Depends, HTTPException, Response
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.security import CurrentUser, assert_vendor_scope, require_permission
from app.db.session import get_db
from app.models.finance import (
    FinancialObligation,
    PeriodLock,
    TripExpense,
    VendorLedger,
    VendorSettlement,
    VendorSettlementLine,
    VendorStatement,
)
from app.models.fleet import Truck, Vendor
from app.models.tenant import Employee, Team
from app.models.trip import Trip
from app.services.calculation_engine import generate_vendor_settlement_draft, q2
from app.services.commercial_accounting import build_vendor_consolidated_accounting
from app.services.statement_export import build_vendor_statement, export_statement_pdf, export_statement_xlsx
from app.services.workflow_engine import next_code, post_vendor_ledger_entry, record_audit_log

router = APIRouter(tags=["Vendor Ledger, Settlements & Statements"])


class SettlementGenerateRequest(BaseModel):
    vendor_id: str
    billing_year: int = Field(ge=2020, le=2100)
    billing_month: int = Field(ge=1, le=12)
    additions_amt: Decimal = Decimal("0.00")
    advance_deduction_amt: Decimal = Decimal("0.00")
    extra_penalty_amt: Decimal = Decimal("0.00")


class ReopenRequest(BaseModel):
    reopen_reason: str


class StatementGenerateRequest(BaseModel):
    vendor_id: str
    statement_type: str  # VENDOR_PAYABLE, VENDOR_COLLECTION, VEHICLE_OUTSTANDING, VENDOR_ACKNOWLEDGEMENT
    period_start: date
    period_end: date
    document_category: str = "STATEMENT"  # STATEMENT, INVOICE, SETTLEMENT
    trip_ids: list[str] = Field(default_factory=list)


class StatementAckRequest(BaseModel):
    acknowledgement_status: str  # DRAFT, SENT, ACKNOWLEDGED, DISPUTED, RECONCILED
    acknowledged_by_name: str | None = None
    dispute_notes: str | None = None


@router.get("/vendors/{vendor_id}/consolidated-accounting")
def get_vendor_consolidated_accounting(
    vendor_id: str,
    user: CurrentUser = Depends(require_permission("fleet.truck.view")),
    db: Session = Depends(get_db),
) -> dict:
    assert_vendor_scope(user, vendor_id)
    vendor = db.get(Vendor, vendor_id)
    if not vendor or vendor.tenant_id != user.tenant_id:
        raise HTTPException(status_code=404, detail="Vendor not found")
    return build_vendor_consolidated_accounting(db, tenant_id=user.tenant_id, vendor=vendor)


@router.get("/vendors/{vendor_id}/ledger")
def get_vendor_ledger(
    vendor_id: str,
    truck_id: str | None = None,
    trip_id: str | None = None,
    team_id: str | None = None,
    user: CurrentUser = Depends(require_permission("fleet.truck.view")),
    db: Session = Depends(get_db),
) -> dict:
    assert_vendor_scope(user, vendor_id)
    vendor = db.get(Vendor, vendor_id)
    if not vendor or vendor.tenant_id != user.tenant_id:
        raise HTTPException(status_code=404, detail="Vendor not found")

    stmt = select(VendorLedger).where(VendorLedger.tenant_id == user.tenant_id, VendorLedger.vendor_id == vendor.id)
    if truck_id:
        stmt = stmt.where(VendorLedger.truck_id == truck_id)
    if trip_id:
        stmt = stmt.where(VendorLedger.trip_id == trip_id)
    if team_id:
        stmt = stmt.where(VendorLedger.team_id == team_id)

    entries = db.scalars(stmt.order_by(VendorLedger.entry_date.asc(), VendorLedger.created_at.asc())).all()
    current_balance = float(entries[-1].running_balance) if entries else float(vendor.opening_balance)
    settlements = db.scalars(
        select(VendorSettlement)
        .where(VendorSettlement.tenant_id == user.tenant_id, VendorSettlement.vendor_id == vendor.id)
        .order_by(VendorSettlement.billing_year.desc(), VendorSettlement.billing_month.desc(), VendorSettlement.version_no.desc())
    ).all()
    trucks = {t.id: t.vehicle_number for t in db.scalars(select(Truck).where(Truck.tenant_id == user.tenant_id, Truck.vendor_id == vendor.id)).all()}
    trips = {t.id: t.trip_code for t in db.scalars(select(Trip).where(Trip.tenant_id == user.tenant_id, Trip.vendor_id == vendor.id)).all()}

    return {
        "vendor": {
            "id": vendor.id,
            "vendor_code": vendor.vendor_code,
            "business_name": vendor.business_name,
            "opening_balance": float(vendor.opening_balance),
            "tds_rate_pct": float(vendor.tds_rate_pct),
            "current_balance": current_balance,
        },
        "entries": [
            {
                "id": e.id,
                "entry_date": e.entry_date.isoformat(),
                "entry_type": e.entry_type,
                "ledger_bucket": e.ledger_bucket,
                "reference_type": e.reference_type,
                "truck_id": e.truck_id,
                "vehicle_number": trucks.get(e.truck_id, "") if e.truck_id else None,
                "trip_id": e.trip_id,
                "trip_code": trips.get(e.trip_id, "") if e.trip_id else None,
                "team_id": e.team_id,
                "debit_amount": float(e.debit_amount),
                "credit_amount": float(e.credit_amount),
                "running_balance": float(e.running_balance),
                "description": e.description,
            }
            for e in entries
        ],
        "settlements": [
            {
                "id": s.id,
                "settlement_code": s.settlement_code,
                "version_no": s.version_no,
                "billing_year": s.billing_year,
                "billing_month": s.billing_month,
                "base_rental_amt": float(s.base_rental_amt),
                "extra_km_amt": float(s.extra_km_amt),
                "approved_expenses_amt": float(s.approved_expenses_amt),
                "advance_deduction_amt": float(s.advance_deduction_amt),
                "penalty_deduction_amt": float(s.penalty_deduction_amt),
                "tds_deduction_amt": float(s.tds_deduction_amt),
                "net_payable_amt": float(s.net_payable_amt),
                "status": s.status,
                "is_locked": s.is_locked,
            }
            for s in settlements
        ],
    }


@router.get("/ledger/traceable")
def traceable_ledger(
    vendor_id: str | None = None,
    truck_id: str | None = None,
    trip_id: str | None = None,
    team_id: str | None = None,
    employee_id: str | None = None,
    direction: str | None = None,
    user: CurrentUser = Depends(require_permission("fleet.truck.view")),
    db: Session = Depends(get_db),
) -> dict:
    stmt = select(FinancialObligation).where(
        FinancialObligation.tenant_id == user.tenant_id,
        FinancialObligation.status != "REVERSED",
    )
    if user.is_vendor and user.vendor_id:
        stmt = stmt.where(FinancialObligation.vendor_id == user.vendor_id)
    elif vendor_id:
        stmt = stmt.where(FinancialObligation.vendor_id == vendor_id)
    if truck_id:
        stmt = stmt.where(FinancialObligation.truck_id == truck_id)
    if trip_id:
        stmt = stmt.where(FinancialObligation.trip_id == trip_id)
    if team_id:
        stmt = stmt.where(FinancialObligation.team_id == team_id)
    if employee_id:
        stmt = stmt.where(FinancialObligation.employee_id == employee_id)
    if direction:
        stmt = stmt.where(FinancialObligation.direction == direction)

    obls = db.scalars(stmt.order_by(FinancialObligation.created_at.desc())).all()
    vendors = {v.id: v.business_name for v in db.scalars(select(Vendor).where(Vendor.tenant_id == user.tenant_id)).all()}
    trucks = {t.id: t.vehicle_number for t in db.scalars(select(Truck).where(Truck.tenant_id == user.tenant_id)).all()}
    trips = {t.id: t.trip_code for t in db.scalars(select(Trip).where(Trip.tenant_id == user.tenant_id)).all()}
    teams = {tm.id: tm.name for tm in db.scalars(select(Team).where(Team.tenant_id == user.tenant_id)).all()}
    emps = {e.id: e.full_name for e in db.scalars(select(Employee).where(Employee.tenant_id == user.tenant_id)).all()}

    total_payable = q2(sum((Decimal(o.outstanding_amount) for o in obls if o.direction == "PAYABLE"), Decimal("0.00")))
    total_receivable = q2(sum((Decimal(o.outstanding_amount) for o in obls if o.direction == "RECEIVABLE"), Decimal("0.00")))

    return {
        "summary": {
            "total_payable_outstanding": float(total_payable),
            "total_receivable_outstanding": float(total_receivable),
            "record_count": len(obls),
        },
        "obligations": [
            {
                "id": o.id,
                "obligation_code": o.obligation_code,
                "queue_type": o.queue_type,
                "obligation_type": o.obligation_type,
                "direction": o.direction,
                "vendor_id": o.vendor_id,
                "vendor_name": vendors.get(o.vendor_id or "", ""),
                "truck_id": o.truck_id,
                "vehicle_number": trucks.get(o.truck_id or "", ""),
                "trip_id": o.trip_id,
                "trip_code": trips.get(o.trip_id or "", ""),
                "team_id": o.team_id,
                "team_name": teams.get(o.team_id or "", ""),
                "employee_id": o.employee_id,
                "employee_name": emps.get(o.employee_id or "", ""),
                "amount_due": float(o.amount_due),
                "amount_settled": float(o.amount_settled),
                "outstanding_amount": float(o.outstanding_amount),
                "status": o.status,
                "verification_status": o.verification_status,
                "source_snapshot": o.source_snapshot_json,
                "created_at": o.created_at.isoformat(),
            }
            for o in obls
        ],
    }


@router.post("/settlements/generate", status_code=201)
def generate_settlement(
    payload: SettlementGenerateRequest,
    user: CurrentUser = Depends(require_permission("settlement.generate")),
    db: Session = Depends(get_db),
) -> dict:
    vendor = db.get(Vendor, payload.vendor_id)
    if not vendor or vendor.tenant_id != user.tenant_id:
        raise HTTPException(status_code=404, detail="Vendor not found")

    try:
        settlement = generate_vendor_settlement_draft(
            db,
            tenant_id=user.tenant_id,
            vendor=vendor,
            year=payload.billing_year,
            month=payload.billing_month,
            generated_by=user.user_id,
            additions_amt=payload.additions_amt,
            advance_deduction_amt=payload.advance_deduction_amt,
            extra_penalty_amt=payload.extra_penalty_amt,
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    db.commit()
    return {
        "id": settlement.id,
        "settlement_code": settlement.settlement_code,
        "version_no": settlement.version_no,
        "base_rental_amt": float(settlement.base_rental_amt),
        "extra_km_amt": float(settlement.extra_km_amt),
        "approved_expenses_amt": float(settlement.approved_expenses_amt),
        "tds_deduction_amt": float(settlement.tds_deduction_amt),
        "net_payable_amt": float(settlement.net_payable_amt),
        "status": settlement.status,
    }


@router.get("/settlements/{settlement_id}")
def get_settlement_detail(
    settlement_id: str,
    user: CurrentUser = Depends(require_permission("settlement.generate")),
    db: Session = Depends(get_db),
) -> dict:
    settlement = db.get(VendorSettlement, settlement_id)
    if not settlement or settlement.tenant_id != user.tenant_id:
        raise HTTPException(status_code=404, detail="Settlement not found")

    lines = db.scalars(
        select(VendorSettlementLine).where(VendorSettlementLine.settlement_id == settlement.id)
    ).all()
    trucks = {t.id: t.vehicle_number for t in db.scalars(select(Truck).where(Truck.tenant_id == user.tenant_id)).all()}

    return {
        "settlement": {
            "id": settlement.id,
            "settlement_code": settlement.settlement_code,
            "version_no": settlement.version_no,
            "billing_year": settlement.billing_year,
            "billing_month": settlement.billing_month,
            "base_rental_amt": float(settlement.base_rental_amt),
            "extra_km_amt": float(settlement.extra_km_amt),
            "approved_expenses_amt": float(settlement.approved_expenses_amt),
            "previous_dues_amt": float(settlement.previous_dues_amt),
            "additions_amt": float(settlement.additions_amt),
            "advance_deduction_amt": float(settlement.advance_deduction_amt),
            "penalty_deduction_amt": float(settlement.penalty_deduction_amt),
            "tds_deduction_amt": float(settlement.tds_deduction_amt),
            "net_payable_amt": float(settlement.net_payable_amt),
            "status": settlement.status,
            "is_locked": settlement.is_locked,
            "config_snapshot": settlement.config_snapshot_json,
        },
        "lines": [
            {
                "id": ln.id,
                "line_type": ln.line_type,
                "vehicle_number": trucks.get(ln.truck_id) if ln.truck_id else None,
                "description": ln.description,
                "present_working_days": ln.present_working_days,
                "present_idle_days": ln.present_idle_days,
                "absent_days": ln.absent_days,
                "billable_days": float(ln.billable_days),
                "actual_km": float(ln.actual_km),
                "included_km": float(ln.included_km),
                "extra_km": float(ln.extra_km),
                "amount": float(ln.amount),
            }
            for ln in lines
        ],
    }


@router.post("/settlements/{settlement_id}/approve-lock")
def approve_and_lock_settlement(
    settlement_id: str,
    user: CurrentUser = Depends(require_permission("settlement.approve_lock")),
    db: Session = Depends(get_db),
) -> dict:
    settlement = db.get(VendorSettlement, settlement_id)
    if not settlement or settlement.tenant_id != user.tenant_id:
        raise HTTPException(status_code=404, detail="Settlement not found")
    if settlement.is_locked:
        raise HTTPException(status_code=422, detail="Settlement is already locked")
    if settlement.generated_by == user.user_id and not user.is_admin:
        raise HTTPException(status_code=403, detail="Maker-checker violation: settlement generator cannot approve/lock it")

    settlement.status = "APPROVED_LOCKED"
    settlement.is_locked = True
    settlement.approved_by = user.user_id
    settlement.approved_at = datetime.now(timezone.utc)

    if Decimal(settlement.net_payable_amt) > Decimal("0.00"):
        obl = FinancialObligation(
            tenant_id=user.tenant_id,
            obligation_code=next_code(db, FinancialObligation, user.tenant_id, "OBL"),
            queue_type="VENDOR_PAYABLE",
            obligation_type="VENDOR_RENTAL_SETTLEMENT",
            direction="PAYABLE",
            party_type="VENDOR",
            party_id=settlement.vendor_id,
            source_entity_type="VENDOR_SETTLEMENT",
            source_entity_id=settlement.id,
            vendor_id=settlement.vendor_id,
            amount_due=q2(settlement.net_payable_amt),
            amount_settled=Decimal("0.00"),
            outstanding_amount=q2(settlement.net_payable_amt),
            status="OPEN",
            verification_status="VERIFIED",
        )
        db.add(obl)
        db.flush()
        settlement.obligation_id = obl.id

    rental_plus_km = q2(Decimal(settlement.base_rental_amt) + Decimal(settlement.extra_km_amt))
    if rental_plus_km > Decimal("0.00"):
        post_vendor_ledger_entry(
            db,
            tenant_id=user.tenant_id,
            vendor_id=settlement.vendor_id,
            entry_date=settlement.period_end,
            entry_type="MONTHLY_RENTAL",
            ledger_bucket="PAYABLE",
            reference_type="VENDOR_SETTLEMENT",
            reference_id=settlement.id,
            credit_amount=rental_plus_km,
            description=f"Monthly settlement {settlement.settlement_code} (Base rent + Extra KM)",
            created_by=user.user_id,
        )

    record_audit_log(
        db,
        tenant_id=user.tenant_id,
        actor_user_id=user.user_id,
        actor_role=",".join(user.roles),
        action="LOCK",
        entity_type="VENDOR_SETTLEMENT",
        entity_id=settlement.id,
        new_values={"status": "APPROVED_LOCKED", "net_payable_amt": str(settlement.net_payable_amt)},
    )
    db.commit()
    return {"id": settlement.id, "status": settlement.status, "is_locked": settlement.is_locked}


@router.post("/settlements/{settlement_id}/reopen")
def reopen_settlement(
    settlement_id: str,
    payload: ReopenRequest,
    user: CurrentUser = Depends(require_permission("settlement.reopen")),
    db: Session = Depends(get_db),
) -> dict:
    settlement = db.get(VendorSettlement, settlement_id)
    if not settlement or settlement.tenant_id != user.tenant_id:
        raise HTTPException(status_code=404, detail="Settlement not found")
    if not payload.reopen_reason.strip():
        raise HTTPException(status_code=422, detail="reopen_reason is mandatory")

    settlement.status = "REOPENED"
    settlement.is_locked = False
    settlement.reopen_reason = payload.reopen_reason
    settlement.reopened_by = user.user_id

    lock = db.scalar(
        select(PeriodLock).where(
            PeriodLock.tenant_id == user.tenant_id,
            PeriodLock.billing_year == settlement.billing_year,
            PeriodLock.billing_month == settlement.billing_month,
        )
    )
    if lock:
        lock.is_locked = False
        lock.reopened_by = user.user_id
        lock.reopened_at = datetime.now(timezone.utc)
        lock.reopen_reason = payload.reopen_reason

    attached = db.scalars(
        select(TripExpense).where(TripExpense.included_in_vendor_settlement_id == settlement.id)
    ).all()
    for e in attached:
        e.included_in_vendor_settlement_id = None

    record_audit_log(
        db,
        tenant_id=user.tenant_id,
        actor_user_id=user.user_id,
        actor_role=",".join(user.roles),
        action="REOPEN",
        entity_type="VENDOR_SETTLEMENT",
        entity_id=settlement.id,
        reason=payload.reopen_reason,
    )
    db.commit()
    return {"id": settlement.id, "status": settlement.status, "is_locked": settlement.is_locked}


@router.post("/statements/generate", status_code=201)
def generate_statement(
    payload: StatementGenerateRequest,
    user: CurrentUser = Depends(require_permission("fleet.truck.view")),
    db: Session = Depends(get_db),
) -> dict:
    assert_vendor_scope(user, payload.vendor_id)
    vendor = db.get(Vendor, payload.vendor_id)
    if not vendor or vendor.tenant_id != user.tenant_id:
        raise HTTPException(status_code=404, detail="Vendor not found")
    if payload.period_end < payload.period_start:
        raise HTTPException(status_code=422, detail="period_end cannot precede period_start")
    try:
        stmt = build_vendor_statement(
            db,
            tenant_id=user.tenant_id,
            vendor=vendor,
            statement_type=payload.statement_type,
            period_start=payload.period_start,
            period_end=payload.period_end,
            generated_by=user.user_id,
            document_category=payload.document_category,
            trip_ids=payload.trip_ids,
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    record_audit_log(
        db,
        tenant_id=user.tenant_id,
        actor_user_id=user.user_id,
        actor_role=",".join(user.roles),
        action="STATEMENT_GENERATE",
        entity_type="VENDOR_STATEMENT",
        entity_id=stmt.id,
        new_values={
            "statement_code": stmt.statement_code,
            "document_category": stmt.document_category,
            "selected_trips": stmt.selected_trip_ids_json,
            "closing_balance": str(stmt.closing_balance),
        },
    )
    db.commit()
    return {
        "id": stmt.id,
        "statement_code": stmt.statement_code,
        "statement_type": stmt.statement_type,
        "document_category": stmt.document_category,
        "acknowledgement_status": stmt.acknowledgement_status,
        "opening_outstanding": float(stmt.opening_outstanding),
        "new_bills": float(stmt.new_bills),
        "credit_notes_amt": float(stmt.credit_notes_amt),
        "payments_amt": float(stmt.payments_amt),
        "adjustments_amt": float(stmt.adjustments_amt),
        "gross_receivable_amt": float(stmt.gross_receivable_amt),
        "gross_payable_amt": float(stmt.gross_payable_amt),
        "net_payable": float(stmt.net_payable),
        "net_receivable": float(stmt.net_receivable),
        "closing_balance": float(stmt.closing_balance),
        "selected_trip_ids": stmt.selected_trip_ids_json,
        "snapshot": stmt.statement_snapshot_json,
    }


@router.get("/statements")
def list_statements(
    vendor_id: str | None = None,
    user: CurrentUser = Depends(require_permission("fleet.truck.view")),
    db: Session = Depends(get_db),
) -> list[dict]:
    stmt = select(VendorStatement).where(VendorStatement.tenant_id == user.tenant_id)
    if user.is_vendor and user.vendor_id:
        stmt = stmt.where(VendorStatement.vendor_id == user.vendor_id)
    elif vendor_id:
        stmt = stmt.where(VendorStatement.vendor_id == vendor_id)
    rows = db.scalars(stmt.order_by(VendorStatement.created_at.desc())).all()
    vendors = {v.id: v.business_name for v in db.scalars(select(Vendor).where(Vendor.tenant_id == user.tenant_id)).all()}
    return [
        {
            "id": s.id,
            "statement_code": s.statement_code,
            "statement_type": s.statement_type,
            "document_category": s.document_category,
            "vendor_id": s.vendor_id,
            "vendor_name": vendors.get(s.vendor_id, ""),
            "period_start": s.period_start.isoformat(),
            "period_end": s.period_end.isoformat(),
            "opening_outstanding": float(s.opening_outstanding),
            "old_unpaid_bills": float(s.old_unpaid_bills),
            "new_bills": float(s.new_bills),
            "debit_notes_amt": float(s.debit_notes_amt),
            "credit_notes_amt": float(s.credit_notes_amt),
            "advances_amt": float(s.advances_amt),
            "payments_amt": float(s.payments_amt),
            "adjustments_amt": float(s.adjustments_amt),
            "gross_receivable_amt": float(s.gross_receivable_amt),
            "gross_payable_amt": float(s.gross_payable_amt),
            "net_payable": float(s.net_payable),
            "net_receivable": float(s.net_receivable),
            "closing_balance": float(s.closing_balance),
            "selected_trip_ids": s.selected_trip_ids_json,
            "acknowledgement_status": s.acknowledgement_status,
            "snapshot": s.statement_snapshot_json,
        }
        for s in rows
    ]


@router.post("/statements/{statement_id}/acknowledge")
def acknowledge_statement(
    statement_id: str,
    payload: StatementAckRequest,
    user: CurrentUser = Depends(require_permission("fleet.truck.view")),
    db: Session = Depends(get_db),
) -> dict:
    stmt = db.get(VendorStatement, statement_id)
    if not stmt or stmt.tenant_id != user.tenant_id:
        raise HTTPException(status_code=404, detail="Statement not found")
    assert_vendor_scope(user, stmt.vendor_id)
    if payload.acknowledgement_status not in ("DRAFT", "SENT", "ACKNOWLEDGED", "DISPUTED", "RECONCILED"):
        raise HTTPException(status_code=422, detail="Invalid acknowledgement_status")

    stmt.acknowledgement_status = payload.acknowledgement_status
    stmt.acknowledged_by_name = payload.acknowledged_by_name
    stmt.dispute_notes = payload.dispute_notes
    stmt.last_modified_by = user.user_id
    if payload.acknowledgement_status in ("ACKNOWLEDGED", "RECONCILED"):
        stmt.acknowledged_at = datetime.now(timezone.utc)
    record_audit_log(
        db,
        tenant_id=user.tenant_id,
        actor_user_id=user.user_id,
        actor_role=",".join(user.roles),
        action="STATEMENT_ACK_UPDATE",
        entity_type="VENDOR_STATEMENT",
        entity_id=stmt.id,
        new_values={"acknowledgement_status": stmt.acknowledgement_status},
    )
    db.commit()
    return {"id": stmt.id, "acknowledgement_status": stmt.acknowledgement_status}


@router.get("/statements/{statement_id}/export")
def export_statement(
    statement_id: str,
    format: str = "pdf",  # pdf or xlsx
    user: CurrentUser = Depends(require_permission("fleet.truck.view")),
    db: Session = Depends(get_db),
) -> Response:
    stmt = db.get(VendorStatement, statement_id)
    if not stmt or stmt.tenant_id != user.tenant_id:
        raise HTTPException(status_code=404, detail="Statement not found")
    assert_vendor_scope(user, stmt.vendor_id)

    if format.lower() == "xlsx":
        content = export_statement_xlsx(stmt)
        return Response(
            content=content,
            media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            headers={"Content-Disposition": f'attachment; filename="{stmt.statement_code}.xlsx"'},
        )
    content = export_statement_pdf(stmt)
    return Response(
        content=content,
        media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="{stmt.statement_code}.pdf"'},
    )
