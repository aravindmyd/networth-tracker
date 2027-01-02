"""slm_configs table

Revision ID: c5d9e3f7a2b4
Revises: b4c8d2e6f1a3
Create Date: 2027-01-02 16:45:00.000000
"""

from typing import Any

import sqlalchemy as sa
from alembic import op

revision = "c5d9e3f7a2b4"
down_revision = "b4c8d2e6f1a3"
branch_labels = None
depends_on: dict[str, Any] | None = None


def upgrade() -> None:
    op.create_table(
        "slm_configs",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("household_id", sa.Integer(), nullable=False),
        sa.Column(
            "enabled",
            sa.Boolean(),
            nullable=False,
            server_default=sa.text("false"),
        ),
        sa.Column("base_url", sa.String(length=500), nullable=False),
        sa.Column(
            "model",
            sa.String(length=120),
            nullable=False,
            server_default=sa.text("'qwen2.5:1.5b'"),
        ),
        sa.Column("api_key_enc", sa.Text(), nullable=True),
        sa.Column(
            "timeout_seconds",
            sa.Float(),
            nullable=False,
            server_default=sa.text("15"),
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("CURRENT_TIMESTAMP"),
        ),
        sa.CheckConstraint(
            "timeout_seconds >= 2 AND timeout_seconds <= 60",
            name="ck_slm_configs_timeout_seconds",
        ),
        sa.ForeignKeyConstraint(
            ["household_id"],
            ["households.id"],
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("household_id"),
    )
    op.create_index(
        op.f("ix_slm_configs_household_id"),
        "slm_configs",
        ["household_id"],
        unique=True,
    )


def downgrade() -> None:
    op.drop_index(op.f("ix_slm_configs_household_id"), table_name="slm_configs")
    op.drop_table("slm_configs")
