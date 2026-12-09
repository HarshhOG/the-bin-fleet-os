from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.security import hash_password
from app.models.finance import (
    Collection,
    ExpenseCategory,
    FinancialObligation,
    PaymentMode,
    TripExpense,
    TripExpenseRevision,
)
from app.models.fleet import (
    Attendance,
    Customer,
    Driver,
    IdleIncident,
    Truck,
    TruckContract,
    Vendor,
)
from app.models.ops import OperationalException
from app.models.tenant import (
    Employee,
    Permission,
    Role,
    RolePermission,
    Team,
    Tenant,
    User,
    UserRole,
    Warehouse,
)
from app.models.trip import Trip, TripAssignment, TripDocument, TripDriver, TripMilestone, TripStop
from app.services.calculation_engine import compute_and_upsert_daily_rental
from app.services.config_service import get_effective_config, seed_default_configs
from app.services.idle_engine import evaluate_idle_threshold
from app.services.workflow_engine import compute_expense_duplicate_hash, ensure_central_ops_checklist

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
        "fleet.truck.view", "fleet.truck.manage", "fleet.contract.manage",
        "attendance.submit", "attendance.approve", "trip.create_execute",
        "trip.assign_roles", "expense.submit", "accounts.collection.update",
        "reports.pnl_export", "admin.audit_logs.view",
    ],
    "TEAM_LEAD": [
        "fleet.truck.view", "fleet.truck.manage", "attendance.submit", "attendance.approve",
        "trip.create_execute", "trip.assign_roles", "expense.submit", "reports.pnl_export",
    ],
    "LOGISTICS_EXEC": [
        "fleet.truck.view", "fleet.truck.manage", "fleet.contract.manage",
        "attendance.submit", "attendance.approve", "trip.create_execute",
        "trip.assign_roles", "expense.submit", "accounts.collection.update", "reports.pnl_export",
    ],
    "FLEET_EXEC": [
        "fleet.truck.view", "fleet.truck.manage", "fleet.contract.manage",
        "attendance.submit", "attendance.approve", "trip.create_execute",
        "trip.assign_roles", "expense.submit", "accounts.collection.update", "reports.pnl_export",
    ],
    "GROUND_OPS": [
        "fleet.truck.view", "attendance.submit", "trip.create_execute", "expense.submit",
    ],
    "CENTRAL_OPS": [
        "fleet.truck.view", "fleet.contract.manage", "attendance.approve",
        "trip.assign_roles", "expense.verify_line", "central_ops.checklist",
        "reports.pnl_export", "admin.audit_logs.view",
    ],
    "ACCOUNTS": [
        "fleet.truck.view", "fleet.contract.manage", "accounts.payment.create",
        "accounts.payment.approve", "accounts.payment.reverse", "accounts.collection.update",
        "settlement.generate", "settlement.approve_lock", "settlement.reopen",
        "trip.financial_close", "reports.pnl_export", "admin.audit_logs.view",
    ],
    "ACCOUNTS_EXEC": [
        "fleet.truck.view", "expense.submit", "accounts.payment.create",
        "accounts.collection.update", "settlement.generate", "trip.financial_close", "reports.pnl_export",
    ],
    "ACCOUNTS_MGR": [
        "fleet.truck.view", "fleet.contract.manage", "accounts.payment.create",
        "accounts.payment.approve", "accounts.payment.reverse", "accounts.collection.update",
        "settlement.generate", "settlement.approve_lock", "settlement.reopen",
        "trip.financial_close", "reports.pnl_export", "admin.audit_logs.view",
    ],
    "VENDOR": [
        "fleet.truck.view",
    ],
}


def seed_pilot_data(db: Session) -> dict:
    existing = db.scalar(select(Tenant).where(Tenant.tenant_code == "NINJACART"))
    if existing:
        seed_default_configs(db, tenant_id=existing.id)
        return {"tenant_id": existing.id, "seeded": False}

    # 1. Permissions
    perm_map: dict[str, Permission] = {}
    for code, mod, act in ALL_PERMISSIONS:
        p = db.scalar(select(Permission).where(Permission.permission_code == code))
        if not p:
            p = Permission(permission_code=code, module_name=mod, action_name=act)
            db.add(p)
            db.flush()
        perm_map[code] = p

    # 2. Tenant, Warehouses & Teams
    tenant = Tenant(tenant_code="NINJACART", legal_name="THE BIN Fleet Operations Pvt Ltd", display_name="THE BIN — Fleet OS")
    db.add(tenant)
    db.flush()

    wh_blr = Warehouse(tenant_id=tenant.id, warehouse_code="BLR-HUB-01", name="Bengaluru Central Hub", city="Bengaluru", state="Karnataka")
    wh_hyd = Warehouse(tenant_id=tenant.id, warehouse_code="HYD-HUB-01", name="Hyderabad Distribution Hub", city="Hyderabad", state="Telangana")
    db.add_all([wh_blr, wh_hyd])
    db.flush()

    team_blr = Team(tenant_id=tenant.id, team_code="TEAM-BLR", name="South Hub Fleet Team", department="Logistics Operations", warehouse_id=wh_blr.id)
    team_hyd = Team(tenant_id=tenant.id, team_code="TEAM-HYD", name="Telangana Express Team", department="Logistics Operations", warehouse_id=wh_hyd.id)
    db.add_all([team_blr, team_hyd])
    db.flush()

    # 3. Roles
    roles_map: dict[str, Role] = {}
    for r_code, p_codes in ROLE_MATRIX.items():
        role = Role(tenant_id=tenant.id, role_code=r_code, role_name=r_code.replace("_", " ").title(), is_system_role=True)
        db.add(role)
        db.flush()
        for pc in p_codes:
            db.add(RolePermission(role_id=role.id, permission_id=perm_map[pc].id))
        roles_map[r_code] = role

    # 4. Pilot Users & Employees (password: demo1234)
    pwd_hash = hash_password("demo1234")
    users_spec = [
        ("superadmin@thebin.in", "SUPER_ADMIN", "EMP-000", "Vikramaditya Rao", "Executive", "Super Admin", team_blr.id),
        ("admin@thebin.in", "ADMIN", "EMP-001", "Harsh Vardhan", "Management", "Fleet OS Admin", team_blr.id),
        ("logistics.mgr@thebin.in", "LOGISTICS_MANAGER", "EMP-006", "Siddharth Menon", "Logistics Operations", "Logistics Manager", team_blr.id),
        ("teamlead@thebin.in", "TEAM_LEAD", "EMP-007", "Ananya Deshmukh", "Logistics Operations", "Team Lead - South", team_blr.id),
        ("fleet@thebin.in", "LOGISTICS_EXEC", "EMP-002", "Arjun Nair", "Fleet Operations", "Logistics Executive", team_blr.id),
        ("groundops@thebin.in", "GROUND_OPS", "EMP-008", "Raghavendra K", "Ground Operations", "Ground Ops Executive", team_blr.id),
        ("ops@thebin.in", "CENTRAL_OPS", "EMP-003", "Priya Sharma", "Central Ops", "Central Ops Verifier", team_blr.id),
        ("accounts@thebin.in", "ACCOUNTS_EXEC", "EMP-004", "Karthik Rao", "Finance", "Accounts Executive", team_blr.id),
        ("finance.mgr@thebin.in", "ACCOUNTS_MGR", "EMP-005", "Meera Iyer", "Finance", "Accounts Manager", team_blr.id),
    ]
    emp_map: dict[str, Employee] = {}
    user_map: dict[str, User] = {}
    for email, role_code, emp_code, name, dept, desig, t_id in users_spec:
        u = User(tenant_id=tenant.id, email=email, password_hash=pwd_hash, status="ACTIVE")
        db.add(u)
        db.flush()
        db.add(UserRole(user_id=u.id, role_id=roles_map[role_code].id))
        if role_code == "ADMIN":
            db.add(UserRole(user_id=u.id, role_id=roles_map["TENANT_ADMIN"].id))
        if role_code == "LOGISTICS_EXEC":
            db.add(UserRole(user_id=u.id, role_id=roles_map["FLEET_EXEC"].id))
        e = Employee(
            tenant_id=tenant.id,
            user_id=u.id,
            employee_code=emp_code,
            full_name=name,
            department=dept,
            designation=desig,
            phone="9876543210",
            email=email,
            team_id=t_id,
            primary_warehouse_id=wh_blr.id,
        )
        db.add(e)
        db.flush()
        emp_map[role_code] = e
        user_map[role_code] = u

    team_blr.team_lead_emp_id = emp_map["TEAM_LEAD"].id
    team_hyd.team_lead_emp_id = emp_map["LOGISTICS_MANAGER"].id

    # Seed Admin configurations
    seed_default_configs(db, tenant_id=tenant.id, created_by=user_map["ADMIN"].id)

    # 5. Expense Categories & Payment Modes
    cats = {}
    for code, name, def_liab in [
        ("DIESEL", "Diesel", "COMPANY"),
        ("FUEL", "Fuel", "COMPANY"),
        ("FASTAG", "FASTag / Toll", "COMPANY"),
        ("RTO", "RTO", "COMPANY"),
        ("LOADING", "Loading", "COMPANY"),
        ("UNLOADING", "Unloading", "COMPANY"),
        ("DRIVER", "Driver expense", "COMPANY"),
        ("MISC", "Miscellaneous", "COMPANY"),
        ("SUSPENSE", "Suspense", "COMPANY"),
        ("REPAIRS", "Repairs", "VENDOR"),
        ("OTHER", "Other", "COMPANY"),
    ]:
        c = ExpenseCategory(tenant_id=tenant.id, category_code=code, category_name=name, default_liability=def_liab)
        db.add(c)
        db.flush()
        cats[code] = c

    modes = {}
    for code, name, req_utr in [
        ("NEFT", "NEFT Bank Transfer", True),
        ("UPI", "UPI", True),
        ("CASH", "Cash", False),
        ("FASTAG", "FASTag", True),
        ("FUEL_CARD", "Fleet Fuel Card", True),
    ]:
        m = PaymentMode(tenant_id=tenant.id, mode_code=code, mode_name=name, requires_utr=req_utr)
        db.add(m)
        db.flush()
        modes[code] = m

    # 6. Vendors, Vendor Portal User, Customers, Drivers
    v1 = Vendor(
        tenant_id=tenant.id,
        vendor_code="VND-001",
        business_name="Sri Balaji Logistics Pvt Ltd",
        owner_name="Ramesh Reddy",
        contact_phone="9845011122",
        gstin="29AABCS1429B1Z5",
        credit_period_days=30,
        tds_rate_pct=Decimal("1.00"),
        opening_balance=Decimal("5000.00"),
        payment_terms_default="BILL_TO_PAY",
        status="ACTIVE",
        created_by=user_map["ADMIN"].id,
    )
    v2 = Vendor(
        tenant_id=tenant.id,
        vendor_code="VND-002",
        business_name="Deccan Cold Chain Fleet",
        owner_name="Suresh Gowda",
        contact_phone="9845033344",
        gstin="29AABCD8891F1Z2",
        credit_period_days=30,
        tds_rate_pct=Decimal("1.00"),
        opening_balance=Decimal("0.00"),
        payment_terms_default="CREDIT",
        status="ACTIVE",
        created_by=user_map["ADMIN"].id,
    )
    db.add_all([v1, v2])
    db.flush()

    v_user = User(tenant_id=tenant.id, email="vendor@thebin.in", password_hash=pwd_hash, status="ACTIVE", vendor_id=v1.id)
    db.add(v_user)
    db.flush()
    db.add(UserRole(user_id=v_user.id, role_id=roles_map["VENDOR"].id))

    cust1 = Customer(
        tenant_id=tenant.id,
        customer_code="CUST-001",
        legal_name="FreshMart Retail Chains Pvt Ltd",
        gstin="29AAACF1234D1Z9",
        credit_days=15,
    )
    db.add(cust1)
    db.flush()

    drv1 = Driver(
        tenant_id=tenant.id,
        driver_code="DRV-001",
        full_name="Mahesh Kumar",
        mobile="9900112233",
        license_number="KA01-20190045123",
        vendor_id=v1.id,
    )
    drv2 = Driver(
        tenant_id=tenant.id,
        driver_code="DRV-002",
        full_name="Imran Pasha",
        mobile="9900445566",
        license_number="KA05-20200088911",
        vendor_id=v2.id,
    )
    db.add_all([drv1, drv2])
    db.flush()

    # 7. Pilot Trucks + Versioned Contracts
    today = date.today()
    month_start = today.replace(day=1)

    t1 = Truck(
        tenant_id=tenant.id,
        vehicle_number="KA01AB4590",
        vehicle_type="22FT",
        tonnage_capacity=Decimal("9.50"),
        ownership="VENDOR_OWNED",
        vendor_id=v1.id,
        home_warehouse_id=wh_blr.id,
        team_id=team_blr.id,
        assigned_employee_id=emp_map["LOGISTICS_EXEC"].id,
        joining_date=date(today.year, 1, 1),
        current_odometer_km=Decimal("45820.00"),
        status="ACTIVE",
        created_by=user_map["LOGISTICS_EXEC"].id,
    )
    t2 = Truck(
        tenant_id=tenant.id,
        vehicle_number="KA05CD7812",
        vehicle_type="REEFER",
        tonnage_capacity=Decimal("7.00"),
        ownership="VENDOR_OWNED",
        vendor_id=v2.id,
        home_warehouse_id=wh_blr.id,
        team_id=team_blr.id,
        assigned_employee_id=emp_map["LOGISTICS_EXEC"].id,
        joining_date=date(today.year, 1, 1),
        current_odometer_km=Decimal("28110.00"),
        status="ACTIVE",
        created_by=user_map["LOGISTICS_EXEC"].id,
    )
    t3 = Truck(
        tenant_id=tenant.id,
        vehicle_number="TS09EF3301",
        vehicle_type="17FT",
        tonnage_capacity=Decimal("5.50"),
        ownership="VENDOR_OWNED",
        vendor_id=v1.id,
        home_warehouse_id=wh_hyd.id,
        team_id=team_hyd.id,
        assigned_employee_id=emp_map["TEAM_LEAD"].id,
        joining_date=date(today.year, 1, 1),
        current_odometer_km=Decimal("61200.00"),
        status="ACTIVE",
        created_by=user_map["LOGISTICS_EXEC"].id,
    )
    db.add_all([t1, t2, t3])
    db.flush()

    c1 = TruckContract(
        tenant_id=tenant.id,
        contract_code="CNT-KA01AB4590",
        version_no=1,
        truck_id=t1.id,
        vendor_id=v1.id,
        effective_from=date(today.year, 1, 1),
        rental_model="PRORATED_MONTHLY",
        monthly_rent=Decimal("135000.00"),
        contract_period_days=30,
        included_km=Decimal("7000.00"),
        extra_km_rate=Decimal("12.50"),
        idle_treatment="BILLABLE_FULL",
        absent_treatment="PRO_RATA_DEDUCTION",
        status="ACTIVE",
        created_by=user_map["LOGISTICS_EXEC"].id,
    )
    c2 = TruckContract(
        tenant_id=tenant.id,
        contract_code="CNT-KA05CD7812",
        version_no=1,
        truck_id=t2.id,
        vendor_id=v2.id,
        effective_from=date(today.year, 1, 1),
        rental_model="PRORATED_MONTHLY",
        monthly_rent=Decimal("155000.00"),
        contract_period_days=30,
        included_km=Decimal("6500.00"),
        extra_km_rate=Decimal("14.00"),
        idle_treatment="FREE_DAYS_THEN_NON_BILLABLE",
        free_idle_days_per_month=2,
        absent_treatment="FIXED_PENALTY_PER_DAY",
        absent_penalty_amount=Decimal("2500.00"),
        status="ACTIVE",
        created_by=user_map["LOGISTICS_EXEC"].id,
    )
    c3 = TruckContract(
        tenant_id=tenant.id,
        contract_code="CNT-TS09EF3301",
        version_no=1,
        truck_id=t3.id,
        vendor_id=v1.id,
        effective_from=date(today.year, 1, 1),
        rental_model="PRORATED_MONTHLY",
        monthly_rent=Decimal("95000.00"),
        contract_period_days=30,
        included_km=Decimal("5000.00"),
        extra_km_rate=Decimal("10.00"),
        idle_treatment="BILLABLE_PARTIAL",
        idle_billable_pct=Decimal("50.00"),
        absent_treatment="PRO_RATA_DEDUCTION",
        status="ACTIVE",
        created_by=user_map["LOGISTICS_EXEC"].id,
    )
    db.add_all([c1, c2, c3])
    db.flush()

    # 8. Sample Attendance + Daily Rental Calculation + Idle Alert
    odo = Decimal("45500.00")
    for offset in range(min(5, today.day)):
        d = month_start + timedelta(days=offset)
        att = Attendance(
            tenant_id=tenant.id,
            attendance_date=d,
            truck_id=t1.id,
            warehouse_id=wh_blr.id,
            team_id=team_blr.id,
            status="PRESENT_WORKING",
            opening_odometer_km=odo,
            closing_odometer_km=odo + Decimal("320.00"),
            daily_km=Decimal("320.00"),
            assigned_employee_id=emp_map["LOGISTICS_EXEC"].id,
            approval_status="APPROVED",
            submitted_by=user_map["LOGISTICS_EXEC"].id,
            approved_by=user_map["LOGISTICS_EXEC"].id,
        )
        db.add(att)
        db.flush()
        compute_and_upsert_daily_rental(db, tenant_id=tenant.id, attendance=att, truck=t1, actor_user_id=user_map["LOGISTICS_EXEC"].id)
        odo += Decimal("320.00")

    now = datetime.now(timezone.utc)
    for idx, idle_d in enumerate([today - timedelta(days=1), today], start=1):
        att_idle = Attendance(
            tenant_id=tenant.id,
            attendance_date=idle_d,
            truck_id=t2.id,
            warehouse_id=wh_blr.id,
            team_id=team_blr.id,
            status="PRESENT_IDLE",
            idle_started_at=now - timedelta(hours=36),
            consecutive_idle_days=idx,
            assigned_employee_id=emp_map["LOGISTICS_EXEC"].id,
            approval_status="APPROVED",
            submitted_by=user_map["LOGISTICS_EXEC"].id,
        )
        db.add(att_idle)
        db.flush()
        compute_and_upsert_daily_rental(db, tenant_id=tenant.id, attendance=att_idle, truck=t2, actor_user_id=user_map["LOGISTICS_EXEC"].id)
        if idx == 2:
            evaluate_idle_threshold(db, tenant_id=tenant.id, truck=t2, attendance=att_idle, actor_user_id=user_map["LOGISTICS_EXEC"].id, as_of=now)

    # 9. Sample Trip BIN-TRP-2026-00001
    sla_cfg, sla_cfg_id = get_effective_config(db, tenant_id=tenant.id, config_group="SLA_RULES", config_key="sla_defaults")
    trip1 = Trip(
        tenant_id=tenant.id,
        trip_code=f"BIN-TRP-{today.year}-00001",
        trip_type="CUSTOMER_DELIVERY",
        booking_date=today,
        truck_id=t1.id,
        vendor_id=v1.id,
        contract_id=c1.id,
        customer_id=cust1.id,
        origin_warehouse_id=wh_blr.id,
        origin_location="Bengaluru Central Hub",
        destination_location="FreshMart Hosur DC",
        loading_point="BLR-HUB-01 Bay 4",
        unloading_point="FreshMart Hosur Gate 2",
        cargo_product="Fresh Produce Crates",
        load_description="Fresh Produce Crates - Temperature Controlled",
        cargo_load_type="FTL",
        planned_quantity=Decimal("8200.000"),
        tonnage=Decimal("8.200"),
        loaded_quantity=Decimal("8200.000"),
        unloaded_quantity=Decimal("8180.000"),
        expected_distance_km=Decimal("320.00"),
        starting_km=Decimal("45500.00"),
        ending_km=Decimal("45820.00"),
        total_km=Decimal("320.00"),
        gps_verified_km=Decimal("318.50"),
        primary_driver_id=drv1.id,
        load_arranger_emp_id=emp_map["LOGISTICS_EXEC"].id,
        responsible_emp_id=emp_map["LOGISTICS_EXEC"].id,
        team_id=team_blr.id,
        payment_terms="BILL_TO_PAY",
        collection_owner_party="COMPANY",
        sla_config_version_id=sla_cfg_id,
        sla_config_snapshot_json=sla_cfg,
        reported_at_loading_at=now - timedelta(hours=9),
        loading_started_at=now - timedelta(hours=8),
        loading_completed_at=now - timedelta(hours=7),
        vehicle_released_loading_at=now - timedelta(hours=6),
        in_transit_started_at=now - timedelta(hours=6),
        reported_at_unloading_at=now - timedelta(hours=3),
        unloading_started_at=now - timedelta(hours=2, minutes=30),
        unloading_completed_at=now - timedelta(hours=2),
        vehicle_released_unloading_at=now - timedelta(hours=1, minutes=30),
        expected_arrival_at=now + timedelta(hours=13),
        actual_arrival_at=now - timedelta(hours=3),
        expected_revenue_amt=Decimal("24500.00"),
        operational_status="SUBMITTED",
        current_lifecycle_step=11,
        verification_status="PENDING_CENTRAL_OPS",
        financial_status="OPEN",
        pod_received=True,
        pod_verified=False,
        submitted_at=now - timedelta(hours=1),
        created_by=user_map["LOGISTICS_EXEC"].id,
    )
    db.add(trip1)
    db.flush()

    db.add_all([
        TripStop(tenant_id=tenant.id, trip_id=trip1.id, stop_sequence=1, stop_type="LOADING", location_name="Bengaluru Central Hub", quantity_handled=Decimal("8200.000"), odometer_km=Decimal("45500.00")),
        TripStop(tenant_id=tenant.id, trip_id=trip1.id, stop_sequence=2, stop_type="UNLOADING", location_name="FreshMart Hosur DC", quantity_handled=Decimal("8180.000"), odometer_km=Decimal("45820.00")),
        TripDriver(tenant_id=tenant.id, trip_id=trip1.id, driver_id=drv1.id, is_primary=True),
        TripDocument(tenant_id=tenant.id, trip_id=trip1.id, document_type="POD", document_number="POD-2026-881", file_url="s3://bin-docs/pod/pod-881.pdf", verification_status="PENDING", uploaded_by=user_map["LOGISTICS_EXEC"].id),
        TripMilestone(tenant_id=tenant.id, trip_id=trip1.id, milestone_step=1, milestone_code="TRIP_CREATED", occurred_at=now - timedelta(hours=10), employee_id=emp_map["LOGISTICS_EXEC"].id, team_id=team_blr.id, odometer_km=Decimal("45500.00"), location_text="Bengaluru Central Hub", recorded_by=user_map["LOGISTICS_EXEC"].id),
        TripMilestone(tenant_id=tenant.id, trip_id=trip1.id, milestone_step=6, milestone_code="IN_TRANSIT", occurred_at=now - timedelta(hours=6), employee_id=emp_map["LOGISTICS_EXEC"].id, team_id=team_blr.id, location_text="Electronic City Toll", recorded_by=user_map["LOGISTICS_EXEC"].id),
        TripMilestone(tenant_id=tenant.id, trip_id=trip1.id, milestone_step=11, milestone_code="COLLECTION_AND_RECONCILIATION", occurred_at=now - timedelta(hours=1), employee_id=emp_map["LOGISTICS_EXEC"].id, team_id=team_blr.id, odometer_km=Decimal("45820.00"), location_text="FreshMart Hosur DC", recorded_by=user_map["LOGISTICS_EXEC"].id),
    ])

    for resp, emp_role in [
        ("TRIP_CREATION", "LOGISTICS_EXEC"),
        ("LOAD_ARRANGEMENT", "LOGISTICS_EXEC"),
        ("VEHICLE_COORDINATION", "LOGISTICS_EXEC"),
        ("POD_SUBMISSION", "LOGISTICS_EXEC"),
        ("CUSTOMER_COLLECTION", "ACCOUNTS_EXEC"),
        ("RECONCILIATION", "ACCOUNTS_EXEC"),
        ("CENTRAL_OPS_VERIFICATION", "CENTRAL_OPS"),
    ]:
        db.add(
            TripAssignment(
                tenant_id=tenant.id,
                trip_id=trip1.id,
                responsibility=resp,
                employee_id=emp_map[emp_role].id,
                assigned_by=user_map["LOGISTICS_EXEC"].id,
                is_active=True,
            )
        )

    ensure_central_ops_checklist(db, tenant_id=tenant.id, trip=trip1, verifier_id=user_map["CENTRAL_OPS"].id)

    obl_col = FinancialObligation(
        tenant_id=tenant.id,
        obligation_code=f"OBL-{today.year}-00001",
        queue_type="CUSTOMER_RECEIVABLE",
        obligation_type="CUSTOMER_RECEIVABLE",
        direction="RECEIVABLE",
        party_type="CUSTOMER",
        party_id=cust1.id,
        source_entity_type="TRIP_COLLECTION",
        source_entity_id=trip1.id,
        trip_id=trip1.id,
        truck_id=t1.id,
        customer_id=cust1.id,
        team_id=team_blr.id,
        amount_due=Decimal("24500.00"),
        amount_settled=Decimal("0.00"),
        outstanding_amount=Decimal("24500.00"),
        status="OPEN",
    )
    db.add(obl_col)
    db.flush()

    col1 = Collection(
        tenant_id=tenant.id,
        collection_code=f"COL-{today.year}-00001",
        trip_id=trip1.id,
        customer_id=cust1.id,
        collection_owner_id=emp_map["ACCOUNTS_EXEC"].id,
        collection_owner_party="COMPANY",
        obligation_id=obl_col.id,
        expected_amount=Decimal("24500.00"),
        collected_amount=Decimal("0.00"),
        credit_note_amount=Decimal("0.00"),
        outstanding_amount=Decimal("24500.00"),
        due_date=today + timedelta(days=15),
        status="PENDING",
    )
    db.add(col1)
    db.flush()
    obl_col.source_entity_id = col1.id

    # 10. Sample Expenses (preserved with revisions)
    exp1 = TripExpense(
        tenant_id=tenant.id,
        expense_code=f"EXP-{today.year}-00001",
        trip_id=trip1.id,
        truck_id=t1.id,
        vendor_id=v1.id,
        team_id=team_blr.id,
        category_id=cats["LOADING"].id,
        description="Loading labour at Bengaluru Central Hub",
        amount=Decimal("1500.00"),
        expense_date=today,
        incurred_by_type="DRIVER",
        incurred_by_id=drv1.id,
        paid_by_type="DRIVER",
        paid_by_id=drv1.id,
        paid_to="Sri Sai Loading Contractor",
        payment_mode_id=modes["CASH"].id,
        responsible_party="COMPANY",
        reimbursement_beneficiary_type="DRIVER",
        reimbursement_beneficiary_id=drv1.id,
        classification_type="DRIVER_PAID",
        receipt_url="s3://bin-docs/receipts/loading-001.jpg",
        duplicate_hash=compute_expense_duplicate_hash(
            tenant_id=tenant.id,
            trip_id=trip1.id,
            truck_id=t1.id,
            category_id=cats["LOADING"].id,
            expense_date=today,
            amount=Decimal("1500.00"),
        ),
        submitted_by=user_map["LOGISTICS_EXEC"].id,
        verification_status="PENDING",
        settlement_status="PENDING_VERIFICATION",
    )
    exp2 = TripExpense(
        tenant_id=tenant.id,
        expense_code=f"EXP-{today.year}-00002",
        trip_id=trip1.id,
        truck_id=t1.id,
        vendor_id=v1.id,
        team_id=team_blr.id,
        category_id=cats["FUEL"].id,
        description="Diesel refill en-route Hosur highway",
        amount=Decimal("4200.00"),
        expense_date=today,
        incurred_by_type="VENDOR",
        incurred_by_id=v1.id,
        paid_by_type="VENDOR",
        paid_by_id=v1.id,
        paid_to="HPCL Highway Fuel Station",
        payment_mode_id=modes["FUEL_CARD"].id,
        responsible_party="COMPANY",
        classification_type="VENDOR_DIRECT",
        receipt_url="s3://bin-docs/receipts/fuel-002.jpg",
        duplicate_hash=compute_expense_duplicate_hash(
            tenant_id=tenant.id,
            trip_id=trip1.id,
            truck_id=t1.id,
            category_id=cats["FUEL"].id,
            expense_date=today,
            amount=Decimal("4200.00"),
        ),
        submitted_by=user_map["LOGISTICS_EXEC"].id,
        verification_status="PENDING",
        settlement_status="PENDING_VERIFICATION",
    )
    db.add_all([exp1, exp2])
    db.flush()
    db.add_all([
        TripExpenseRevision(tenant_id=tenant.id, trip_expense_id=exp1.id, revision_no=1, revision_type="ACTUAL", amount=Decimal("1500.00"), paid_by_type="DRIVER", responsible_party="COMPANY", created_by=user_map["LOGISTICS_EXEC"].id),
        TripExpenseRevision(tenant_id=tenant.id, trip_expense_id=exp2.id, revision_no=1, revision_type="ACTUAL", amount=Decimal("4200.00"), paid_by_type="VENDOR", responsible_party="COMPANY", created_by=user_map["LOGISTICS_EXEC"].id),
    ])

    db.commit()
    return {"tenant_id": tenant.id, "seeded": True}
