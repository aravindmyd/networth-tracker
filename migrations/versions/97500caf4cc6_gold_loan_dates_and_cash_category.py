"""gold loan dates and cash category

Revision ID: 97500caf4cc6
Revises: 5483abce7074
Create Date: 2026-12-25 12:34:00.931349
"""
import sqlalchemy as sa
from alembic import op

revision = "97500caf4cc6"
down_revision = "5483abce7074"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("loans", sa.Column("start_on", sa.Date(), nullable=True))
    op.add_column("loans", sa.Column("maturity_on", sa.Date(), nullable=True))
    # Split the old "Bank and cash" category into separate Bank and Cash categories. Existing
    # bank_cash assets stay as Bank; they can be re-categorised to Cash in the asset edit form.
    op.execute(sa.text("UPDATE assets SET category = 'bank' WHERE category = 'bank_cash'"))


def downgrade() -> None:
    op.execute(
        sa.text("UPDATE assets SET category = 'bank_cash' WHERE category IN ('bank', 'cash')")
    )
    op.drop_column("loans", "maturity_on")
    op.drop_column("loans", "start_on")
