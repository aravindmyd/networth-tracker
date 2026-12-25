"""custom views

Revision ID: eb8fdacf889b
Revises: 97500caf4cc6
Create Date: 2026-12-25 13:49:47.349179
"""
import sqlalchemy as sa
from alembic import op

revision = "eb8fdacf889b"
down_revision = "97500caf4cc6"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "custom_views",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("household_id", sa.Integer(), nullable=False),
        sa.Column("name", sa.String(length=80), nullable=False),
        sa.Column("members", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["household_id"], ["households.id"]),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        op.f("ix_custom_views_household_id"), "custom_views", ["household_id"], unique=False
    )


def downgrade() -> None:
    op.drop_index(op.f("ix_custom_views_household_id"), table_name="custom_views")
    op.drop_table("custom_views")
