"""add expires_at column to agent_tokens

Revision ID: e5b8c2a1f4d7
Revises: d2e8f4a1c6b9
Create Date: 2026-12-27 04:36:00.000000
"""
from typing import Any

import sqlalchemy as sa
from alembic import op

revision = "e5b8c2a1f4d7"
down_revision = "f4b1c9d2e7a3"
branch_labels = None
depends_on: dict[str, Any] | None = None


def upgrade() -> None:
    op.add_column(
        "agent_tokens",
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index(
        op.f("ix_agent_tokens_expires_at"),
        "agent_tokens",
        ["expires_at"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index(op.f("ix_agent_tokens_expires_at"), table_name="agent_tokens")
    op.drop_column("agent_tokens", "expires_at")
