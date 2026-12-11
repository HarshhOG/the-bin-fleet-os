from datetime import date, datetime, timezone
from decimal import Decimal

from fastapi.testclient import TestClient
import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.bootstrap import bootstrap_production
from app.db.base import Base
from app.db.session import get_db
from app.main import app
from app.models.finance import ExpenseCategory, FinancialObligation, LiabilityParty, TripExpense
from app.models.fleet import Truck, Vendor
from app.models.tenant import Team, User
from app.models.trip import Trip


@pytest.fixture()
def admin_client(tmp_path):
    db_file = tmp_path / "admin_enhancements.db"
    engine = create_engine(f"sqlite:///{db_file}", connect_args={"check_same_thread": False})
    Base.metadata.create_all(bind=engine)
    SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)

    def _override_db():
        db = SessionLocal()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = _override_db
    with SessionLocal() as db:
        boot_a = bootstrap_production(
            db,
            tenant_code="TENANT_A",
            legal_name="Tenant A Logistics Pvt Ltd",
            display_name="Tenant A Fleet OS",
            admin_email="super.a@tenant-a.example",
            admin_password="SuperPasswordAlpha#2026",
            admin_name="Super Admin A",
        )
        boot_b = bootstrap_production(
            db,
            tenant_code="TENANT_B",
            legal_name="Tenant B Logistics Pvt Ltd",
            display_name="Tenant B Fleet OS",
            admin_email="super.b@tenant-b.example",
            admin_password="SuperPasswordBeta#2026",
            admin_name="Super Admin B",
        )

    with TestClient(app) as c:
        yield c, SessionLocal, boot_a, boot_b

    app.dependency_overrides.clear()


def _login(client: TestClient, email: str, password: str) -> tuple[str, dict]:
    resp = client.post("/api/v1/auth/login", json={"email": email, "password": password})
    assert resp.status_code == 200, resp.text
    body = resp.json()
    return body["access_token"], body["user"]


def _headers(token: str, tenant_id: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}", "X-Tenant-ID": tenant_id}


def test_expense_category_and_liability_party_independence_and_reconciliation(admin_client):
    c, SessionLocal, boot_a, boot_b = admin_client
    tok_a, user_a = _login(c, "super.a@tenant-a.example", "SuperPasswordAlpha#2026")
    tok_b, _ = _login(c, "super.b@tenant-b.example", "SuperPasswordBeta#2026")
    h_a = _headers(tok_a, boot_a["tenant_id"])
    h_b = _headers(tok_b, boot_b["tenant_id"])

    # 1. Create an expense category with ONLY category_name -> no liability required or assigned
    cat_resp = c.post(
        "/api/v1/admin/expense-categories",
        json={"category_name": "Border Entry Pass"},
        headers=h_a,
    )
    assert cat_resp.status_code == 201, cat_resp.text
    cat = cat_resp.json()
    assert cat["category_name"] == "Border Entry Pass"
    assert cat["default_liability"] is None

    # 2. Create independent custom liability party without linking any category
    lp_resp = c.post(
        "/api/v1/admin/liability-parties",
        json={"party_name": "Transit Insurer", "party_type": "OTHER", "description": "Insurer reimburses cargo damage"},
        headers=h_a,
    )
    assert lp_resp.status_code == 201, lp_resp.text
    lp = lp_resp.json()
    assert lp["party_name"] == "Transit Insurer"
    assert lp["is_active"] is True

    # Confirm category stays completely unlinked to liability parties
    cats = c.get("/api/v1/admin/expense-categories", headers=h_a).json()
    created_cat = next(x for x in cats if x["id"] == cat["id"])
    assert created_cat["default_liability"] is None

    # Cross-tenant isolation on category and liability party updates
    assert c.patch(f"/api/v1/admin/expense-categories/{cat['id']}", json={"category_name": "Hacked"}, headers=h_b).status_code == 404
    assert c.patch(f"/api/v1/admin/liability-parties/{lp['id']}", json={"party_name": "Hacked"}, headers=h_b).status_code == 404

    # 3. Record expense with independent category + initial liability + actual payer,
    #    then change liability/payer/category during revision & Central Ops verification
    with SessionLocal() as db:
        v = Vendor(
            tenant_id=boot_a["tenant_id"],
            vendor_code="VND-A1",
            business_name="Alpha Carriers",
            contact_phone="9800001111",
            status="ACTIVE",
        )
        db.add(v)
        db.flush()
        tr = Truck(
            tenant_id=boot_a["tenant_id"],
            vehicle_number="KA01AD9900",
            vehicle_type="22FT",
            tonnage_capacity=Decimal("9.5"),
            vendor_id=v.id,
            joining_date=date.today(),
            status="ACTIVE",
        )
        db.add(tr)
        db.flush()
        trip = Trip(
            tenant_id=boot_a["tenant_id"],
            trip_code="TRP-A-001",
            trip_type="CUSTOMER_DELIVERY",
            booking_date=date.today(),
            truck_id=tr.id,
            vendor_id=v.id,
            origin_location="BLR",
            destination_location="CHN",
            operational_status="IN_TRANSIT",
            created_by=user_a["id"],
        )
        db.add(trip)
        db.commit()
        trip_id = trip.id

    exp_resp = c.post(
        "/api/v1/expenses",
        headers=h_a,
        json={
            "trip_id": trip_id,
            "category_id": cat["id"],
            "description": "State entry fee",
            "is_estimated": True,
            "amount": 500.0,
            "expense_date": date.today().isoformat(),
            "paid_by_type": "DRIVER",
            "paid_to": "State Checkpost",
            "responsible_party": "CUSTOMER",
        },
    )
    assert exp_resp.status_code == 201, exp_resp.text
    exp_id = exp_resp.json()["id"]
    assert exp_resp.json()["responsible_party"] == "CUSTOMER"

    # Revision selects independent liability party ("TRANSIT_INSURER") & different actual payer ("VENDOR")
    rev_resp = c.post(
        f"/api/v1/expenses/{exp_id}/revisions",
        headers=h_a,
        json={
            "revision_type": "ACTUAL",
            "amount": 650.0,
            "paid_by_type": "VENDOR",
            "responsible_party": lp["party_code"],
            "notes": "Updated actual & responsible insurer during reconciliation",
        },
    )
    assert rev_resp.status_code == 201, rev_resp.text
    assert rev_resp.json()["responsible_party"] == lp["party_code"]

    # Pre-approval reconciliation can also override liability/payer/category independently
    rec_pre = c.post(
        f"/api/v1/trips/{trip_id}/reconciliation",
        headers=h_a,
        json={
            "notes": "Pre-approval reconciliation check",
            "expense_overrides": [
                {
                    "expense_id": exp_id,
                    "responsible_party": "CUSTOMER",
                    "paid_by_type": "VENDOR",
                }
            ],
        },
    )
    assert rec_pre.status_code == 201, rec_pre.text
    assert rec_pre.json()["lines"][0]["responsible_party"] == "CUSTOMER"
    assert rec_pre.json()["lines"][0]["paid_by"] == "VENDOR"

    # Central Ops line verification can also select liability / payer / category cleanly
    verify_resp = c.post(
        f"/api/v1/central-ops/expenses/{exp_id}/verify",
        headers=h_a,
        json={
            "decision": "APPROVED",
            "approved_amount": 650.0,
            "paid_by_type": "DRIVER",
            "responsible_party": "COMPANY",
            "remarks": "Verified at reconciliation",
        },
    )
    assert verify_resp.status_code == 200, verify_resp.text
    assert verify_resp.json()["responsible_party"] == "COMPANY"
    assert verify_resp.json()["obligation_code"] is not None

    # Post-verification reconciliation reflects verified expense values accurately
    rec_resp = c.post(f"/api/v1/trips/{trip_id}/reconciliation", headers=h_a, json={"notes": "Final check"})
    assert rec_resp.status_code == 201, rec_resp.text
    assert rec_resp.json()["actual_expense_total"] == 650.0
    assert rec_resp.json()["lines"][0]["responsible_party"] == "COMPANY"


def test_config_history_audit_and_restore_preserves_history(admin_client):
    c, SessionLocal, boot_a, boot_b = admin_client
    tok_a, _ = _login(c, "super.a@tenant-a.example", "SuperPasswordAlpha#2026")
    tok_b, _ = _login(c, "super.b@tenant-b.example", "SuperPasswordBeta#2026")
    h_a = _headers(tok_a, boot_a["tenant_id"])
    h_b = _headers(tok_b, boot_b["tenant_id"])

    with SessionLocal() as db:
        v = Vendor(tenant_id=boot_a["tenant_id"], vendor_code="VND-C1", business_name="Config Fleet", contact_phone="9800002222", status="ACTIVE")
        db.add(v)
        db.flush()
        tr = Truck(tenant_id=boot_a["tenant_id"], vehicle_number="KA02CF1111", vehicle_type="17FT", tonnage_capacity=Decimal("5.5"), vendor_id=v.id, joining_date=date.today(), status="ACTIVE")
        db.add(tr)
        db.commit()
        truck_id = tr.id

    # Create Trip 1 under v1 Transit Rules (400 km/day)
    t1 = c.post(
        "/api/v1/trips",
        headers=h_a,
        json={
            "booking_date": date.today().isoformat(),
            "truck_id": truck_id,
            "origin_location": "BLR",
            "destination_location": "HYD",
            "expected_distance_km": 400,
            "starting_km": 1000,
            "trip_created_at": "2026-10-01T08:00:00+00:00",
        },
    ).json()

    # Save v2 and v3 for TRANSIT_RULES
    v2 = c.put(
        "/api/v1/admin/configs/TRANSIT_RULES/transit_defaults",
        headers=h_a,
        json={
            "value": {"transit_daily_benchmark_km": 500, "transit_buffer_hours": 2, "gps_discrepancy_km_threshold": 15.0, "timezone": "Asia/Kolkata"},
            "effective_from": datetime.now(timezone.utc).isoformat(),
            "change_reason": "Highway corridor speed upgrade",
        },
    )
    assert v2.status_code == 200
    assert v2.json()["version_no"] == 2
    assert v2.json()["previous_value"]["transit_daily_benchmark_km"] == 400

    v3 = c.put(
        "/api/v1/admin/configs/TRANSIT_RULES/transit_defaults",
        headers=h_a,
        json={
            "value": {"transit_daily_benchmark_km": 600, "transit_buffer_hours": 1, "gps_discrepancy_km_threshold": 12.0, "timezone": "Asia/Kolkata"},
            "effective_from": datetime.now(timezone.utc).isoformat(),
            "change_reason": "Expressway pilot benchmark",
        },
    )
    assert v3.status_code == 200
    assert v3.json()["version_no"] == 3

    hist = c.get("/api/v1/admin/configs/history?config_group=TRANSIT_RULES&config_key=transit_defaults", headers=h_a).json()
    assert len(hist) == 3
    assert hist[0]["created_by_name"] == "Super Admin A"
    v2_row = next(row for row in hist if row["version_no"] == 2)

    # Tenant B cannot inspect or restore Tenant A's config version
    assert c.post(f"/api/v1/admin/configs/history/{v2_row['id']}/restore", headers=h_b, json={}).status_code == 404

    # Restore v2 -> must create NEW v4 ACTIVE without deleting/overwriting v1..v3
    restored = c.post(
        f"/api/v1/admin/configs/history/{v2_row['id']}/restore",
        headers=h_a,
        json={"change_reason": "Rollback expressway benchmark to v2 (500 km/day)"},
    )
    assert restored.status_code == 200, restored.text
    r_body = restored.json()
    assert r_body["version_no"] == 4
    assert r_body["status"] == "ACTIVE"
    assert r_body["value"]["transit_daily_benchmark_km"] == 500
    assert r_body["previous_value"]["transit_daily_benchmark_km"] == 600

    hist_after = c.get("/api/v1/admin/configs/history?config_group=TRANSIT_RULES&config_key=transit_defaults", headers=h_a).json()
    assert [row["version_no"] for row in hist_after] == [4, 3, 2, 1]
    assert sum(1 for row in hist_after if row["status"] == "ACTIVE") == 1

    # Trip 1 still preserves v1 historical snapshot (400 km/day), while Trip 2 uses restored v4 (500 km/day)
    t1_detail = c.get(f"/api/v1/trips/{t1['id']}", headers=h_a).json()
    assert t1_detail["trip"]["sla_config_snapshot"]["transit_daily_benchmark_km"] == 400

    t2 = c.post(
        "/api/v1/trips",
        headers=h_a,
        json={
            "booking_date": date.today().isoformat(),
            "truck_id": truck_id,
            "origin_location": "BLR",
            "destination_location": "HYD",
            "expected_distance_km": 400,
            "starting_km": 1500,
        },
    ).json()
    t2_detail = c.get(f"/api/v1/trips/{t2['id']}", headers=h_a).json()
    assert t2_detail["trip"]["sla_config_snapshot"]["transit_daily_benchmark_km"] == 500


def test_user_edit_soft_delete_token_revocation_and_last_super_admin_guard(admin_client):
    c, SessionLocal, boot_a, boot_b = admin_client
    tok_a, admin_a = _login(c, "super.a@tenant-a.example", "SuperPasswordAlpha#2026")
    tok_b, _ = _login(c, "super.b@tenant-b.example", "SuperPasswordBeta#2026")
    h_a = _headers(tok_a, boot_a["tenant_id"])
    h_b = _headers(tok_b, boot_b["tenant_id"])

    # Cannot delete or deactivate the last active Super Admin
    assert c.delete(f"/api/v1/admin/users/{admin_a['id']}", headers=h_a).status_code == 422
    assert c.patch(f"/api/v1/admin/users/{admin_a['id']}", json={"status": "INACTIVE"}, headers=h_a).status_code == 422
    assert c.patch(f"/api/v1/admin/users/{admin_a['id']}", json={"role_codes": ["ADMIN"]}, headers=h_a).status_code == 422

    # Create Team and User 1 (who will perform operational action -> soft-deleted on delete)
    team_id = c.post("/api/v1/admin/teams", json={"team_code": "OPS-NORTH", "name": "North Team"}, headers=h_a).json()["id"]
    u1_resp = c.post(
        "/api/v1/admin/users",
        json={
            "email": "exec1@tenant-a.example",
            "password": "ExecOnePassword#2026",
            "full_name": "Exec One",
            "role_codes": ["LOGISTICS_EXEC"],
            "team_id": team_id,
        },
        headers=h_a,
    )
    assert u1_resp.status_code == 201
    u1_id = u1_resp.json()["id"]

    # Create User 2 (unused account -> email uniqueness & clean delete)
    u2_id = c.post(
        "/api/v1/admin/users",
        json={"email": "temp@tenant-a.example", "password": "TempUserPass#2026", "full_name": "Temp User", "role_codes": ["GROUND_OPS"]},
        headers=h_a,
    ).json()["id"]

    # Email uniqueness check during Edit User
    dup_edit = c.patch(f"/api/v1/admin/users/{u1_id}", json={"email": "temp@tenant-a.example"}, headers=h_a)
    assert dup_edit.status_code == 409

    # Valid Edit User (name, email, role, team)
    edit_ok = c.patch(
        f"/api/v1/admin/users/{u1_id}",
        json={"full_name": "Exec One Updated", "email": "exec1.updated@tenant-a.example", "role_codes": ["TEAM_LEAD"], "team_id": team_id},
        headers=h_a,
    )
    assert edit_ok.status_code == 200
    assert edit_ok.json()["full_name"] == "Exec One Updated"
    assert edit_ok.json()["roles"] == ["TEAM_LEAD"]

    # Cross-tenant user edit/delete blocked
    assert c.patch(f"/api/v1/admin/users/{u1_id}", json={"full_name": "Cross"}, headers=h_b).status_code == 404
    assert c.delete(f"/api/v1/admin/users/{u1_id}", headers=h_b).status_code == 404

    # Log in as u1 and create a trip (historical operational attribution)
    tok_u1, _ = _login(c, "exec1.updated@tenant-a.example", "ExecOnePassword#2026")
    h_u1 = _headers(tok_u1, boot_a["tenant_id"])
    assert c.get("/api/v1/trips", headers=h_u1).status_code == 200

    # Non-admin u1 cannot manage categories, liability parties, configs, or delete users (RBAC enforced)
    assert c.post("/api/v1/admin/expense-categories", json={"category_name": "Unauthorized"}, headers=h_u1).status_code == 403
    assert c.post("/api/v1/admin/liability-parties", json={"party_name": "Unauthorized"}, headers=h_u1).status_code == 403
    assert c.get("/api/v1/admin/configs/history", headers=h_u1).status_code == 403
    assert c.delete(f"/api/v1/admin/users/{u2_id}", headers=h_u1).status_code == 403

    with SessionLocal() as db:
        v = Vendor(tenant_id=boot_a["tenant_id"], vendor_code="VND-U1", business_name="U1 Fleet", contact_phone="9800003333", status="ACTIVE")
        db.add(v)
        db.flush()
        tr = Truck(tenant_id=boot_a["tenant_id"], vehicle_number="KA03U19999", vehicle_type="22FT", tonnage_capacity=Decimal("9.5"), vendor_id=v.id, joining_date=date.today(), status="ACTIVE")
        db.add(tr)
        db.commit()
        truck_id = tr.id

    created_trip = c.post(
        "/api/v1/trips",
        headers=h_u1,
        json={"booking_date": date.today().isoformat(), "truck_id": truck_id, "origin_location": "BLR", "destination_location": "PUNE", "expected_distance_km": 500, "starting_km": 100},
    )
    assert created_trip.status_code == 201
    trip_id = created_trip.json()["id"]

    # Delete u1 -> must soft-delete, immediately revoke existing JWT token, and preserve trip attribution!
    del_u1 = c.delete(f"/api/v1/admin/users/{u1_id}", headers=h_a)
    assert del_u1.status_code == 200
    assert del_u1.json()["deletion_mode"] == "SOFT_DELETE"
    assert del_u1.json()["historical_attribution_preserved"] is True

    # Existing active token for u1 is IMMEDIATELY revoked (401) and login is blocked (403)
    assert c.get("/api/v1/trips", headers=h_u1).status_code == 401
    assert c.post("/api/v1/auth/login", json={"email": "exec1.updated@tenant-a.example", "password": "ExecOnePassword#2026"}).status_code == 403

    # Trip historical attribution stays intact
    with SessionLocal() as db:
        db_user = db.get(User, u1_id)
        db_trip = db.get(Trip, trip_id)
        assert db_user is not None and db_user.deleted_at is not None and db_user.status == "INACTIVE"
        assert db_trip.created_by == u1_id

    # Delete unused u2 -> physical delete cleanly allowed when zero historical refs
    del_u2 = c.delete(f"/api/v1/admin/users/{u2_id}", headers=h_a)
    assert del_u2.status_code == 200
    assert del_u2.json()["deletion_mode"] == "HARD_DELETE"
