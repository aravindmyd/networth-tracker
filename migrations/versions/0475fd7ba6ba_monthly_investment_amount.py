"""monthly investment amount

Revision ID: 0475fd7ba6ba
Revises: eb8fdacf889b
Create Date: 2026-12-25 14:00:30.852150
"""
import sqlalchemy as sa
from alembic import op

revision = "0475fd7ba6ba"
down_revision = "eb8fdacf889b"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "assets",
        sa.Column(
            "monthly_investment_paise", sa.BigInteger(), nullable=False, server_default=sa.text("0")
        ),
    )


def downgrade() -> None:
    op.drop_column("assets", "monthly_investment_paise")
