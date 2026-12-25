"""business ledger reinvested profit and reset

Revision ID: 83e80a78197a
Revises: 738e274069ca
Create Date: 2026-12-25 10:54:30.815019
"""
import sqlalchemy as sa
from alembic import op

revision = "83e80a78197a"
down_revision = "738e274069ca"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "business_transactions",
        sa.Column("reinvested_paise", sa.BigInteger(), nullable=False, server_default=sa.text("0")),
    )
    # Decision 7A: no real business data yet. Reset business ledgers to the capital-account
    # model (business value is derived from member capital from now on).
    op.execute(sa.text("DELETE FROM business_transactions"))
    op.execute(
        sa.text(
            "UPDATE assets SET invested_paise = 0, current_value_paise = 0, valuation_on = NULL "
            "WHERE category = 'business'"
        )
    )


def downgrade() -> None:
    op.drop_column("business_transactions", "reinvested_paise")
