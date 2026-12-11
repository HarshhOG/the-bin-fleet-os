from fastapi import APIRouter, Depends, HTTPException, Response, status
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.security import (
    CurrentUser,
    create_access_token,
    get_current_user,
    require_permission,
    verify_password,
)
from app.db.session import get_db
from app.models.finance import ExpenseCategory, LiabilityParty, PaymentMode
from app.models.fleet import Customer, Driver
from app.models.ops import AuditLog
from app.models.tenant import Employee, Permission, Role, RolePermission, Team, Tenant, User, UserRole, Warehouse
from app.services.config_service import get_effective_configs_bulk

router = APIRouter(tags=["Auth & Masters"])

BOOTSTRAP_CONFIG_KEYS: list[tuple[str, str]] = [
    ("ATTENDANCE_POLICY", "attendance_statuses"),
    ("IDLE_POLICY", "idle_reasons"),
    ("PAYMENT_TERMS", "payment_terms"),
    ("COLLECTION_PARTIES", "collection_and_payment_parties"),
    ("VEHICLE_TYPES", "vehicle_types"),
    ("SLA_RULES", "sla_defaults"),
]


class LoginRequest(BaseModel):
    email: str
    password: str
    tenant_code: str | None = None


@router.post("/auth/login")
def login(payload: LoginRequest, db: Session = Depends(get_db)) -> dict:
    stmt = (
        select(User, Employee, Tenant)
        .outerjoin(Employee, Employee.user_id == User.id)
        .join(Tenant, Tenant.id == User.tenant_id)
        .where(User.email == payload.email.strip().lower())
    )
    if payload.tenant_code:
        stmt = stmt.where(Tenant.tenant_code == payload.tenant_code)

    row = db.execute(stmt).first()
    if not row:
        detail = "Invalid tenant or credentials" if payload.tenant_code else "Invalid email or password"
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail=detail)

    user, emp, tenant = row
    if not verify_password(payload.password, user.password_hash):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid email or password")
    if user.deleted_at is not None or user.status != "ACTIVE":
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=f"Account is {user.status}")

    rp_rows = db.execute(
        select(Role.role_code, Permission.permission_code)
        .select_from(UserRole)
        .join(Role, Role.id == UserRole.role_id)
        .outerjoin(RolePermission, RolePermission.role_id == Role.id)
        .outerjoin(Permission, Permission.id == RolePermission.permission_id)
        .where(UserRole.user_id == user.id)
    ).all()
    role_codes = list(dict.fromkeys(r_code for r_code, _ in rp_rows))
    perm_codes = sorted({p_code for _, p_code in rp_rows if p_code is not None})

    token = create_access_token(
        user_id=user.id,
        tenant_id=user.tenant_id,
        employee_id=emp.id if emp else None,
        team_id=emp.team_id if emp else None,
        vendor_id=user.vendor_id,
        email=user.email,
        roles=role_codes,
        permissions=perm_codes,
        token_version=user.token_version,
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
def get_masters_bootstrap(
    response: Response,
    user: CurrentUser = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    response.headers["Cache-Control"] = "private, no-store"
    warehouses = db.scalars(select(Warehouse).where(Warehouse.tenant_id == user.tenant_id)).all()
    teams = db.scalars(select(Team).where(Team.tenant_id == user.tenant_id, Team.is_active.is_(True))).all()
    employees = db.scalars(select(Employee).where(Employee.tenant_id == user.tenant_id, Employee.is_active.is_(True))).all()
    customers = db.scalars(select(Customer).where(Customer.tenant_id == user.tenant_id)).all()
    drivers = db.scalars(select(Driver).where(Driver.tenant_id == user.tenant_id, Driver.is_active.is_(True))).all()
    categories = db.scalars(
        select(ExpenseCategory)
        .where(ExpenseCategory.tenant_id == user.tenant_id, ExpenseCategory.is_active.is_(True))
        .order_by(ExpenseCategory.category_name.asc())
    ).all()
    liability_parties = db.scalars(
        select(LiabilityParty)
        .where(LiabilityParty.tenant_id == user.tenant_id, LiabilityParty.is_active.is_(True))
        .order_by(LiabilityParty.party_name.asc())
    ).all()
    payment_modes = db.scalars(select(PaymentMode).where(PaymentMode.tenant_id == user.tenant_id)).all()

    configs = get_effective_configs_bulk(db, tenant_id=user.tenant_id, keys=BOOTSTRAP_CONFIG_KEYS)
    att_cfg, _ = configs[("ATTENDANCE_POLICY", "attendance_statuses")]
    idle_reasons_cfg, _ = configs[("IDLE_POLICY", "idle_reasons")]
    pay_terms_cfg, _ = configs[("PAYMENT_TERMS", "payment_terms")]
    parties_cfg, _ = configs[("COLLECTION_PARTIES", "collection_and_payment_parties")]
    veh_types_cfg, _ = configs[("VEHICLE_TYPES", "vehicle_types")]
    sla_cfg, _ = configs[("SLA_RULES", "sla_defaults")]

    responsible_opts = (
        [
            {"code": lp.party_code, "label": lp.party_name, "party_type": lp.party_type, "active": lp.is_active}
            for lp in liability_parties
        ]
        if liability_parties
        else [i for i in parties_cfg.get("responsible_parties", []) if i.get("active", True)]
    )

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
        "liability_parties": [
            {
                "id": lp.id,
                "code": lp.party_code,
                "name": lp.party_name,
                "party_type": lp.party_type,
                "description": lp.description,
                "is_system": lp.is_system,
            }
            for lp in liability_parties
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
            "responsible_parties": responsible_opts,
            "vehicle_types": [i for i in veh_types_cfg.get("items", []) if i.get("active", True)],
            "sla_defaults": sla_cfg,
        },
    }


@router.get("/audit-logs")
def list_audit_logs(
    entity_type: str | None = None,
    entity_id: str | None = None,
    limit: int = 50,
    user: CurrentUser = Depends(require_permission("admin.audit_logs.view")),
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
