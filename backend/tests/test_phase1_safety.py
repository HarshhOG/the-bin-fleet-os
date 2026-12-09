from pathlib import Path

from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from pydantic import ValidationError
import pytest
from sqlalchemy import create_engine, inspect
from sqlalchemy.orm import sessionmaker

from app import cli
import app.bootstrap as bootstrap_module
from app.bootstrap import ALL_PERMISSIONS, ROLE_MATRIX, bootstrap_production
from app.core.config import Settings, settings
from app.core.security import verify_password
from app.db.base import Base
from app.main import app
from app.models.config import SystemConfigVersion
from app.models.finance import ExpenseCategory, PaymentMode, TripExpense
from app.models.fleet import Truck, Vendor
from app.models.tenant import Employee, Permission, Role, RolePermission, Tenant, User, UserRole
from app.models.trip import Trip
from app.seed import seed_pilot_data


def _alembic_config(db_url: str) -> Config:
    backend_dir = Path(__file__).resolve().parents[1]
    cfg = Config(str(backend_dir / "alembic.ini"))
    cfg.set_main_option("script_location", str(backend_dir / "alembic"))
    cfg.set_main_option("sqlalchemy.url", db_url)
    return cfg


def _assert_bootstrap_tables_empty(db) -> None:
    assert db.query(Tenant).count() == 0
    assert db.query(Permission).count() == 0
    assert db.query(Role).count() == 0
    assert db.query(RolePermission).count() == 0
    assert db.query(User).count() == 0
    assert db.query(UserRole).count() == 0
    assert db.query(Employee).count() == 0
    assert db.query(ExpenseCategory).count() == 0
    assert db.query(PaymentMode).count() == 0
    assert db.query(SystemConfigVersion).count() == 0


def test_production_config_guards_reject_insecure_defaults():
    # Default JWT secret rejected in production & staging
    with pytest.raises(ValidationError, match="JWT_SECRET_KEY"):
        Settings(
            APP_ENV="production",
            DATABASE_URL="postgresql+psycopg://u:p@aws-0-ap-south-1.pooler.supabase.com:6543/postgres?sslmode=require",
            CORS_ORIGINS=["https://binos.vercel.app"],
        )

    with pytest.raises(ValidationError, match="JWT_SECRET_KEY"):
        Settings(
            APP_ENV="staging",
            JWT_SECRET_KEY="short-secret",
            DATABASE_URL="postgresql+psycopg://u:p@aws-0-ap-south-1.pooler.supabase.com:6543/postgres?sslmode=require",
            CORS_ORIGINS=["https://binos-preview.vercel.app"],
        )

    # SQLite rejected in production
    with pytest.raises(ValidationError, match="SQLite"):
        Settings(
            APP_ENV="production",
            JWT_SECRET_KEY="a" * 40,
            DATABASE_URL="sqlite:///./bin_fleet_os.db",
            CORS_ORIGINS=["https://binos.vercel.app"],
        )

    # Remote Postgres without sslmode=require rejected in production
    with pytest.raises(ValidationError, match="SSL"):
        Settings(
            APP_ENV="production",
            JWT_SECRET_KEY="a" * 40,
            DATABASE_URL="postgresql+psycopg://u:p@aws-0-ap-south-1.pooler.supabase.com:6543/postgres",
            CORS_ORIGINS=["https://binos.vercel.app"],
        )

    # Localhost / wildcard CORS rejected in production
    with pytest.raises(ValidationError, match="localhost"):
        Settings(
            APP_ENV="production",
            JWT_SECRET_KEY="a" * 40,
            DATABASE_URL="postgresql+psycopg://u:p@aws-0-ap-south-1.pooler.supabase.com:6543/postgres?sslmode=require",
            CORS_ORIGINS=["http://localhost:3000"],
        )

    with pytest.raises(ValidationError, match="wildcard"):
        Settings(
            APP_ENV="production",
            JWT_SECRET_KEY="a" * 40,
            DATABASE_URL="postgresql+psycopg://u:p@aws-0-ap-south-1.pooler.supabase.com:6543/postgres?sslmode=require",
            CORS_ORIGINS=["*"],
        )

    # Valid production configuration passes
    prod = Settings(
        APP_ENV="production",
        JWT_SECRET_KEY="x" * 48,
        DATABASE_URL="postgres://u:p@aws-0-ap-south-1.pooler.supabase.com:6543/postgres?sslmode=require",
        MIGRATION_DATABASE_URL="postgresql://u:p@aws-0-ap-south-1.pooler.supabase.com:5432/postgres?sslmode=require",
        CORS_ORIGINS=["https://binos.vercel.app"],
    )
    assert prod.effective_database_url.startswith("postgresql+psycopg://")
    assert prod.effective_migration_database_url.startswith("postgresql+psycopg://")


@pytest.mark.parametrize("env_name", ["production", "prod", "staging", "preview"])
def test_demo_seeding_blocked_in_prod_and_staging(tmp_path, monkeypatch, env_name):
    db_file = tmp_path / "blocked.db"
    engine = create_engine(f"sqlite:///{db_file}")
    TestingSession = sessionmaker(autocommit=False, autoflush=False, bind=engine)
    monkeypatch.setattr(settings, "APP_ENV", env_name)

    with TestingSession() as db:
        with pytest.raises(RuntimeError, match="forbidden"):
            seed_pilot_data(db)

    assert cli.main(["seed-dev"]) == 1


def test_fastapi_lifespan_does_not_create_tables_or_seed(monkeypatch):
    import app.main as main_module
    import app.seed as seed_module

    create_calls = []
    seed_calls = []

    def _forbidden_create_all(*args, **kwargs):
        create_calls.append((args, kwargs))
        raise AssertionError("Base.metadata.create_all() must not run during FastAPI startup")

    def _forbidden_seed(*args, **kwargs):
        seed_calls.append((args, kwargs))
        raise AssertionError("seed_pilot_data() must not run during FastAPI startup")

    assert not hasattr(main_module, "seed_pilot_data")
    monkeypatch.setattr(Base.metadata, "create_all", _forbidden_create_all)
    monkeypatch.setattr(seed_module, "seed_pilot_data", _forbidden_seed)

    with TestClient(app) as c:
        resp = c.get("/health")
        assert resp.status_code == 200
        assert resp.json()["status"] == "ok"

    assert create_calls == []
    assert seed_calls == []


def test_alembic_upgrade_downgrade_and_production_bootstrap(tmp_path, monkeypatch):
    db_file = tmp_path / "alembic_boot.db"
    db_url = f"sqlite:///{db_file}"
    cfg = _alembic_config(db_url)
    monkeypatch.setattr(settings, "MIGRATION_DATABASE_URL", db_url)
    monkeypatch.setattr(settings, "DATABASE_URL", db_url)

    command.upgrade(cfg, "head")
    engine = create_engine(db_url)
    tables = set(inspect(engine).get_table_names())
    expected_tables = set(Base.metadata.tables.keys()) | {"alembic_version"}
    assert expected_tables.issubset(tables)

    Session = sessionmaker(autocommit=False, autoflush=False, bind=engine)
    with Session() as db:
        # Invalid passwords leave zero tenant/role/master-data records
        for bad_pw, pattern in [
            ("demo1234", "demo"),
            ("shortpass", "12 characters"),
            ("123456789012", "weak or demo"),
        ]:
            with pytest.raises(ValueError, match=pattern):
                bootstrap_production(
                    db,
                    tenant_code="THEBIN",
                    legal_name="THE BIN Fleet Operations Pvt Ltd",
                    display_name="THE BIN — Fleet OS",
                    admin_email="ops-admin@thebin.example",
                    admin_password=bad_pw,
                )
            _assert_bootstrap_tables_empty(db)

        # Missing or invalid email leaves zero records when initial admin is required
        for bad_email in [None, "", "not-an-email"]:
            with pytest.raises(ValueError, match="BOOTSTRAP_ADMIN_EMAIL"):
                bootstrap_production(
                    db,
                    tenant_code="THEBIN",
                    legal_name="THE BIN Fleet Operations Pvt Ltd",
                    display_name="THE BIN — Fleet OS",
                    admin_email=bad_email,
                    admin_password="StrongFleetProdPass#2026",
                )
            _assert_bootstrap_tables_empty(db)

        # Valid bootstrap creates tenant, roles, master data, and admin atomically
        res1 = bootstrap_production(
            db,
            tenant_code="THEBIN",
            legal_name="THE BIN Fleet Operations Pvt Ltd",
            display_name="THE BIN — Fleet OS",
            admin_email="ops-admin@thebin.example",
            admin_password="StrongFleetProdPass#2026",
            admin_name="Production Admin",
            admin_phone="9876500000",
        )
        assert res1["created_tenant"] is True
        assert res1["created_admin"] is True

        # Idempotent re-run does not duplicate tenant or admin (even without password)
        res2 = bootstrap_production(
            db,
            tenant_code="THEBIN",
            legal_name="THE BIN Fleet Operations Pvt Ltd",
            display_name="THE BIN — Fleet OS",
            admin_email=None,
            admin_password=None,
        )
        assert res2["created_tenant"] is False
        assert res2["created_admin"] is False
        assert res2["admin_user_id"] == res1["admin_user_id"]

        res3 = bootstrap_production(
            db,
            tenant_code="THEBIN",
            legal_name="THE BIN Fleet Operations Pvt Ltd",
            display_name="THE BIN — Fleet OS",
            admin_email="ops-admin@thebin.example",
            admin_password="StrongFleetProdPass#2026",
        )
        assert res3["created_tenant"] is False
        assert res3["created_admin"] is False

        assert db.query(Tenant).count() == 1
        assert db.query(Permission).count() == len(ALL_PERMISSIONS)
        assert db.query(Role).count() == len(ROLE_MATRIX)
        assert db.query(SystemConfigVersion).count() > 0
        assert db.query(ExpenseCategory).count() == 11
        assert db.query(PaymentMode).count() == 5
        assert db.query(User).count() == 1
        assert db.query(Employee).count() == 1

        # No demo operational records created
        assert db.query(Vendor).count() == 0
        assert db.query(Truck).count() == 0
        assert db.query(Trip).count() == 0
        assert db.query(TripExpense).count() == 0

        admin_user = db.query(User).one()
        assert verify_password("StrongFleetProdPass#2026", admin_user.password_hash) is True
        assert verify_password("demo1234", admin_user.password_hash) is False

    # Verify deterministic downgrade -> re-upgrade cycle
    command.downgrade(cfg, "base")
    remaining = set(inspect(engine).get_table_names()) - {"alembic_version"}
    assert remaining == set()

    command.upgrade(cfg, "head")
    assert set(Base.metadata.tables.keys()).issubset(set(inspect(engine).get_table_names()))


def test_bootstrap_rolls_back_all_records_on_midway_db_failure(tmp_path, monkeypatch):
    db_file = tmp_path / "rollback_test.db"
    db_url = f"sqlite:///{db_file}"
    cfg = _alembic_config(db_url)
    monkeypatch.setattr(settings, "MIGRATION_DATABASE_URL", db_url)
    monkeypatch.setattr(settings, "DATABASE_URL", db_url)

    command.upgrade(cfg, "head")
    engine = create_engine(db_url)
    Session = sessionmaker(autocommit=False, autoflush=False, bind=engine)

    def _boom(*args, **kwargs):
        raise RuntimeError("Simulated mid-bootstrap database error")

    monkeypatch.setattr(bootstrap_module, "seed_default_configs", _boom)

    with Session() as db:
        with pytest.raises(RuntimeError, match="Simulated mid-bootstrap"):
            bootstrap_production(
                db,
                tenant_code="THEBIN",
                legal_name="THE BIN Fleet Operations Pvt Ltd",
                display_name="THE BIN — Fleet OS",
                admin_email="ops-admin@thebin.example",
                admin_password="StrongFleetProdPass#2026",
            )
        _assert_bootstrap_tables_empty(db)
