from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.db.base import Base
from app.db.session import get_db
from app.main import app
from app.models.fleet import Truck, TruckContract, Vendor
from app.models.tenant import Team, Tenant
from app.seed import seed_pilot_data


@pytest.fixture()
def client(tmp_path):
    db_file = tmp_path / "test_fleet.db"
    engine = create_engine(f"sqlite:///{db_file}", connect_args={"check_same_thread": False})
    TestingSession = sessionmaker(autocommit=False, autoflush=False, bind=engine)
    Base.metadata.create_all(bind=engine)

    def _override_db():
        db = TestingSession()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = _override_db
    with TestingSession() as db:
        seed_pilot_data(db)

    with TestClient(app) as c:
        yield c, TestingSession

    app.dependency_overrides.clear()


def _login(client: TestClient, email: str) -> tuple[str, dict]:
    resp = client.post("/api/v1/auth/login", json={"email": email, "password": "demo1234"})
    assert resp.status_code == 200, resp.text
    data = resp.json()
    return data["access_token"], data["user"]


def _auth(token: str, tenant_id: str | None = None) -> dict[str, str]:
    h = {"Authorization": f"Bearer {token}"}
    if tenant_id:
        h["X-Tenant-ID"] = tenant_id
    return h


def test_01_inactive_vendor_cannot_be_assigned_truck(client):
    c, Session = client
    admin_tok, _ = _login(c, "admin@thebin.in")
    with Session() as db:
        tenant_id = db.query(Vendor).first().tenant_id
        inactive_v = Vendor(
            tenant_id=tenant_id,
            vendor_code="VND-INACT",
            business_name="Dormant Fleet",
            contact_phone="9999999999",
            status="INACTIVE",
        )
        db.add(inactive_v)
        db.commit()
        vid = inactive_v.id

    resp = c.post(
        "/api/v1/trucks",
        headers=_auth(admin_tok),
        json={
            "vehicle_number": "KA99ZZ0001",
            "vehicle_type": "22FT",
            "tonnage_capacity": 9.0,
            "vendor_id": vid,
            "joining_date": date.today().isoformat(),
        },
    )
    assert resp.status_code == 422


def test_02_contract_prorated_rental_and_extra_km_math(client):
    c, Session = client
    fleet_tok, _ = _login(c, "fleet@thebin.in")
    with Session() as db:
        v = db.query(Vendor).filter_by(vendor_code="VND-001").first()
        t = Truck(
            tenant_id=v.tenant_id,
            vehicle_number="KA01PR1509",
            vehicle_type="22FT",
            tonnage_capacity=Decimal("9.50"),
            vendor_id=v.id,
            joining_date=date(2026, 9, 15),
            status="ACTIVE",
        )
        db.add(t)
        db.flush()
        db.add(
            TruckContract(
                tenant_id=v.tenant_id,
                contract_code="CNT-PRD-EX",
                version_no=1,
                truck_id=t.id,
                vendor_id=v.id,
                effective_from=date(2026, 9, 15),
                rental_model="PRORATED_MONTHLY",
                monthly_rent=Decimal("135000.00"),
                contract_period_days=30,
                included_km=Decimal("7000.00"),
                extra_km_rate=Decimal("12.50"),
                prorate_included_km=True,
                idle_treatment="BILLABLE_FULL",
                absent_treatment="PRO_RATA_DEDUCTION",
                status="ACTIVE",
            )
        )
        db.commit()
        tid = t.id

    odo = 10000.0
    for i in range(16):
        km_day = 256.25
        r = c.post(
            "/api/v1/attendance",
            headers=_auth(fleet_tok),
            json={
                "attendance_date": (date(2026, 9, 15) + timedelta(days=i)).isoformat(),
                "truck_id": tid,
                "status": "PRESENT_WORKING",
                "opening_odometer_km": odo,
                "closing_odometer_km": odo + km_day,
            },
        )
        assert r.status_code == 201
        odo += km_day

    ov = c.get(f"/api/v1/trucks/{tid}/overview?year=2026&month=9", headers=_auth(fleet_tok))
    assert ov.status_code == 200
    sub = ov.json()["monthly_payout_preview"]["sub_periods"][0]
    assert sub["billable_days"] == 16.0
    assert sub["base_rental_amt"] == 72000.00
    assert sub["included_km"] == 3733.33
    assert sub["extra_km"] == 366.67
    assert sub["extra_km_amt"] == 4583.38


def test_03_negative_distance_and_duplicate_expense_blocked(client):
    c, _ = client
    fleet_tok, _ = _login(c, "fleet@thebin.in")
    trips = c.get("/api/v1/trips", headers=_auth(fleet_tok)).json()
    trip_id = trips[0]["id"]

    bad_trip = c.post(
        f"/api/v1/trips/{trip_id}/stage-transition",
        headers=_auth(fleet_tok),
        json={"target_status": "UNLOADED", "starting_km": 5000, "ending_km": 4900},
    )
    assert bad_trip.status_code == 422

    masters = c.get("/api/v1/masters/bootstrap", headers=_auth(fleet_tok)).json()
    loading_cat = next(cat["id"] for cat in masters["expense_categories"] if cat["code"] == "LOADING")
    dup_resp = c.post(
        "/api/v1/expenses",
        headers=_auth(fleet_tok),
        json={
            "trip_id": trip_id,
            "category_id": loading_cat,
            "description": "Duplicate loading charge",
            "amount": 1500.00,
            "expense_date": date.today().isoformat(),
            "paid_by_type": "DRIVER",
            "paid_to": "Sri Sai Loading Contractor",
            "responsible_party": "COMPANY",
        },
    )
    assert dup_resp.status_code == 409


def test_04_central_ops_accounts_maker_checker_closure_and_reversal(client):
    c, _ = client
    ops_tok, _ = _login(c, "ops@thebin.in")
    acc_exec_tok, _ = _login(c, "accounts@thebin.in")
    acc_mgr_tok, _ = _login(c, "finance.mgr@thebin.in")

    queue = c.get("/api/v1/central-ops/queue", headers=_auth(ops_tok)).json()
    trip_id = queue[0]["trip_id"]

    elig = c.get(f"/api/v1/trips/{trip_id}/closure-eligibility", headers=_auth(acc_exec_tok)).json()
    assert elig["eligible_for_closure"] is False

    cl = c.get(f"/api/v1/central-ops/trips/{trip_id}/checklist", headers=_auth(ops_tok)).json()
    for exp in cl["expenses"]:
        v_resp = c.post(
            f"/api/v1/central-ops/expenses/{exp['id']}/verify",
            headers=_auth(ops_tok),
            json={"decision": "APPROVED"},
        )
        assert v_resp.status_code == 200

    for item in cl["items"]:
        c.put(
            f"/api/v1/central-ops/trips/{trip_id}/checklist/{item['check_code']}",
            headers=_auth(ops_tok),
            json={"status": "PASSED"},
        )
    trip_detail = c.get(f"/api/v1/trips/{trip_id}", headers=_auth(ops_tok)).json()
    pod_id = trip_detail["documents"][0]["id"]
    c.post(f"/api/v1/trips/{trip_id}/documents/{pod_id}/verify?approved=true", headers=_auth(ops_tok))
    c.post(
        f"/api/v1/central-ops/trips/{trip_id}/finalize-verification",
        headers=_auth(ops_tok),
        json={"outcome": "APPROVED"},
    )

    reimb_q = c.get("/api/v1/accounts/queues/REIMBURSEMENT", headers=_auth(acc_exec_tok)).json()
    assert len(reimb_q) == 1
    obl_id = reimb_q[0]["id"]
    modes = c.get("/api/v1/masters/bootstrap", headers=_auth(acc_exec_tok)).json()["payment_modes"]
    neft_id = next(m["id"] for m in modes if m["code"] == "NEFT")

    pay_resp = c.post(
        "/api/v1/payments",
        headers=_auth(acc_exec_tok),
        json={
            "classification_type": "DRIVER_PAID",
            "direction": "PAYABLE",
            "payer_type": "COMPANY",
            "recipient_type": "DRIVER",
            "linked_trip_id": trip_id,
            "amount": 1500.00,
            "payment_date": date.today().isoformat(),
            "payment_mode_id": neft_id,
            "utr_number": "UTR99887766",
        },
    )
    assert pay_resp.status_code == 201
    pay_id = pay_resp.json()["id"]

    # Maker-checker block
    assert c.post(f"/api/v1/payments/{pay_id}/approve", headers=_auth(acc_exec_tok)).status_code == 403
    assert c.post(f"/api/v1/payments/{pay_id}/approve", headers=_auth(acc_mgr_tok)).status_code == 200

    # Over-allocation blocked
    assert (
        c.post(
            f"/api/v1/payments/{pay_id}/allocations",
            headers=_auth(acc_exec_tok),
            json={"allocations": [{"obligation_id": obl_id, "allocated_amount": 2000.00}]},
        ).status_code
        == 422
    )

    # Partial payment allocation (1000 then 500)
    p1 = c.post(
        f"/api/v1/payments/{pay_id}/allocations",
        headers=_auth(acc_exec_tok),
        json={"allocations": [{"obligation_id": obl_id, "allocated_amount": 1000.00}]},
    )
    assert p1.status_code == 201
    assert p1.json()["unallocated_amount"] == 500.0

    p2 = c.post(
        f"/api/v1/payments/{pay_id}/allocations",
        headers=_auth(acc_exec_tok),
        json={"allocations": [{"obligation_id": obl_id, "allocated_amount": 500.00}]},
    )
    assert p2.status_code == 201
    assert p2.json()["unallocated_amount"] == 0.0

    rev = c.post(
        f"/api/v1/payments/{pay_id}/reverse",
        headers=_auth(acc_mgr_tok),
        json={"reason": "Wrong UTR posted"},
    )
    assert rev.status_code == 200
    assert rev.json()["original_status"] == "REVERSED"
    reimb_after = c.get("/api/v1/accounts/queues/REIMBURSEMENT", headers=_auth(acc_exec_tok)).json()
    assert reimb_after[0]["outstanding_amount"] == 1500.0


def test_05_admin_config_versioning_and_historical_trip_pinning(client):
    c, _ = client
    admin_tok, _ = _login(c, "admin@thebin.in")
    fleet_tok, _ = _login(c, "fleet@thebin.in")
    trucks = c.get("/api/v1/trucks", headers=_auth(fleet_tok)).json()
    truck_id = trucks[0]["id"]

    # Create trip under default v1 SLA (400 km/day)
    tr1 = c.post(
        "/api/v1/trips",
        headers=_auth(fleet_tok),
        json={
            "booking_date": date.today().isoformat(),
            "truck_id": truck_id,
            "origin_location": "BLR",
            "destination_location": "BOM",
            "expected_distance_km": 800,
            "starting_km": 46000,
            "trip_created_at": "2026-10-01T06:00:00+00:00",
        },
    )
    assert tr1.status_code == 201
    t1_id = tr1.json()["id"]
    t1_eta_before = tr1.json()["expected_arrival_at"]

    # Admin updates SLA transit benchmark to 500 km/day effective now
    upd = c.put(
        "/api/v1/admin/configs/SLA_RULES/sla_defaults",
        headers=_auth(admin_tok),
        json={
            "value": {
                "loading_cutoff_hour": 15,
                "loading_cutoff_minute": 0,
                "loading_after_cutoff_hours": 18,
                "unloading_cutoff_hour": 16,
                "unloading_cutoff_minute": 0,
                "unloading_after_cutoff_hours": 24,
                "next_load_sla_hours": 12,
                "transit_daily_benchmark_km": 500,
                "transit_buffer_hours": 0,
                "timezone": "Asia/Kolkata",
            },
            "effective_from": datetime.now(timezone.utc).isoformat(),
            "change_reason": "Highway speed improvement",
        },
    )
    assert upd.status_code == 200
    assert upd.json()["version_no"] == 2
    assert upd.json()["previous_value"]["transit_daily_benchmark_km"] == 400

    # Historical trip retains v1 snapshot (400 km/day)
    t1_detail = c.get(f"/api/v1/trips/{t1_id}", headers=_auth(fleet_tok)).json()
    assert t1_detail["trip"]["sla_config_snapshot"]["transit_daily_benchmark_km"] == 400
    assert t1_detail["trip"]["expected_arrival_at"] == t1_eta_before

    # Config history records previous and new values
    hist = c.get("/api/v1/admin/configs/history?config_key=sla_defaults", headers=_auth(admin_tok)).json()
    assert len(hist) == 2


def test_06_effective_dated_contracts_and_daily_deductions_debit_notes(client):
    c, Session = client
    admin_tok, _ = _login(c, "admin@thebin.in")
    trucks = c.get("/api/v1/trucks", headers=_auth(admin_tok)).json()
    truck_id = trucks[0]["id"]

    # Amend contract mid-month effective Oct 16
    amend = c.post(
        f"/api/v1/trucks/{truck_id}/contracts",
        headers=_auth(admin_tok),
        json={
            "contract_code": "CNT-KA01AB4590-AMEND",
            "effective_from": "2026-10-16",
            "rental_model": "PRORATED_MONTHLY",
            "monthly_rent": 150000.00,
            "contract_period_days": 30,
            "included_km": 7500.00,
            "extra_km_rate": 14.00,
            "absent_treatment": "FIXED_PENALTY_PER_DAY",
            "absent_penalty_amount": 1000.00,
            "maintenance_treatment": "FIXED_PENALTY_PER_DAY",
            "maintenance_penalty_amount": 500.00,
            "amendment_reason": "Rate revision",
        },
    )
    assert amend.status_code == 201
    assert amend.json()["version_no"] == 2

    # Log ABSENT on Oct 17 and MAINTENANCE on Oct 18 -> must create daily rentals & auditable debit notes
    r_abs = c.post(
        "/api/v1/attendance",
        headers=_auth(admin_tok),
        json={"attendance_date": "2026-10-17", "truck_id": truck_id, "status": "ABSENT", "idle_or_absent_reason": "Driver no-show"},
    )
    assert r_abs.status_code == 201
    assert r_abs.json()["daily_rental"]["absent_deduction"] == 6000.0  # 5000 daily + 1000 penalty

    r_mnt = c.post(
        "/api/v1/attendance",
        headers=_auth(admin_tok),
        json={"attendance_date": "2026-10-18", "truck_id": truck_id, "status": "MAINTENANCE", "idle_or_absent_reason": "Clutch service"},
    )
    assert r_mnt.status_code == 201
    assert r_mnt.json()["daily_rental"]["maintenance_deduction"] == 5500.0  # 5000 daily + 500 penalty

    dns = c.get("/api/v1/attendance/debit-notes", headers=_auth(admin_tok)).json()
    assert len(dns) >= 2

    # Split operational event without duplicate attendance row
    cal = c.get("/api/v1/attendance/calendar?view=daily&target_date=2026-10-17", headers=_auth(admin_tok)).json()
    att_id = next(v["cells"]["2026-10-17"]["attendance_id"] for v in cal["vehicles"] if v["truck_id"] == truck_id)
    sp = c.post(
        f"/api/v1/attendance/{att_id}/split-events",
        headers=_auth(admin_tok),
        json={"event_status": "MAINTENANCE", "started_at": "2026-10-17T14:00:00+00:00", "notes": "Evening workshop check"},
    )
    assert sp.status_code == 201


def test_07_idle_alert_24h_requires_reason_and_other_description(client):
    c, _ = client
    fleet_tok, _ = _login(c, "fleet@thebin.in")
    alerts = c.get("/api/v1/attendance/idle-alerts?status=OPEN", headers=_auth(fleet_tok)).json()
    assert len(alerts) >= 1
    inc_id = alerts[0]["id"]

    # Selecting OTHER without description must be rejected
    bad = c.post(
        f"/api/v1/attendance/idle-alerts/{inc_id}/submit-reason",
        headers=_auth(fleet_tok),
        json={"reason_code": "OTHER", "description": ""},
    )
    assert bad.status_code == 422

    # Valid reason with description resolves/updates alert
    ok = c.post(
        f"/api/v1/attendance/idle-alerts/{inc_id}/submit-reason",
        headers=_auth(fleet_tok),
        json={"reason_code": "OTHER", "description": "Customer warehouse closed due to local holiday"},
    )
    assert ok.status_code == 200
    assert ok.json()["alert_status"] == "REASON_SUBMITTED"


def test_08_sla_loading_unloading_transit_eta_and_next_load_breaches(client):
    c, _ = client
    fleet_tok, _ = _login(c, "fleet@thebin.in")
    trucks = c.get("/api/v1/trucks", headers=_auth(fleet_tok)).json()
    truck_id = trucks[2]["id"]

    # Create trip 1: 800 km -> at 400 km/day benchmark, expected transit is 48 hours from release
    tr = c.post(
        "/api/v1/trips",
        headers=_auth(fleet_tok),
        json={
            "booking_date": "2026-11-01",
            "truck_id": truck_id,
            "origin_location": "Hyderabad",
            "destination_location": "Pune",
            "expected_distance_km": 800,
            "starting_km": 61200,
            "trip_created_at": "2026-11-01T08:00:00+05:30",
        },
    ).json()
    tid = tr["id"]

    # Report at loading at 10:00 AM IST (< 4 PM) -> SLA requires release same calendar day (Nov 1 23:59:59 IST)
    c.post(
        f"/api/v1/trips/{tid}/milestones",
        headers=_auth(fleet_tok),
        json={"milestone_code": "VEHICLE_REPORTED_AT_LOADING", "occurred_at": "2026-11-01T10:00:00+05:30"},
    )
    # Release next day Nov 2 -> LOADING_SLA breached!
    m_rel = c.post(
        f"/api/v1/trips/{tid}/milestones",
        headers=_auth(fleet_tok),
        json={"milestone_code": "VEHICLE_RELEASED_LOADING", "occurred_at": "2026-11-02T09:00:00+05:30"},
    ).json()
    assert m_rel["sla_evaluation"]["loading_breached"] is True

    # Start transit Nov 2 09:00 -> ETA = Nov 4 09:00 (48h for 800 km @ 400 km/day)
    c.post(
        f"/api/v1/trips/{tid}/milestones",
        headers=_auth(fleet_tok),
        json={"milestone_code": "IN_TRANSIT", "occurred_at": "2026-11-02T09:00:00+05:30"},
    )
    # Report at unloading Nov 4 17:00 IST (> 4 PM cutoff, and 8h late vs ETA -> TRANSIT_SLA breached!)
    m_arr = c.post(
        f"/api/v1/trips/{tid}/milestones",
        headers=_auth(fleet_tok),
        json={"milestone_code": "VEHICLE_REPORTED_AT_UNLOADING", "occurred_at": "2026-11-04T17:00:00+05:30"},
    ).json()
    assert m_arr["sla_evaluation"]["transit_breached"] is True

    # Release after unloading Nov 5 20:00 IST (> 24h after 17:00 Nov 4 -> UNLOADING_SLA breached!)
    m_urel = c.post(
        f"/api/v1/trips/{tid}/milestones",
        headers=_auth(fleet_tok),
        json={"milestone_code": "VEHICLE_RELEASED_UNLOADING", "occurred_at": "2026-11-05T20:00:00+05:30", "odometer_km": 62010},
    ).json()
    assert m_urel["sla_evaluation"]["unloading_breached"] is True

    # SLA dashboard flags NEXT_LOAD_SLA too since >24h passed without next trip
    sla_dash = c.get("/api/v1/sla/dashboard", headers=_auth(fleet_tok)).json()
    assert sla_dash["summary"]["loading_sla_breached"] >= 1
    assert sla_dash["summary"]["transit_sla_breached"] >= 1
    assert sla_dash["summary"]["unloading_sla_breached"] >= 1
    assert sla_dash["summary"]["next_load_sla_breached"] >= 1


def test_09_estimated_vs_actual_reconciliation_and_vendor_statements_exports(client):
    c, _ = client
    fleet_tok, _ = _login(c, "fleet@thebin.in")
    ops_tok, _ = _login(c, "ops@thebin.in")
    acc_tok, _ = _login(c, "accounts@thebin.in")

    trips = c.get("/api/v1/trips", headers=_auth(fleet_tok)).json()
    trip_id = trips[0]["id"]
    masters = c.get("/api/v1/masters/bootstrap", headers=_auth(fleet_tok)).json()
    diesel_cat = next(cat["id"] for cat in masters["expense_categories"] if cat["code"] == "DIESEL")

    # Record estimated expense (2000) then actual revision (2500) without overwriting estimate
    est = c.post(
        "/api/v1/expenses",
        headers=_auth(fleet_tok),
        json={
            "trip_id": trip_id,
            "category_id": diesel_cat,
            "description": "Estimated Diesel",
            "is_estimated": True,
            "amount": 2000.00,
            "expense_date": date.today().isoformat(),
            "paid_by_type": "VENDOR",
            "paid_to": "IOCL Bunk",
            "responsible_party": "COMPANY",
        },
    ).json()
    rev = c.post(
        f"/api/v1/expenses/{est['id']}/revisions",
        headers=_auth(fleet_tok),
        json={"revision_type": "ACTUAL", "amount": 2500.00, "notes": "Actual diesel bill"},
    )
    assert rev.status_code == 201
    assert rev.json()["original_amount"] == 2000.0
    assert rev.json()["revised_amount"] == 2500.0

    rec = c.post(
        f"/api/v1/trips/{trip_id}/reconciliation",
        headers=_auth(fleet_tok),
        json={"final_odometer_km": 45830},
    )
    assert rec.status_code == 201
    assert rec.json()["estimated_expense_total"] == 2000.0
    assert rec.json()["difference_amt"] == rec.json()["actual_expense_total"] - 2000.0

    # Generate Vendor Acknowledgement Statement & export PDF + Excel
    vendors = c.get("/api/v1/vendors", headers=_auth(acc_tok)).json()
    vid = vendors[0]["id"]
    stmt = c.post(
        "/api/v1/statements/generate",
        headers=_auth(acc_tok),
        json={
            "vendor_id": vid,
            "statement_type": "VENDOR_ACKNOWLEDGEMENT",
            "period_start": date.today().replace(day=1).isoformat(),
            "period_end": date.today().isoformat(),
        },
    )
    assert stmt.status_code == 201
    sid = stmt.json()["id"]

    pdf_resp = c.get(f"/api/v1/statements/{sid}/export?format=pdf", headers=_auth(acc_tok))
    assert pdf_resp.status_code == 200
    assert pdf_resp.content[:4] == b"%PDF"

    xlsx_resp = c.get(f"/api/v1/statements/{sid}/export?format=xlsx", headers=_auth(acc_tok))
    assert xlsx_resp.status_code == 200
    assert xlsx_resp.content[:2] == b"PK"

    ack = c.post(
        f"/api/v1/statements/{sid}/acknowledge",
        headers=_auth(ops_tok),
        json={"acknowledgement_status": "ACKNOWLEDGED", "acknowledged_by_name": "Ramesh Reddy"},
    )
    assert ack.status_code == 200
    assert ack.json()["acknowledgement_status"] == "ACKNOWLEDGED"


def test_10_rbac_no_self_elevation_vendor_and_tenant_isolation(client):
    c, _ = client
    fleet_tok, fleet_user = _login(c, "fleet@thebin.in")
    vendor_tok, vendor_user = _login(c, "vendor@thebin.in")

    # Non-admin cannot elevate their own role or call admin endpoints
    elevate = c.patch(
        f"/api/v1/admin/users/{fleet_user['id']}",
        headers=_auth(fleet_tok),
        json={"role_codes": ["SUPER_ADMIN"]},
    )
    assert elevate.status_code == 403

    # Tenant isolation via X-Tenant-ID mismatch
    mismatch = c.get("/api/v1/trucks", headers=_auth(fleet_tok, tenant_id="other-tenant-id"))
    assert mismatch.status_code == 403

    # Vendor isolation: VND-001 user cannot view VND-002 ledger
    admin_tok, _ = _login(c, "admin@thebin.in")
    all_vendors = c.get("/api/v1/vendors", headers=_auth(admin_tok)).json()
    v2_id = next(v["id"] for v in all_vendors if v["vendor_code"] == "VND-002")

    vendor_own_list = c.get("/api/v1/vendors", headers=_auth(vendor_tok)).json()
    assert len(vendor_own_list) == 1
    assert vendor_own_list[0]["id"] == vendor_user["vendor_id"]

    other_ledger = c.get(f"/api/v1/vendors/{v2_id}/ledger", headers=_auth(vendor_tok))
    assert other_ledger.status_code == 403


def test_11_timezone_offset_persistence_and_sla_cutoff_boundaries(client):
    from app.models.trip import Trip

    c, Session = client
    admin_tok, _ = _login(c, "admin@thebin.in")
    fleet_tok, _ = _login(c, "fleet@thebin.in")
    trucks = c.get("/api/v1/trucks", headers=_auth(fleet_tok)).json()
    assert len(trucks) >= 3

    # Case 1: Pre-cutoff (< 16:00 IST) -> same calendar day; exact cutoff (16:00 IST) -> +24h; exact ETA
    t1 = c.post(
        "/api/v1/trips",
        headers=_auth(fleet_tok),
        json={
            "booking_date": "2026-11-10",
            "truck_id": trucks[0]["id"],
            "origin_location": "Bengaluru",
            "destination_location": "Mumbai",
            "expected_distance_km": 800,
            "starting_km": 10000,
            "trip_created_at": "2026-11-10T09:00:00+05:30",
        },
    ).json()["id"]

    # 15:59 IST is 1 minute before 16:00 IST cutoff -> deadline is 23:59:59 IST (18:29:59 UTC)
    m1_rep = c.post(
        f"/api/v1/trips/{t1}/milestones",
        headers=_auth(fleet_tok),
        json={"milestone_code": "VEHICLE_REPORTED_AT_LOADING", "occurred_at": "2026-11-10T15:59:00+05:30"},
    ).json()
    assert datetime.fromisoformat(m1_rep["sla_evaluation"]["loading_deadline"]) == datetime(
        2026, 11, 10, 18, 29, 59, tzinfo=timezone.utc
    )

    m1_rel = c.post(
        f"/api/v1/trips/{t1}/milestones",
        headers=_auth(fleet_tok),
        json={"milestone_code": "VEHICLE_RELEASED_LOADING", "occurred_at": "2026-11-10T23:30:00+05:30"},
    ).json()
    assert m1_rel["sla_evaluation"]["loading_breached"] is False

    m1_tr = c.post(
        f"/api/v1/trips/{t1}/milestones",
        headers=_auth(fleet_tok),
        json={"milestone_code": "IN_TRANSIT", "occurred_at": "2026-11-10T23:30:00+05:30"},
    ).json()
    assert datetime.fromisoformat(m1_tr["sla_evaluation"]["expected_arrival_at"]) == datetime(
        2026, 11, 12, 18, 0, 0, tzinfo=timezone.utc
    )

    # Report unloading at exact 16:00:00 IST cutoff -> deadline is +24h (Nov 13 16:00 IST = 10:30 UTC)
    m1_uarr = c.post(
        f"/api/v1/trips/{t1}/milestones",
        headers=_auth(fleet_tok),
        json={"milestone_code": "VEHICLE_REPORTED_AT_UNLOADING", "occurred_at": "2026-11-12T16:00:00+05:30"},
    ).json()
    assert m1_uarr["sla_evaluation"]["transit_breached"] is False
    assert datetime.fromisoformat(m1_uarr["sla_evaluation"]["unloading_deadline"]) == datetime(
        2026, 11, 13, 10, 30, 0, tzinfo=timezone.utc
    )

    m1_urel = c.post(
        f"/api/v1/trips/{t1}/milestones",
        headers=_auth(fleet_tok),
        json={"milestone_code": "VEHICLE_RELEASED_UNLOADING", "occurred_at": "2026-11-13T15:59:00+05:30", "odometer_km": 10810},
    ).json()
    assert m1_urel["sla_evaluation"]["unloading_breached"] is False

    # Case 2: Non-UTC (-05:00 & +05:30) persistence across requests in SQLite without offset drift
    t2 = c.post(
        "/api/v1/trips",
        headers=_auth(fleet_tok),
        json={
            "booking_date": "2026-11-15",
            "truck_id": trucks[1]["id"],
            "origin_location": "Chennai",
            "destination_location": "Delhi",
            "expected_distance_km": 400,
            "starting_km": 20000,
            "trip_created_at": "2026-11-15T00:00:00-05:00",
        },
    ).json()["id"]

    # 05:30-05:00 == 10:30 UTC == 16:00+05:30
    c.post(
        f"/api/v1/trips/{t2}/milestones",
        headers=_auth(fleet_tok),
        json={"milestone_code": "VEHICLE_REPORTED_AT_UNLOADING", "occurred_at": "2026-11-15T05:30:00-05:00"},
    )
    with Session() as db:
        db_trip = db.get(Trip, t2)
        assert db_trip.reported_at_unloading_at is not None
        assert db_trip.reported_at_unloading_at.tzinfo == timezone.utc
        assert db_trip.reported_at_unloading_at == datetime(2026, 11, 15, 10, 30, 0, tzinfo=timezone.utc)

    # Released 1 minute past +24h deadline (16:01 IST = 10:31 UTC)
    m2_urel = c.post(
        f"/api/v1/trips/{t2}/milestones",
        headers=_auth(fleet_tok),
        json={"milestone_code": "VEHICLE_RELEASED_UNLOADING", "occurred_at": "2026-11-16T16:01:00+05:30", "odometer_km": 20400},
    ).json()
    assert m2_urel["sla_evaluation"]["unloading_breached"] is True

    # Case 3: Admin-configured unloading cutoff & window evaluated cleanly on offset timestamps
    cfg_upd = c.put(
        "/api/v1/admin/configs/SLA_RULES/sla_defaults",
        headers=_auth(admin_tok),
        json={
            "value": {
                "loading_cutoff_hour": 15,
                "loading_cutoff_minute": 0,
                "loading_after_cutoff_hours": 18,
                "unloading_cutoff_hour": 14,
                "unloading_cutoff_minute": 30,
                "unloading_after_cutoff_hours": 12,
                "next_load_sla_hours": 24,
                "transit_daily_benchmark_km": 400,
                "transit_buffer_hours": 0,
                "timezone": "Asia/Kolkata",
            },
            "effective_from": "2027-01-09T00:00:00+05:30",
            "change_reason": "Tighten unloading SLA cutoff to 14:30 IST",
        },
    )
    assert cfg_upd.status_code == 200

    t3 = c.post(
        "/api/v1/trips",
        headers=_auth(fleet_tok),
        json={
            "booking_date": "2027-01-10",
            "truck_id": trucks[2]["id"],
            "origin_location": "Nagpur",
            "destination_location": "Jaipur",
            "expected_distance_km": 400,
            "starting_km": 30000,
            "trip_created_at": "2027-01-10T09:00:00+05:30",
        },
    ).json()["id"]

    # 14:45 IST is after custom 14:30 IST cutoff -> +12h deadline = 2027-01-11 02:45 IST (2027-01-10 21:15 UTC)
    c.post(
        f"/api/v1/trips/{t3}/milestones",
        headers=_auth(fleet_tok),
        json={"milestone_code": "VEHICLE_REPORTED_AT_UNLOADING", "occurred_at": "2027-01-10T14:45:00+05:30"},
    )
    m3_urel = c.post(
        f"/api/v1/trips/{t3}/milestones",
        headers=_auth(fleet_tok),
        json={"milestone_code": "VEHICLE_RELEASED_UNLOADING", "occurred_at": "2027-01-11T04:45:00+05:30", "odometer_km": 30400},
    ).json()
    assert m3_urel["sla_evaluation"]["unloading_breached"] is True

    t3_detail = c.get(f"/api/v1/trips/{t3}", headers=_auth(fleet_tok)).json()
    breach = next(b for b in t3_detail["sla_breaches"] if b["breach_type"] == "UNLOADING_SLA")
    assert datetime.fromisoformat(breach["expected_by_at"]) == datetime(2027, 1, 10, 21, 15, 0, tzinfo=timezone.utc)
    assert breach["hours_delayed"] == 2.0


def test_12_vendor_statement_date_boundary_and_timezone_filtering(client):
    from app.models.finance import FinancialObligation, VendorLedger

    c, Session = client
    acc_tok, acc_user = _login(c, "accounts@thebin.in")
    ist = timezone(timedelta(hours=5, minutes=30))

    with Session() as db:
        tenant_id = db.query(Tenant).first().id
        vendor = Vendor(
            tenant_id=tenant_id,
            vendor_code="VND-STM",
            business_name="Boundary Statement Logistics",
            contact_phone="9876501234",
            opening_balance=Decimal("0.00"),
            status="ACTIVE",
        )
        db.add(vendor)
        db.flush()
        vid = vendor.id
        uid = acc_user["id"]

        obls = [
            # 1) Strictly before 2026-12-01T00:00:00Z -> included in old_unpaid_bills
            FinancialObligation(
                tenant_id=tenant_id,
                obligation_code="OBL-STM-001",
                queue_type="VENDOR_PAYABLE",
                obligation_type="VENDOR_BILL",
                direction="PAYABLE",
                party_type="VENDOR",
                party_id=vid,
                source_entity_type="MANUAL",
                source_entity_id="src-1",
                vendor_id=vid,
                amount_due=Decimal("1000.00"),
                amount_settled=Decimal("0.00"),
                outstanding_amount=Decimal("1000.00"),
                status="OPEN",
                created_at=datetime(2026, 11, 30, 23, 59, 59, tzinfo=timezone.utc),
            ),
            # 2) +05:30 timestamp on Dec 1 local time (2026-11-30 20:30:00 UTC) -> still before Dec 1 UTC
            FinancialObligation(
                tenant_id=tenant_id,
                obligation_code="OBL-STM-002",
                queue_type="VENDOR_PAYABLE",
                obligation_type="VENDOR_BILL",
                direction="PAYABLE",
                party_type="VENDOR",
                party_id=vid,
                source_entity_type="MANUAL",
                source_entity_id="src-2",
                vendor_id=vid,
                amount_due=Decimal("800.00"),
                amount_settled=Decimal("300.00"),
                outstanding_amount=Decimal("500.00"),
                status="PARTIALLY_SETTLED",
                created_at=datetime(2026, 12, 1, 2, 0, 0, tzinfo=ist),
            ),
            # 3) Exact period_start midnight UTC -> in-period, NOT old_unpaid_bills
            FinancialObligation(
                tenant_id=tenant_id,
                obligation_code="OBL-STM-003",
                queue_type="VENDOR_PAYABLE",
                obligation_type="VENDOR_BILL",
                direction="PAYABLE",
                party_type="VENDOR",
                party_id=vid,
                source_entity_type="MANUAL",
                source_entity_id="src-3",
                vendor_id=vid,
                amount_due=Decimal("750.00"),
                amount_settled=Decimal("0.00"),
                outstanding_amount=Decimal("750.00"),
                status="OPEN",
                created_at=datetime(2026, 12, 1, 0, 0, 0, tzinfo=timezone.utc),
            ),
            # 4) End of period_end date (2026-12-31 23:59:59 UTC) -> included in open payables, NOT old_unpaid_bills
            FinancialObligation(
                tenant_id=tenant_id,
                obligation_code="OBL-STM-004",
                queue_type="VENDOR_PAYABLE",
                obligation_type="VENDOR_BILL",
                direction="PAYABLE",
                party_type="VENDOR",
                party_id=vid,
                source_entity_type="MANUAL",
                source_entity_id="src-4",
                vendor_id=vid,
                amount_due=Decimal("250.00"),
                amount_settled=Decimal("0.00"),
                outstanding_amount=Decimal("250.00"),
                status="OPEN",
                created_at=datetime(2026, 12, 31, 23, 59, 59, tzinfo=timezone.utc),
            ),
        ]
        db.add_all(obls)

        ledger_rows = [
            VendorLedger(
                tenant_id=tenant_id,
                vendor_id=vid,
                entry_date=date(2026, 11, 30),
                entry_type="APPROVED_TRIP_EXPENSE",
                reference_type="OBLIGATION",
                reference_id="src-1",
                debit_amount=Decimal("0.00"),
                credit_amount=Decimal("1500.00"),
                running_balance=Decimal("1500.00"),
                description="Prior period open bills",
                created_by=uid,
                created_at=datetime(2026, 11, 30, 20, 30, 0, tzinfo=timezone.utc),
            ),
            VendorLedger(
                tenant_id=tenant_id,
                vendor_id=vid,
                entry_date=date(2026, 12, 1),
                entry_type="APPROVED_TRIP_EXPENSE",
                reference_type="OBLIGATION",
                reference_id="src-3",
                debit_amount=Decimal("0.00"),
                credit_amount=Decimal("750.00"),
                running_balance=Decimal("2250.00"),
                description="Start date expense",
                created_by=uid,
                created_at=datetime(2026, 12, 1, 0, 0, 0, tzinfo=timezone.utc),
            ),
            VendorLedger(
                tenant_id=tenant_id,
                vendor_id=vid,
                entry_date=date(2026, 12, 31),
                entry_type="APPROVED_TRIP_EXPENSE",
                reference_type="OBLIGATION",
                reference_id="src-4",
                debit_amount=Decimal("0.00"),
                credit_amount=Decimal("250.00"),
                running_balance=Decimal("2500.00"),
                description="Final date expense",
                created_by=uid,
                created_at=datetime(2026, 12, 31, 23, 59, 59, tzinfo=timezone.utc),
            ),
            VendorLedger(
                tenant_id=tenant_id,
                vendor_id=vid,
                entry_date=date(2027, 1, 1),
                entry_type="APPROVED_TRIP_EXPENSE",
                reference_type="OBLIGATION",
                reference_id="src-5",
                debit_amount=Decimal("0.00"),
                credit_amount=Decimal("999.00"),
                running_balance=Decimal("3499.00"),
                description="Next period expense",
                created_by=uid,
                created_at=datetime(2027, 1, 1, 0, 0, 0, tzinfo=timezone.utc),
            ),
        ]
        db.add_all(ledger_rows)
        db.commit()

        # Verify UTC normalization persisted OBL-STM-002 cleanly
        obl2 = db.query(FinancialObligation).filter_by(obligation_code="OBL-STM-002").one()
        assert obl2.created_at.tzinfo == timezone.utc
        assert obl2.created_at == datetime(2026, 11, 30, 20, 30, 0, tzinfo=timezone.utc)

    resp = c.post(
        "/api/v1/statements/generate",
        headers=_auth(acc_tok),
        json={
            "vendor_id": vid,
            "statement_type": "VENDOR_PAYABLE",
            "period_start": "2026-12-01",
            "period_end": "2026-12-31",
        },
    )
    assert resp.status_code == 201, resp.text
    sid = resp.json()["id"]

    listed = c.get(f"/api/v1/statements?vendor_id={vid}", headers=_auth(acc_tok)).json()
    assert len(listed) == 1
    st = listed[0]
    assert st["opening_outstanding"] == 1500.0
    assert st["old_unpaid_bills"] == 1500.0
    assert st["new_bills"] == 1000.0
    assert st["net_payable"] == 2500.0
    assert st["closing_balance"] == 2500.0

    line_dates = [ln["entry_date"] for ln in st["snapshot"]["ledger_lines"]]
    assert line_dates == ["2026-12-01", "2026-12-31"]

    pdf_resp = c.get(f"/api/v1/statements/{sid}/export?format=pdf", headers=_auth(acc_tok))
    assert pdf_resp.status_code == 200
    assert pdf_resp.content[:4] == b"%PDF"
