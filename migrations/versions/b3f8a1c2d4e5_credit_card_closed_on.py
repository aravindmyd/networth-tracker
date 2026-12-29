"""credit_cards.closed_on date for operationally closed cards

Revision ID: b3f8a1c2d4e5
Revises: 5c9e2a7d4b18
Create Date: 2026-12-29 12:00:00.000000
"""

from typing import Any

import sqlalchemy as sa
from alembic import op

revision = "b3f8a1c2d4e5"
down_revision = "5c9e2a7d4b18"
branch_labels = None
depends_on: dict[str, Any] | None = None


def upgrade() -> None:
    with op.batch_alter_table("credit_cards") as batch:
        batch.add_column(sa.Column("closed_on", sa.Date(), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("credit_cards") as batch:
        batch.drop_column("closed_on")
