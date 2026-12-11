from datetime import date

from fastapi.testclient import TestClient
import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.bootstrap import bootstrap_production
from app.db.base import Base
from app.db.session import get_db
from app.main import app


@pytest.fixture()
def vendor_client(tmp_path):
    db_file = tmp_path / "vendors_create.db"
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
            admin_email="admin.a@tenant-a.example",
            admin_password="StrongVendorPassA#2026",
            admin_name="Admin Alpha",
        )
        boot_b = bootstrap_production(
            db,
            tenant_code="TENANT_B",
            legal_name="Tenant B Logistics Pvt Ltd",
            display_name="Tenant B Fleet OS",
            admin_email="admin.b@tenant-b.example",
            admin_password="StrongVendorPassB#2026",
            admin_name="Admin Beta",
        )

    with TestClient(app) as c:
        yield c, boot_a, boot_b

    app.dependency_overrides.clear()


def _login(c: TestClient, email: str, password: str) -> dict:
    resp = c.post("/api/v1/auth/login", json={"email": email, "password": password})
    assert resp.status_code == 200, resp.text
    return resp.json()


def _headers(token: str, tenant_id: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}", "X-Tenant-ID": tenant_id}


def test_create_vendor_validations_rbac_audit_and_truck_onboarding(vendor_client):
    c, boot_a, boot_b = vendor_client
    login_a = _login(c, "admin.a@tenant-a.example", "StrongVendorPassA#2026")
    login_b = _login(c, "admin.b@tenant-b.example", "StrongVendorPassB#2026")
    h_a = _headers(login_a["access_token"], boot_a["tenant_id"])
    h_b = _headers(login_b["access_token"], boot_b["tenant_id"])

    # Unauthenticated request rejected
    assert c.post("/api/v1/vendors", json={"vendor_code": "V1", "business_name": "X", "contact_phone": "9999999999"}).status_code == 401

    # Non-fleet-manage role (GROUND_OPS lacks fleet.truck.manage) blocked with 403
    gops_res = c.post(
        "/api/v1/admin/users",
        headers=h_a,
        json={
            "email": "ground.a@tenant-a.example",
            "password": "GroundOpsPassword#2026",
            "full_name": "Ground Ops A",
            "role_codes": ["GROUND_OPS"],
        },
    )
    assert gops_res.status_code == 201
    gops_tok = _login(c, "ground.a@tenant-a.example", "GroundOpsPassword#2026")["access_token"]
    assert (
        c.post(
            "/api/v1/vendors",
            headers=_headers(gops_tok, boot_a["tenant_id"]),
            json={"vendor_code": "VND-FORBID", "business_name": "Blocked", "contact_phone": "9999999999"},
        ).status_code
        == 403
    )

    # Validation checks: blank required fields / bad TDS rejected with 422
    assert c.post("/api/v1/vendors", headers=h_a, json={"vendor_code": "   ", "business_name": "B", "contact_phone": "9800000000"}).status_code == 422
    assert c.post("/api/v1/vendors", headers=h_a, json={"vendor_code": "V1", "business_name": "  ", "contact_phone": "9800000000"}).status_code == 422
    assert c.post("/api/v1/vendors", headers=h_a, json={"vendor_code": "V1", "business_name": "B", "contact_phone": "9800000000", "tds_rate_pct": 120}).status_code == 422

    # Full vendor creation succeeds with normalized code & tax/bank fields
    created = c.post(
        "/api/v1/vendors",
        headers=h_a,
        json={
            "vendor_code": " vnd-001 ",
            "business_name": "Kaveri Transports Pvt Ltd",
            "owner_name": "Ramesh",
            "contact_phone": "9845011122",
            "contact_email": "accounts@kaveri.example",
            "pan_number": "aaack1234a",
            "gstin": "29aaack1234a1z5",
            "bank_account_name": "Kaveri Transports Pvt Ltd",
            "bank_account_no": "123456789012",
            "bank_ifsc": "hdfc0001234",
            "bank_name": "HDFC Bank",
            "registered_address": "Peenya Industrial Area, Bengaluru",
            "credit_period_days": 45,
            "tds_rate_pct": 2.0,
            "opening_balance": 1500.5,
            "payment_terms_default": "bill_to_pay",
        },
    )
    assert created.status_code == 201, created.text
    v_body = created.json()
    assert v_body["vendor_code"] == "VND-001"
    assert v_body["business_name"] == "Kaveri Transports Pvt Ltd"
    assert v_body["status"] == "ACTIVE"

    # Duplicate vendor code in same tenant returns 409 Conflict
    dup = c.post(
        "/api/v1/vendors",
        headers=h_a,
        json={"vendor_code": "VND-001", "business_name": "Duplicate", "contact_phone": "9999999999"},
    )
    assert dup.status_code == 409

    # Same vendor code is allowed in Tenant B, and Tenant B cannot onboard truck to Tenant A vendor
    other_created = c.post(
        "/api/v1/vendors",
        headers=h_b,
        json={"vendor_code": "VND-001", "business_name": "Beta Logistics", "contact_phone": "9888888888"},
    )
    assert other_created.status_code == 201
    assert (
        c.post(
            "/api/v1/trucks",
            headers=h_b,
            json={
                "vehicle_number": "KA05TEST11",
                "vehicle_type": "22FT",
                "tonnage_capacity": 9.5,
                "vendor_id": v_body["id"],
                "joining_date": date.today().isoformat(),
            },
        ).status_code
        == 404
    )

    # New vendor appears in /vendors, /reports/vendor-exposure, and can onboard a vehicle
    vendors_list = c.get("/api/v1/vendors", headers=h_a).json()
    assert len(vendors_list) == 1
    assert vendors_list[0]["pan_number"] == "AAACK1234A"
    assert vendors_list[0]["credit_period_days"] == 45

    exposure = c.get("/api/v1/reports/vendor-exposure", headers=h_a).json()
    assert len(exposure) == 1
    assert exposure[0]["current_net_payable"] == 1500.5

    truck_resp = c.post(
        "/api/v1/trucks",
        headers=h_a,
        json={
            "vehicle_number": "KA01KT0001",
            "vehicle_type": "22FT",
            "tonnage_capacity": 9.5,
            "vendor_id": v_body["id"],
            "joining_date": date.today().isoformat(),
        },
    )
    assert truck_resp.status_code == 201

    # Audit log recorded for VENDOR creation
    logs = c.get(f"/api/v1/audit-logs?entity_type=VENDOR&entity_id={v_body['id']}", headers=h_a).json()
    assert len(logs) == 1
    assert logs[0]["action"] == "CREATE"
    assert logs[0]["new_values"]["vendor_code"] == "VND-001"
