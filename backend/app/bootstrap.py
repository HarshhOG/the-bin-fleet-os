from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.security import hash_password
from app.models.finance import ExpenseCategory, LiabilityParty, PaymentMode
from app.models.tenant import (
    Employee,
    Permission,
    Role,
    RolePermission,
    Tenant,
    User,
    UserRole,
)
from app.services.config_service import seed_default_configs

ALL_PERMISSIONS = [
    ("fleet.truck.view", "fleet", "view"),
    ("fleet.truck.manage", "fleet", "manage"),
    ("fleet.contract.manage", "fleet", "contract"),
    ("attendance.submit", "attendance", "submit"),
    ("attendance.approve", "attendance", "approve"),
    ("trip.create_execute", "trip", "create_execute"),
    ("trip.assign_roles", "trip", "assign_roles"),
    ("expense.submit", "expense", "submit"),
    ("expense.verify_line", "expense", "verify_line"),
    ("central_ops.checklist", "central_ops", "checklist"),
    ("accounts.payment.create", "accounts", "payment_create"),
    ("accounts.payment.approve", "accounts", "payment_approve"),
    ("accounts.payment.reverse", "accounts", "payment_reverse"),
    ("accounts.collection.update", "accounts", "collection_update"),
    ("settlement.generate", "settlement", "generate"),
    ("settlement.approve_lock", "settlement", "approve_lock"),
    ("settlement.reopen", "settlement", "reopen"),
    ("trip.financial_close", "trip", "financial_close"),
    ("reports.pnl_export", "reports", "pnl_export"),
    ("admin.audit_logs.view", "admin", "audit_logs"),
    ("admin.employees.manage", "admin", "employees"),
    ("admin.config.manage", "admin", "config"),
]

ROLE_MATRIX = {
    "SUPER_ADMIN": [p[0] for p in ALL_PERMISSIONS],
    "ADMIN": [p[0] for p in ALL_PERMISSIONS],
    "TENANT_ADMIN": [p[0] for p in ALL_PERMISSIONS],
    "LOGISTICS_MANAGER": [
        "fleet.truck.view",
        "fleet.truck.manage",
        "fleet.contract.manage",
        "attendance.submit",
        "attendance.approve",
        "trip.create_execute",
        "trip.assign_roles",
        "expense.submit",
        "accounts.collection.update",
        "reports.pnl_export",
        "admin.audit_logs.view",
    ],
    "TEAM_LEAD": [
        "fleet.truck.view",
        "fleet.truck.manage",
        "attendance.submit",
        "attendance.approve",
        "trip.create_execute",
        "trip.assign_roles",
        "expense.submit",
        "reports.pnl_export",
    ],
    "LOGISTICS_EXEC": [
        "fleet.truck.view",
        "fleet.truck.manage",
        "fleet.contract.manage",
        "attendance.submit",
        "attendance.approve",
        "trip.create_execute",
        "trip.assign_roles",
        "expense.submit",
        "accounts.collection.update",
        "reports.pnl_export",
    ],
    "FLEET_EXEC": [
        "fleet.truck.view",
        "fleet.truck.manage",
        "fleet.contract.manage",
        "attendance.submit",
        "attendance.approve",
        "trip.create_execute",
        "trip.assign_roles",
        "expense.submit",
        "accounts.collection.update",
        "reports.pnl_export",
    ],
    "GROUND_OPS": [
        "fleet.truck.view",
        "attendance.submit",
        "trip.create_execute",
        "expense.submit",
    ],
    "CENTRAL_OPS": [
        "fleet.truck.view",
        "fleet.contract.manage",
        "attendance.approve",
        "trip.assign_roles",
        "expense.verify_line",
        "central_ops.checklist",
        "reports.pnl_export",
        "admin.audit_logs.view",
    ],
    "ACCOUNTS": [
        "fleet.truck.view",
        "fleet.contract.manage",
        "accounts.payment.create",
        "accounts.payment.approve",
        "accounts.payment.reverse",
        "accounts.collection.update",
        "settlement.generate",
        "settlement.approve_lock",
        "settlement.reopen",
        "trip.financial_close",
        "reports.pnl_export",
        "admin.audit_logs.view",
    ],
    "ACCOUNTS_EXEC": [
        "fleet.truck.view",
        "expense.submit",
        "accounts.payment.create",
        "accounts.collection.update",
        "settlement.generate",
        "trip.financial_close",
        "reports.pnl_export",
    ],
    "ACCOUNTS_MGR": [
        "fleet.truck.view",
        "fleet.contract.manage",
        "accounts.payment.create",
        "accounts.payment.approve",
        "accounts.payment.reverse",
        "accounts.collection.update",
        "settlement.generate",
        "settlement.approve_lock",
        "settlement.reopen",
        "trip.financial_close",
        "reports.pnl_export",
        "admin.audit_logs.view",
    ],
    "VENDOR": [
        "fleet.truck.view",
    ],
}

DEFAULT_EXPENSE_CATEGORIES: list[tuple[str, str]] = [
    ("DIESEL", "Diesel"),
    ("FUEL", "Fuel"),
    ("FASTAG", "FASTag / Toll"),
    ("RTO", "RTO"),
    ("LOADING", "Loading"),
    ("UNLOADING", "Unloading"),
    ("DRIVER", "Driver expense"),
    ("MISC", "Miscellaneous"),
    ("SUSPENSE", "Suspense"),
    ("REPAIRS", "Repairs"),
    ("OTHER", "Other"),
]

DEFAULT_LIABILITY_PARTIES: list[tuple[str, str, str, str]] = [
    ("VENDOR", "Vendor", "VENDOR", "Fleet vendor bears expense liability"),
    ("COMPANY", "Company", "COMPANY", "Company bears expense liability"),
    ("CUSTOMER", "Customer", "CUSTOMER", "Customer bears expense liability"),
    ("EMPLOYEE", "Employee", "EMPLOYEE", "Employee bears expense liability"),
    ("DRIVER", "Driver", "DRIVER", "Driver bears expense liability"),
    ("OTHER", "Other Party", "OTHER", "Other configurable financially responsible party"),
]

DEFAULT_PAYMENT_MODES: list[tuple[str, str, bool]] = [
    ("NEFT", "NEFT Bank Transfer", True),
    ("UPI", "UPI", True),
    ("CASH", "Cash", False),
    ("FASTAG", "FASTag", True),
    ("FUEL_CARD", "Fleet Fuel Card", True),
]

FORBIDDEN_BOOTSTRAP_PASSWORDS = frozenset(
    {
        "demo1234",
        "changeme",
        "password",
        "password123",
        "admin123",
        "12345678",
        "123456789012",
    }
)


def ensure_permissions_and_roles(db: Session, *, tenant_id: str) -> tuple[dict[str, Permission], dict[str, Role]]:
    """Idempotently ensure global permissions and tenant system roles exist."""
    perm_map: dict[str, Permission] = {}
    for code, mod, act in ALL_PERMISSIONS:
        perm = db.scalar(select(Permission).where(Permission.permission_code == code))
        if not perm:
            perm = Permission(permission_code=code, module_name=mod, action_name=act)
            db.add(perm)
            db.flush()
        perm_map[code] = perm

    roles_map: dict[str, Role] = {}
    for role_code, perm_codes in ROLE_MATRIX.items():
        role = db.scalar(
            select(Role).where(Role.tenant_id == tenant_id, Role.role_code == role_code)
        )
        if not role:
            role = Role(
                tenant_id=tenant_id,
                role_code=role_code,
                role_name=role_code.replace("_", " ").title(),
                is_system_role=True,
            )
            db.add(role)
            db.flush()

        existing_perm_ids = set(
            db.scalars(select(RolePermission.permission_id).where(RolePermission.role_id == role.id)).all()
        )
        for perm_code in perm_codes:
            perm_id = perm_map[perm_code].id
            if perm_id not in existing_perm_ids:
                db.add(RolePermission(role_id=role.id, permission_id=perm_id))
        roles_map[role_code] = role

    db.flush()
    return perm_map, roles_map


def ensure_reference_master_data(db: Session, *, tenant_id: str) -> None:
    """Idempotently ensure baseline expense categories, liability parties, and payment modes exist."""
    for code, name in DEFAULT_EXPENSE_CATEGORIES:
        existing_cat = db.scalar(
            select(ExpenseCategory).where(
                ExpenseCategory.tenant_id == tenant_id,
                ExpenseCategory.category_code == code,
            )
        )
        if not existing_cat:
            db.add(
                ExpenseCategory(
                    tenant_id=tenant_id,
                    category_code=code,
                    category_name=name,
                    default_liability=None,
                )
            )

    for code, name, party_type, desc in DEFAULT_LIABILITY_PARTIES:
        existing_lp = db.scalar(
            select(LiabilityParty).where(
                LiabilityParty.tenant_id == tenant_id,
                LiabilityParty.party_code == code,
            )
        )
        if not existing_lp:
            db.add(
                LiabilityParty(
                    tenant_id=tenant_id,
                    party_code=code,
                    party_name=name,
                    party_type=party_type,
                    description=desc,
                    is_system=True,
                    is_active=True,
                )
            )

    for code, name, requires_utr in DEFAULT_PAYMENT_MODES:
        existing_mode = db.scalar(
            select(PaymentMode).where(
                PaymentMode.tenant_id == tenant_id,
                PaymentMode.mode_code == code,
            )
        )
        if not existing_mode:
            db.add(
                PaymentMode(
                    tenant_id=tenant_id,
                    mode_code=code,
                    mode_name=name,
                    requires_utr=requires_utr,
                )
            )
    db.flush()


def _validate_bootstrap_password(password: str | None) -> str:
    if not password or not password.strip():
        raise ValueError("BOOTSTRAP_ADMIN_PASSWORD is required when creating the initial admin user")
    cleaned = password.strip()
    if cleaned.lower() in FORBIDDEN_BOOTSTRAP_PASSWORDS:
        raise ValueError("BOOTSTRAP_ADMIN_PASSWORD cannot use a known weak or demo password")
    if len(cleaned) < 12:
        raise ValueError("BOOTSTRAP_ADMIN_PASSWORD must be at least 12 characters long")
    return cleaned


def _validate_non_empty(value: str | None, field_name: str) -> str:
    cleaned = (value or "").strip()
    if not cleaned:
        raise ValueError(f"{field_name} is required")
    return cleaned


def _validate_bootstrap_email(email: str | None) -> str:
    cleaned = (email or "").strip().lower()
    if not cleaned or "@" not in cleaned or cleaned.startswith("@") or cleaned.endswith("@"):
        raise ValueError("BOOTSTRAP_ADMIN_EMAIL is required and must be a valid email address")
    return cleaned


def bootstrap_production(
    db: Session,
    *,
    tenant_code: str,
    legal_name: str,
    display_name: str,
    admin_email: str | None = None,
    admin_password: str | None = None,
    admin_name: str = "Fleet OS Administrator",
    admin_phone: str = "9000000000",
    admin_emp_code: str = "EMP-001",
) -> dict:
    """Idempotently bootstrap system RBAC, config, master data, and an initial admin atomically."""
    normalized_tenant_code = _validate_non_empty(tenant_code, "tenant_code").upper()
    normalized_legal_name = _validate_non_empty(legal_name, "legal_name")
    normalized_display_name = _validate_non_empty(display_name, "display_name")

    existing_tenant = db.scalar(select(Tenant).where(Tenant.tenant_code == normalized_tenant_code))
    existing_admin: User | None = None
    if existing_tenant is not None:
        existing_admin = db.scalar(
            select(User)
            .join(UserRole, UserRole.user_id == User.id)
            .join(Role, Role.id == UserRole.role_id)
            .where(
                User.tenant_id == existing_tenant.id,
                User.status == "ACTIVE",
                User.deleted_at.is_(None),
                Role.tenant_id == existing_tenant.id,
                Role.role_code.in_(("SUPER_ADMIN", "ADMIN")),
            )
            .limit(1)
        )

    normalized_email: str | None = None
    validated_password: str | None = None
    normalized_admin_name = (admin_name or "").strip() or "Fleet OS Administrator"
    normalized_admin_phone = (admin_phone or "").strip() or "9000000000"
    normalized_emp_code = (admin_emp_code or "").strip() or "EMP-001"
    if existing_admin is None:
        normalized_email = _validate_bootstrap_email(admin_email)
        validated_password = _validate_bootstrap_password(admin_password)

    try:
        tenant = existing_tenant
        created_tenant = False
        if tenant is None:
            tenant = Tenant(
                tenant_code=normalized_tenant_code,
                legal_name=normalized_legal_name,
                display_name=normalized_display_name,
            )
            db.add(tenant)
            db.flush()
            created_tenant = True

        _, roles_map = ensure_permissions_and_roles(db, tenant_id=tenant.id)
        ensure_reference_master_data(db, tenant_id=tenant.id)

        created_admin = False
        admin_user_id: str | None = existing_admin.id if existing_admin else None
        if existing_admin is None:
            assert normalized_email is not None and validated_password is not None
            existing_user = db.scalar(
                select(User).where(User.tenant_id == tenant.id, User.email == normalized_email)
            )
            if not existing_user:
                existing_user = User(
                    tenant_id=tenant.id,
                    email=normalized_email,
                    phone=normalized_admin_phone,
                    password_hash=hash_password(validated_password),
                    status="ACTIVE",
                )
                db.add(existing_user)
                db.flush()
                created_admin = True

            for role_code in ("SUPER_ADMIN", "ADMIN"):
                role_id = roles_map[role_code].id
                has_role = db.scalar(
                    select(UserRole).where(
                        UserRole.user_id == existing_user.id,
                        UserRole.role_id == role_id,
                    )
                )
                if not has_role:
                    db.add(UserRole(user_id=existing_user.id, role_id=role_id))

            existing_emp = db.scalar(
                select(Employee).where(
                    Employee.tenant_id == tenant.id,
                    Employee.employee_code == normalized_emp_code,
                )
            )
            if not existing_emp:
                db.add(
                    Employee(
                        tenant_id=tenant.id,
                        user_id=existing_user.id,
                        employee_code=normalized_emp_code,
                        full_name=normalized_admin_name,
                        department="Management",
                        designation="System Administrator",
                        phone=normalized_admin_phone,
                        email=normalized_email,
                    )
                )
            admin_user_id = existing_user.id

        seed_default_configs(db, tenant_id=tenant.id, created_by=admin_user_id)
        db.commit()
    except Exception:
        db.rollback()
        raise

    return {
        "tenant_id": tenant.id,
        "tenant_code": tenant.tenant_code,
        "created_tenant": created_tenant,
        "created_admin": created_admin,
        "admin_user_id": admin_user_id,
    }
