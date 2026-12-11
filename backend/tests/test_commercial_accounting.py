from datetime import date
from decimal import Decimal
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker

from app.bootstrap import bootstrap_production
from app.core.security import hash_password
from app.db.base import Base
from app.db.session import get_db
from app.main import app
from app.models.ops import AuditLog
from app.models.finance import (
    ExpenseCategory,
    FinancialObligation,
    PaymentMode,
    VendorLedger,
)
from app.models.fleet import Driver, Truck, Vendor
from app.models.tenant import Employee, Role, Team, User, UserRole
from app.models.trip import Trip


@pytest.fixture()
def comm_client(tmp_path):
    db_file = tmp_path / "commercial_accounting.db"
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
        boot = bootstrap_production(
            db,
            tenant_code="THEBIN",
            legal_name="BIN Logistics Pvt Ltd",
            display_name="BIN Fleet OS",
            admin_email="superadmin@bin.test",
            admin_password="SuperSecurePassword#2026",
            admin_name="Super Admin",
        )
        tid = boot["tenant_id"]

        team = Team(tenant_id=tid, team_code="CORR-NORTH", name="North Corridor")
        db.add(team)
        db.flush()

        # Second approver user for strict Maker-Checker testing
        emp2 = Employee(
            tenant_id=tid,
            employee_code="EMP-FIN-CHK",
            full_name="Finance Checker",
            department="Finance",
            designation="Finance Manager",
            phone="9800000099",
            email="checker@bin.test",
            team_id=team.id,
        )
        db.add(emp2)
        db.flush()

        u_chk = User(
            tenant_id=tid,
            employee_id=emp2.id,
            email="checker@bin.test",
            password_hash=hash_password("CheckerPassword#2026"),
            status="ACTIVE",
        )
        db.add(u_chk)
        db.flush()

        fin_role = db.scalar(select(Role).where(Role.tenant_id == tid, Role.code == "FINANCE_MANAGER"))
        assert fin_role is not None
        db.add(UserRole(tenant_id=tid, user_id=u_chk.id, role_id=fin_role.id, team_id=team.id))

        # Two independent vendors
        v1 = Vendor(
            tenant_id=tid,
            vendor_code="VND-ALPHA",
            business_name="Alpha Fleet Logistics",
            contact_phone="9800000001",
            status="ACTIVE",
        )
        v2 = Vendor(
            tenant_id=tid,
            vendor_code="VND-BETA",
            business_name="Beta Carriers",
            contact_phone="9800000002",
            status="ACTIVE",
        )
        db.add_all([v1, v2])
        db.flush()

        # Vendor portal user (cannot override commercial snapshots)
        u_vnd = User(
            tenant_id=tid,
            vendor_id=v1.id,
            email="vendor@alpha.test",
            password_hash=hash_password("VendorPassword#2026"),
            status="ACTIVE",
        )
        db.add(u_vnd)
        db.flush()
        vnd_role = db.scalar(select(Role).where(Role.tenant_id == tid, Role.code == "VENDOR_USER"))
        assert vnd_role is not None
        db.add(UserRole(tenant_id=tid, user_id=u_vnd.id, role_id=vnd_role.id))

        t1 = Truck(
            tenant_id=tid,
            vehicle_number="KA01CA1001",
            vehicle_type="32FT_MXL",
            tonnage_capacity=Decimal("15.00"),
            vendor_id=v1.id,
            team_id=team.id,
            joining_date=date(2026, 1, 1),
            status="ACTIVE",
        )
        t2 = Truck(
            tenant_id=tid,
            vehicle_number="KA01CB2002",
            vehicle_type="22FT",
            tonnage_capacity=Decimal("9.00"),
            vendor_id=v2.id,
            team_id=team.id,
            joining_date=date(2026, 1, 1),
            status="ACTIVE",
        )
        d1 = Driver(
            tenant_id=tid,
            driver_code="DRV-A1",
            vendor_id=v1.id,
            full_name="Driver Alpha",
            mobile="9700000001",
        )
        db.add_all([t1, t2, d1])
        db.commit()

        ids = {
            "tenant_id": tid,
            "team_id": team.id,
            "vendor1_id": v1.id,
            "vendor2_id": v2.id,
            "truck1_id": t1.id,
            "truck2_id": t2.id,
            "driver1_id": d1.id,
        }

    with TestClient(app) as c:
        yield c, SessionLocal, ids

    app.dependency_overrides.clear()


def _login(c: TestClient, email: str, password: str) -> str:
    r = c.post("/api/v1/auth/login", json={"email": email, "password": password})
    assert r.status_code == 200, r.text
    return r.json()["access_token"]


def _headers(token: str, tenant_id: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}", "X-Tenant-ID": tenant_id}


def test_section_a_b_contract_profit_share_and_immutable_trip_snapshot(comm_client):
    c, SessionLocal, ids = comm_client
    tid = ids["tenant_id"]
    admin_tok = _login(c, "superadmin@bin.test", "SuperSecurePassword#2026")
    vnd_tok = _login(c, "vendor@alpha.test", "VendorPassword#2026")
    h_admin = _headers(admin_tok, tid)
    h_vnd = _headers(vnd_tok, tid)

    # Section A: Independent contract profit-sharing & rental configurations for two different vendors
    c1_resp = c.post(
        f"/api/v1/trucks/{ids['truck1_id']}/contracts",
        headers=h_admin,
        json={
            "contract_code": "CNT-ALPHA",
            "effective_from": "2026-01-01",
            "effective_to": "2026-12-31",
            "rental_model": "FIXED_TRIP",
            "rental_charging_basis": "PER_TRIP",
            "fixed_trip_rental_amt": 4000,
            "fixed_profit_share_amt": 1200,
            "expense_recovery_rules": {"notes": "Company paid trip charges recoverable from vendor"},
            "other_charges": [{"code": "GPS_FEE", "label": "GPS Tracking Fee", "amount": 300, "direction": "VENDOR_OWES_BIN", "category": "CHARGE"}],
            "deductions": [{"code": "TOLL_ALLOW", "label": "Toll Allowance Credit", "amount": 200, "direction": "BIN_OWES_VENDOR", "category": "DEDUCTION"}],
            "status": "ACTIVE",
        },
    )
    assert c1_resp.status_code == 201, c1_resp.text
    c1 = c1_resp.json()
    assert c1["version_no"] == 1
    assert c1["fixed_trip_rental_amt"] == 4000.0
    assert c1["fixed_profit_share_amt"] == 1200.0

    c2_resp = c.post(
        f"/api/v1/trucks/{ids['truck2_id']}/contracts",
        headers=h_admin,
        json={
            "contract_code": "CNT-BETA",
            "effective_from": "2026-01-01",
            "rental_model": "ZERO_RENTAL",
            "rental_charging_basis": "NONE",
            "fixed_trip_rental_amt": 0,
            "fixed_profit_share_amt": 2500,
            "status": "ACTIVE",
        },
    )
    assert c2_resp.status_code == 201, c2_resp.text
    assert c2_resp.json()["fixed_profit_share_amt"] == 2500.0

    # Verify contract status lifecycle endpoint works
    c1_pause = c.patch(
        f"/api/v1/contracts/{c1['id']}/status",
        headers=h_admin,
        json={"status": "ACTIVE", "reason": "Confirmed commercial schedule"},
    )
    assert c1_pause.status_code == 200

    # Section B: Create Trip 1 -> captures immutable snapshot of contract v1
    tr1_resp = c.post(
        "/api/v1/trips",
        headers=h_admin,
        json={
            "trip_type": "LINE_HAUL",
            "booking_date": "2026-06-10",
            "truck_id": ids["truck1_id"],
            "origin_location": "Bengaluru",
            "destination_location": "Hyderabad",
            "expected_distance_km": 570,
            "expected_revenue_amt": 15000,
            "payment_terms": "TO_PAY",
            "collection_owner_party": "BIN",
        },
    )
    assert tr1_resp.status_code == 201, tr1_resp.text
    tr1_id = tr1_resp.json()["id"]
    assert tr1_resp.json()["contract_version_no"] == 1
    assert tr1_resp.json()["commercial_snapshot"]["vehicle_rental_amount"] == 4000.0
    assert tr1_resp.json()["commercial_snapshot"]["fixed_profit_share_amt"] == 1200.0

    # Amend contract on Truck 1 to v2 (drastically higher values)
    c1_v2 = c.post(
        f"/api/v1/trucks/{ids['truck1_id']}/contracts",
        headers=h_admin,
        json={
            "contract_code": "CNT-ALPHA",
            "effective_from": "2026-06-15",
            "rental_model": "FIXED_TRIP",
            "rental_charging_basis": "PER_TRIP",
            "fixed_trip_rental_amt": 9999,
            "fixed_profit_share_amt": 5555,
            "status": "ACTIVE",
            "amendment_reason": "Mid-month tariff revision",
        },
    )
    assert c1_v2.status_code == 201
    assert c1_v2.json()["version_no"] == 2

    # Create Trip 2 on or after 2026-06-15 -> gets v2
    tr2_resp = c.post(
        "/api/v1/trips",
        headers=h_admin,
        json={
            "trip_type": "LINE_HAUL",
            "booking_date": "2026-06-20",
            "truck_id": ids["truck1_id"],
            "origin_location": "Chennai",
            "destination_location": "Bengaluru",
            "expected_distance_km": 350,
            "expected_revenue_amt": 14000,
            "payment_terms": "TO_PAY",
            "collection_owner_party": "BIN",
        },
    )
    assert tr2_resp.status_code == 201
    assert tr2_resp.json()["contract_version_no"] == 2
    assert tr2_resp.json()["commercial_snapshot"]["fixed_profit_share_amt"] == 5555.0

    # Historical Trip 1 MUST NOT be recalculated after v2 amendment
    tr1_check = c.get(f"/api/v1/trips/{tr1_id}", headers=h_admin).json()
    assert tr1_check["trip"]["contract_version_no"] == 1
    assert tr1_check["trip"]["commercial_snapshot"]["vehicle_rental_amount"] == 4000.0
    assert tr1_check["trip"]["commercial_snapshot"]["fixed_profit_share_amt"] == 1200.0

    # Vendor cannot override commercial snapshot -> 403
    ov_forbidden = c.put(
        f"/api/v1/trips/{tr1_id}/commercial-snapshot/override",
        headers=h_vnd,
        json={"fixed_profit_share_amt": 100, "reason": "Self reduction attempt"},
    )
    assert ov_forbidden.status_code == 403

    # Empty reason rejected -> 422
    ov_no_reason = c.put(
        f"/api/v1/trips/{tr1_id}/commercial-snapshot/override",
        headers=h_admin,
        json={"fixed_profit_share_amt": 1500, "reason": "   "},
    )
    assert ov_no_reason.status_code == 422

    # Authorized override with mandatory audit reason succeeds
    ov_ok = c.put(
        f"/api/v1/trips/{tr1_id}/commercial-snapshot/override",
        headers=h_admin,
        json={
            "vehicle_rental_amount": 4500,
            "fixed_profit_share_amt": 1500,
            "reason": "Peak lane negotiated rate",
        },
    )
    assert ov_ok.status_code == 200, ov_ok.text
    snap = ov_ok.json()["commercial_snapshot"]
    assert snap["is_overridden"] is True
    assert snap["vehicle_rental_amount"] == 4500.0
    assert snap["fixed_profit_share_amt"] == 1500.0
    assert len(snap["override_history"]) == 1

    with SessionLocal() as db:
        aud = db.scalar(
            select(AuditLog).where(AuditLog.entity_id == tr1_id, AuditLog.action == "COMMERCIAL_OVERRIDE")
        )
        assert aud is not None
        assert aud.reason == "Peak lane negotiated rate"


def test_section_c_d_e_f_g_h_end_to_end_commercial_accounting(comm_client):
    c, SessionLocal, ids = comm_client
    tid = ids["tenant_id"]
    admin_tok = _login(c, "superadmin@bin.test", "SuperSecurePassword#2026")
    chk_tok = _login(c, "checker@bin.test", "CheckerPassword#2026")
    h_admin = _headers(admin_tok, tid)
    h_chk = _headers(chk_tok, tid)

    with SessionLocal() as db:
        cat = db.scalar(select(ExpenseCategory).where(ExpenseCategory.tenant_id == tid))
        pmode = db.scalar(select(PaymentMode).where(PaymentMode.tenant_id == tid))
        assert cat is not None and pmode is not None
        cat_id = cat.id
        mode_id = pmode.id

    # Configure Vendor 1 commercial contract
    assert (
        c.post(
            f"/api/v1/trucks/{ids['truck1_id']}/contracts",
            headers=h_admin,
            json={
                "contract_code": "CNT-FULL-01",
                "effective_from": "2026-01-01",
                "rental_model": "FIXED_TRIP",
                "rental_charging_basis": "PER_TRIP",
                "fixed_trip_rental_amt": 4500,
                "fixed_profit_share_amt": 1500,
                "other_charges": [{"code": "GPS_FEE", "label": "GPS Fee", "amount": 300, "direction": "VENDOR_OWES_BIN", "category": "CHARGE"}],
                "deductions": [{"code": "TOLL_CR", "label": "Toll Credit", "amount": 200, "direction": "BIN_OWES_VENDOR", "category": "DEDUCTION"}],
                "status": "ACTIVE",
            },
        ).status_code
        == 201
    )

    # Create Trip 1 & Trip 2 (both under same vendor contract)
    t1 = c.post(
        "/api/v1/trips",
        headers=h_admin,
        json={
            "trip_type": "LINE_HAUL",
            "booking_date": "2026-06-10",
            "truck_id": ids["truck1_id"],
            "origin_location": "Pune",
            "destination_location": "Mumbai",
            "expected_distance_km": 160,
            "expected_revenue_amt": 12000,
            "payment_terms": "TO_PAY",
            "collection_owner_party": "CUSTOMER_DIRECT",
        },
    ).json()
    t2 = c.post(
        "/api/v1/trips",
        headers=h_admin,
        json={
            "trip_type": "LINE_HAUL",
            "booking_date": "2026-06-12",
            "truck_id": ids["truck1_id"],
            "origin_location": "Mumbai",
            "destination_location": "Surat",
            "expected_distance_km": 280,
            "expected_revenue_amt": 13500,
            "payment_terms": "TO_PAY",
            "collection_owner_party": "CUSTOMER_DIRECT",
        },
    ).json()

    # Section C: Record independent actual payer vs responsible party expenses on Trip 1
    e1 = c.post(
        f"/api/v1/trips/{t1['id']}/expenses",
        headers=h_admin,
        json={
            "category_id": cat_id,
            "expense_date": "2026-06-10",
            "description": "Company card diesel advance recoverable from vendor",
            "amount": 1000,
            "paid_by_type": "COMPANY",
            "responsible_party": "VENDOR",
            "is_estimated": False,
        },
    )
    assert e1.status_code == 201, e1.text

    e2 = c.post(
        f"/api/v1/trips/{t1['id']}/expenses",
        headers=h_admin,
        json={
            "category_id": cat_id,
            "expense_date": "2026-06-10",
            "description": "Vendor paid loading labor recoverable from BIN",
            "amount": 700,
            "paid_by_type": "VENDOR",
            "responsible_party": "COMPANY",
            "is_estimated": False,
        },
    )
    assert e2.status_code == 201, e2.text

    # Reconcile Trip 1 and finalize verification (materializes expense + commercial obligations)
    assert c.post(f"/api/v1/trips/{t1['id']}/reconciliation", headers=h_admin, json={"final_odometer_km": 165}).status_code == 201
    fin1 = c.post(
        f"/api/v1/central-ops/trips/{t1['id']}/finalize-verification",
        headers=h_chk,
        json={"decision": "APPROVED", "notes": "Verified receipts & contract terms"},
    )
    assert fin1.status_code == 200, fin1.text

    # Also finalize verification & materialize Trip 2
    assert c.post(f"/api/v1/trips/{t2['id']}/reconciliation", headers=h_admin, json={"final_odometer_km": 285}).status_code == 201
    assert (
        c.post(
            f"/api/v1/central-ops/trips/{t2['id']}/finalize-verification",
            headers=h_chk,
            json={"decision": "APPROVED", "notes": "Verified Trip 2"},
        ).status_code
        == 200
    )

    # Section D & H: Re-running materialization must create ZERO duplicate obligations
    dup_mat = c.post(f"/api/v1/trips/{t1['id']}/commercial-obligations/materialize", headers=h_admin)
    assert dup_mat.status_code == 200
    assert dup_mat.json()["created_count"] == 0

    # Snapshot override blocked after obligations materialized -> 422 (must use audited adjustment)
    post_mat_ov = c.put(
        f"/api/v1/trips/{t1['id']}/commercial-snapshot/override",
        headers=h_admin,
        json={"fixed_profit_share_amt": 900, "reason": "Late edit"},
    )
    assert post_mat_ov.status_code == 422

    # Verify Trip 1 obligations: Vendor owes BIN (4500+1500+300+1000 = 7300) AND BIN owes Vendor (200+700 = 900)
    t1_detail = c.get(f"/api/v1/trips/{t1['id']}", headers=h_admin).json()
    t1_obls = t1_detail["obligations"]
    recv_t1 = [o for o in t1_obls if o["direction"] == "RECEIVABLE"]
    pay_t1 = [o for o in t1_obls if o["direction"] == "PAYABLE"]
    assert sum(o["amount_due"] for o in recv_t1) == pytest.approx(7300.0)
    assert sum(o["amount_due"] for o in pay_t1) == pytest.approx(900.0)

    # Verify expenses expose obligation references
    assert all(ex["obligation_id"] is not None for ex in t1_detail["expenses"])
    assert len(c.get(f"/api/v1/expenses?trip_id={t1['id']}", headers=h_admin).json()) == 2

    # Trip 2 receivables (4500 + 1500 + 300 = 6300)
    t2_obls = c.get(f"/api/v1/trips/{t2['id']}", headers=h_admin).json()["obligations"]
    recv_t2 = [o for o in t2_obls if o["direction"] == "RECEIVABLE"]
    t2_rental = next(o for o in recv_t2 if o["obligation_type"] == "VEHICLE_RENTAL")
    t1_rental = next(o for o in recv_t1 if o["obligation_type"] == "VEHICLE_RENTAL")
    t1_profit = next(o for o in recv_t1 if o["obligation_type"] == "PROFIT_SHARE")
    t1_vnd_exp = next(o for o in pay_t1 if o["obligation_type"] == "VENDOR_TRIP_EXPENSE")

    # Section E: Advance receipt from vendor -> Maker-Checker -> cross-direction blocked -> 1 payment allocated across 2 trips
    p_adv_resp = c.post(
        "/api/v1/payments",
        headers=h_admin,
        json={
            "classification_type": "ADVANCE_RECOVERY",
            "direction": "RECEIVABLE",
            "payer_type": "VENDOR",
            "recipient_type": "NINJACART",
            "linked_vendor_id": ids["vendor1_id"],
            "amount": 10000,
            "payment_date": "2026-06-15",
            "payment_mode_id": mode_id,
            "utr_number": "UTR-VND-ADV-1",
            "is_advance": True,
        },
    )
    assert p_adv_resp.status_code == 201, p_adv_resp.text
    p1_id = p_adv_resp.json()["id"]
    assert c.post(f"/api/v1/payments/{p1_id}/approve", headers=h_chk).status_code == 200

    # Never allow netting a RECEIVABLE payment against a PAYABLE obligation
    cross_net = c.post(
        f"/api/v1/payments/{p1_id}/allocations",
        headers=h_admin,
        json={"allocations": [{"obligation_id": t1_vnd_exp["id"], "allocated_amount": 500}]},
    )
    assert cross_net.status_code == 422

    # Allocate 1 payment across Trip 1 (full rental 4500 + full profit 1500) AND Trip 2 (partial rental 4000)
    multi_alloc = c.post(
        f"/api/v1/payments/{p1_id}/allocations",
        headers=h_admin,
        json={
            "allocations": [
                {"obligation_id": t1_rental["id"], "allocated_amount": 4500},
                {"obligation_id": t1_profit["id"], "allocated_amount": 1500},
                {"obligation_id": t2_rental["id"], "allocated_amount": 4000},
            ]
        },
    )
    assert multi_alloc.status_code == 200, multi_alloc.text
    assert multi_alloc.json()["unallocated_amount"] == 0.0

    # Second payment -> partially settles remaining 500 on Trip 2 rental (so 2 payments against 1 trip)
    p2_resp = c.post(
        "/api/v1/payments",
        headers=h_admin,
        json={
            "classification_type": "VENDOR_RECEIPT",
            "direction": "RECEIVABLE",
            "payer_type": "VENDOR",
            "recipient_type": "NINJACART",
            "linked_vendor_id": ids["vendor1_id"],
            "amount": 500,
            "payment_date": "2026-06-16",
            "payment_mode_id": mode_id,
            "utr_number": "UTR-VND-2",
        },
    ).json()
    assert c.post(f"/api/v1/payments/{p2_resp['id']}/approve", headers=h_chk).status_code == 200

    # Over-allocation rejected -> 422
    assert (
        c.post(
            f"/api/v1/payments/{p2_resp['id']}/allocations",
            headers=h_admin,
            json={"allocations": [{"obligation_id": t2_rental["id"], "allocated_amount": 600}]},
        ).status_code
        == 422
    )

    assert (
        c.post(
            f"/api/v1/payments/{p2_resp['id']}/allocations",
            headers=h_admin,
            json={"allocations": [{"obligation_id": t2_rental["id"], "allocated_amount": 500}]},
        ).status_code
        == 200
    )

    # Reverse second payment -> restores Trip 2 rental open balance from 0 back to 500
    rev = c.post(
        f"/api/v1/payments/{p2_resp['id']}/reverse",
        headers=h_chk,
        json={"reason": "Cheque bounced"},
    )
    assert rev.status_code == 200, rev.text

    # Append-only Credit/Waiver adjustment on Trip 1 vendor recovery (1000 -> waive 200 -> 800 open)
    t1_recov = next(o for o in recv_t1 if o["obligation_type"] == "VENDOR_RECOVERY")
    adj_resp = c.post(
        f"/api/v1/obligations/{t1_recov['id']}/adjustments",
        headers=h_chk,
        json={"adjustment_type": "CREDIT_OR_WAIVER", "amount": 200, "reason": "Fuel voucher credit approved"},
    )
    assert adj_resp.status_code == 201, adj_resp.text
    assert adj_resp.json()["target_outstanding_amount"] == 800.0

    # Section F: Gross accounts summary + consolidated vendor accounting report
    gross_list = c.get("/api/v1/accounts/vendor-gross-summary", headers=h_admin).json()
    v1_gross = next(x for x in gross_list if x["vendor_id"] == ids["vendor1_id"])
    # Trip1 recv open: (7300 - 4500 - 1500 - 200 = 1100), Trip2 recv open: (6300 - 4000 = 2300) => 3400 gross open
    assert v1_gross["gross_receivable_outstanding"] == pytest.approx(3400.0)
    assert v1_gross["gross_payable_outstanding"] == pytest.approx(1100.0)  # Trip1 900 + Trip2 200 deduction

    cons = c.get(f"/api/v1/vendors/{ids['vendor1_id']}/consolidated-accounting", headers=h_admin).json()
    assert cons["gross_summary"]["gross_receivable_outstanding"] == pytest.approx(3400.0)
    assert cons["gross_summary"]["gross_payable_outstanding"] == pytest.approx(1100.0)
    assert len(cons["trip_statements"]) == 2
    assert len(cons["receivable_ledger"]) >= 2
    assert len(cons["payable_ledger"]) >= 1
    assert len(cons["vehicle_rental_summary"]) == 1
    assert cons["profit_sharing_summary"]["total_billed"] == pytest.approx(3000.0)

    # Section G: Consolidated Multi-Trip Invoice & Settlement PDF + Excel Export
    inv_resp = c.post(
        "/api/v1/statements/generate",
        headers=h_admin,
        json={
            "vendor_id": ids["vendor1_id"],
            "statement_type": "VENDOR_COLLECTION",
            "document_category": "INVOICE",
            "period_start": "2026-06-01",
            "period_end": "2026-06-30",
            "trip_ids": [t1["id"], t2["id"]],
        },
    )
    assert inv_resp.status_code == 201, inv_resp.text
    inv = inv_resp.json()
    assert inv["document_category"] == "INVOICE"
    assert len(inv["selected_trip_ids"]) == 2
    assert len(inv["snapshot"]["trip_breakdowns"]) == 2

    pdf_bytes = c.get(f"/api/v1/statements/{inv['id']}/export?format=pdf", headers=h_admin).content
    xlsx_bytes = c.get(f"/api/v1/statements/{inv['id']}/export?format=xlsx", headers=h_admin).content
    assert pdf_bytes.startswith(b"%PDF")
    assert xlsx_bytes.startswith(b"PK")

    stl_resp = c.post(
        "/api/v1/statements/generate",
        headers=h_admin,
        json={
            "vendor_id": ids["vendor1_id"],
            "statement_type": "VENDOR_PAYABLE",
            "document_category": "SETTLEMENT",
            "period_start": "2026-06-01",
            "period_end": "2026-06-30",
            "trip_ids": [t1["id"]],
        },
    )
    assert stl_resp.status_code == 201

    # Section H: Operational completion remains separate from financial closure
    for code in ["TRIP_CREATED", "TRUCK_ASSIGNED", "TRUCK_DISPATCHED", "ARRIVED_AT_ORIGIN", "LOADING_STARTED", "LOADING_COMPLETED", "IN_TRANSIT", "ARRIVED_AT_DESTINATION", "UNLOADING_COMPLETED", "POD_UPLOADED", "POD_VERIFIED", "OPERATIONAL_COMPLETE"]:
        m_resp = c.post(f"/api/v1/trips/{t2['id']}/milestones", headers=h_admin, json={"milestone_code": code, "odometer_km": 285})
        assert m_resp.status_code == 201, m_resp.text
    c.post(
        f"/api/v1/trips/{t2['id']}/documents",
        headers=h_admin,
        json={"document_type": "POD", "document_number": "POD-T2", "file_url": "https://docs.bin.test/pod-t2.pdf"},
    )
    # Operational closure achieved, yet financial closure MUST block until receivables/payables settle!
    close_fail = c.post(f"/api/v1/trips/{t2['id']}/financial-close", headers=h_admin)
    assert close_fail.status_code == 422
    t2_after = c.get(f"/api/v1/trips/{t2['id']}", headers=h_admin).json()["trip"]
    assert t2_after["operational_status"] == "COMPLETED"
    assert t2_after["financial_status"] == "OPEN"
