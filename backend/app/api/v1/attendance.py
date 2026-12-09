from calendar import monthrange
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.security import CurrentUser, require_permission
from app.db.session import get_db
from app.models.fleet import (
    Attendance,
    AttendanceSplitEvent,
    DailyRentalCalculation,
    IdleIncident,
    OdometerLog,
    Truck,
    Vendor,
    VendorDebitNote,
)
from app.models.tenant import Employee, Team
from app.services.calculation_engine import compute_and_upsert_daily_rental, q2
from app.services.config_service import get_effective_config
from app.services.idle_engine import evaluate_idle_threshold, submit_idle_reason
from app.services.workflow_engine import record_audit_log

router = APIRouter(tags=["Attendance & Idle Control"])


class AttendanceSubmit(BaseModel):
    attendance_date: date
    truck_id: str
    warehouse_id: str | None = None
    team_id: str | None = None
    linked_trip_id: str | None = None
    status: str
    opening_odometer_km: Decimal | None = Field(default=None, ge=0)
    closing_odometer_km: Decimal | None = Field(default=None, ge=0)
    idle_reason_code: str | None = None
    idle_or_absent_reason: str | None = None
    idle_started_at: datetime | None = None
    idle_ended_at: datetime | None = None
    assigned_employee_id: str | None = None
    remarks: str | None = None


class SplitEventCreate(BaseModel):
    event_status: str
    started_at: datetime
    ended_at: datetime | None = None
    trip_id: str | None = None
    odometer_km: Decimal | None = Field(default=None, ge=0)
    notes: str | None = None


class IdleReasonSubmit(BaseModel):
    reason_code: str
    description: str | None = None
    idle_ended_at: datetime | None = None


@router.get("/attendance")
def list_attendance(
    attendance_date: date | None = None,
    truck_id: str | None = None,
    vendor_id: str | None = None,
    team_id: str | None = None,
    user: CurrentUser = Depends(require_permission("fleet.truck.view")),
    db: Session = Depends(get_db),
) -> list[dict]:
    stmt = select(Attendance).where(Attendance.tenant_id == user.tenant_id)
    if attendance_date:
        stmt = stmt.where(Attendance.attendance_date == attendance_date)
    if truck_id:
        stmt = stmt.where(Attendance.truck_id == truck_id)
    if team_id:
        stmt = stmt.where(Attendance.team_id == team_id)

    rows = db.scalars(stmt.order_by(Attendance.attendance_date.desc())).all()
    truck_stmt = select(Truck).where(Truck.tenant_id == user.tenant_id)
    if user.is_vendor and user.vendor_id:
        truck_stmt = truck_stmt.where(Truck.vendor_id == user.vendor_id)
    elif vendor_id:
        truck_stmt = truck_stmt.where(Truck.vendor_id == vendor_id)
    trucks = {t.id: t for t in db.scalars(truck_stmt).all()}

    rentals = {
        (r.truck_id, r.attendance_date): r
        for r in db.scalars(select(DailyRentalCalculation).where(DailyRentalCalculation.tenant_id == user.tenant_id)).all()
    }

    out = []
    for a in rows:
        if a.truck_id not in trucks:
            continue
        r = rentals.get((a.truck_id, a.attendance_date))
        out.append(
            {
                "id": a.id,
                "attendance_date": a.attendance_date.isoformat(),
                "truck_id": a.truck_id,
                "vehicle_number": trucks[a.truck_id].vehicle_number,
                "vendor_id": trucks[a.truck_id].vendor_id,
                "team_id": a.team_id,
                "status": a.status,
                "opening_odometer_km": float(a.opening_odometer_km) if a.opening_odometer_km is not None else None,
                "closing_odometer_km": float(a.closing_odometer_km) if a.closing_odometer_km is not None else None,
                "daily_km": float(a.daily_km) if a.daily_km is not None else None,
                "consecutive_idle_days": a.consecutive_idle_days,
                "idle_reason_code": a.idle_reason_code,
                "idle_or_absent_reason": a.idle_or_absent_reason,
                "approval_status": a.approval_status,
                "daily_rental": {
                    "contractual_daily_rental": float(r.contractual_daily_rental),
                    "actual_working_rental": float(r.actual_working_rental),
                    "idle_rental": float(r.idle_rental),
                    "absent_deduction": float(r.absent_deduction),
                    "maintenance_deduction": float(r.maintenance_deduction),
                    "breakdown_deduction": float(r.breakdown_deduction),
                    "net_vendor_payable": float(r.net_vendor_payable),
                    "operational_loss": float(r.operational_loss),
                } if r else None,
            }
        )
    return out


@router.get("/attendance/calendar")
def attendance_calendar(
    view: str = "monthly",  # daily, weekly, monthly
    target_date: date | None = None,
    truck_id: str | None = None,
    vendor_id: str | None = None,
    team_id: str | None = None,
    user: CurrentUser = Depends(require_permission("fleet.truck.view")),
    db: Session = Depends(get_db),
) -> dict:
    ref = target_date or date.today()
    if view == "daily":
        start_d, end_d = ref, ref
    elif view == "weekly":
        start_d = ref - timedelta(days=ref.weekday())
        end_d = start_d + timedelta(days=6)
    else:
        start_d = ref.replace(day=1)
        end_d = ref.replace(day=monthrange(ref.year, ref.month)[1])

    truck_stmt = select(Truck).where(Truck.tenant_id == user.tenant_id)
    if user.is_vendor and user.vendor_id:
        truck_stmt = truck_stmt.where(Truck.vendor_id == user.vendor_id)
    elif vendor_id:
        truck_stmt = truck_stmt.where(Truck.vendor_id == vendor_id)
    if truck_id:
        truck_stmt = truck_stmt.where(Truck.id == truck_id)
    if team_id:
        truck_stmt = truck_stmt.where(Truck.team_id == team_id)

    trucks = db.scalars(truck_stmt.order_by(Truck.vehicle_number)).all()
    truck_ids = [t.id for t in trucks]
    vendors = {v.id: v.business_name for v in db.scalars(select(Vendor).where(Vendor.tenant_id == user.tenant_id)).all()}
    teams = {t.id: t.name for t in db.scalars(select(Team).where(Team.tenant_id == user.tenant_id)).all()}

    att_rows = (
        db.scalars(
            select(Attendance).where(
                Attendance.tenant_id == user.tenant_id,
                Attendance.truck_id.in_(truck_ids) if truck_ids else False,
                Attendance.attendance_date >= start_d,
                Attendance.attendance_date <= end_d,
            )
        ).all()
        if truck_ids
        else []
    )
    att_map = {(a.truck_id, a.attendance_date): a for a in att_rows}
    splits_by_att: dict[str, list[dict]] = {}
    if att_rows:
        splits = db.scalars(
            select(AttendanceSplitEvent).where(AttendanceSplitEvent.attendance_id.in_([a.id for a in att_rows]))
        ).all()
        for sp in splits:
            splits_by_att.setdefault(sp.attendance_id, []).append(
                {
                    "id": sp.id,
                    "event_status": sp.event_status,
                    "started_at": sp.started_at.isoformat(),
                    "ended_at": sp.ended_at.isoformat() if sp.ended_at else None,
                    "notes": sp.notes,
                }
            )

    rental_rows = (
        db.scalars(
            select(DailyRentalCalculation).where(
                DailyRentalCalculation.tenant_id == user.tenant_id,
                DailyRentalCalculation.truck_id.in_(truck_ids) if truck_ids else False,
                DailyRentalCalculation.attendance_date >= start_d,
                DailyRentalCalculation.attendance_date <= end_d,
            )
        ).all()
        if truck_ids
        else []
    )
    rental_map = {(r.truck_id, r.attendance_date): r for r in rental_rows}

    days = [
        (start_d + timedelta(days=i)).isoformat()
        for i in range((end_d - start_d).days + 1)
    ]

    matrix = []
    for t in trucks:
        cells = {}
        for d_iso in days:
            d_obj = date.fromisoformat(d_iso)
            a = att_map.get((t.id, d_obj))
            r = rental_map.get((t.id, d_obj))
            if a:
                cells[d_iso] = {
                    "attendance_id": a.id,
                    "status": a.status,
                    "daily_km": float(a.daily_km) if a.daily_km is not None else None,
                    "consecutive_idle_days": a.consecutive_idle_days,
                    "reason": a.idle_or_absent_reason,
                    "split_events": splits_by_att.get(a.id, []),
                    "net_vendor_payable": float(r.net_vendor_payable) if r else None,
                    "operational_loss": float(r.operational_loss) if r else None,
                }
            else:
                cells[d_iso] = None
        matrix.append(
            {
                "truck_id": t.id,
                "vehicle_number": t.vehicle_number,
                "vehicle_type": t.vehicle_type,
                "vendor_id": t.vendor_id,
                "vendor_name": vendors.get(t.vendor_id, ""),
                "team_id": t.team_id,
                "team_name": teams.get(t.team_id, "") if t.team_id else "",
                "cells": cells,
            }
        )

    return {
        "view": view,
        "start_date": start_d.isoformat(),
        "end_date": end_d.isoformat(),
        "days": days,
        "vehicles": matrix,
    }


@router.post("/attendance", status_code=201)
def submit_attendance(
    payload: AttendanceSubmit,
    user: CurrentUser = Depends(require_permission("attendance.submit")),
    db: Session = Depends(get_db),
) -> dict:
    truck = db.get(Truck, payload.truck_id)
    if not truck or truck.tenant_id != user.tenant_id:
        raise HTTPException(status_code=404, detail="Truck not found")

    att_cfg, _ = get_effective_config(
        db,
        tenant_id=user.tenant_id,
        config_group="ATTENDANCE_POLICY",
        config_key="attendance_statuses",
    )
    valid_statuses = {item["code"]: item for item in att_cfg.get("items", []) if item.get("active", True)}
    if payload.status not in valid_statuses:
        raise HTTPException(status_code=422, detail=f"Invalid or disabled attendance status: {payload.status}")

    if (
        payload.opening_odometer_km is not None
        and payload.closing_odometer_km is not None
        and payload.closing_odometer_km < payload.opening_odometer_km
    ):
        raise HTTPException(status_code=422, detail="closing_odometer_km cannot be less than opening_odometer_km")

    status_meta = valid_statuses[payload.status]
    if status_meta.get("requires_reason") and payload.status != "PRESENT_IDLE" and not payload.idle_or_absent_reason:
        raise HTTPException(status_code=422, detail=f"Reason is required for status {payload.status}")

    daily_km = None
    if payload.opening_odometer_km is not None and payload.closing_odometer_km is not None:
        daily_km = q2(payload.closing_odometer_km - payload.opening_odometer_km)
        truck.current_odometer_km = max(Decimal(truck.current_odometer_km), payload.closing_odometer_km)

    consecutive_idle = 0
    if payload.status == "PRESENT_IDLE":
        prev_day = db.scalar(
            select(Attendance).where(
                Attendance.tenant_id == user.tenant_id,
                Attendance.truck_id == truck.id,
                Attendance.attendance_date == payload.attendance_date - timedelta(days=1),
            )
        )
        consecutive_idle = (prev_day.consecutive_idle_days + 1) if (prev_day and prev_day.status == "PRESENT_IDLE") else 1

    eff_team_id = payload.team_id or truck.team_id or user.team_id
    eff_emp_id = payload.assigned_employee_id or truck.assigned_employee_id or user.employee_id

    existing = db.scalar(
        select(Attendance).where(
            Attendance.tenant_id == user.tenant_id,
            Attendance.truck_id == truck.id,
            Attendance.attendance_date == payload.attendance_date,
        )
    )
    if existing:
        existing.status = payload.status
        existing.warehouse_id = payload.warehouse_id or existing.warehouse_id
        existing.team_id = eff_team_id
        existing.linked_trip_id = payload.linked_trip_id or existing.linked_trip_id
        existing.opening_odometer_km = payload.opening_odometer_km
        existing.closing_odometer_km = payload.closing_odometer_km
        existing.daily_km = daily_km
        existing.idle_reason_code = payload.idle_reason_code
        existing.idle_or_absent_reason = payload.idle_or_absent_reason
        existing.idle_started_at = payload.idle_started_at or existing.idle_started_at
        existing.idle_ended_at = payload.idle_ended_at
        existing.consecutive_idle_days = consecutive_idle
        existing.assigned_employee_id = eff_emp_id
        existing.remarks = payload.remarks
        existing.last_modified_by = user.user_id
        rec = existing
    else:
        rec = Attendance(
            tenant_id=user.tenant_id,
            attendance_date=payload.attendance_date,
            truck_id=truck.id,
            warehouse_id=payload.warehouse_id or truck.home_warehouse_id,
            team_id=eff_team_id,
            linked_trip_id=payload.linked_trip_id,
            status=payload.status,
            opening_odometer_km=payload.opening_odometer_km,
            closing_odometer_km=payload.closing_odometer_km,
            daily_km=daily_km,
            idle_reason_code=payload.idle_reason_code,
            idle_or_absent_reason=payload.idle_or_absent_reason,
            idle_started_at=payload.idle_started_at,
            idle_ended_at=payload.idle_ended_at,
            consecutive_idle_days=consecutive_idle,
            assigned_employee_id=eff_emp_id,
            remarks=payload.remarks,
            approval_status="APPROVED",
            submitted_by=user.user_id,
            approved_by=user.user_id,
            last_modified_by=user.user_id,
        )
        db.add(rec)
        db.flush()

    if payload.closing_odometer_km is not None:
        db.add(
            OdometerLog(
                tenant_id=user.tenant_id,
                truck_id=truck.id,
                attendance_id=rec.id,
                reading_km=payload.closing_odometer_km,
                source="ATTENDANCE_CLOSING",
                recorded_by=user.user_id,
            )
        )

    daily_calc = compute_and_upsert_daily_rental(
        db,
        tenant_id=user.tenant_id,
        attendance=rec,
        truck=truck,
        actor_user_id=user.user_id,
    )

    idle_inc = evaluate_idle_threshold(
        db,
        tenant_id=user.tenant_id,
        truck=truck,
        attendance=rec,
        actor_user_id=user.user_id,
    )

    record_audit_log(
        db,
        tenant_id=user.tenant_id,
        actor_user_id=user.user_id,
        actor_role=",".join(user.roles),
        action="ATTENDANCE_RECORD",
        entity_type="ATTENDANCE",
        entity_id=rec.id,
        new_values={"status": rec.status, "date": rec.attendance_date.isoformat(), "truck_id": truck.id},
    )

    db.commit()
    return {
        "id": rec.id,
        "status": rec.status,
        "daily_km": float(rec.daily_km) if rec.daily_km is not None else None,
        "consecutive_idle_days": rec.consecutive_idle_days,
        "idle_incident_id": idle_inc.id if idle_inc else None,
        "daily_rental": {
            "contractual_daily_rental": float(daily_calc.contractual_daily_rental),
            "net_vendor_payable": float(daily_calc.net_vendor_payable),
            "absent_deduction": float(daily_calc.absent_deduction),
            "maintenance_deduction": float(daily_calc.maintenance_deduction),
            "breakdown_deduction": float(daily_calc.breakdown_deduction),
        } if daily_calc else None,
    }


@router.post("/attendance/{attendance_id}/split-events", status_code=201)
def add_attendance_split_event(
    attendance_id: str,
    payload: SplitEventCreate,
    user: CurrentUser = Depends(require_permission("attendance.submit")),
    db: Session = Depends(get_db),
) -> dict:
    att = db.get(Attendance, attendance_id)
    if not att or att.tenant_id != user.tenant_id:
        raise HTTPException(status_code=404, detail="Attendance record not found")

    ev = AttendanceSplitEvent(
        tenant_id=user.tenant_id,
        attendance_id=att.id,
        truck_id=att.truck_id,
        trip_id=payload.trip_id,
        event_status=payload.event_status,
        started_at=payload.started_at,
        ended_at=payload.ended_at,
        odometer_km=payload.odometer_km,
        team_id=att.team_id,
        responsible_employee_id=att.assigned_employee_id or user.employee_id,
        notes=payload.notes,
        created_by=user.user_id,
        last_modified_by=user.user_id,
    )
    db.add(ev)
    db.commit()
    return {"id": ev.id, "attendance_id": att.id, "event_status": ev.event_status}


@router.get("/attendance/idle-alerts")
def list_idle_alerts(
    status: str | None = None,
    truck_id: str | None = None,
    user: CurrentUser = Depends(require_permission("fleet.truck.view")),
    db: Session = Depends(get_db),
) -> list[dict]:
    # Refresh idle checks for trucks currently marked PRESENT_IDLE
    idle_atts = db.scalars(
        select(Attendance).where(
            Attendance.tenant_id == user.tenant_id,
            Attendance.status == "PRESENT_IDLE",
        )
    ).all()
    trucks_map = {t.id: t for t in db.scalars(select(Truck).where(Truck.tenant_id == user.tenant_id)).all()}
    for a in idle_atts:
        if a.truck_id in trucks_map:
            evaluate_idle_threshold(
                db,
                tenant_id=user.tenant_id,
                truck=trucks_map[a.truck_id],
                attendance=a,
                actor_user_id=user.user_id,
            )
    db.commit()

    stmt = select(IdleIncident).where(IdleIncident.tenant_id == user.tenant_id)
    if status:
        stmt = stmt.where(IdleIncident.alert_status == status)
    if truck_id:
        stmt = stmt.where(IdleIncident.truck_id == truck_id)
    rows = db.scalars(stmt.order_by(IdleIncident.idle_started_at.desc())).all()
    emps = {e.id: e.full_name for e in db.scalars(select(Employee).where(Employee.tenant_id == user.tenant_id)).all()}
    teams = {t.id: t.name for t in db.scalars(select(Team).where(Team.tenant_id == user.tenant_id)).all()}

    return [
        {
            "id": r.id,
            "incident_code": r.incident_code,
            "truck_id": r.truck_id,
            "vehicle_number": trucks_map[r.truck_id].vehicle_number if r.truck_id in trucks_map else "",
            "team_id": r.team_id,
            "team_name": teams.get(r.team_id, "") if r.team_id else "",
            "responsible_employee_id": r.responsible_employee_id,
            "responsible_employee_name": emps.get(r.responsible_employee_id, "") if r.responsible_employee_id else "",
            "idle_started_at": r.idle_started_at.isoformat(),
            "idle_ended_at": r.idle_ended_at.isoformat() if r.idle_ended_at else None,
            "duration_hours": float(r.duration_hours),
            "threshold_hours_snapshot": float(r.threshold_hours_snapshot),
            "alert_status": r.alert_status,
            "idle_reason_code": r.idle_reason_code,
            "idle_reason_description": r.idle_reason_description,
        }
        for r in rows
    ]


@router.post("/attendance/idle-alerts/{incident_id}/submit-reason")
def submit_idle_alert_reason(
    incident_id: str,
    payload: IdleReasonSubmit,
    user: CurrentUser = Depends(require_permission("attendance.submit")),
    db: Session = Depends(get_db),
) -> dict:
    inc = db.get(IdleIncident, incident_id)
    if not inc or inc.tenant_id != user.tenant_id:
        raise HTTPException(status_code=404, detail="Idle incident not found")
    try:
        updated = submit_idle_reason(
            db,
            incident=inc,
            reason_code=payload.reason_code,
            description=payload.description,
            actor_user_id=user.user_id,
            idle_ended_at=payload.idle_ended_at,
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    db.commit()
    return {
        "id": updated.id,
        "incident_code": updated.incident_code,
        "alert_status": updated.alert_status,
        "idle_reason_code": updated.idle_reason_code,
        "idle_reason_description": updated.idle_reason_description,
        "duration_hours": float(updated.duration_hours),
    }


@router.get("/attendance/daily-rentals")
def list_daily_rentals(
    truck_id: str | None = None,
    vendor_id: str | None = None,
    team_id: str | None = None,
    user: CurrentUser = Depends(require_permission("fleet.truck.view")),
    db: Session = Depends(get_db),
) -> list[dict]:
    stmt = select(DailyRentalCalculation).where(DailyRentalCalculation.tenant_id == user.tenant_id)
    if user.is_vendor and user.vendor_id:
        stmt = stmt.where(DailyRentalCalculation.vendor_id == user.vendor_id)
    elif vendor_id:
        stmt = stmt.where(DailyRentalCalculation.vendor_id == vendor_id)
    if truck_id:
        stmt = stmt.where(DailyRentalCalculation.truck_id == truck_id)
    if team_id:
        stmt = stmt.where(DailyRentalCalculation.team_id == team_id)

    rows = db.scalars(stmt.order_by(DailyRentalCalculation.attendance_date.desc())).all()
    trucks = {t.id: t.vehicle_number for t in db.scalars(select(Truck).where(Truck.tenant_id == user.tenant_id)).all()}
    vendors = {v.id: v.business_name for v in db.scalars(select(Vendor).where(Vendor.tenant_id == user.tenant_id)).all()}
    return [
        {
            "id": r.id,
            "attendance_date": r.attendance_date.isoformat(),
            "truck_id": r.truck_id,
            "vehicle_number": trucks.get(r.truck_id, ""),
            "vendor_id": r.vendor_id,
            "vendor_name": vendors.get(r.vendor_id, ""),
            "team_id": r.team_id,
            "contract_version_no": r.contract_version_no,
            "attendance_status": r.attendance_status,
            "contractual_daily_rental": float(r.contractual_daily_rental),
            "actual_working_rental": float(r.actual_working_rental),
            "idle_rental": float(r.idle_rental),
            "absent_deduction": float(r.absent_deduction),
            "maintenance_deduction": float(r.maintenance_deduction),
            "breakdown_deduction": float(r.breakdown_deduction),
            "net_vendor_payable": float(r.net_vendor_payable),
            "operational_loss": float(r.operational_loss),
            "debit_note_id": r.debit_note_id,
        }
        for r in rows
    ]


@router.get("/attendance/debit-notes")
def list_debit_notes(
    vendor_id: str | None = None,
    user: CurrentUser = Depends(require_permission("fleet.truck.view")),
    db: Session = Depends(get_db),
) -> list[dict]:
    stmt = select(VendorDebitNote).where(VendorDebitNote.tenant_id == user.tenant_id)
    if user.is_vendor and user.vendor_id:
        stmt = stmt.where(VendorDebitNote.vendor_id == user.vendor_id)
    elif vendor_id:
        stmt = stmt.where(VendorDebitNote.vendor_id == vendor_id)
    rows = db.scalars(stmt.order_by(VendorDebitNote.attendance_date.desc())).all()
    trucks = {t.id: t.vehicle_number for t in db.scalars(select(Truck).where(Truck.tenant_id == user.tenant_id)).all()}
    return [
        {
            "id": d.id,
            "debit_note_code": d.debit_note_code,
            "vendor_id": d.vendor_id,
            "truck_id": d.truck_id,
            "vehicle_number": trucks.get(d.truck_id, ""),
            "attendance_date": d.attendance_date.isoformat(),
            "contract_version_no": d.contract_version_no,
            "reason_type": d.reason_type,
            "amount": float(d.amount),
            "description": d.description,
            "status": d.status,
        }
        for d in rows
    ]


@router.get("/attendance/exceptions")
def attendance_exceptions(
    target_date: date | None = None,
    user: CurrentUser = Depends(require_permission("fleet.truck.view")),
    db: Session = Depends(get_db),
) -> dict:
    d = target_date or date.today()
    active_trucks = db.scalars(
        select(Truck).where(Truck.tenant_id == user.tenant_id, Truck.status == "ACTIVE")
    ).all()
    att_rows = db.scalars(
        select(Attendance).where(Attendance.tenant_id == user.tenant_id, Attendance.attendance_date == d)
    ).all()
    att_map = {a.truck_id: a for a in att_rows}

    missing = []
    idle_ageing = []
    for t in active_trucks:
        a = att_map.get(t.id)
        if not a:
            missing.append({"truck_id": t.id, "vehicle_number": t.vehicle_number, "date": d.isoformat()})
        elif a.status == "PRESENT_IDLE":
            idle_ageing.append(
                {
                    "truck_id": t.id,
                    "vehicle_number": t.vehicle_number,
                    "consecutive_idle_days": a.consecutive_idle_days,
                    "bucket": "3+ days" if a.consecutive_idle_days >= 3 else f"{a.consecutive_idle_days} day(s)",
                    "reason": a.idle_or_absent_reason,
                }
            )

    return {"date": d.isoformat(), "missing_attendance": missing, "idle_trucks": idle_ageing}
