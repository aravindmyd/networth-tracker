"""investment ledger and insurance owner

Revision ID: 5483abce7074
Revises: 83e80a78197a
Create Date: 2026-12-25 11:19:57.458827
"""
import sqlalchemy as sa
from alembic import op

revision = "5483abce7074"
down_revision = "83e80a78197a"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "investment_transactions",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("asset_id", sa.Integer(), nullable=False),
        sa.Column("kind", sa.String(length=20), nullable=False),
        sa.Column("on", sa.Date(), nullable=False),
        sa.Column("amount_paise", sa.BigInteger(), nullable=False),
        sa.Column("note", sa.String(length=500), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["asset_id"], ["assets.id"]),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        op.f("ix_investment_transactions_asset_id"),
        "investment_transactions",
        ["asset_id"],
        unique=False,
    )
    op.add_column("insurance_policies", sa.Column("owner", sa.String(length=80), nullable=True))

    # "Retirement and FI" is replaced by the separate NPS and EPF categories. Preserve any
    # existing retirement assets as NPS (no data loss).
    op.execute(sa.text("UPDATE assets SET category = 'nps' WHERE category = 'retirement'"))
    # Backfill opening ledger entries for existing investment assets so their current values and
    # invested amounts stay the same under the ledger model.
    op.execute(
        sa.text(
            """
            INSERT INTO investment_transactions (asset_id, kind, "on", amount_paise, note, created_at)
            SELECT id, 'investment', COALESCE(acquired_on, CURRENT_DATE), invested_paise,
                   'Opening investment', CURRENT_TIMESTAMP
            FROM assets
            WHERE category IN ('nps', 'epf', 'stocks', 'mutual_funds')
              AND invested_paise > 0
            """
        )
    )
    op.execute(
        sa.text(
            """
            INSERT INTO investment_transactions (asset_id, kind, "on", amount_paise, note, created_at)
            SELECT id, 'value_update', COALESCE(acquired_on, CURRENT_DATE), current_value_paise,
                   'Opening value', CURRENT_TIMESTAMP
            FROM assets
            WHERE category IN ('nps', 'epf', 'stocks', 'mutual_funds')
              AND current_value_paise <> invested_paise
            """
        )
    )


def downgrade() -> None:
    op.execute(sa.text("UPDATE assets SET category = 'retirement' WHERE category = 'nps'"))
    op.drop_column("insurance_policies", "owner")
    op.drop_index(
        op.f("ix_investment_transactions_asset_id"), table_name="investment_transactions"
    )
    op.drop_table("investment_transactions")
