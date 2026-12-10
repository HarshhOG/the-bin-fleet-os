from datetime import datetime, time, timedelta, timezone
from decimal import Decimal
from zoneinfo import ZoneInfo
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models.ops import OperationalException
from app.models.trip import SLABreach, Trip
from app.services.calculation_engine import q2
from app.services.config_service import get_effective_config, get_effective_config_record


def _to_tz(dt: datetime) -> datetime:
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def resolve_trip_sla_and_transit_config(
    db: Session,
    *,
    tenant_id: str,
    as_of: datetime | None = None,
) -> tuple[dict, str | None]:
    """Resolve SLA defaults merged with Transit Rules when Transit Rules were explicitly updated later."""
    target_dt = _to_tz(as_of or datetime.now(timezone.utc))
    sla_rec = get_effective_config_record(
        db, tenant_id=tenant_id, config_group="SLA_RULES", config_key="sla_defaults", as_of=target_dt
    )
    transit_rec = get_effective_config_record(
        db, tenant_id=tenant_id, config_group="TRANSIT_RULES", config_key="transit_defaults", as_of=target_dt
    )
    sla_cfg, sla_cfg_id = get_effective_config(
        db, tenant_id=tenant_id, config_group="SLA_RULES", config_key="sla_defaults", as_of=target_dt
    )
    merged = dict(sla_cfg)
    if transit_rec is not None:
        transit_newer = (
            sla_rec is None
            or (
                transit_rec.version_no > 1
                and (sla_rec.version_no == 1 or _to_tz(transit_rec.created_at) >= _to_tz(sla_rec.created_at))
            )
        )
        if transit_newer:
            t_val = transit_rec.config_value_json
            if "transit_daily_benchmark_km" in t_val:
                merged["transit_daily_benchmark_km"] = t_val["transit_daily_benchmark_km"]
            if "transit_buffer_hours" in t_val:
                merged["transit_buffer_hours"] = t_val["transit_buffer_hours"]
            merged["transit_config_version_id"] = transit_rec.id
    return merged, sla_cfg_id


def _trip_sla_config(db: Session, trip: Trip) -> tuple[dict, str | None]:
    if trip.sla_config_snapshot_json:
        return dict(trip.sla_config_snapshot_json), trip.sla_config_version_id
    return resolve_trip_sla_and_transit_config(db, tenant_id=trip.tenant_id, as_of=trip.created_at)


def compute_cutoff_deadline(reported_at: datetime, cutoff_hour: int, cutoff_minute: int, after_cutoff_hours: int, tz_name: str) -> datetime:
    tz = ZoneInfo(tz_name or "Asia/Kolkata")
    rep_local = _to_tz(reported_at).astimezone(tz)
    cutoff_local = datetime.combine(rep_local.date(), time(cutoff_hour, cutoff_minute), tzinfo=tz)
    if rep_local < cutoff_local:
        end_of_day = datetime.combine(rep_local.date(), time(23, 59, 59), tzinfo=tz)
        return end_of_day.astimezone(timezone.utc)
    return (rep_local + timedelta(hours=after_cutoff_hours)).astimezone(timezone.utc)


def compute_transit_eta(
    *,
    transit_start: datetime,
    expected_distance_km: Decimal | None,
    sla_cfg: dict,
) -> datetime | None:
    if expected_distance_km is None or Decimal(expected_distance_km) <= Decimal("0"):
        return None
    benchmark_km_per_day = Decimal(str(sla_cfg.get("transit_daily_benchmark_km", 400)))
    if benchmark_km_per_day <= Decimal("0"):
        benchmark_km_per_day = Decimal("400")
    buffer_hours = Decimal(str(sla_cfg.get("transit_buffer_hours", 0)))
    transit_hours = (Decimal(expected_distance_km) / benchmark_km_per_day) * Decimal("24") + buffer_hours
    return _to_tz(transit_start) + timedelta(hours=float(transit_hours))


def _record_breach(
    db: Session,
    *,
    trip: Trip,
    breach_type: str,
    cfg_id: str | None,
    expected_by: datetime,
    actual_at: datetime | None,
    hours_delayed: Decimal,
    details: dict,
) -> SLABreach:
    existing = db.scalar(
        select(SLABreach).where(
            SLABreach.tenant_id == trip.tenant_id,
            SLABreach.trip_id == trip.id,
            SLABreach.breach_type == breach_type,
        )
    )
    if existing:
        existing.expected_by_at = _to_tz(expected_by)
        existing.actual_at = _to_tz(actual_at) if actual_at else None
        existing.hours_delayed = q2(hours_delayed)
        existing.details_json = details
        db.flush()
        return existing

    cnt = db.scalar(select(func.count()).select_from(SLABreach).where(SLABreach.tenant_id == trip.tenant_id)) or 0
    breach = SLABreach(
        tenant_id=trip.tenant_id,
        breach_code=f"SLA-{datetime.now(timezone.utc).year}-{cnt + 1:05d}",
        trip_id=trip.id,
        truck_id=trip.truck_id,
        breach_type=breach_type,
        sla_config_version_id=cfg_id,
        expected_by_at=_to_tz(expected_by),
        actual_at=_to_tz(actual_at) if actual_at else None,
        hours_delayed=q2(hours_delayed),
        responsible_employee_id=trip.responsible_emp_id or trip.load_arranger_emp_id,
        team_id=trip.team_id,
        status="OPEN",
        details_json=details,
    )
    db.add(breach)
    db.flush()

    exc_cnt = db.scalar(select(func.count()).select_from(OperationalException).where(OperationalException.tenant_id == trip.tenant_id)) or 0
    db.add(
        OperationalException(
            tenant_id=trip.tenant_id,
            exception_code=f"EXC-{datetime.now(timezone.utc).year}-{exc_cnt + 1:05d}",
            exception_type=breach_type,
            severity="CRITICAL" if hours_delayed >= Decimal("12") else "HIGH",
            entity_type="TRIP",
            entity_id=trip.id,
            assigned_to_emp_id=trip.responsible_emp_id or trip.load_arranger_emp_id,
            ageing_days=int(hours_delayed // Decimal("24")),
            details_json={"trip_code": trip.trip_code, "breach_type": breach_type, "hours_delayed": str(q2(hours_delayed)), **details},
            status="OPEN",
        )
    )
    db.flush()
    return breach


def evaluate_trip_slas(db: Session, *, trip: Trip, as_of: datetime | None = None) -> dict:
    now = _to_tz(as_of or datetime.now(timezone.utc))
    sla_cfg, cfg_id = _trip_sla_config(db, trip)
    tz_name = str(sla_cfg.get("timezone", "Asia/Kolkata"))

    loading_breached = False
    unloading_breached = False
    transit_breached = False
    next_load_breached = False
    loading_deadline: datetime | None = None
    unloading_deadline: datetime | None = None
    next_load_deadline: datetime | None = None

    if trip.reported_at_loading_at:
        loading_deadline = compute_cutoff_deadline(
            trip.reported_at_loading_at,
            int(sla_cfg.get("loading_cutoff_hour", 16)),
            int(sla_cfg.get("loading_cutoff_minute", 0)),
            int(sla_cfg.get("loading_after_cutoff_hours", 24)),
            tz_name,
        )
        check_dt = _to_tz(trip.vehicle_released_loading_at) if trip.vehicle_released_loading_at else now
        if check_dt > loading_deadline:
            loading_breached = True
            hrs = Decimal(str((check_dt - loading_deadline).total_seconds() / 3600))
            _record_breach(
                db,
                trip=trip,
                breach_type="LOADING_SLA",
                cfg_id=cfg_id,
                expected_by=loading_deadline,
                actual_at=trip.vehicle_released_loading_at,
                hours_delayed=hrs,
                details={"reported_at_loading": _to_tz(trip.reported_at_loading_at).isoformat(), "cutoff_hour": sla_cfg.get("loading_cutoff_hour", 16)},
            )

    if trip.reported_at_unloading_at:
        unloading_deadline = compute_cutoff_deadline(
            trip.reported_at_unloading_at,
            int(sla_cfg.get("unloading_cutoff_hour", 16)),
            int(sla_cfg.get("unloading_cutoff_minute", 0)),
            int(sla_cfg.get("unloading_after_cutoff_hours", 24)),
            tz_name,
        )
        check_dt = _to_tz(trip.vehicle_released_unloading_at) if trip.vehicle_released_unloading_at else now
        if check_dt > unloading_deadline:
            unloading_breached = True
            hrs = Decimal(str((check_dt - unloading_deadline).total_seconds() / 3600))
            _record_breach(
                db,
                trip=trip,
                breach_type="UNLOADING_SLA",
                cfg_id=cfg_id,
                expected_by=unloading_deadline,
                actual_at=trip.vehicle_released_unloading_at,
                hours_delayed=hrs,
                details={"reported_at_unloading": _to_tz(trip.reported_at_unloading_at).isoformat(), "cutoff_hour": sla_cfg.get("unloading_cutoff_hour", 16)},
            )

    transit_start = trip.in_transit_started_at or trip.vehicle_released_loading_at
    if transit_start and trip.expected_distance_km:
        eta = compute_transit_eta(
            transit_start=transit_start,
            expected_distance_km=Decimal(trip.expected_distance_km),
            sla_cfg=sla_cfg,
        )
        if eta:
            trip.expected_arrival_at = eta
            arrival_ref = _to_tz(trip.actual_arrival_at or trip.reported_at_unloading_at) if (trip.actual_arrival_at or trip.reported_at_unloading_at) else now
            if arrival_ref > eta:
                transit_breached = True
                hrs = Decimal(str((arrival_ref - eta).total_seconds() / 3600))
                _record_breach(
                    db,
                    trip=trip,
                    breach_type="TRANSIT_SLA",
                    cfg_id=cfg_id,
                    expected_by=eta,
                    actual_at=trip.actual_arrival_at or trip.reported_at_unloading_at,
                    hours_delayed=hrs,
                    details={
                        "expected_distance_km": str(trip.expected_distance_km),
                        "daily_benchmark_km": sla_cfg.get("transit_daily_benchmark_km", 400),
                        "eta": eta.isoformat(),
                    },
                )

    if trip.vehicle_released_unloading_at:
        next_load_hrs = int(sla_cfg.get("next_load_sla_hours", 24))
        next_load_deadline = _to_tz(trip.vehicle_released_unloading_at) + timedelta(hours=next_load_hrs)
        next_trip = db.scalar(
            select(Trip)
            .where(
                Trip.tenant_id == trip.tenant_id,
                Trip.truck_id == trip.truck_id,
                Trip.id != trip.id,
                Trip.created_at > trip.vehicle_released_unloading_at,
                Trip.operational_status != "CANCELLED",
            )
            .order_by(Trip.created_at.asc())
        )
        check_next_dt = _to_tz(next_trip.created_at) if next_trip else now
        if check_next_dt > next_load_deadline:
            next_load_breached = True
            hrs = Decimal(str((check_next_dt - next_load_deadline).total_seconds() / 3600))
            _record_breach(
                db,
                trip=trip,
                breach_type="NEXT_LOAD_SLA",
                cfg_id=cfg_id,
                expected_by=next_load_deadline,
                actual_at=next_trip.created_at if next_trip else None,
                hours_delayed=hrs,
                details={"next_load_sla_hours": next_load_hrs, "next_trip_code": next_trip.trip_code if next_trip else None},
            )

    db.flush()
    return {
        "trip_id": trip.id,
        "trip_code": trip.trip_code,
        "sla_config_version_id": cfg_id,
        "loading_deadline": loading_deadline.isoformat() if loading_deadline else None,
        "unloading_deadline": unloading_deadline.isoformat() if unloading_deadline else None,
        "expected_arrival_at": trip.expected_arrival_at.isoformat() if trip.expected_arrival_at else None,
        "next_load_deadline": next_load_deadline.isoformat() if next_load_deadline else None,
        "loading_breached": loading_breached,
        "unloading_breached": unloading_breached,
        "transit_breached": transit_breached,
        "next_load_breached": next_load_breached,
    }
