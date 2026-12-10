from datetime import date, datetime, timezone
from decimal import Decimal
import re
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.security import CurrentUser, hash_password, require_admin, require_permission
from app.db.session import get_db
from app.models.config import SystemConfigVersion
from app.models.finance import (
    ExpenseCategory,
    FinancialObligation,
    LiabilityParty,
    Payment,
    PaymentAllocation,
    PeriodLock,
    Reconciliation,
    TripExpense,
    TripExpenseRevision,
    TripReconciliation,
    VendorLedger,
    VendorSettlement,
    VendorStatement,
)
from app.models.fleet import (
    Attendance,
    AttendanceSplitEvent,
    DailyRentalCalculation,
    Driver,
    IdleIncident,
    OdometerLog,
    Truck,
    TruckContract,
    TruckDocument,
    Vendor,
    VendorDebitNote,
)
from app.models.ops import AuditLog, OperationalException, VerificationChecklist, VerificationItem
from app.models.tenant import Employee, Permission, Role, RolePermission, Team, User, UserRole, Warehouse
from app.models.trip import SLABreach, Trip, TripAssignment, TripDocument, TripMilestone
from app.services.config_service import (
    get_config_history,
    list_all_active_configs,
    restore_config_version,
    update_config_version,
)
from app.services.workflow_engine import record_audit_log

router = APIRouter(prefix="/admin", tags=["Admin Configuration Centre"])


def _assert_tenant_ref(db: Session, model: type, record_id: str | None, tenant_id: str, label: str) -> None:
    if not record_id:
        return
    rec = db.get(model, record_id)
    if not rec or getattr(rec, "tenant_id", None) != tenant_id:
        raise HTTPException(status_code=404, detail=f"{label} not found")


def _slug_code(name: str, fallback: str = "ITEM") -> str:
    cleaned = re.sub(r"[^A-Z0-9]+", "_", name.strip().upper()).strip("_")
    return (cleaned or fallback)[:24]


def _next_unique_code(db: Session, model: type, code_col, tenant_id: str, base_name: str, fallback: str) -> str:  # type: ignore[no-untyped-def]
    base = _slug_code(base_name, fallback=fallback)
    candidate = base
    suffix = 2
    while db.scalar(select(model).where(model.tenant_id == tenant_id, code_col == candidate)):
        candidate = f"{base[:20]}_{suffix}"
        suffix += 1
    return candidate


def _normalize_email(raw: str | None) -> str:
    cleaned = (raw or "").strip().lower()
    if not cleaned or "@" not in cleaned or cleaned.startswith("@") or cleaned.endswith("@"):
        raise HTTPException(status_code=422, detail="Valid email address is required")
    return cleaned


def _get_user_role_codes(db: Session, user_id: str) -> list[str]:
    rows = db.scalars(
        select(Role.role_code).join(UserRole, UserRole.role_id == Role.id).where(UserRole.user_id == user_id)
    ).all()
    return list(dict.fromkeys(rows))


def _count_other_active_super_admins(db: Session, tenant_id: str, exclude_user_id: str) -> int:
    rows = db.scalars(
        select(User.id)
        .distinct()
        .join(UserRole, UserRole.user_id == User.id)
        .join(Role, Role.id == UserRole.role_id)
        .where(
            User.tenant_id == tenant_id,
            User.id != exclude_user_id,
            User.status == "ACTIVE",
            User.deleted_at.is_(None),
            Role.tenant_id == tenant_id,
            Role.role_code == "SUPER_ADMIN",
        )
    ).all()
    return len(rows)


def _user_has_historical_records(db: Session, target: User, emp: Employee | None) -> bool:
    """Detect whether User or linked Employee owns any operational, financial, config, or audit history."""
    user_checks: list[tuple[type, list]] = [
        (Trip, [Trip.created_by, Trip.financially_closed_by, Trip.last_modified_by]),
        (TripMilestone, [TripMilestone.recorded_by]),
        (TripAssignment, [TripAssignment.assigned_by]),
        (TripDocument, [TripDocument.uploaded_by, TripDocument.verified_by]),
        (TripExpense, [TripExpense.submitted_by, TripExpense.verified_by, TripExpense.last_modified_by]),
        (TripExpenseRevision, [TripExpenseRevision.created_by]),
        (TripReconciliation, [TripReconciliation.reconciled_by, TripReconciliation.verified_by]),
        (Payment, [Payment.processed_by, Payment.approved_by, Payment.reconciled_by]),
        (PaymentAllocation, [PaymentAllocation.allocated_by]),
        (VendorSettlement, [VendorSettlement.generated_by, VendorSettlement.approved_by, VendorSettlement.reopened_by]),
        (VendorLedger, [VendorLedger.created_by]),
        (VendorStatement, [VendorStatement.generated_by, VendorStatement.last_modified_by]),
        (Reconciliation, [Reconciliation.reconciled_by]),
        (PeriodLock, [PeriodLock.locked_by, PeriodLock.reopened_by]),
        (VerificationChecklist, [VerificationChecklist.verifier_id]),
        (VerificationItem, [VerificationItem.checked_by]),
        (OperationalException, [OperationalException.resolved_by]),
        (Attendance, [Attendance.submitted_by, Attendance.approved_by, Attendance.last_modified_by]),
        (AttendanceSplitEvent, [AttendanceSplitEvent.created_by, AttendanceSplitEvent.last_modified_by]),
        (IdleIncident, [IdleIncident.reason_submitted_by, IdleIncident.created_by, IdleIncident.last_modified_by]),
        (VendorDebitNote, [VendorDebitNote.created_by, VendorDebitNote.approved_by, VendorDebitNote.last_modified_by]),
        (DailyRentalCalculation, [DailyRentalCalculation.created_by, DailyRentalCalculation.last_modified_by]),
        (OdometerLog, [OdometerLog.recorded_by, OdometerLog.verified_by]),
        (SystemConfigVersion, [SystemConfigVersion.created_by, SystemConfigVersion.approved_by, SystemConfigVersion.last_modified_by]),
        (LiabilityParty, [LiabilityParty.created_by, LiabilityParty.last_modified_by]),
        (Team, [Team.created_by, Team.last_modified_by]),
        (Vendor, [Vendor.created_by, Vendor.last_modified_by]),
        (Truck, [Truck.created_by, Truck.last_modified_by]),
        (TruckDocument, [TruckDocument.uploaded_by]),
        (TruckContract, [TruckContract.approved_by, TruckContract.created_by, TruckContract.last_modified_by]),
        (AuditLog, [AuditLog.actor_user_id, AuditLog.approved_by]),
    ]
    for model, cols in user_checks:
        for col in cols:
            if db.scalar(select(model.id).where(col == target.id).limit(1)):
                return True

    if emp is not None:
        emp_checks: list[tuple[type, list]] = [
            (Trip, [Trip.load_arranger_emp_id, Trip.responsible_emp_id]),
            (TripMilestone, [TripMilestone.employee_id]),
            (TripAssignment, [TripAssignment.employee_id]),
            (SLABreach, [SLABreach.responsible_employee_id]),
            (FinancialObligation, [FinancialObligation.employee_id]),
            (Payment, [Payment.linked_employee_id]),
            (VendorLedger, [VendorLedger.employee_id]),
            (Truck, [Truck.assigned_employee_id]),
            (Attendance, [Attendance.assigned_employee_id]),
            (AttendanceSplitEvent, [AttendanceSplitEvent.responsible_employee_id]),
            (IdleIncident, [IdleIncident.responsible_employee_id]),
            (VendorDebitNote, [VendorDebitNote.responsible_employee_id]),
            (DailyRentalCalculation, [DailyRentalCalculation.responsible_employee_id]),
            (OperationalException, [OperationalException.assigned_to_emp_id, OperationalException.escalated_to_emp_id]),
            (Team, [Team.team_lead_emp_id]),
            (Employee, [Employee.reporting_manager_id]),
        ]
        for model, cols in emp_checks:
            for col in cols:
                if db.scalar(select(model.id).where(col == emp.id).limit(1)):
                    return True
    return False


class ConfigUpdateRequest(BaseModel):
    value: dict
    effective_from: datetime | None = None
    effective_to: datetime | None = None
    change_reason: str | None = None


class ConfigRestoreRequest(BaseModel):
    effective_from: datetime | None = None
    change_reason: str | None = None


class TeamCreate(BaseModel):
    team_code: str
    name: str
    department: str = "Logistics Operations"
    team_lead_emp_id: str | None = None
    warehouse_id: str | None = None


class TeamUpdate(BaseModel):
    name: str | None = None
    department: str | None = None
    team_lead_emp_id: str | None = None
    warehouse_id: str | None = None
    is_active: bool | None = None


class UserCreate(BaseModel):
    email: str
    password: str
    full_name: str
    employee_code: str | None = None
    department: str = "Operations"
    designation: str = "Logistics Executive"
    phone: str = "9800000000"
    role_codes: list[str]
    team_id: str | None = None
    primary_warehouse_id: str | None = None
    vendor_id: str | None = None


class UserUpdate(BaseModel):
    full_name: str | None = None
    email: str | None = None
    phone: str | None = None
    department: str | None = None
    designation: str | None = None
    status: str | None = None
    role_codes: list[str] | None = None
    team_id: str | None = None
    primary_warehouse_id: str | None = None
    vendor_id: str | None = None
    is_active: bool | None = None


class RolePermissionsUpdate(BaseModel):
    permission_codes: list[str]


class ExpenseCategoryCreate(BaseModel):
    category_name: str
    category_code: str | None = None
    default_liability: str | None = None
    requires_receipt: bool = True
    receipt_threshold_amt: Decimal = Decimal("0.00")
    accounting_code: str | None = None


class ExpenseCategoryUpdate(BaseModel):
    category_name: str | None = None
    default_liability: str | None = None
    requires_receipt: bool | None = None
    receipt_threshold_amt: Decimal | None = None
    accounting_code: str | None = None
    is_active: bool | None = None


class LiabilityPartyCreate(BaseModel):
    party_name: str
    party_code: str | None = None
    party_type: str = "OTHER"
    description: str | None = None


class LiabilityPartyUpdate(BaseModel):
    party_name: str | None = None
    party_type: str | None = None
    description: str | None = None
    is_active: bool | None = None


class DriverCreate(BaseModel):
    driver_code: str
    full_name: str
    mobile: str
    license_number: str
    license_expiry: date | None = None
    vendor_id: str | None = None


class PeriodLockRequest(BaseModel):
    billing_year: int
    billing_month: int
    is_locked: bool
    reason: str | None = None


@router.get("/configs")
def admin_list_configs(
    user: CurrentUser = Depends(require_permission("fleet.truck.view")),
    db: Session = Depends(get_db),
) -> list[dict]:
    return list_all_active_configs(db, tenant_id=user.tenant_id)


@router.get("/configs/history")
def admin_config_history(
    config_group: str | None = None,
    config_key: str | None = None,
    user: CurrentUser = Depends(require_admin),
    db: Session = Depends(get_db),
) -> list[dict]:
    return get_config_history(
        db,
        tenant_id=user.tenant_id,
        config_group=config_group,
        config_key=config_key,
    )


@router.put("/configs/{config_group}/{config_key}")
def admin_update_config(
    config_group: str,
    config_key: str,
    payload: ConfigUpdateRequest,
    user: CurrentUser = Depends(require_admin),
    db: Session = Depends(get_db),
) -> dict:
    try:
        rec = update_config_version(
            db,
            tenant_id=user.tenant_id,
            config_group=config_group,
            config_key=config_key,
            new_value=payload.value,
            effective_from=payload.effective_from,
            effective_to=payload.effective_to,
            change_reason=payload.change_reason,
            actor_user_id=user.user_id,
            actor_role=",".join(user.roles),
            approved_by=user.user_id,
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    db.commit()
    return {
        "id": rec.id,
        "config_group": rec.config_group,
        "config_key": rec.config_key,
        "version_no": rec.version_no,
        "effective_from": rec.effective_from.isoformat(),
        "effective_to": rec.effective_to.isoformat() if rec.effective_to else None,
        "value": rec.config_value_json,
        "previous_value": rec.previous_value_json,
        "change_reason": rec.change_reason,
        "status": rec.status,
    }


@router.post("/configs/history/{version_id}/restore")
def admin_restore_config_version(
    version_id: str,
    payload: ConfigRestoreRequest | None = None,
    user: CurrentUser = Depends(require_admin),
    db: Session = Depends(get_db),
) -> dict:
    req = payload or ConfigRestoreRequest()
    try:
        rec = restore_config_version(
            db,
            tenant_id=user.tenant_id,
            version_id=version_id,
            effective_from=req.effective_from,
            change_reason=req.change_reason,
            actor_user_id=user.user_id,
            actor_role=",".join(user.roles),
        )
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    db.commit()
    return {
        "id": rec.id,
        "config_group": rec.config_group,
        "config_key": rec.config_key,
        "version_no": rec.version_no,
        "effective_from": rec.effective_from.isoformat(),
        "effective_to": rec.effective_to.isoformat() if rec.effective_to else None,
        "value": rec.config_value_json,
        "previous_value": rec.previous_value_json,
        "change_reason": rec.change_reason,
        "status": rec.status,
    }


@router.get("/teams")
def list_teams(
    user: CurrentUser = Depends(require_permission("fleet.truck.view")),
    db: Session = Depends(get_db),
) -> list[dict]:
    teams = db.scalars(select(Team).where(Team.tenant_id == user.tenant_id).order_by(Team.name)).all()
    emps = db.scalars(select(Employee).where(Employee.tenant_id == user.tenant_id, Employee.is_active.is_(True))).all()
    emp_map = {e.id: e.full_name for e in emps}
    member_counts: dict[str, int] = {}
    for e in emps:
        if e.team_id:
            member_counts[e.team_id] = member_counts.get(e.team_id, 0) + 1
    return [
        {
            "id": t.id,
            "team_code": t.team_code,
            "name": t.name,
            "department": t.department,
            "team_lead_emp_id": t.team_lead_emp_id,
            "team_lead_name": emp_map.get(t.team_lead_emp_id) if t.team_lead_emp_id else None,
            "warehouse_id": t.warehouse_id,
            "member_count": member_counts.get(t.id, 0),
            "is_active": t.is_active,
        }
        for t in teams
    ]


@router.post("/teams", status_code=201)
def create_team(
    payload: TeamCreate,
    user: CurrentUser = Depends(require_admin),
    db: Session = Depends(get_db),
) -> dict:
    _assert_tenant_ref(db, Employee, payload.team_lead_emp_id, user.tenant_id, "Team lead employee")
    _assert_tenant_ref(db, Warehouse, payload.warehouse_id, user.tenant_id, "Warehouse")
    team = Team(
        tenant_id=user.tenant_id,
        team_code=payload.team_code.strip().upper(),
        name=payload.name.strip(),
        department=payload.department,
        team_lead_emp_id=payload.team_lead_emp_id,
        warehouse_id=payload.warehouse_id,
        is_active=True,
        created_by=user.user_id,
        last_modified_by=user.user_id,
    )
    db.add(team)
    db.flush()
    record_audit_log(
        db,
        tenant_id=user.tenant_id,
        actor_user_id=user.user_id,
        actor_role=",".join(user.roles),
        action="CREATE",
        entity_type="TEAM",
        entity_id=team.id,
        new_values={"team_code": team.team_code, "name": team.name},
    )
    db.commit()
    return {"id": team.id, "team_code": team.team_code, "name": team.name}


@router.patch("/teams/{team_id}")
def update_team(
    team_id: str,
    payload: TeamUpdate,
    user: CurrentUser = Depends(require_admin),
    db: Session = Depends(get_db),
) -> dict:
    team = db.get(Team, team_id)
    if not team or team.tenant_id != user.tenant_id:
        raise HTTPException(status_code=404, detail="Team not found")
    _assert_tenant_ref(db, Employee, payload.team_lead_emp_id, user.tenant_id, "Team lead employee")
    _assert_tenant_ref(db, Warehouse, payload.warehouse_id, user.tenant_id, "Warehouse")
    for field in ("name", "department", "team_lead_emp_id", "warehouse_id", "is_active"):
        val = getattr(payload, field)
        if val is not None:
            setattr(team, field, val)
    team.last_modified_by = user.user_id
    db.commit()
    return {"id": team.id, "name": team.name, "is_active": team.is_active}


@router.get("/roles")
def list_roles_and_permissions(
    user: CurrentUser = Depends(require_admin),
    db: Session = Depends(get_db),
) -> dict:
    roles = db.scalars(select(Role).where(Role.tenant_id == user.tenant_id).order_by(Role.role_code)).all()
    perms = db.scalars(select(Permission).order_by(Permission.permission_code)).all()
    perm_by_id = {p.id: p.permission_code for p in perms}
    rp_rows = db.scalars(select(RolePermission).where(RolePermission.role_id.in_([r.id for r in roles]))).all() if roles else []
    rp_map: dict[str, list[str]] = {}
    for rp in rp_rows:
        if rp.permission_id in perm_by_id:
            rp_map.setdefault(rp.role_id, []).append(perm_by_id[rp.permission_id])

    return {
        "roles": [
            {
                "id": r.id,
                "role_code": r.role_code,
                "role_name": r.role_name,
                "description": r.description,
                "permissions": sorted(rp_map.get(r.id, [])),
            }
            for r in roles
        ],
        "all_permissions": [
            {"code": p.permission_code, "module": p.module_name, "action": p.action_name}
            for p in perms
        ],
    }


@router.put("/roles/{role_id}/permissions")
def update_role_permissions(
    role_id: str,
    payload: RolePermissionsUpdate,
    user: CurrentUser = Depends(require_admin),
    db: Session = Depends(get_db),
) -> dict:
    if not user.is_super_admin and "ADMIN" not in user.roles and "TENANT_ADMIN" not in user.roles:
        raise HTTPException(status_code=403, detail="Only Super Admin or Admin can modify role permissions")
    role = db.get(Role, role_id)
    if not role or role.tenant_id != user.tenant_id:
        raise HTTPException(status_code=404, detail="Role not found")
    if role.role_code == "SUPER_ADMIN" and not user.is_super_admin:
        raise HTTPException(status_code=403, detail="Only Super Admin can modify SUPER_ADMIN role")

    perms = db.scalars(select(Permission).where(Permission.permission_code.in_(payload.permission_codes))).all()
    old_rps = db.scalars(select(RolePermission).where(RolePermission.role_id == role.id)).all()
    for old_rp in old_rps:
        db.delete(old_rp)
    db.flush()
    for p in perms:
        db.add(RolePermission(role_id=role.id, permission_id=p.id))

    record_audit_log(
        db,
        tenant_id=user.tenant_id,
        actor_user_id=user.user_id,
        actor_role=",".join(user.roles),
        action="ROLE_PERMISSIONS_UPDATE",
        entity_type="ROLE",
        entity_id=role.id,
        new_values={"role_code": role.role_code, "permissions": [p.permission_code for p in perms]},
    )
    db.commit()
    return {"role_id": role.id, "role_code": role.role_code, "permissions": sorted(p.permission_code for p in perms)}


@router.get("/users")
def list_users(
    include_deleted: bool = False,
    user: CurrentUser = Depends(require_admin),
    db: Session = Depends(get_db),
) -> list[dict]:
    stmt = select(User).where(User.tenant_id == user.tenant_id)
    if not include_deleted:
        stmt = stmt.where(User.deleted_at.is_(None))
    users = db.scalars(stmt.order_by(User.email)).all()
    emps = {e.user_id: e for e in db.scalars(select(Employee).where(Employee.tenant_id == user.tenant_id)).all() if e.user_id}
    roles = {r.id: r.role_code for r in db.scalars(select(Role).where(Role.tenant_id == user.tenant_id)).all()}
    teams = {t.id: t.name for t in db.scalars(select(Team).where(Team.tenant_id == user.tenant_id)).all()}
    ur_rows = db.scalars(select(UserRole).where(UserRole.user_id.in_([u.id for u in users]))).all() if users else []
    ur_map: dict[str, list[str]] = {}
    for ur in ur_rows:
        if ur.role_id in roles:
            ur_map.setdefault(ur.user_id, []).append(roles[ur.role_id])

    return [
        {
            "id": u.id,
            "email": u.email,
            "phone": u.phone or (emps[u.id].phone if u.id in emps else ""),
            "status": u.status,
            "deleted_at": u.deleted_at.isoformat() if u.deleted_at else None,
            "vendor_id": u.vendor_id,
            "roles": sorted(ur_map.get(u.id, [])),
            "employee_id": emps[u.id].id if u.id in emps else None,
            "employee_code": emps[u.id].employee_code if u.id in emps else None,
            "full_name": emps[u.id].full_name if u.id in emps else u.email,
            "department": emps[u.id].department if u.id in emps else "",
            "designation": emps[u.id].designation if u.id in emps else "",
            "team_id": emps[u.id].team_id if u.id in emps else None,
            "primary_warehouse_id": emps[u.id].primary_warehouse_id if u.id in emps else None,
            "team_name": teams.get(emps[u.id].team_id) if (u.id in emps and emps[u.id].team_id) else None,
            "is_active": emps[u.id].is_active if u.id in emps else (u.status == "ACTIVE"),
        }
        for u in users
    ]


@router.post("/users", status_code=201)
def create_user(
    payload: UserCreate,
    user: CurrentUser = Depends(require_admin),
    db: Session = Depends(get_db),
) -> dict:
    email = _normalize_email(payload.email)
    if not payload.password or len(payload.password.strip()) < 8:
        raise HTTPException(status_code=422, detail="Password must be at least 8 characters long")
    full_name = payload.full_name.strip()
    if not full_name:
        raise HTTPException(status_code=422, detail="Full name is required")
    if db.scalar(select(User).where(User.tenant_id == user.tenant_id, User.email == email)):
        raise HTTPException(status_code=409, detail="User with this email already exists")

    requested_roles = list(dict.fromkeys(r.strip() for r in payload.role_codes if r.strip()))
    if not requested_roles:
        raise HTTPException(status_code=422, detail="At least one valid role_code is required")
    if "SUPER_ADMIN" in requested_roles and not user.is_super_admin:
        raise HTTPException(status_code=403, detail="Only Super Admin can assign SUPER_ADMIN role")

    _assert_tenant_ref(db, Team, payload.team_id, user.tenant_id, "Team")
    _assert_tenant_ref(db, Warehouse, payload.primary_warehouse_id, user.tenant_id, "Warehouse")
    _assert_tenant_ref(db, Vendor, payload.vendor_id, user.tenant_id, "Vendor")

    roles = db.scalars(
        select(Role).where(Role.tenant_id == user.tenant_id, Role.role_code.in_(requested_roles))
    ).all()
    if len(roles) != len(requested_roles):
        raise HTTPException(status_code=422, detail="One or more role_codes are invalid")

    new_user = User(
        tenant_id=user.tenant_id,
        email=email,
        phone=payload.phone,
        password_hash=hash_password(payload.password),
        status="ACTIVE",
        vendor_id=payload.vendor_id,
    )
    db.add(new_user)
    db.flush()

    for r in roles:
        db.add(UserRole(user_id=new_user.id, role_id=r.id))

    emp_count = db.scalar(select(func.count()).select_from(Employee).where(Employee.tenant_id == user.tenant_id)) or 0
    emp = Employee(
        tenant_id=user.tenant_id,
        user_id=new_user.id,
        employee_code=payload.employee_code or f"EMP-{emp_count + 1:03d}",
        full_name=full_name,
        department=payload.department,
        designation=payload.designation,
        phone=payload.phone,
        email=email,
        team_id=payload.team_id,
        primary_warehouse_id=payload.primary_warehouse_id,
        is_active=True,
    )
    db.add(emp)
    db.flush()

    record_audit_log(
        db,
        tenant_id=user.tenant_id,
        actor_user_id=user.user_id,
        actor_role=",".join(user.roles),
        action="USER_CREATE",
        entity_type="USER",
        entity_id=new_user.id,
        new_values={
            "email": email,
            "full_name": full_name,
            "roles": sorted(r.role_code for r in roles),
            "team_id": payload.team_id,
        },
    )
    db.commit()
    return {"id": new_user.id, "employee_id": emp.id, "email": new_user.email, "roles": sorted(r.role_code for r in roles)}


@router.patch("/users/{target_user_id}")
def update_user(
    target_user_id: str,
    payload: UserUpdate,
    user: CurrentUser = Depends(require_admin),
    db: Session = Depends(get_db),
) -> dict:
    target = db.get(User, target_user_id)
    if not target or target.tenant_id != user.tenant_id or target.deleted_at is not None:
        raise HTTPException(status_code=404, detail="User not found")

    emp = db.scalar(select(Employee).where(Employee.user_id == target.id))
    current_roles = _get_user_role_codes(db, target.id)
    target_is_super = "SUPER_ADMIN" in current_roles
    if target_is_super and not user.is_super_admin:
        raise HTTPException(status_code=403, detail="Only Super Admin can modify a SUPER_ADMIN account")

    old_values = {
        "email": target.email,
        "phone": target.phone,
        "status": target.status,
        "vendor_id": target.vendor_id,
        "roles": sorted(current_roles),
        "full_name": emp.full_name if emp else None,
        "department": emp.department if emp else None,
        "designation": emp.designation if emp else None,
        "team_id": emp.team_id if emp else None,
        "primary_warehouse_id": emp.primary_warehouse_id if emp else None,
    }

    normalized_email: str | None = None
    if payload.email is not None:
        normalized_email = _normalize_email(payload.email)
        dup = db.scalar(
            select(User).where(
                User.tenant_id == user.tenant_id,
                User.email == normalized_email,
                User.id != target.id,
            )
        )
        if dup:
            raise HTTPException(status_code=409, detail="Another user with this email already exists")

    team_id_clean = (payload.team_id.strip() or None) if payload.team_id is not None else None
    wh_id_clean = (payload.primary_warehouse_id.strip() or None) if payload.primary_warehouse_id is not None else None
    vendor_id_clean = (payload.vendor_id.strip() or None) if payload.vendor_id is not None else None

    if team_id_clean:
        _assert_tenant_ref(db, Team, team_id_clean, user.tenant_id, "Team")
    if wh_id_clean:
        _assert_tenant_ref(db, Warehouse, wh_id_clean, user.tenant_id, "Warehouse")
    if vendor_id_clean:
        _assert_tenant_ref(db, Vendor, vendor_id_clean, user.tenant_id, "Vendor")

    requested_roles: list[str] | None = None
    new_roles_objs: list[Role] = []
    if payload.role_codes is not None:
        requested_roles = list(dict.fromkeys(r.strip() for r in payload.role_codes if r.strip()))
        if not requested_roles:
            raise HTTPException(status_code=422, detail="At least one valid role_code is required")
        if "SUPER_ADMIN" in requested_roles and not user.is_super_admin:
            raise HTTPException(status_code=403, detail="Only Super Admin can assign SUPER_ADMIN role")
        new_roles_objs = list(
            db.scalars(
                select(Role).where(Role.tenant_id == user.tenant_id, Role.role_code.in_(requested_roles))
            ).all()
        )
        if len(new_roles_objs) != len(requested_roles):
            raise HTTPException(status_code=422, detail="No valid roles provided")

    next_status = target.status
    if payload.status is not None:
        next_status = payload.status.strip().upper()
        if next_status not in ("ACTIVE", "INACTIVE", "SUSPENDED"):
            raise HTTPException(status_code=422, detail="Status must be ACTIVE, INACTIVE, or SUSPENDED")
    if payload.is_active is not None:
        next_status = "ACTIVE" if payload.is_active else "INACTIVE"

    next_roles = requested_roles if requested_roles is not None else current_roles
    if target.status == "ACTIVE" and target_is_super:
        removing_super = "SUPER_ADMIN" not in next_roles
        deactivating = next_status != "ACTIVE"
        if (removing_super or deactivating) and _count_other_active_super_admins(db, user.tenant_id, target.id) == 0:
            raise HTTPException(
                status_code=422,
                detail="Cannot deactivate or remove SUPER_ADMIN role from the last active Super Admin",
            )

    revoke_session = False
    if normalized_email is not None and normalized_email != target.email:
        target.email = normalized_email
        if emp:
            emp.email = normalized_email
        revoke_session = True
    if payload.phone is not None:
        target.phone = payload.phone.strip() or None
        if emp and payload.phone.strip():
            emp.phone = payload.phone.strip()
    if payload.vendor_id is not None:
        target.vendor_id = vendor_id_clean
    if next_status != target.status:
        target.status = next_status
        if next_status != "ACTIVE":
            revoke_session = True

    if emp:
        if payload.full_name is not None:
            cleaned_name = payload.full_name.strip()
            if not cleaned_name:
                raise HTTPException(status_code=422, detail="Full name cannot be empty")
            emp.full_name = cleaned_name
        if payload.department is not None:
            emp.department = payload.department.strip() or emp.department
        if payload.designation is not None:
            emp.designation = payload.designation.strip() or emp.designation
        if payload.team_id is not None:
            emp.team_id = team_id_clean
        if payload.primary_warehouse_id is not None:
            emp.primary_warehouse_id = wh_id_clean
        emp.is_active = next_status == "ACTIVE"
        emp.deactivated_on = None if next_status == "ACTIVE" else date.today()

    if requested_roles is not None:
        if sorted(requested_roles) != sorted(current_roles):
            revoke_session = True
        for old_ur in db.scalars(select(UserRole).where(UserRole.user_id == target.id)).all():
            db.delete(old_ur)
        db.flush()
        for r in new_roles_objs:
            db.add(UserRole(user_id=target.id, role_id=r.id))

    if revoke_session:
        target.token_version += 1

    new_values = {
        "email": target.email,
        "phone": target.phone,
        "status": target.status,
        "vendor_id": target.vendor_id,
        "roles": sorted(next_roles),
        "full_name": emp.full_name if emp else None,
        "department": emp.department if emp else None,
        "designation": emp.designation if emp else None,
        "team_id": emp.team_id if emp else None,
        "primary_warehouse_id": emp.primary_warehouse_id if emp else None,
        "session_revoked": revoke_session,
    }
    record_audit_log(
        db,
        tenant_id=user.tenant_id,
        actor_user_id=user.user_id,
        actor_role=",".join(user.roles),
        action="USER_UPDATE",
        entity_type="USER",
        entity_id=target.id,
        old_values=old_values,
        new_values=new_values,
    )
    db.commit()
    return {
        "id": target.id,
        "email": target.email,
        "full_name": emp.full_name if emp else target.email,
        "status": target.status,
        "roles": sorted(next_roles),
        "team_id": emp.team_id if emp else None,
        "session_revoked": revoke_session,
    }


@router.delete("/users/{target_user_id}")
def delete_or_deactivate_user(
    target_user_id: str,
    user: CurrentUser = Depends(require_admin),
    db: Session = Depends(get_db),
) -> dict:
    target = db.get(User, target_user_id)
    if not target or target.tenant_id != user.tenant_id or target.deleted_at is not None:
        raise HTTPException(status_code=404, detail="User not found")

    roles = _get_user_role_codes(db, target.id)
    target_is_super = "SUPER_ADMIN" in roles
    if target_is_super and not user.is_super_admin:
        raise HTTPException(status_code=403, detail="Only Super Admin can delete or deactivate a SUPER_ADMIN user")
    if target.status == "ACTIVE" and target_is_super and _count_other_active_super_admins(db, user.tenant_id, target.id) == 0:
        raise HTTPException(
            status_code=422,
            detail="Cannot delete or deactivate the last active Super Admin",
        )

    emp = db.scalar(select(Employee).where(Employee.user_id == target.id))
    has_history = _user_has_historical_records(db, target, emp)
    old_values = {
        "email": target.email,
        "status": target.status,
        "roles": sorted(roles),
        "full_name": emp.full_name if emp else None,
    }

    if has_history:
        now = datetime.now(timezone.utc)
        target.status = "INACTIVE"
        target.deleted_at = now
        target.token_version += 1
        if emp:
            emp.is_active = False
            emp.deactivated_on = date.today()
        record_audit_log(
            db,
            tenant_id=user.tenant_id,
            actor_user_id=user.user_id,
            actor_role=",".join(user.roles),
            action="USER_SOFT_DELETE",
            entity_type="USER",
            entity_id=target.id,
            old_values=old_values,
            new_values={"status": "INACTIVE", "deleted_at": now.isoformat(), "deletion_mode": "SOFT_DELETE"},
            reason="Deactivated & access revoked while preserving historical attribution",
        )
        db.commit()
        return {
            "id": target.id,
            "deletion_mode": "SOFT_DELETE",
            "status": target.status,
            "historical_attribution_preserved": True,
        }

    for ur in db.scalars(select(UserRole).where(UserRole.user_id == target.id)).all():
        db.delete(ur)
    if emp:
        db.delete(emp)
    db.flush()
    db.delete(target)
    record_audit_log(
        db,
        tenant_id=user.tenant_id,
        actor_user_id=user.user_id,
        actor_role=",".join(user.roles),
        action="USER_DELETE",
        entity_type="USER",
        entity_id=target_user_id,
        old_values=old_values,
        new_values={"deletion_mode": "HARD_DELETE"},
    )
    db.commit()
    return {
        "id": target_user_id,
        "deletion_mode": "HARD_DELETE",
        "status": "DELETED",
        "historical_attribution_preserved": False,
    }


@router.get("/expense-categories")
def admin_list_expense_categories(
    user: CurrentUser = Depends(require_permission("fleet.truck.view")),
    db: Session = Depends(get_db),
) -> list[dict]:
    rows = db.scalars(
        select(ExpenseCategory)
        .where(ExpenseCategory.tenant_id == user.tenant_id)
        .order_by(ExpenseCategory.category_name)
    ).all()
    return [
        {
            "id": c.id,
            "category_code": c.category_code,
            "category_name": c.category_name,
            "default_liability": c.default_liability,
            "requires_receipt": c.requires_receipt,
            "receipt_threshold_amt": float(c.receipt_threshold_amt),
            "accounting_code": c.accounting_code,
            "is_active": c.is_active,
        }
        for c in rows
    ]


@router.post("/expense-categories", status_code=201)
def admin_create_expense_category(
    payload: ExpenseCategoryCreate,
    user: CurrentUser = Depends(require_admin),
    db: Session = Depends(get_db),
) -> dict:
    name = payload.category_name.strip()
    if not name:
        raise HTTPException(status_code=422, detail="Category name is required")

    if payload.category_code and payload.category_code.strip():
        code = payload.category_code.strip().upper()
        if db.scalar(
            select(ExpenseCategory).where(
                ExpenseCategory.tenant_id == user.tenant_id,
                ExpenseCategory.category_code == code,
            )
        ):
            raise HTTPException(status_code=409, detail="Expense category code already exists")
    else:
        code = _next_unique_code(db, ExpenseCategory, ExpenseCategory.category_code, user.tenant_id, name, "CAT")

    cat = ExpenseCategory(
        tenant_id=user.tenant_id,
        category_code=code,
        category_name=name,
        default_liability=None,
        requires_receipt=payload.requires_receipt,
        receipt_threshold_amt=payload.receipt_threshold_amt,
        accounting_code=payload.accounting_code,
        is_active=True,
    )
    db.add(cat)
    db.flush()
    record_audit_log(
        db,
        tenant_id=user.tenant_id,
        actor_user_id=user.user_id,
        actor_role=",".join(user.roles),
        action="CREATE",
        entity_type="EXPENSE_CATEGORY",
        entity_id=cat.id,
        new_values={
            "category_code": cat.category_code,
            "category_name": cat.category_name,
            "default_liability": None,
        },
    )
    db.commit()
    return {
        "id": cat.id,
        "category_code": cat.category_code,
        "category_name": cat.category_name,
        "default_liability": cat.default_liability,
        "is_active": cat.is_active,
    }


@router.patch("/expense-categories/{cat_id}")
def admin_update_expense_category(
    cat_id: str,
    payload: ExpenseCategoryUpdate,
    user: CurrentUser = Depends(require_admin),
    db: Session = Depends(get_db),
) -> dict:
    cat = db.get(ExpenseCategory, cat_id)
    if not cat or cat.tenant_id != user.tenant_id:
        raise HTTPException(status_code=404, detail="Expense category not found")
    old_values = {
        "category_name": cat.category_name,
        "default_liability": cat.default_liability,
        "requires_receipt": cat.requires_receipt,
        "accounting_code": cat.accounting_code,
        "is_active": cat.is_active,
    }
    if payload.category_name is not None:
        cleaned = payload.category_name.strip()
        if not cleaned:
            raise HTTPException(status_code=422, detail="Category name cannot be empty")
        cat.category_name = cleaned
    if payload.default_liability is not None:
        cat.default_liability = payload.default_liability.strip() or None
    for field in ("requires_receipt", "receipt_threshold_amt", "accounting_code", "is_active"):
        val = getattr(payload, field)
        if val is not None:
            setattr(cat, field, val)
    record_audit_log(
        db,
        tenant_id=user.tenant_id,
        actor_user_id=user.user_id,
        actor_role=",".join(user.roles),
        action="UPDATE",
        entity_type="EXPENSE_CATEGORY",
        entity_id=cat.id,
        old_values=old_values,
        new_values={
            "category_name": cat.category_name,
            "default_liability": cat.default_liability,
            "requires_receipt": cat.requires_receipt,
            "accounting_code": cat.accounting_code,
            "is_active": cat.is_active,
        },
    )
    db.commit()
    return {
        "id": cat.id,
        "category_code": cat.category_code,
        "category_name": cat.category_name,
        "default_liability": cat.default_liability,
        "is_active": cat.is_active,
    }


@router.get("/liability-parties")
def admin_list_liability_parties(
    user: CurrentUser = Depends(require_permission("fleet.truck.view")),
    db: Session = Depends(get_db),
) -> list[dict]:
    rows = db.scalars(
        select(LiabilityParty)
        .where(LiabilityParty.tenant_id == user.tenant_id)
        .order_by(LiabilityParty.party_name.asc())
    ).all()
    return [
        {
            "id": p.id,
            "party_code": p.party_code,
            "party_name": p.party_name,
            "party_type": p.party_type,
            "description": p.description,
            "is_system": p.is_system,
            "is_active": p.is_active,
        }
        for p in rows
    ]


@router.post("/liability-parties", status_code=201)
def admin_create_liability_party(
    payload: LiabilityPartyCreate,
    user: CurrentUser = Depends(require_admin),
    db: Session = Depends(get_db),
) -> dict:
    name = payload.party_name.strip()
    if not name:
        raise HTTPException(status_code=422, detail="Liability party name is required")

    if payload.party_code and payload.party_code.strip():
        code = payload.party_code.strip().upper()
        if db.scalar(
            select(LiabilityParty).where(
                LiabilityParty.tenant_id == user.tenant_id,
                LiabilityParty.party_code == code,
            )
        ):
            raise HTTPException(status_code=409, detail="Liability party code already exists")
    else:
        code = _next_unique_code(db, LiabilityParty, LiabilityParty.party_code, user.tenant_id, name, "PARTY")

    party_type = (payload.party_type or "OTHER").strip().upper()
    lp = LiabilityParty(
        tenant_id=user.tenant_id,
        party_code=code,
        party_name=name,
        party_type=party_type,
        description=payload.description.strip() if payload.description else None,
        is_system=False,
        is_active=True,
        created_by=user.user_id,
        last_modified_by=user.user_id,
    )
    db.add(lp)
    db.flush()
    record_audit_log(
        db,
        tenant_id=user.tenant_id,
        actor_user_id=user.user_id,
        actor_role=",".join(user.roles),
        action="CREATE",
        entity_type="LIABILITY_PARTY",
        entity_id=lp.id,
        new_values={"party_code": lp.party_code, "party_name": lp.party_name, "party_type": lp.party_type},
    )
    db.commit()
    return {
        "id": lp.id,
        "party_code": lp.party_code,
        "party_name": lp.party_name,
        "party_type": lp.party_type,
        "description": lp.description,
        "is_system": lp.is_system,
        "is_active": lp.is_active,
    }


@router.patch("/liability-parties/{party_id}")
def admin_update_liability_party(
    party_id: str,
    payload: LiabilityPartyUpdate,
    user: CurrentUser = Depends(require_admin),
    db: Session = Depends(get_db),
) -> dict:
    lp = db.get(LiabilityParty, party_id)
    if not lp or lp.tenant_id != user.tenant_id:
        raise HTTPException(status_code=404, detail="Liability party not found")
    old_values = {
        "party_name": lp.party_name,
        "party_type": lp.party_type,
        "description": lp.description,
        "is_active": lp.is_active,
    }
    if payload.party_name is not None:
        cleaned = payload.party_name.strip()
        if not cleaned:
            raise HTTPException(status_code=422, detail="Liability party name cannot be empty")
        lp.party_name = cleaned
    if payload.party_type is not None and payload.party_type.strip():
        lp.party_type = payload.party_type.strip().upper()
    if payload.description is not None:
        lp.description = payload.description.strip() or None
    if payload.is_active is not None:
        lp.is_active = payload.is_active
    lp.last_modified_by = user.user_id

    record_audit_log(
        db,
        tenant_id=user.tenant_id,
        actor_user_id=user.user_id,
        actor_role=",".join(user.roles),
        action="UPDATE",
        entity_type="LIABILITY_PARTY",
        entity_id=lp.id,
        old_values=old_values,
        new_values={
            "party_name": lp.party_name,
            "party_type": lp.party_type,
            "description": lp.description,
            "is_active": lp.is_active,
        },
    )
    db.commit()
    return {
        "id": lp.id,
        "party_code": lp.party_code,
        "party_name": lp.party_name,
        "party_type": lp.party_type,
        "description": lp.description,
        "is_system": lp.is_system,
        "is_active": lp.is_active,
    }


@router.post("/drivers", status_code=201)
def admin_create_driver(
    payload: DriverCreate,
    user: CurrentUser = Depends(require_permission("fleet.truck.manage")),
    db: Session = Depends(get_db),
) -> dict:
    _assert_tenant_ref(db, Vendor, payload.vendor_id, user.tenant_id, "Vendor")
    drv = Driver(tenant_id=user.tenant_id, **payload.model_dump(), is_active=True)
    db.add(drv)
    db.commit()
    return {"id": drv.id, "driver_code": drv.driver_code, "full_name": drv.full_name}


@router.get("/period-locks")
def list_period_locks(
    user: CurrentUser = Depends(require_admin),
    db: Session = Depends(get_db),
) -> list[dict]:
    locks = db.scalars(
        select(PeriodLock)
        .where(PeriodLock.tenant_id == user.tenant_id)
        .order_by(PeriodLock.billing_year.desc(), PeriodLock.billing_month.desc())
    ).all()
    return [
        {
            "id": l.id,
            "billing_year": l.billing_year,
            "billing_month": l.billing_month,
            "is_locked": l.is_locked,
            "locked_at": l.locked_at.isoformat(),
            "reopen_reason": l.reopen_reason,
        }
        for l in locks
    ]


@router.post("/period-locks")
def toggle_period_lock(
    payload: PeriodLockRequest,
    user: CurrentUser = Depends(require_admin),
    db: Session = Depends(get_db),
) -> dict:
    existing = db.scalar(
        select(PeriodLock).where(
            PeriodLock.tenant_id == user.tenant_id,
            PeriodLock.billing_year == payload.billing_year,
            PeriodLock.billing_month == payload.billing_month,
        )
    )
    now = datetime.now(timezone.utc)
    if existing:
        existing.is_locked = payload.is_locked
        if not payload.is_locked:
            existing.reopened_by = user.user_id
            existing.reopened_at = now
            existing.reopen_reason = payload.reason
    else:
        existing = PeriodLock(
            tenant_id=user.tenant_id,
            billing_year=payload.billing_year,
            billing_month=payload.billing_month,
            is_locked=payload.is_locked,
            locked_by=user.user_id,
            locked_at=now,
        )
        db.add(existing)
    db.commit()
    return {"billing_year": existing.billing_year, "billing_month": existing.billing_month, "is_locked": existing.is_locked}
