from datetime import datetime, timedelta, timezone
from decimal import Decimal
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models.fleet import Attendance, IdleIncident, Truck
from app.models.ops import AuditLog, OperationalException
from app.services.calculation_engine import q2
from app.services.config_service import get_effective_config


def _tz(dt: datetime) -> datetime:
    return dt.astimezone(timezone.utc) if dt.tzinfo is not None else dt.replace(tzinfo=timezone.utc)


def evaluate_idle_threshold(
    db: Session,
    *,
    tenant_id: str,
    truck: Truck,
    attendance: Attendance,
    actor_user_id: str,
    as_of: datetime | None = None,
) -> IdleIncident | None:
    now = _tz(as_of or datetime.now(timezone.utc))
    idle_cfg, cfg_id = get_effective_config(
        db,
        tenant_id=tenant_id,
        config_group="IDLE_POLICY",
        config_key="idle_defaults",
        as_of=now,
    )
    threshold_hours = Decimal(str(idle_cfg.get("idle_alert_threshold_hours", 24)))

    if attendance.status != "PRESENT_IDLE":
        # Close any active idle incidents when truck returns to working/other state
        open_incidents = db.scalars(
            select(IdleIncident).where(
                IdleIncident.tenant_id == tenant_id,
                IdleIncident.truck_id == truck.id,
                IdleIncident.idle_ended_at.is_(None),
            )
        ).all()
        for inc in open_incidents:
            inc.idle_ended_at = now
            inc.duration_hours = q2(Decimal(str((now - _tz(inc.idle_started_at)).total_seconds() / 3600)))
            inc.last_modified_by = actor_user_id
        db.flush()
        return None

    started_at = _tz(attendance.idle_started_at) if attendance.idle_started_at else _tz(
        datetime.combine(
            attendance.attendance_date - timedelta(days=max(0, attendance.consecutive_idle_days - 1)),
            datetime.min.time(),
            tzinfo=timezone.utc,
        )
    )
    attendance.idle_started_at = started_at

    end_ref = _tz(attendance.idle_ended_at) if attendance.idle_ended_at else now
    elapsed_hours = q2(max(Decimal("0.00"), Decimal(str((end_ref - started_at).total_seconds() / 3600))))
    # Also ensure consecutive_idle_days >= 1 triggers when elapsed >= threshold_hours
    if elapsed_hours < threshold_hours:
        return None

    existing = db.scalar(
        select(IdleIncident).where(
            IdleIncident.tenant_id == tenant_id,
            IdleIncident.truck_id == truck.id,
            IdleIncident.alert_status == "OPEN",
        )
    )
    if existing:
        existing.duration_hours = elapsed_hours
        existing.idle_ended_at = attendance.idle_ended_at
        existing.last_modified_by = actor_user_id
        db.flush()
        return existing

    cnt = db.scalar(select(func.count()).select_from(IdleIncident).where(IdleIncident.tenant_id == tenant_id)) or 0
    inc = IdleIncident(
        tenant_id=tenant_id,
        incident_code=f"IDL-{now.year}-{cnt + 1:05d}",
        truck_id=truck.id,
        vendor_id=truck.vendor_id,
        attendance_id=attendance.id,
        team_id=attendance.team_id or truck.team_id,
        responsible_employee_id=attendance.assigned_employee_id or truck.assigned_employee_id,
        idle_started_at=started_at,
        idle_ended_at=attendance.idle_ended_at,
        duration_hours=elapsed_hours,
        threshold_hours_snapshot=threshold_hours,
        config_version_id=cfg_id,
        alert_status="OPEN",
        created_by=actor_user_id,
        last_modified_by=actor_user_id,
    )
    db.add(inc)
    db.flush()

    exc_cnt = db.scalar(select(func.count()).select_from(OperationalException).where(OperationalException.tenant_id == tenant_id)) or 0
    db.add(
        OperationalException(
            tenant_id=tenant_id,
            exception_code=f"EXC-{now.year}-{exc_cnt + 1:05d}",
            exception_type="IDLE_THRESHOLD_BREACH",
            severity="CRITICAL" if elapsed_hours >= threshold_hours * 2 else "HIGH",
            entity_type="TRUCK",
            entity_id=truck.id,
            assigned_to_emp_id=inc.responsible_employee_id,
            ageing_days=max(1, int(elapsed_hours // Decimal("24"))),
            details_json={
                "incident_code": inc.incident_code,
                "vehicle_number": truck.vehicle_number,
                "duration_hours": str(elapsed_hours),
                "threshold_hours": str(threshold_hours),
            },
            status="OPEN",
        )
    )
    db.flush()
    return inc


def submit_idle_reason(
    db: Session,
    *,
    incident: IdleIncident,
    reason_code: str,
    description: str | None,
    actor_user_id: str,
    idle_ended_at: datetime | None = None,
) -> IdleIncident:
    reasons_cfg, _ = get_effective_config(
        db,
        tenant_id=incident.tenant_id,
        config_group="IDLE_POLICY",
        config_key="idle_reasons",
    )
    valid_reasons = {item["code"]: item for item in reasons_cfg.get("items", []) if item.get("active", True)}
    if reason_code not in valid_reasons:
        raise ValueError(f"Invalid or inactive idle reason code: {reason_code}")

    if valid_reasons[reason_code].get("requires_description") and (not description or not description.strip()):
        raise ValueError(f"Description is mandatory when selecting idle reason '{reason_code}'")

    now = datetime.now(timezone.utc)
    incident.idle_reason_code = reason_code
    incident.idle_reason_description = description.strip() if description else valid_reasons[reason_code].get("label")
    incident.reason_submitted_by = actor_user_id
    incident.reason_submitted_at = now
    incident.last_modified_by = actor_user_id
    if idle_ended_at:
        incident.idle_ended_at = _tz(idle_ended_at)
        incident.duration_hours = q2(Decimal(str((incident.idle_ended_at - _tz(incident.idle_started_at)).total_seconds() / 3600)))
    incident.alert_status = "RESOLVED" if incident.idle_ended_at else "REASON_SUBMITTED"

    if incident.attendance_id:
        att = db.get(Attendance, incident.attendance_id)
        if att:
            att.idle_reason_code = reason_code
            att.idle_or_absent_reason = incident.idle_reason_description
            att.last_modified_by = actor_user_id

    db.add(
        AuditLog(
            tenant_id=incident.tenant_id,
            actor_user_id=actor_user_id,
            action="IDLE_REASON_SUBMITTED",
            entity_type="IDLE_INCIDENT",
            entity_id=incident.id,
            new_values={
                "incident_code": incident.incident_code,
                "reason_code": reason_code,
                "description": incident.idle_reason_description,
                "alert_status": incident.alert_status,
            },
        )
    )
    db.flush()
    return incident
