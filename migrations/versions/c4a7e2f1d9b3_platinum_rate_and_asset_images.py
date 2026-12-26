"""platinum metal rate and asset image metadata

Revision ID: c4a7e2f1d9b3
Revises: b6d1f4a9c8e2
Create Date: 2026-12-26 17:30:00.000000
"""
from typing import Any

import sqlalchemy as sa
from alembic import op

revision = "c4a7e2f1d9b3"
down_revision = "b6d1f4a9c8e2"
branch_labels = None
depends_on: dict[str, Any] | None = None


def upgrade() -> None:
    with op.batch_alter_table("metal_rates") as batch_op:
        batch_op.add_column(
            sa.Column("platinum999_per_gram", sa.Numeric(12, 2), nullable=True)
        )

    op.create_table(
        "asset_images",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("asset_id", sa.Integer(), nullable=False),
        sa.Column("household_id", sa.Integer(), nullable=False),
        sa.Column("filename", sa.String(length=120), nullable=False),
        sa.Column("original_name", sa.String(length=255), nullable=False),
        sa.Column("content_type", sa.String(length=50), nullable=False),
        sa.Column("size_bytes", sa.BigInteger(), nullable=False),
        sa.Column("sort_order", sa.Integer(), nullable=False, server_default=sa.text("0")),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("CURRENT_TIMESTAMP"),
        ),
        sa.ForeignKeyConstraint(["asset_id"], ["assets.id"]),
        sa.ForeignKeyConstraint(["household_id"], ["households.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("filename"),
        sa.UniqueConstraint("asset_id", "sort_order", name="uq_asset_images_asset_sort"),
    )
    op.create_index(
        op.f("ix_asset_images_asset_id"), "asset_images", ["asset_id"], unique=False
    )
    op.create_index(
        op.f("ix_asset_images_household_id"),
        "asset_images",
        ["household_id"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index(op.f("ix_asset_images_household_id"), table_name="asset_images")
    op.drop_index(op.f("ix_asset_images_asset_id"), table_name="asset_images")
    op.drop_table("asset_images")
    with op.batch_alter_table("metal_rates") as batch_op:
        batch_op.drop_column("platinum999_per_gram")
