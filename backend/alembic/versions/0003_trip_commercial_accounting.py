"""Add commercial contract terms, trip commercial snapshot & overrides, separate ledger buckets, obligation uniqueness & statement billing fields."""

from alembic import op
import sqlalchemy as sa

revision = "0003_trip_commercial_accounting"
down_revision = "0002_admin_enhancements"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # 1. TruckContract commercial configuration terms
    op.add_column("truck_contracts", sa.Column("rental_charging_basis", sa.String(length=32), nullable=True))
    op.add_column("truck_contracts", sa.Column("fixed_trip_rental_amt", sa.Numeric(precision=12, scale=2), nullable=True))
    op.add_column("truck_contracts", sa.Column("fixed_profit_share_amt", sa.Numeric(precision=12, scale=2), nullable=True))
    op.add_column("truck_contracts", sa.Column("expense_recovery_rules_json", sa.JSON(), nullable=True))
    op.add_column("truck_contracts", sa.Column("commercial_terms_json", sa.JSON(), nullable=True))

    op.execute(
        "UPDATE truck_contracts SET "
        "rental_charging_basis = 'MONTHLY_PRORATED', "
        "fixed_trip_rental_amt = 0.00, "
        "fixed_profit_share_amt = 0.00, "
        "expense_recovery_rules_json = '{}', "
        "commercial_terms_json = '{}'"
    )
    with op.batch_alter_table("truck_contracts") as batch_op:
        batch_op.alter_column("rental_charging_basis", existing_type=sa.String(length=32), nullable=False)
        batch_op.alter_column("fixed_trip_rental_amt", existing_type=sa.Numeric(precision=12, scale=2), nullable=False)
        batch_op.alter_column("fixed_profit_share_amt", existing_type=sa.Numeric(precision=12, scale=2), nullable=False)
        batch_op.alter_column("expense_recovery_rules_json", existing_type=sa.JSON(), nullable=False)
        batch_op.alter_column("commercial_terms_json", existing_type=sa.JSON(), nullable=False)

    # 2. Trip commercial snapshot & authorized override metadata
    with op.batch_alter_table("trips") as batch_op:
        batch_op.add_column(sa.Column("contract_version_no", sa.SmallInteger(), nullable=True))
        batch_op.add_column(sa.Column("commercial_snapshot_json", sa.JSON(), nullable=True))
        batch_op.add_column(sa.Column("commercial_override_by", sa.String(length=36), nullable=True))
        batch_op.add_column(sa.Column("commercial_override_at", sa.DateTime(timezone=True), nullable=True))
        batch_op.add_column(sa.Column("commercial_override_reason", sa.Text(), nullable=True))
        batch_op.create_foreign_key(
            "fk_trips_commercial_override_by_users",
            "users",
            ["commercial_override_by"],
            ["id"],
        )

    # 3. FinancialObligation verification, adjustment link, snapshot & source uniqueness
    op.add_column("financial_obligations", sa.Column("verification_status", sa.String(length=24), nullable=True))
    op.add_column("financial_obligations", sa.Column("adjusted_from_obligation_id", sa.String(length=36), nullable=True))
    op.add_column("financial_obligations", sa.Column("source_snapshot_json", sa.JSON(), nullable=True))
    op.execute("UPDATE financial_obligations SET verification_status = 'VERIFIED' WHERE verification_status IS NULL")
    with op.batch_alter_table("financial_obligations") as batch_op:
        batch_op.alter_column("verification_status", existing_type=sa.String(length=24), nullable=False)
        batch_op.create_foreign_key(
            "fk_fin_obls_adjusted_from",
            "financial_obligations",
            ["adjusted_from_obligation_id"],
            ["id"],
        )
        batch_op.create_unique_constraint(
            "uq_fin_obl_source_identity",
            ["tenant_id", "source_entity_type", "source_entity_id", "obligation_type"],
        )

    # 4. VendorLedger gross bucket separation
    op.add_column("vendor_ledger", sa.Column("ledger_bucket", sa.String(length=24), nullable=True))
    op.execute(
        "UPDATE vendor_ledger SET ledger_bucket = CASE "
        "WHEN entry_type IN ('DEBIT_NOTE', 'VEHICLE_RENTAL', 'PROFIT_SHARE', 'OTHER_VENDOR_CHARGE', 'RECEIPT_RECEIVED', 'VENDOR_RECOVERY') "
        "THEN 'RECEIVABLE' ELSE 'PAYABLE' END"
    )
    with op.batch_alter_table("vendor_ledger") as batch_op:
        batch_op.alter_column("ledger_bucket", existing_type=sa.String(length=24), nullable=False)

    # 5. VendorStatement consolidated billing & separate gross balance totals
    op.add_column("vendor_statements", sa.Column("document_category", sa.String(length=24), nullable=True))
    op.add_column("vendor_statements", sa.Column("gross_receivable_amt", sa.Numeric(precision=14, scale=2), nullable=True))
    op.add_column("vendor_statements", sa.Column("gross_payable_amt", sa.Numeric(precision=14, scale=2), nullable=True))
    op.add_column("vendor_statements", sa.Column("adjustments_amt", sa.Numeric(precision=14, scale=2), nullable=True))
    op.add_column("vendor_statements", sa.Column("selected_trip_ids_json", sa.JSON(), nullable=True))
    op.execute(
        "UPDATE vendor_statements SET "
        "document_category = 'STATEMENT', "
        "gross_receivable_amt = COALESCE(net_receivable, 0.00), "
        "gross_payable_amt = COALESCE(net_payable, 0.00), "
        "adjustments_amt = 0.00, "
        "selected_trip_ids_json = '[]'"
    )
    with op.batch_alter_table("vendor_statements") as batch_op:
        batch_op.alter_column("document_category", existing_type=sa.String(length=24), nullable=False)
        batch_op.alter_column("gross_receivable_amt", existing_type=sa.Numeric(precision=14, scale=2), nullable=False)
        batch_op.alter_column("gross_payable_amt", existing_type=sa.Numeric(precision=14, scale=2), nullable=False)
        batch_op.alter_column("adjustments_amt", existing_type=sa.Numeric(precision=14, scale=2), nullable=False)
        batch_op.alter_column("selected_trip_ids_json", existing_type=sa.JSON(), nullable=False)


def downgrade() -> None:
    with op.batch_alter_table("vendor_statements") as batch_op:
        batch_op.drop_column("selected_trip_ids_json")
        batch_op.drop_column("adjustments_amt")
        batch_op.drop_column("gross_payable_amt")
        batch_op.drop_column("gross_receivable_amt")
        batch_op.drop_column("document_category")

    op.drop_column("vendor_ledger", "ledger_bucket")

    with op.batch_alter_table("financial_obligations") as batch_op:
        batch_op.drop_constraint("uq_fin_obl_source_identity", type_="unique")
        batch_op.drop_constraint("fk_fin_obls_adjusted_from", type_="foreignkey")
        batch_op.drop_column("source_snapshot_json")
        batch_op.drop_column("adjusted_from_obligation_id")
        batch_op.drop_column("verification_status")

    with op.batch_alter_table("trips") as batch_op:
        batch_op.drop_constraint("fk_trips_commercial_override_by_users", type_="foreignkey")
        batch_op.drop_column("commercial_override_reason")
        batch_op.drop_column("commercial_override_at")
        batch_op.drop_column("commercial_override_by")
        batch_op.drop_column("commercial_snapshot_json")
        batch_op.drop_column("contract_version_no")

    with op.batch_alter_table("truck_contracts") as batch_op:
        batch_op.drop_column("commercial_terms_json")
        batch_op.drop_column("expense_recovery_rules_json")
        batch_op.drop_column("fixed_profit_share_amt")
        batch_op.drop_column("fixed_trip_rental_amt")
        batch_op.drop_column("rental_charging_basis")
