from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.security import (
    CurrentUser,
    create_access_token,
    get_current_user,
    verify_password,
)
from app.db.session import get_db
from app.models.finance import ExpenseCategory, PaymentMode
from app.models.fleet import Customer, Driver
from app.models.ops import AuditLog
from app.models.tenant import Employee, Permission, Role, RolePermission, Team, Tenant, User, UserRole, Warehouse
from app.services.config_service import get_effective_config

router = APIRouter(tags=["Auth & Masters"])


class LoginRequest(BaseModel):
    email: str
    password: str
    tenant_code: str | None = None


@router.post("/auth/login")
def login(payload: LoginRequest, db: Session = Depends(get_db)) -> dict:
    stmt = select(User).where(User.email == payload.email.strip().lower())
    if payload.tenant_code:
        tenant = db.scalar(select(Tenant).where(Tenant.tenant_code == payload.tenant_code))
        if not tenant:
            raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid tenant or credentials")
        stmt = stmt.where(User.tenant_id == tenant.id)

    user = db.scalar(stmt)
    if not user or not verify_password(payload.password, user.password_hash):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid email or password")
    if user.status != "ACTIVE":
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=f"Account is {user.status}")

    roles_rows = db.scalars(
        select(Role).join(UserRole, UserRole.role_id == Role.id).where(UserRole.user_id == user.id)
    ).all()
    role_codes = [r.role_code for r in roles_rows]
    role_ids = [r.id for r in roles_rows]

    perm_codes: list[str] = []
    if role_ids:
        perms = db.scalars(
            select(Permission)
            .join(RolePermission, RolePermission.permission_id == Permission.id)
            .where(RolePermission.role_id.in_(role_ids))
        ).all()
        perm_codes = sorted({p.permission_code for p in perms})

    emp = db.scalar(select(Employee).where(Employee.user_id == user.id))
    tenant = db.get(Tenant, user.tenant_id)
    token = create_access_token(
        user_id=user.id,
        tenant_id=user.tenant_id,
        employee_id=emp.id if emp else None,
        team_id=emp.team_id if emp else None,
        vendor_id=user.vendor_id,
        email=user.email,
        roles=role_codes,
        permissions=perm_codes,
    )
    return {
        "access_token": token,
        "token_type": "bearer",
        "user": {
            "id": user.id,
            "email": user.email,
            "tenant_id": user.tenant_id,
            "tenant_name": tenant.display_name if tenant else "THE BIN",
            "employee_id": emp.id if emp else None,
            "team_id": emp.team_id if emp else None,
            "vendor_id": user.vendor_id,
            "full_name": emp.full_name if emp else user.email,
            "designation": emp.designation if emp else "",
            "roles": role_codes,
            "permissions": perm_codes,
        },
    }


@router.get("/auth/me")
def get_me(user: CurrentUser = Depends(get_current_user), db: Session = Depends(get_db)) -> dict:
    emp = db.get(Employee, user.employee_id) if user.employee_id else None
    return {
        "user_id": user.user_id,
        "tenant_id": user.tenant_id,
        "employee_id": user.employee_id,
        "team_id": user.team_id,
        "vendor_id": user.vendor_id,
        "full_name": emp.full_name if emp else user.email,
        "designation": emp.designation if emp else "",
        "email": user.email,
        "roles": list(user.roles),
        "permissions": sorted(user.permissions),
    }


@router.get("/masters/bootstrap")
def get_masters_bootstrap(user: CurrentUser = Depends(get_current_user), db: Session = Depends(get_db)) -> dict:
    warehouses = db.scalars(select(Warehouse).where(Warehouse.tenant_id == user.tenant_id)).all()
    teams = db.scalars(select(Team).where(Team.tenant_id == user.tenant_id, Team.is_active.is_(True))).all()
    employees = db.scalars(select(Employee).where(Employee.tenant_id == user.tenant_id, Employee.is_active.is_(True))).all()
    customers = db.scalars(select(Customer).where(Customer.tenant_id == user.tenant_id)).all()
    drivers = db.scalars(select(Driver).where(Driver.tenant_id == user.tenant_id, Driver.is_active.is_(True))).all()
    categories = db.scalars(
        select(ExpenseCategory).where(ExpenseCategory.tenant_id == user.tenant_id, ExpenseCategory.is_active.is_(True))
    ).all()
    payment_modes = db.scalars(select(PaymentMode).where(PaymentMode.tenant_id == user.tenant_id)).all()

    att_cfg, _ = get_effective_config(db, tenant_id=user.tenant_id, config_group="ATTENDANCE_POLICY", config_key="attendance_statuses")
    idle_reasons_cfg, _ = get_effective_config(db, tenant_id=user.tenant_id, config_group="IDLE_POLICY", config_key="idle_reasons")
    pay_terms_cfg, _ = get_effective_config(db, tenant_id=user.tenant_id, config_group="PAYMENT_TERMS", config_key="payment_terms")
    parties_cfg, _ = get_effective_config(db, tenant_id=user.tenant_id, config_group="COLLECTION_PARTIES", config_key="collection_and_payment_parties")
    veh_types_cfg, _ = get_effective_config(db, tenant_id=user.tenant_id, config_group="VEHICLE_TYPES", config_key="vehicle_types")
    sla_cfg, _ = get_effective_config(db, tenant_id=user.tenant_id, config_group="SLA_RULES", config_key="sla_defaults")

    return {
        "warehouses": [{"id": w.id, "code": w.warehouse_code, "name": w.name, "city": w.city} for w in warehouses],
        "teams": [{"id": t.id, "code": t.team_code, "name": t.name, "department": t.department} for t in teams],
        "employees": [
            {
                "id": e.id,
                "code": e.employee_code,
                "full_name": e.full_name,
                "department": e.department,
                "designation": e.designation,
                "team_id": e.team_id,
                "is_active": e.is_active,
            }
            for e in employees
        ],
        "customers": [{"id": c.id, "code": c.customer_code, "name": c.legal_name} for c in customers],
        "drivers": [
            {"id": d.id, "code": d.driver_code, "full_name": d.full_name, "mobile": d.mobile, "license_number": d.license_number}
            for d in drivers
        ],
        "expense_categories": [
            {
                "id": c.id,
                "code": c.category_code,
                "name": c.category_name,
                "default_liability": c.default_liability,
                "requires_receipt": c.requires_receipt,
            }
            for c in categories
        ],
        "payment_modes": [
            {"id": m.id, "code": m.mode_code, "name": m.mode_name, "requires_utr": m.requires_utr}
            for m in payment_modes
        ],
        "configurable_options": {
            "attendance_statuses": [i for i in att_cfg.get("items", []) if i.get("active", True)],
            "idle_reasons": [i for i in idle_reasons_cfg.get("items", []) if i.get("active", True)],
            "payment_terms": [i for i in pay_terms_cfg.get("items", []) if i.get("active", True)],
            "collection_owners": [i for i in parties_cfg.get("collection_owners", []) if i.get("active", True)],
            "paid_by_parties": [i for i in parties_cfg.get("paid_by_parties", []) if i.get("active", True)],
            "responsible_parties": [i for i in parties_cfg.get("responsible_parties", []) if i.get("active", True)],
            "vehicle_types": [i for i in veh_types_cfg.get("items", []) if i.get("active", True)],
            "sla_defaults": sla_cfg,
        },
    }


@router.get("/audit-logs")
def list_audit_logs(
    entity_type: str | None = None,
    entity_id: str | None = None,
    limit: int = 50,
    user: CurrentUser = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[dict]:
    stmt = select(AuditLog).where(AuditLog.tenant_id == user.tenant_id)
    if entity_type:
        stmt = stmt.where(AuditLog.entity_type == entity_type)
    if entity_id:
        stmt = stmt.where(AuditLog.entity_id == entity_id)
    rows = db.scalars(stmt.order_by(AuditLog.created_at.desc()).limit(min(limit, 200))).all()
    return [
        {
            "id": r.id,
            "action": r.action,
            "entity_type": r.entity_type,
            "entity_id": r.entity_id,
            "actor_user_id": r.actor_user_id,
            "actor_role": r.actor_role,
            "old_values": r.old_values,
            "new_values": r.new_values,
            "reason": r.reason,
            "created_at": r.created_at.isoformat(),
        }
        for r in rows
    ]
