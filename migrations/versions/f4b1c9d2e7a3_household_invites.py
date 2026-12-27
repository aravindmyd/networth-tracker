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
    # Track which user created each REST agent token so deactivation/demotion can revoke
    # tokens and bearer auth can verify the creator is still an active owner.
    with op.batch_alter_table("agent_tokens") as batch_op:
        batch_op.add_column(
            sa.Column("created_by_user_id", sa.Integer(), nullable=True)
        )
        batch_op.create_foreign_key(
            "fk_agent_tokens_created_by_user_id_users",
            "users",
            ["created_by_user_id"],
            ["id"],
        )
        batch_op.create_index(
            op.f("ix_agent_tokens_created_by_user_id"),
            ["created_by_user_id"],
            unique=False,
        )
    # Best-effort backfill for existing tokens: attribute them to the household's first
    # active owner in id order. Households without an active owner keep legacy NULL creator.
    op.execute(
        sa.text(
            "UPDATE agent_tokens "
            "SET created_by_user_id = ("
            "SELECT u.id FROM users u "
            "WHERE u.household_id = agent_tokens.household_id "
            "AND u.role = 'owner' AND u.active "
            "ORDER BY u.id LIMIT 1"
            ") WHERE created_by_user_id IS NULL"
        )
    )


def downgrade() -> None:
    with op.batch_alter_table("agent_tokens") as batch_op:
        batch_op.drop_index(op.f("ix_agent_tokens_created_by_user_id"))
        batch_op.drop_constraint(
            "fk_agent_tokens_created_by_user_id_users", type_="foreignkey"
        )
        batch_op.drop_column("created_by_user_id")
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
