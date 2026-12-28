"""households.include_card_bills_in_liabilities toggle

Revision ID: 24e55c2c7add
Revises: b7e1c4d9a2f6
Create Date: 2026-12-28 16:00:00.000000
"""

from typing import Any

import sqlalchemy as sa
from alembic import op

revision = "24e55c2c7add"
down_revision = "b7e1c4d9a2f6"
branch_labels = None
depends_on: dict[str, Any] | None = None


def upgrade() -> None:
    with op.batch_alter_table("households") as batch:
        batch.add_column(
            sa.Column(
                "include_card_bills_in_liabilities",
                sa.Boolean(),
                nullable=False,
                server_default=sa.false(),
            )
        )


def downgrade() -> None:
    with op.batch_alter_table("households") as batch:
        batch.drop_column("include_card_bills_in_liabilities")
