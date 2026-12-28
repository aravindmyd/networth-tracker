"""user_totp table for TOTP 2FA enrollment and hashed recovery codes

Revision ID: d4f7b2e5a8c1
Revises: c3e6a1d4f9b2
Create Date: 2026-12-28 11:20:00.000000
"""

from typing import Any

import sqlalchemy as sa
from alembic import op

revision = "d4f7b2e5a8c1"
down_revision = "c3e6a1d4f9b2"
branch_labels = None
depends_on: dict[str, Any] | None = None


def upgrade() -> None:
    op.create_table(
        "user_totp",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("user_id", sa.Integer(), nullable=False),
        sa.Column("secret", sa.String(length=128), nullable=False),
        sa.Column("enabled", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("last_used_step", sa.BigInteger(), nullable=True),
        sa.Column("recovery_codes_json", sa.JSON(), nullable=False),
        sa.Column("enabled_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("CURRENT_TIMESTAMP"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("user_id"),
    )
    op.create_index(op.f("ix_user_totp_user_id"), "user_totp", ["user_id"], unique=True)


def downgrade() -> None:
    op.drop_index(op.f("ix_user_totp_user_id"), table_name="user_totp")
    op.drop_table("user_totp")
