import argparse
import json
import os
import sys

from app.bootstrap import bootstrap_production
from app.core.config import settings
from app.db.session import SessionLocal
from app.seed import seed_pilot_data


def _cmd_check_config() -> int:
    settings.validate_production_safety()
    dialect = "sqlite" if settings.effective_database_url.startswith("sqlite") else "postgresql"
    print(
        json.dumps(
            {
                "status": "ok",
                "app_env": settings.normalized_app_env,
                "database_dialect": dialect,
                "migration_override_configured": bool(settings.MIGRATION_DATABASE_URL),
                "pool_size": settings.DB_POOL_SIZE,
                "max_overflow": settings.DB_MAX_OVERFLOW,
                "dev_seed_allowed": settings.is_dev_seed_allowed,
            }
        )
    )
    return 0


def _cmd_bootstrap_prod(args: argparse.Namespace) -> int:
    settings.validate_production_safety()
    with SessionLocal() as db:
        result = bootstrap_production(
            db,
            tenant_code=args.tenant_code,
            legal_name=args.legal_name,
            display_name=args.display_name,
            admin_email=args.admin_email,
            admin_password=os.getenv("BOOTSTRAP_ADMIN_PASSWORD"),
            admin_name=args.admin_name,
            admin_phone=args.admin_phone,
            admin_emp_code=args.admin_emp_code,
        )
    print(json.dumps(result))
    return 0


def _cmd_seed_dev() -> int:
    if not settings.is_dev_seed_allowed:
        print(
            f"Refusing to run demo seed in APP_ENV={settings.APP_ENV!r}. "
            "Demo seeding is restricted to development/local/test environments.",
            file=sys.stderr,
        )
        return 1

    with SessionLocal() as db:
        result = seed_pilot_data(db)
    print(json.dumps(result))
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="python -m app.cli", description="THE BIN Fleet OS CLI")
    subparsers = parser.add_subparsers(dest="command", required=True)

    subparsers.add_parser("check-config", help="Validate runtime and production security configuration")

    boot = subparsers.add_parser(
        "bootstrap-prod",
        help="Idempotently bootstrap RBAC, system config, master data, and initial admin user",
    )
    boot.add_argument("--tenant-code", default=os.getenv("BOOTSTRAP_TENANT_CODE", "THEBIN"))
    boot.add_argument(
        "--legal-name",
        default=os.getenv("BOOTSTRAP_TENANT_LEGAL_NAME", "THE BIN Fleet Operations Pvt Ltd"),
    )
    boot.add_argument(
        "--display-name",
        default=os.getenv("BOOTSTRAP_TENANT_DISPLAY_NAME", "THE BIN — Fleet OS"),
    )
    boot.add_argument("--admin-email", default=os.getenv("BOOTSTRAP_ADMIN_EMAIL"))
    boot.add_argument("--admin-name", default=os.getenv("BOOTSTRAP_ADMIN_NAME", "Fleet OS Administrator"))
    boot.add_argument("--admin-phone", default=os.getenv("BOOTSTRAP_ADMIN_PHONE", "9000000000"))
    boot.add_argument("--admin-emp-code", default=os.getenv("BOOTSTRAP_ADMIN_EMP_CODE", "EMP-001"))

    subparsers.add_parser("seed-dev", help="Seed development/demo pilot data (blocked in prod/staging)")
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    if args.command == "check-config":
        return _cmd_check_config()
    if args.command == "bootstrap-prod":
        return _cmd_bootstrap_prod(args)
    if args.command == "seed-dev":
        return _cmd_seed_dev()
    parser.error(f"Unknown command: {args.command}")
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
