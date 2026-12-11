from copy import deepcopy
from datetime import datetime, timezone
from typing import Any
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.config import SystemConfigVersion
from app.models.ops import AuditLog
from app.models.tenant import Employee, User

DEFAULT_CONFIG_SEEDS: list[tuple[str, str, dict[str, Any]]] = [
    (
        "SLA_RULES",
        "sla_defaults",
        {
            "loading_cutoff_hour": 16,
            "loading_cutoff_minute": 0,
            "loading_after_cutoff_hours": 24,
            "unloading_cutoff_hour": 16,
            "unloading_cutoff_minute": 0,
            "unloading_after_cutoff_hours": 24,
            "next_load_sla_hours": 24,
            "transit_daily_benchmark_km": 400,
            "transit_buffer_hours": 0,
            "timezone": "Asia/Kolkata",
        },
    ),
    (
        "TRANSIT_RULES",
        "transit_defaults",
        {
            "transit_daily_benchmark_km": 400,
            "transit_buffer_hours": 0,
            "gps_discrepancy_km_threshold": 10.0,
            "timezone": "Asia/Kolkata",
        },
    ),
    (
        "IDLE_POLICY",
        "idle_defaults",
        {
            "idle_alert_threshold_hours": 24,
            "require_reason_for_idle": True,
            "keep_alert_open_until_reason": True,
        },
    ),
    (
        "IDLE_POLICY",
        "idle_reasons",
        {
            "items": [
                {"code": "NO_LOAD_AVAILABLE", "label": "No load available", "requires_description": False, "active": True},
                {"code": "VENDOR_ISSUE", "label": "Vendor issue", "requires_description": False, "active": True},
                {"code": "DRIVER_UNAVAILABLE", "label": "Driver unavailable", "requires_description": False, "active": True},
                {"code": "VEHICLE_BREAKDOWN", "label": "Vehicle breakdown", "requires_description": False, "active": True},
                {"code": "WAREHOUSE_DELAY", "label": "Warehouse delay", "requires_description": False, "active": True},
                {"code": "OPERATIONAL_PLANNING_ISSUE", "label": "Operational planning issue", "requires_description": False, "active": True},
                {"code": "OTHER", "label": "Other", "requires_description": True, "active": True},
            ]
        },
    ),
    (
        "ATTENDANCE_POLICY",
        "attendance_statuses",
        {
            "items": [
                {"code": "PRESENT_WORKING", "label": "Present Working", "counts_as_working": True, "requires_reason": False, "active": True},
                {"code": "PRESENT_IDLE", "label": "Present Idle", "counts_as_working": False, "requires_reason": True, "active": True},
                {"code": "ABSENT", "label": "Absent", "counts_as_working": False, "requires_reason": True, "active": True},
                {"code": "MAINTENANCE", "label": "Maintenance", "counts_as_working": False, "requires_reason": True, "active": True},
                {"code": "BREAKDOWN", "label": "Breakdown", "counts_as_working": False, "requires_reason": True, "active": True},
                {"code": "UNDER_LOADING", "label": "Under Loading", "counts_as_working": True, "requires_reason": False, "active": True},
                {"code": "IN_TRANSIT", "label": "In Transit", "counts_as_working": True, "requires_reason": False, "active": True},
                {"code": "UNDER_UNLOADING", "label": "Under Unloading", "counts_as_working": True, "requires_reason": False, "active": True},
                {"code": "STANDBY", "label": "Standby", "counts_as_working": False, "requires_reason": True, "active": True},
            ]
        },
    ),
    (
        "PAYMENT_TERMS",
        "payment_terms",
        {
            "items": [
                {"code": "TO_PAY", "label": "To Pay", "active": True},
                {"code": "BILL_TO_PAY", "label": "Bill To Pay", "active": True},
                {"code": "PAID", "label": "Paid", "active": True},
                {"code": "CREDIT", "label": "Credit", "active": True},
                {"code": "CUSTOM", "label": "Custom", "active": True},
            ]
        },
    ),
    (
        "COLLECTION_PARTIES",
        "collection_and_payment_parties",
        {
            "collection_owners": [
                {"code": "VENDOR", "label": "Vendor", "active": True},
                {"code": "LOGISTICS_TEAM", "label": "Logistics Team", "active": True},
                {"code": "COMPANY", "label": "Company", "active": True},
                {"code": "OTHER", "label": "Other Assigned Party", "active": True},
            ],
            "paid_by_parties": [
                {"code": "VENDOR", "label": "Vendor", "active": True},
                {"code": "COMPANY", "label": "Company", "active": True},
                {"code": "EMPLOYEE", "label": "Employee", "active": True},
                {"code": "DRIVER", "label": "Driver", "active": True},
                {"code": "OTHER", "label": "Other", "active": True},
            ],
            "responsible_parties": [
                {"code": "VENDOR", "label": "Vendor", "active": True},
                {"code": "COMPANY", "label": "Company", "active": True},
                {"code": "EMPLOYEE", "label": "Employee", "active": True},
                {"code": "DRIVER", "label": "Driver", "active": True},
                {"code": "CUSTOMER", "label": "Customer", "active": True},
                {"code": "OTHER", "label": "Other", "active": True},
            ],
        },
    ),
    (
        "VEHICLE_TYPES",
        "vehicle_types",
        {
            "items": [
                {"code": "14FT", "label": "14 FT Open/Closed", "default_tonnage": 3.5, "active": True},
                {"code": "17FT", "label": "17 FT Container", "default_tonnage": 5.5, "active": True},
                {"code": "22FT", "label": "22 FT Container", "default_tonnage": 9.5, "active": True},
                {"code": "32FT_SXL", "label": "32 FT Single Axle", "default_tonnage": 14.0, "active": True},
                {"code": "REEFER", "label": "Reefer Cold Chain", "default_tonnage": 7.0, "active": True},
            ]
        },
    ),
    (
        "FINANCIAL_RULES",
        "financial_defaults",
        {
            "default_tds_rate_pct": 1.0,
            "default_credit_days": 30,
            "default_contract_period_days": 30,
            "gps_discrepancy_km_threshold": 10.0,
            "gps_discrepancy_pct_threshold": 5.0,
            "only_approved_expenses_create_obligations": True,
            "allow_over_allocation": False,
        },
    ),
    (
        "APPROVAL_WORKFLOWS",
        "approval_rules",
        {
            "require_maker_checker_payments": True,
            "require_maker_checker_settlements": True,
            "require_central_ops_expense_verification": True,
            "require_admin_approval_for_config": False,
        },
    ),
    (
        "NOTIFICATION_RULES",
        "notification_thresholds",
        {
            "idle_warning_hours": 18,
            "idle_critical_hours": 24,
            "sla_pre_breach_warning_hours": 2,
            "popup_on_open_idle_alert": True,
        },
    ),
    (
        "COMPANY_DETAILS",
        "company_profile",
        {
            "brand_name": "THE BIN",
            "philosophy": "QUESTION. SIMPLIFY. BUILD.",
            "legal_name": "THE BIN Fleet Operations Pvt Ltd",
            "gstin": "29AABCT1234F1Z5",
            "support_email": "ops@thebin.in",
            "currency_code": "INR",
            "timezone": "Asia/Kolkata",
        },
    ),
    (
        "REPORTING_PERIOD",
        "financial_reporting",
        {
            "fiscal_year_start_month": 4,
            "default_billing_cycle": "MONTHLY",
            "auto_lock_on_settlement_approval": False,
        },
    ),
]

_DEFAULT_SEEDS_MAP: dict[tuple[str, str], dict[str, Any]] = {
    (group, key): value for group, key, value in DEFAULT_CONFIG_SEEDS
}


def seed_default_configs(db: Session, *, tenant_id: str, created_by: str | None = None) -> None:
    effective_start = datetime(2025, 1, 1, tzinfo=timezone.utc)
    for group, key, value in DEFAULT_CONFIG_SEEDS:
        existing = db.scalar(
            select(SystemConfigVersion).where(
                SystemConfigVersion.tenant_id == tenant_id,
                SystemConfigVersion.config_group == group,
                SystemConfigVersion.config_key == key,
            )
        )
        if not existing:
            db.add(
                SystemConfigVersion(
                    tenant_id=tenant_id,
                    config_group=group,
                    config_key=key,
                    version_no=1,
                    effective_from=effective_start,
                    effective_to=None,
                    config_value_json=value,
                    previous_value_json=None,
                    change_reason="Initial system default seed",
                    status="ACTIVE",
                    created_by=created_by,
                    approved_by=created_by,
                    approved_at=datetime.now(timezone.utc),
                    last_modified_by=created_by,
                )
            )
    db.flush()


def _ensure_tz(dt: datetime) -> datetime:
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def _pick_effective_row(
    rows: list[SystemConfigVersion],
    target_dt: datetime,
) -> SystemConfigVersion | None:
    for row in rows:
        eff_from = _ensure_tz(row.effective_from)
        eff_to = _ensure_tz(row.effective_to) if row.effective_to else None
        if eff_from <= target_dt and (eff_to is None or eff_to >= target_dt):
            return row
    for row in rows:
        if row.status == "ACTIVE":
            return row
    return rows[0] if rows else None


def get_effective_config_record(
    db: Session,
    *,
    tenant_id: str,
    config_group: str,
    config_key: str,
    as_of: datetime | None = None,
) -> SystemConfigVersion | None:
    target_dt = _ensure_tz(as_of or datetime.now(timezone.utc))
    rows = db.scalars(
        select(SystemConfigVersion)
        .where(
            SystemConfigVersion.tenant_id == tenant_id,
            SystemConfigVersion.config_group == config_group,
            SystemConfigVersion.config_key == config_key,
            SystemConfigVersion.status.in_(["ACTIVE", "SUPERSEDED"]),
        )
        .order_by(SystemConfigVersion.effective_from.desc(), SystemConfigVersion.version_no.desc())
    ).all()
    return _pick_effective_row(list(rows), target_dt)


def get_effective_config(
    db: Session,
    *,
    tenant_id: str,
    config_group: str,
    config_key: str,
    as_of: datetime | None = None,
) -> tuple[dict[str, Any], str | None]:
    rec = get_effective_config_record(
        db,
        tenant_id=tenant_id,
        config_group=config_group,
        config_key=config_key,
        as_of=as_of,
    )
    if rec:
        return dict(rec.config_value_json), rec.id
    default_val = _DEFAULT_SEEDS_MAP.get((config_group, config_key))
    if default_val is not None:
        return dict(default_val), None
    return {}, None


def get_effective_configs_bulk(
    db: Session,
    *,
    tenant_id: str,
    keys: list[tuple[str, str]],
    as_of: datetime | None = None,
) -> dict[tuple[str, str], tuple[dict[str, Any], str | None]]:
    """Resolve multiple effective configs for a tenant in one SQL query."""
    if not keys:
        return {}
    target_dt = _ensure_tz(as_of or datetime.now(timezone.utc))
    wanted_groups = sorted({g for g, _ in keys})
    rows = db.scalars(
        select(SystemConfigVersion)
        .where(
            SystemConfigVersion.tenant_id == tenant_id,
            SystemConfigVersion.config_group.in_(wanted_groups),
            SystemConfigVersion.status.in_(["ACTIVE", "SUPERSEDED"]),
        )
        .order_by(SystemConfigVersion.effective_from.desc(), SystemConfigVersion.version_no.desc())
    ).all()

    grouped: dict[tuple[str, str], list[SystemConfigVersion]] = {}
    for row in rows:
        grouped.setdefault((row.config_group, row.config_key), []).append(row)

    out: dict[tuple[str, str], tuple[dict[str, Any], str | None]] = {}
    for pair in keys:
        rec = _pick_effective_row(grouped.get(pair, []), target_dt)
        if rec:
            out[pair] = (dict(rec.config_value_json), rec.id)
        else:
            default_val = _DEFAULT_SEEDS_MAP.get(pair)
            out[pair] = (dict(default_val), None) if default_val is not None else ({}, None)
    return out


def update_config_version(
    db: Session,
    *,
    tenant_id: str,
    config_group: str,
    config_key: str,
    new_value: dict[str, Any],
    effective_from: datetime | None,
    effective_to: datetime | None,
    change_reason: str | None,
    actor_user_id: str,
    actor_role: str,
    approved_by: str | None = None,
    audit_action: str = "CONFIG_UPDATE",
) -> SystemConfigVersion:
    eff_from = _ensure_tz(effective_from or datetime.now(timezone.utc))
    eff_to = _ensure_tz(effective_to) if effective_to else None
    if eff_to and eff_to < eff_from:
        raise ValueError("effective_to cannot precede effective_from")

    existing_rows = db.scalars(
        select(SystemConfigVersion)
        .where(
            SystemConfigVersion.tenant_id == tenant_id,
            SystemConfigVersion.config_group == config_group,
            SystemConfigVersion.config_key == config_key,
        )
        .order_by(SystemConfigVersion.version_no.desc())
    ).all()

    prev_latest = existing_rows[0] if existing_rows else None
    max_ver = prev_latest.version_no if prev_latest else 0
    active_prev = next((r for r in existing_rows if r.status == "ACTIVE"), prev_latest)
    previous_val = deepcopy(active_prev.config_value_json) if active_prev else None

    for old in existing_rows:
        if old.status == "ACTIVE":
            old_from = _ensure_tz(old.effective_from)
            old_to = _ensure_tz(old.effective_to) if old.effective_to else None
            if old_from < eff_from and (old_to is None or old_to >= eff_from):
                old.effective_to = eff_from
            old.status = "SUPERSEDED"
            old.last_modified_by = actor_user_id

    rec = SystemConfigVersion(
        tenant_id=tenant_id,
        config_group=config_group,
        config_key=config_key,
        version_no=max_ver + 1,
        effective_from=eff_from,
        effective_to=eff_to,
        config_value_json=deepcopy(new_value),
        previous_value_json=previous_val,
        change_reason=(change_reason or "").strip() or "Admin configuration update",
        status="ACTIVE",
        created_by=actor_user_id,
        approved_by=approved_by or actor_user_id,
        approved_at=datetime.now(timezone.utc),
        last_modified_by=actor_user_id,
    )
    db.add(rec)
    db.flush()

    db.add(
        AuditLog(
            tenant_id=tenant_id,
            actor_user_id=actor_user_id,
            actor_role=actor_role,
            action=audit_action,
            entity_type="SYSTEM_CONFIG",
            entity_id=rec.id,
            old_values=previous_val,
            new_values=deepcopy(new_value),
            reason=rec.change_reason,
            approved_by=rec.approved_by,
        )
    )
    db.flush()
    return rec


def restore_config_version(
    db: Session,
    *,
    tenant_id: str,
    version_id: str,
    effective_from: datetime | None,
    change_reason: str | None,
    actor_user_id: str,
    actor_role: str,
) -> SystemConfigVersion:
    """Create a new ACTIVE version from a historical snapshot without overwriting history."""
    source = db.get(SystemConfigVersion, version_id)
    if not source or source.tenant_id != tenant_id:
        raise LookupError("Configuration version not found")

    reason = (change_reason or "").strip() or f"Restored from v{source.version_no}"
    return update_config_version(
        db,
        tenant_id=tenant_id,
        config_group=source.config_group,
        config_key=source.config_key,
        new_value=deepcopy(source.config_value_json),
        effective_from=effective_from or datetime.now(timezone.utc),
        effective_to=None,
        change_reason=reason,
        actor_user_id=actor_user_id,
        actor_role=actor_role,
        approved_by=actor_user_id,
        audit_action="CONFIG_RESTORE",
    )


def _resolve_actor_labels(db: Session, rows: list[SystemConfigVersion]) -> dict[str, tuple[str, str]]:
    user_ids = list({r.created_by for r in rows if r.created_by})
    if not user_ids:
        return {}
    user_rows = db.execute(
        select(User.id, User.email, Employee.full_name)
        .outerjoin(Employee, Employee.user_id == User.id)
        .where(User.id.in_(user_ids))
    ).all()
    return {uid: (full_name or email, email) for uid, email, full_name in user_rows}


def list_all_active_configs(db: Session, *, tenant_id: str) -> list[dict[str, Any]]:
    rows = list(
        db.scalars(
            select(SystemConfigVersion)
            .where(SystemConfigVersion.tenant_id == tenant_id, SystemConfigVersion.status == "ACTIVE")
            .order_by(SystemConfigVersion.config_group.asc(), SystemConfigVersion.config_key.asc())
        ).all()
    )
    actors = _resolve_actor_labels(db, rows)
    return [
        {
            "id": r.id,
            "config_group": r.config_group,
            "config_key": r.config_key,
            "version_no": r.version_no,
            "effective_from": r.effective_from.isoformat(),
            "effective_to": r.effective_to.isoformat() if r.effective_to else None,
            "value": r.config_value_json,
            "previous_value": r.previous_value_json,
            "change_reason": r.change_reason,
            "status": r.status,
            "created_by": r.created_by,
            "created_by_name": actors[r.created_by][0] if r.created_by and r.created_by in actors else None,
            "created_by_email": actors[r.created_by][1] if r.created_by and r.created_by in actors else None,
            "approved_by": r.approved_by,
            "created_at": r.created_at.isoformat(),
            "updated_at": r.updated_at.isoformat(),
        }
        for r in rows
    ]


def get_config_history(
    db: Session,
    *,
    tenant_id: str,
    config_group: str | None = None,
    config_key: str | None = None,
) -> list[dict[str, Any]]:
    stmt = select(SystemConfigVersion).where(SystemConfigVersion.tenant_id == tenant_id)
    if config_group:
        stmt = stmt.where(SystemConfigVersion.config_group == config_group)
    if config_key:
        stmt = stmt.where(SystemConfigVersion.config_key == config_key)
    rows = list(
        db.scalars(stmt.order_by(SystemConfigVersion.created_at.desc(), SystemConfigVersion.version_no.desc())).all()
    )
    actors = _resolve_actor_labels(db, rows)
    return [
        {
            "id": r.id,
            "config_group": r.config_group,
            "config_key": r.config_key,
            "version_no": r.version_no,
            "effective_from": r.effective_from.isoformat(),
            "effective_to": r.effective_to.isoformat() if r.effective_to else None,
            "value": r.config_value_json,
            "previous_value": r.previous_value_json,
            "change_reason": r.change_reason,
            "status": r.status,
            "created_by": r.created_by,
            "created_by_name": actors[r.created_by][0] if r.created_by and r.created_by in actors else None,
            "created_by_email": actors[r.created_by][1] if r.created_by and r.created_by in actors else None,
            "approved_by": r.approved_by,
            "created_at": r.created_at.isoformat(),
            "updated_at": r.updated_at.isoformat(),
        }
        for r in rows
    ]
