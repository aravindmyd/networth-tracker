"""idempotency_keys table for safe replay of unsafe API requests

Revision ID: a1c4e8b2d9f3
Revises: f9a3d1c2e7b4
Create Date: 2026-12-28 10:35:00.000000
"""

from typing import Any

import sqlalchemy as sa
from alembic import op

revision = "a1c4e8b2d9f3"
down_revision = "f9a3d1c2e7b4"
branch_labels = None
depends_on: dict[str, Any] | None = None


def upgrade() -> None:
    op.create_table(
        "idempotency_keys",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("household_id", sa.Integer(), nullable=False),
        sa.Column("key", sa.String(length=200), nullable=False),
        sa.Column("method", sa.String(length=10), nullable=False),
        sa.Column("path", sa.String(length=255), nullable=False),
        sa.Column("request_hash", sa.String(length=64), nullable=False),
        sa.Column("status_code", sa.Integer(), nullable=False),
        sa.Column("response_body", sa.Text(), nullable=False),
        sa.Column("media_type", sa.String(length=100), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("CURRENT_TIMESTAMP"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(["household_id"], ["households.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "household_id",
            "key",
            name="uq_idempotency_keys_household_key",
        ),
    )
    op.create_index(
        op.f("ix_idempotency_keys_household_id"),
        "idempotency_keys",
        ["household_id"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index(op.f("ix_idempotency_keys_household_id"), table_name="idempotency_keys")
    op.drop_table("idempotency_keys")
