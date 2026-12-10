from datetime import datetime, timedelta, timezone
from decimal import Decimal

from fastapi.testclient import TestClient
from jose import jwt
import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.api.v1.auth import BOOTSTRAP_CONFIG_KEYS
from app.bootstrap import bootstrap_production
from app.core.config import settings
from app.db.base import Base
from app.db.session import get_db
from app.main import app
from app.models.finance import FinancialObligation
from app.models.tenant import Team
from app.services.config_service import get_effective_config, get_effective_configs_bulk, update_config_version


@pytest.fixture()
def isolated_client(tmp_path):
    db_file = tmp_path / "phase3_perf_audit.db"
    eng = create_engine(f"sqlite:///{db_file}", connect_args={"check_same_thread": False})
    Base.metadata.create_all(bind=eng)
    SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=eng)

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
            admin_password="StrongPasswordAlpha#2026",
            admin_name="Admin Alpha",
        )
        boot_b = bootstrap_production(
            db,
            tenant_code="TENANT_B",
            legal_name="Tenant B Logistics Pvt Ltd",
            display_name="Tenant B Fleet OS",
            admin_email="admin.b@tenant-b.example",
            admin_password="StrongPasswordBeta#2026",
            admin_name="Admin Beta",
        )

    with TestClient(app) as client:
        yield client, SessionLocal, boot_a, boot_b

    app.dependency_overrides.clear()


def _login(client: TestClient, email: str, password: str, tenant_code: str | None = None) -> dict:
    payload = {"email": email, "password": password}
    if tenant_code:
        payload["tenant_code"] = tenant_code
    resp = client.post("/api/v1/auth/login", json=payload)
    assert resp.status_code == 200, resp.text
    return resp.json()


def test_get_effective_configs_bulk_matches_single_lookups(isolated_client):
    _, SessionLocal, boot_a, _ = isolated_client
    tenant_id = boot_a["tenant_id"]
    admin_id = boot_a["admin_user_id"]

    with SessionLocal() as db:
        update_config_version(
            db,
            tenant_id=tenant_id,
            config_group="SLA_RULES",
            config_key="sla_defaults",
            new_value={"loading_cutoff_hour": 17, "transit_daily_benchmark_km": 450, "timezone": "Asia/Kolkata"},
            effective_from=datetime.now(timezone.utc) - timedelta(hours=1),
            effective_to=None,
            change_reason="Phase 3 bulk equivalence check",
            actor_user_id=admin_id,
            actor_role="SUPER_ADMIN",
        )
        db.commit()

        bulk = get_effective_configs_bulk(db, tenant_id=tenant_id, keys=BOOTSTRAP_CONFIG_KEYS)
        assert set(bulk.keys()) == set(BOOTSTRAP_CONFIG_KEYS)
        for pair in BOOTSTRAP_CONFIG_KEYS:
            single_val, single_id = get_effective_config(db, tenant_id=tenant_id, config_group=pair[0], config_key=pair[1])
            assert bulk[pair] == (single_val, single_id)
        assert bulk[("SLA_RULES", "sla_defaults")][0]["loading_cutoff_hour"] == 17


def test_login_and_bootstrap_preserve_full_rbac_and_tenant_payloads(isolated_client):
    client, _, boot_a, boot_b = isolated_client

    login_a = _login(client, "admin.a@tenant-a.example", "StrongPasswordAlpha#2026")
    assert login_a["user"]["tenant_id"] == boot_a["tenant_id"]
    assert login_a["user"]["tenant_name"] == "Tenant A Fleet OS"
    assert "SUPER_ADMIN" in login_a["user"]["roles"]
    assert "admin.audit_logs.view" in login_a["user"]["permissions"]

    headers_a = {"Authorization": f"Bearer {login_a['access_token']}", "X-Tenant-ID": boot_a["tenant_id"]}
    boot_resp = client.get("/api/v1/masters/bootstrap", headers=headers_a)
    assert boot_resp.status_code == 200
    assert "no-store" in boot_resp.headers.get("cache-control", "")
    data = boot_resp.json()
    assert len(data["expense_categories"]) == 11
    assert len(data["payment_modes"]) == 5
    assert "sla_defaults" in data["configurable_options"]

    # Wrong tenant_id header rejected cleanly with 403
    mismatch_headers = {"Authorization": f"Bearer {login_a['access_token']}", "X-Tenant-ID": boot_b["tenant_id"]}
    assert client.get("/api/v1/masters/bootstrap", headers=mismatch_headers).status_code == 403


def test_expired_jwt_rejected(isolated_client):
    client, _, boot_a, _ = isolated_client
    expired_payload = {
        "sub": boot_a["admin_user_id"],
        "tenant_id": boot_a["tenant_id"],
        "email": "admin.a@tenant-a.example",
        "roles": ["SUPER_ADMIN"],
        "permissions": ["admin.audit_logs.view"],
        "iat": int((datetime.now(timezone.utc) - timedelta(hours=10)).timestamp()),
        "exp": int((datetime.now(timezone.utc) - timedelta(minutes=5)).timestamp()),
    }
    expired_token = jwt.encode(expired_payload, settings.JWT_SECRET_KEY, algorithm=settings.JWT_ALGORITHM)
    resp = client.get(
        "/api/v1/dashboard/summary",
        headers={"Authorization": f"Bearer {expired_token}", "X-Tenant-ID": boot_a["tenant_id"]},
    )
    assert resp.status_code == 401


def test_dashboard_summary_sql_aggregation_and_filtered_empty_lists(isolated_client):
    client, SessionLocal, boot_a, _ = isolated_client
    login_a = _login(client, "admin.a@tenant-a.example", "StrongPasswordAlpha#2026")
    headers_a = {"Authorization": f"Bearer {login_a['access_token']}", "X-Tenant-ID": boot_a["tenant_id"]}

    with SessionLocal() as db:
        db.add_all(
            [
                FinancialObligation(
                    tenant_id=boot_a["tenant_id"],
                    obligation_code="OBL-TEST-1",
                    queue_type="VENDOR_PAYABLE",
                    obligation_type="VENDOR_RENTAL",
                    direction="PAYABLE",
                    party_type="VENDOR",
                    party_id="v1",
                    source_entity_type="MANUAL",
                    source_entity_id="s1",
                    amount_due=Decimal("12500.50"),
                    amount_settled=Decimal("0.00"),
                    outstanding_amount=Decimal("12500.50"),
                    status="OPEN",
                ),
                FinancialObligation(
                    tenant_id=boot_a["tenant_id"],
                    obligation_code="OBL-TEST-2",
                    queue_type="REIMBURSEMENT",
                    obligation_type="DRIVER_REIMBURSEMENT",
                    direction="PAYABLE",
                    party_type="EMPLOYEE",
                    party_id="e1",
                    source_entity_type="MANUAL",
                    source_entity_id="s2",
                    amount_due=Decimal("750.25"),
                    amount_settled=Decimal("250.25"),
                    outstanding_amount=Decimal("500.00"),
                    status="PARTIALLY_SETTLED",
                ),
            ]
        )
        db.commit()

    dash = client.get("/api/v1/dashboard/summary", headers=headers_a)
    assert dash.status_code == 200
    body = dash.json()
    assert body["queue_totals"]["VENDOR_PAYABLE"] == 12500.50
    assert body["queue_totals"]["REIMBURSEMENT"] == 500.00
    assert body["queue_totals"]["CUSTOMER_RECEIVABLE"] == 0.0
    assert client.get("/api/v1/trucks", headers=headers_a).json() == []
    assert client.get("/api/v1/accounts/queues/VENDOR_PAYABLE", headers=headers_a).status_code == 200
    assert client.get("/api/v1/payments", headers=headers_a).json() == []
    assert client.get("/api/v1/collections", headers=headers_a).json() == []


def test_audit_logs_rbac_and_cross_tenant_user_assignment_blocked(isolated_client):
    client, SessionLocal, boot_a, boot_b = isolated_client
    login_a = _login(client, "admin.a@tenant-a.example", "StrongPasswordAlpha#2026")
    login_b = _login(client, "admin.b@tenant-b.example", "StrongPasswordBeta#2026")
    headers_a = {"Authorization": f"Bearer {login_a['access_token']}", "X-Tenant-ID": boot_a["tenant_id"]}
    headers_b = {"Authorization": f"Bearer {login_b['access_token']}", "X-Tenant-ID": boot_b["tenant_id"]}

    # Create a team in Tenant B
    team_b_resp = client.post("/api/v1/admin/teams", json={"team_code": "TB-OPS", "name": "Tenant B Ops"}, headers=headers_b)
    assert team_b_resp.status_code == 201
    team_b_id = team_b_resp.json()["id"]

    # Tenant A admin cannot create a user referencing Tenant B's team
    bad_user = client.post(
        "/api/v1/admin/users",
        json={
            "email": "cross@tenant-a.example",
            "password": "CrossTenantTest#2026",
            "full_name": "Cross Tenant Probe",
            "role_codes": ["GROUND_OPS"],
            "team_id": team_b_id,
        },
        headers=headers_a,
    )
    assert bad_user.status_code == 404

    # Create a GROUND_OPS user in Tenant A (does NOT have admin.audit_logs.view)
    gops_resp = client.post(
        "/api/v1/admin/users",
        json={
            "email": "groundops@tenant-a.example",
            "password": "GroundOpsUser#2026",
            "full_name": "Ground Ops User",
            "role_codes": ["GROUND_OPS"],
        },
        headers=headers_a,
    )
    assert gops_resp.status_code == 201
    gops_user_id = gops_resp.json()["id"]

    # Cannot patch user to reference Tenant B's team
    bad_patch = client.patch(
        f"/api/v1/admin/users/{gops_user_id}",
        json={"team_id": team_b_id},
        headers=headers_a,
    )
    assert bad_patch.status_code == 404

    # Audit logs RBAC: unauthenticated -> 401, GROUND_OPS -> 403, ADMIN -> 200 (tenant-scoped)
    assert client.get("/api/v1/audit-logs").status_code == 401
    gops_login = _login(client, "groundops@tenant-a.example", "GroundOpsUser#2026")
    gops_headers = {"Authorization": f"Bearer {gops_login['access_token']}", "X-Tenant-ID": boot_a["tenant_id"]}
    assert client.get("/api/v1/audit-logs", headers=gops_headers).status_code == 403
    admin_logs = client.get("/api/v1/audit-logs", headers=headers_a)
    assert admin_logs.status_code == 200
    assert all(row["entity_id"] != team_b_id for row in admin_logs.json())

    # Double-check Team table row isolation
    with SessionLocal() as db:
        assert db.query(Team).filter(Team.tenant_id == boot_a["tenant_id"]).count() == 0
        assert db.query(Team).filter(Team.tenant_id == boot_b["tenant_id"]).count() == 1
