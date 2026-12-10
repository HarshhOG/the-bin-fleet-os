from datetime import date, datetime, timezone
from decimal import Decimal
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.security import CurrentUser, hash_password, require_admin, require_permission
from app.db.session import get_db
from app.models.finance import ExpenseCategory, PeriodLock
from app.models.fleet import Driver, Vendor
from app.models.tenant import Employee, Permission, Role, RolePermission, Team, User, UserRole, Warehouse
from app.services.config_service import get_config_history, list_all_active_configs, update_config_version
from app.services.workflow_engine import record_audit_log

router = APIRouter(prefix="/admin", tags=["Admin Configuration Centre"])


def _assert_tenant_ref(db: Session, model: type, record_id: str | None, tenant_id: str, label: str) -> None:
    if not record_id:
        return
    rec = db.get(model, record_id)
    if not rec or getattr(rec, "tenant_id", None) != tenant_id:
        raise HTTPException(status_code=404, detail=f"{label} not found")


class ConfigUpdateRequest(BaseModel):
    value: dict
    effective_from: datetime | None = None
    effective_to: datetime | None = None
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
    status: str | None = None
    role_codes: list[str] | None = None
    team_id: str | None = None
    is_active: bool | None = None


class RolePermissionsUpdate(BaseModel):
    permission_codes: list[str]


class ExpenseCategoryCreate(BaseModel):
    category_code: str
    category_name: str
    default_liability: str = "COMPANY"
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
        "status": rec.status,
    }


@router.get("/teams")
def list_teams(
    user: CurrentUser = Depends(require_permission("fleet.truck.view")),
    db: Session = Depends(get_db),
) -> list[dict]:
    teams = db.scalars(select(Team).where(Team.tenant_id == user.tenant_id).order_by(Team.name)).all()
    emps = db.scalars(select(Employee).where(Employee.tenant_id == user.tenant_id)).all()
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
    user: CurrentUser = Depends(require_admin),
    db: Session = Depends(get_db),
) -> list[dict]:
    users = db.scalars(select(User).where(User.tenant_id == user.tenant_id).order_by(User.email)).all()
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
            "status": u.status,
            "vendor_id": u.vendor_id,
            "roles": sorted(ur_map.get(u.id, [])),
            "employee_id": emps[u.id].id if u.id in emps else None,
            "employee_code": emps[u.id].employee_code if u.id in emps else None,
            "full_name": emps[u.id].full_name if u.id in emps else u.email,
            "department": emps[u.id].department if u.id in emps else "",
            "designation": emps[u.id].designation if u.id in emps else "",
            "team_id": emps[u.id].team_id if u.id in emps else None,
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
    email = payload.email.strip().lower()
    if db.scalar(select(User).where(User.tenant_id == user.tenant_id, User.email == email)):
        raise HTTPException(status_code=409, detail="User with this email already exists")
    if "SUPER_ADMIN" in payload.role_codes and not user.is_super_admin:
        raise HTTPException(status_code=403, detail="Only Super Admin can assign SUPER_ADMIN role")

    _assert_tenant_ref(db, Team, payload.team_id, user.tenant_id, "Team")
    _assert_tenant_ref(db, Warehouse, payload.primary_warehouse_id, user.tenant_id, "Warehouse")
    _assert_tenant_ref(db, Vendor, payload.vendor_id, user.tenant_id, "Vendor")

    roles = db.scalars(
        select(Role).where(Role.tenant_id == user.tenant_id, Role.role_code.in_(payload.role_codes))
    ).all()
    if not roles:
        raise HTTPException(status_code=422, detail="At least one valid role_code is required")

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
        full_name=payload.full_name,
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
        new_values={"email": email, "roles": [r.role_code for r in roles], "team_id": payload.team_id},
    )
    db.commit()
    return {"id": new_user.id, "employee_id": emp.id, "email": new_user.email, "roles": [r.role_code for r in roles]}


@router.patch("/users/{target_user_id}")
def update_user(
    target_user_id: str,
    payload: UserUpdate,
    user: CurrentUser = Depends(require_admin),
    db: Session = Depends(get_db),
) -> dict:
    target = db.get(User, target_user_id)
    if not target or target.tenant_id != user.tenant_id:
        raise HTTPException(status_code=404, detail="User not found")
    if payload.team_id:
        _assert_tenant_ref(db, Team, payload.team_id, user.tenant_id, "Team")

    if payload.status is not None:
        target.status = payload.status
    emp = db.scalar(select(Employee).where(Employee.user_id == target.id))
    if emp:
        if payload.team_id is not None:
            emp.team_id = payload.team_id or None
        if payload.is_active is not None:
            emp.is_active = payload.is_active
            target.status = "ACTIVE" if payload.is_active else "INACTIVE"

    if payload.role_codes is not None:
        if "SUPER_ADMIN" in payload.role_codes and not user.is_super_admin:
            raise HTTPException(status_code=403, detail="Only Super Admin can assign SUPER_ADMIN role")
        new_roles = db.scalars(
            select(Role).where(Role.tenant_id == user.tenant_id, Role.role_code.in_(payload.role_codes))
        ).all()
        if not new_roles:
            raise HTTPException(status_code=422, detail="No valid roles provided")
        for old_ur in db.scalars(select(UserRole).where(UserRole.user_id == target.id)).all():
            db.delete(old_ur)
        db.flush()
        for r in new_roles:
            db.add(UserRole(user_id=target.id, role_id=r.id))

    record_audit_log(
        db,
        tenant_id=user.tenant_id,
        actor_user_id=user.user_id,
        actor_role=",".join(user.roles),
        action="USER_UPDATE",
        entity_type="USER",
        entity_id=target.id,
        new_values=payload.model_dump(exclude_none=True),
    )
    db.commit()
    return {"id": target.id, "status": target.status}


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
    cat = ExpenseCategory(
        tenant_id=user.tenant_id,
        category_code=payload.category_code.strip().upper(),
        category_name=payload.category_name.strip(),
        default_liability=payload.default_liability,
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
        new_values={"category_code": cat.category_code, "category_name": cat.category_name},
    )
    db.commit()
    return {"id": cat.id, "category_code": cat.category_code, "category_name": cat.category_name}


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
    for field in ("category_name", "default_liability", "requires_receipt", "receipt_threshold_amt", "accounting_code", "is_active"):
        val = getattr(payload, field)
        if val is not None:
            setattr(cat, field, val)
    db.commit()
    return {"id": cat.id, "category_name": cat.category_name, "is_active": cat.is_active}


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
