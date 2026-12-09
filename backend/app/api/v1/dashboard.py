from datetime import date
from decimal import Decimal
from fastapi import APIRouter, Depends
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.security import CurrentUser, get_current_user
from app.db.session import get_db
from app.models.finance import Collection, FinancialObligation, TripExpense
from app.models.fleet import Attendance, Truck
from app.models.ops import OperationalException
from app.models.trip import Trip, TripAssignment

router = APIRouter(tags=["Dashboard"])


@router.get("/dashboard/summary")
def dashboard_summary(user: CurrentUser = Depends(get_current_user), db: Session = Depends(get_db)) -> dict:
    today = date.today()
    trucks = db.scalars(select(Truck).where(Truck.tenant_id == user.tenant_id)).all()
    att_today = db.scalars(
        select(Attendance).where(Attendance.tenant_id == user.tenant_id, Attendance.attendance_date == today)
    ).all()
    att_by_truck = {a.truck_id: a for a in att_today}

    fleet_status = {
        "total_trucks": len(trucks),
        "PRESENT_WORKING": 0,
        "PRESENT_IDLE": 0,
        "ABSENT": 0,
        "MAINTENANCE": 0,
        "BREAKDOWN": 0,
        "STANDBY": 0,
        "MISSING_ATTENDANCE": 0,
    }
    for t in trucks:
        if t.status != "ACTIVE":
            continue
        rec = att_by_truck.get(t.id)
        if not rec:
            fleet_status["MISSING_ATTENDANCE"] += 1
        else:
            fleet_status[rec.status] = fleet_status.get(rec.status, 0) + 1

    # Financial queue totals
    open_obls = db.scalars(
        select(FinancialObligation).where(
            FinancialObligation.tenant_id == user.tenant_id,
            FinancialObligation.status.in_(["OPEN", "PARTIALLY_SETTLED"]),
        )
    ).all()
    queue_totals = {
        "VENDOR_PAYABLE": 0.0,
        "REIMBURSEMENT": 0.0,
        "CUSTOMER_RECEIVABLE": 0.0,
        "COMPANY_EXPENSE": 0.0,
    }
    for o in open_obls:
        queue_totals[o.queue_type] = queue_totals.get(o.queue_type, 0.0) + float(o.outstanding_amount)

    pending_central_ops = db.scalar(
        select(func.count())
        .select_from(Trip)
        .where(
            Trip.tenant_id == user.tenant_id,
            Trip.verification_status.in_(["PENDING_CENTRAL_OPS", "IN_REVIEW", "PARTIALLY_APPROVED", "ESCALATED"]),
        )
    ) or 0

    open_trips_financial = db.scalar(
        select(func.count())
        .select_from(Trip)
        .where(Trip.tenant_id == user.tenant_id, Trip.financial_status != "CLOSED", Trip.operational_status != "CANCELLED")
    ) or 0

    exceptions = db.scalars(
        select(OperationalException)
        .where(
            OperationalException.tenant_id == user.tenant_id,
            OperationalException.status.in_(["OPEN", "ESCALATED", "IN_PROGRESS"]),
        )
        .order_by(OperationalException.ageing_days.desc())
        .limit(10)
    ).all()

    return {
        "date": today.isoformat(),
        "fleet_status": fleet_status,
        "queue_totals": queue_totals,
        "pending_central_ops_trips": pending_central_ops,
        "financially_open_trips": open_trips_financial,
        "open_exceptions": [
            {
                "id": e.id,
                "exception_code": e.exception_code,
                "exception_type": e.exception_type,
                "severity": e.severity,
                "entity_type": e.entity_type,
                "entity_id": e.entity_id,
                "ageing_days": e.ageing_days,
                "status": e.status,
                "details": e.details_json,
            }
            for e in exceptions
        ],
    }


@router.get("/me/tasks")
def my_tasks(user: CurrentUser = Depends(get_current_user), db: Session = Depends(get_db)) -> dict:
    tasks: list[dict] = []

    if user.employee_id:
        my_assigns = db.scalars(
            select(TripAssignment).where(
                TripAssignment.tenant_id == user.tenant_id,
                TripAssignment.employee_id == user.employee_id,
                TripAssignment.is_active.is_(True),
            )
        ).all()
        trip_ids = list({a.trip_id for a in my_assigns})
        if trip_ids:
            trips_map = {t.id: t for t in db.scalars(select(Trip).where(Trip.id.in_(trip_ids))).all()}
            for a in my_assigns:
                t = trips_map.get(a.trip_id)
                if not t or t.operational_status == "CANCELLED":
                    continue
                if a.responsibility == "POD_SUBMISSION" and not t.pod_received:
                    tasks.append({
                        "type": "POD_PENDING",
                        "title": f"Upload POD for {t.trip_code}",
                        "subtitle": f"{t.origin_location} → {t.destination_location}",
                        "link": f"/trips/{t.id}",
                        "priority": "HIGH",
                    })
                if a.responsibility == "CUSTOMER_COLLECTION" and Decimal(t.expected_revenue_amt) > 0:
                    col = db.scalar(select(Collection).where(Collection.trip_id == t.id))
                    if col and col.status != "COLLECTED":
                        tasks.append({
                            "type": "COLLECTION_PENDING",
                            "title": f"Collect ₹{col.outstanding_amount} for {t.trip_code}",
                            "subtitle": f"Status: {col.status}",
                            "link": "/accounts",
                            "priority": "HIGH" if col.status == "OVERDUE" else "MEDIUM",
                        })

    # Returned expenses for correction
    rejected_exps = db.scalars(
        select(TripExpense).where(
            TripExpense.tenant_id == user.tenant_id,
            TripExpense.submitted_by == user.user_id,
            TripExpense.verification_status.in_(["CORRECTION_REQUIRED", "REJECTED"]),
        )
    ).all()
    for e in rejected_exps:
        tasks.append({
            "type": "EXPENSE_CORRECTION",
            "title": f"Fix expense {e.expense_code} (₹{e.amount})",
            "subtitle": e.verification_remarks or e.verification_status,
            "link": "/expenses",
            "priority": "HIGH",
        })

    if user.has_permission("central_ops.checklist"):
        co_count = db.scalar(
            select(func.count())
            .select_from(Trip)
            .where(
                Trip.tenant_id == user.tenant_id,
                Trip.verification_status.in_(["PENDING_CENTRAL_OPS", "IN_REVIEW", "PARTIALLY_APPROVED"]),
            )
        ) or 0
        if co_count:
            tasks.append({
                "type": "CENTRAL_OPS_QUEUE",
                "title": f"{co_count} trip(s) awaiting Central Ops verification",
                "subtitle": "Review 11-point checklist & expense lines",
                "link": "/central-ops",
                "priority": "HIGH",
            })

    return {"tasks": tasks}
