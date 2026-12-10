"""Admin enhancements: nullable category default_liability, liability_parties table, and user soft-delete/token revocation."""

from datetime import datetime, timezone
import uuid
from alembic import op
import sqlalchemy as sa

revision = "0002_admin_enhancements"
down_revision = "0001_fleet_os"
branch_labels = None
depends_on = None

DEFAULT_LIABILITY_PARTIES = [
    ("VENDOR", "Vendor", "VENDOR", "Fleet vendor bears expense liability"),
    ("COMPANY", "Company", "COMPANY", "Company bears expense liability"),
    ("CUSTOMER", "Customer", "CUSTOMER", "Customer bears expense liability"),
    ("EMPLOYEE", "Employee", "EMPLOYEE", "Employee bears expense liability"),
    ("DRIVER", "Driver", "DRIVER", "Driver bears expense liability"),
    ("OTHER", "Other Party", "OTHER", "Other configurable financially responsible party"),
]


def upgrade() -> None:
    # 1. User session revocation (token_version) and soft deletion (deleted_at)
    op.add_column("users", sa.Column("token_version", sa.Integer(), nullable=True))
    op.execute("UPDATE users SET token_version = 1 WHERE token_version IS NULL")
    with op.batch_alter_table("users") as batch_op:
        batch_op.alter_column("token_version", existing_type=sa.Integer(), nullable=False)
    op.add_column("users", sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True))

    # 2. Make expense_categories.default_liability nullable so categories are independent of liability
    with op.batch_alter_table("expense_categories") as batch_op:
        batch_op.alter_column(
            "default_liability",
            existing_type=sa.String(length=24),
            nullable=True,
        )

    # 3. Create independent liability_parties master table
    op.create_table(
        "liability_parties",
        sa.Column("tenant_id", sa.String(length=36), nullable=False),
        sa.Column("party_code", sa.String(length=32), nullable=False),
        sa.Column("party_name", sa.String(length=80), nullable=False),
        sa.Column("party_type", sa.String(length=32), nullable=False),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("is_system", sa.Boolean(), nullable=False),
        sa.Column("is_active", sa.Boolean(), nullable=False),
        sa.Column("created_by", sa.String(length=36), nullable=True),
        sa.Column("last_modified_by", sa.String(length=36), nullable=True),
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["created_by"], ["users.id"]),
        sa.ForeignKeyConstraint(["last_modified_by"], ["users.id"]),
        sa.ForeignKeyConstraint(["tenant_id"], ["tenants.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("tenant_id", "party_code"),
    )

    bind = op.get_bind()
    if bind.dialect.name == "postgresql":
        op.execute("ALTER TABLE liability_parties ENABLE ROW LEVEL SECURITY")

    # Backfill default liability parties for any existing tenants
    tenant_rows = bind.execute(sa.text("SELECT id FROM tenants")).fetchall()
    now = datetime.now(timezone.utc)
    for (tenant_id,) in tenant_rows:
        for code, name, ptype, desc in DEFAULT_LIABILITY_PARTIES:
            existing = bind.execute(
                sa.text(
                    "SELECT id FROM liability_parties WHERE tenant_id = :tid AND party_code = :code"
                ),
                {"tid": tenant_id, "code": code},
            ).fetchone()
            if not existing:
                bind.execute(
                    sa.text(
                        "INSERT INTO liability_parties "
                        "(id, tenant_id, party_code, party_name, party_type, description, is_system, is_active, created_at, updated_at) "
                        "VALUES (:id, :tid, :code, :name, :ptype, :desc, :is_sys, :is_act, :ca, :ua)"
                    ),
                    {
                        "id": str(uuid.uuid4()),
                        "tid": tenant_id,
                        "code": code,
                        "name": name,
                        "ptype": ptype,
                        "desc": desc,
                        "is_sys": True,
                        "is_act": True,
                        "ca": now,
                        "ua": now,
                    },
                )


def downgrade() -> None:
    op.drop_table("liability_parties")

    op.execute(
        "UPDATE expense_categories SET default_liability = 'COMPANY' WHERE default_liability IS NULL"
    )
    with op.batch_alter_table("expense_categories") as batch_op:
        batch_op.alter_column(
            "default_liability",
            existing_type=sa.String(length=24),
            nullable=False,
        )

    op.drop_column("users", "deleted_at")
    op.drop_column("users", "token_version")
