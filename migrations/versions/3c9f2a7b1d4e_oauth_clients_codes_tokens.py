"""oauth clients, authorization codes and tokens

Revision ID: 3c9f2a7b1d4e
Revises: 0475fd7ba6ba
Create Date: 2026-12-26 10:30:00.000000
"""
import sqlalchemy as sa
from alembic import op

revision = "3c9f2a7b1d4e"
down_revision = "0475fd7ba6ba"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "oauth_clients",
        sa.Column("client_id", sa.String(length=64), nullable=False),
        sa.Column("client_name", sa.String(length=120), nullable=False),
        sa.Column("redirect_uris", sa.JSON(), nullable=False),
        sa.Column("grant_types", sa.JSON(), nullable=False),
        sa.Column("scopes", sa.JSON(), nullable=False),
        sa.Column("token_endpoint_auth_method", sa.String(length=30), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("client_id"),
    )

    op.create_table(
        "oauth_auth_codes",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("code_hash", sa.String(length=64), nullable=False),
        sa.Column("family_id", sa.String(length=64), nullable=True),
        sa.Column("client_id", sa.String(length=64), nullable=False),
        sa.Column("user_id", sa.Integer(), nullable=False),
        sa.Column("household_id", sa.Integer(), nullable=False),
        sa.Column("redirect_uri", sa.String(length=512), nullable=False),
        sa.Column("scopes", sa.JSON(), nullable=False),
        sa.Column("audience", sa.String(length=255), nullable=False),
        sa.Column("code_challenge", sa.String(length=128), nullable=False),
        sa.Column("code_challenge_method", sa.String(length=10), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("used_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["client_id"], ["oauth_clients.client_id"]),
        sa.ForeignKeyConstraint(["household_id"], ["households.id"]),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"]),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        op.f("ix_oauth_auth_codes_client_id"),
        "oauth_auth_codes",
        ["client_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_oauth_auth_codes_code_hash"),
        "oauth_auth_codes",
        ["code_hash"],
        unique=True,
    )
    op.create_index(
        op.f("ix_oauth_auth_codes_expires_at"),
        "oauth_auth_codes",
        ["expires_at"],
        unique=False,
    )
    op.create_index(
        op.f("ix_oauth_auth_codes_family_id"),
        "oauth_auth_codes",
        ["family_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_oauth_auth_codes_household_id"),
        "oauth_auth_codes",
        ["household_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_oauth_auth_codes_user_id"),
        "oauth_auth_codes",
        ["user_id"],
        unique=False,
    )

    op.create_table(
        "oauth_tokens",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("token_hash", sa.String(length=64), nullable=False),
        sa.Column("kind", sa.String(length=10), nullable=False),
        sa.Column("family_id", sa.String(length=64), nullable=False),
        sa.Column("client_id", sa.String(length=64), nullable=False),
        sa.Column("user_id", sa.Integer(), nullable=False),
        sa.Column("household_id", sa.Integer(), nullable=False),
        sa.Column("scopes", sa.JSON(), nullable=False),
        sa.Column("audience", sa.String(length=255), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_used_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["client_id"], ["oauth_clients.client_id"]),
        sa.ForeignKeyConstraint(["household_id"], ["households.id"]),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"]),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        op.f("ix_oauth_tokens_client_id"), "oauth_tokens", ["client_id"], unique=False
    )
    op.create_index(
        op.f("ix_oauth_tokens_expires_at"), "oauth_tokens", ["expires_at"], unique=False
    )
    op.create_index(
        op.f("ix_oauth_tokens_family_id"), "oauth_tokens", ["family_id"], unique=False
    )
    op.create_index(
        op.f("ix_oauth_tokens_household_id"), "oauth_tokens", ["household_id"], unique=False
    )
    op.create_index(
        op.f("ix_oauth_tokens_kind"), "oauth_tokens", ["kind"], unique=False
    )
    op.create_index(
        op.f("ix_oauth_tokens_token_hash"), "oauth_tokens", ["token_hash"], unique=True
    )
    op.create_index(
        op.f("ix_oauth_tokens_user_id"), "oauth_tokens", ["user_id"], unique=False
    )


def downgrade() -> None:
    op.drop_index(op.f("ix_oauth_tokens_user_id"), table_name="oauth_tokens")
    op.drop_index(op.f("ix_oauth_tokens_token_hash"), table_name="oauth_tokens")
    op.drop_index(op.f("ix_oauth_tokens_kind"), table_name="oauth_tokens")
    op.drop_index(op.f("ix_oauth_tokens_household_id"), table_name="oauth_tokens")
    op.drop_index(op.f("ix_oauth_tokens_family_id"), table_name="oauth_tokens")
    op.drop_index(op.f("ix_oauth_tokens_expires_at"), table_name="oauth_tokens")
    op.drop_index(op.f("ix_oauth_tokens_client_id"), table_name="oauth_tokens")
    op.drop_table("oauth_tokens")

    op.drop_index(op.f("ix_oauth_auth_codes_user_id"), table_name="oauth_auth_codes")
    op.drop_index(op.f("ix_oauth_auth_codes_household_id"), table_name="oauth_auth_codes")
    op.drop_index(op.f("ix_oauth_auth_codes_expires_at"), table_name="oauth_auth_codes")
    op.drop_index(op.f("ix_oauth_auth_codes_family_id"), table_name="oauth_auth_codes")
    op.drop_index(op.f("ix_oauth_auth_codes_code_hash"), table_name="oauth_auth_codes")
    op.drop_index(op.f("ix_oauth_auth_codes_client_id"), table_name="oauth_auth_codes")
    op.drop_table("oauth_auth_codes")

    op.drop_table("oauth_clients")
