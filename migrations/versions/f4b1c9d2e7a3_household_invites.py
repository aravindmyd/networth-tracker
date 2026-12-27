"""household invites for additional member logins

Revision ID: f4b1c9d2e7a3
Revises: d2e8f4a1c6b9
Create Date: 2026-12-27 02:10:00.000000
"""
from typing import Any

import sqlalchemy as sa
from alembic import op

revision = "f4b1c9d2e7a3"
down_revision = "d2e8f4a1c6b9"
branch_labels = None
depends_on: dict[str, Any] | None = None


def upgrade() -> None:
    op.create_table(
        "household_invites",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("household_id", sa.Integer(), nullable=False),
        sa.Column("email", sa.String(length=255), nullable=False),
        sa.Column("role", sa.String(length=20), nullable=False),
        sa.Column("token_hash", sa.String(length=64), nullable=False),
        sa.Column("invited_by_user_id", sa.Integer(), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("accepted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("CURRENT_TIMESTAMP"),
        ),
        sa.Column("accepted_user_id", sa.Integer(), nullable=True),
        sa.CheckConstraint(
            "role IN ('owner', 'member')",
            name="ck_household_invites_role",
        ),
        sa.ForeignKeyConstraint(["accepted_user_id"], ["users.id"]),
        sa.ForeignKeyConstraint(["household_id"], ["households.id"]),
        sa.ForeignKeyConstraint(["invited_by_user_id"], ["users.id"]),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        op.f("ix_household_invites_accepted_user_id"),
        "household_invites",
        ["accepted_user_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_household_invites_email"),
        "household_invites",
        ["email"],
        unique=False,
    )
    op.create_index(
        op.f("ix_household_invites_expires_at"),
        "household_invites",
        ["expires_at"],
        unique=False,
    )
    op.create_index(
        op.f("ix_household_invites_household_id"),
        "household_invites",
        ["household_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_household_invites_invited_by_user_id"),
        "household_invites",
        ["invited_by_user_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_household_invites_token_hash"),
        "household_invites",
        ["token_hash"],
        unique=True,
    )


def downgrade() -> None:
    op.drop_index(
        op.f("ix_household_invites_token_hash"), table_name="household_invites"
    )
    op.drop_index(
        op.f("ix_household_invites_invited_by_user_id"), table_name="household_invites"
    )
    op.drop_index(
        op.f("ix_household_invites_household_id"), table_name="household_invites"
    )
    op.drop_index(
        op.f("ix_household_invites_expires_at"), table_name="household_invites"
    )
    op.drop_index(
        op.f("ix_household_invites_email"), table_name="household_invites"
    )
    op.drop_index(
        op.f("ix_household_invites_accepted_user_id"), table_name="household_invites"
    )
    op.drop_table("household_invites")
