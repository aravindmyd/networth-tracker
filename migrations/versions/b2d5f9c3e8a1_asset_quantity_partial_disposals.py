"""add quantity_total and quantity_unit columns to assets for partial disposals

Revision ID: b2d5f9c3e8a1
Revises: a1c4e8b2d9f3
Create Date: 2026-12-28 11:00:00.000000
"""

from typing import Any

import sqlalchemy as sa
from alembic import op

revision = "b2d5f9c3e8a1"
down_revision = "a1c4e8b2d9f3"
branch_labels = None
depends_on: dict[str, Any] | None = None


def upgrade() -> None:
    with op.batch_alter_table("assets") as batch:
        batch.add_column(sa.Column("quantity_total", sa.Numeric(precision=20, scale=6), nullable=True))
        batch.add_column(sa.Column("quantity_unit", sa.String(length=40), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("assets") as batch:
        batch.drop_column("quantity_unit")
        batch.drop_column("quantity_total")
