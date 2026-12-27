"""entity documents for assets, loans and insurance policies

Revision ID: d2e8f4a1c6b9
Revises: c4a7e2f1d9b3
Create Date: 2026-12-27 00:55:00.000000
"""
from typing import Any

import sqlalchemy as sa
from alembic import op

revision = "d2e8f4a1c6b9"
down_revision = "c4a7e2f1d9b3"
branch_labels = None
depends_on: dict[str, Any] | None = None


def upgrade() -> None:
    op.create_table(
        "entity_documents",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("household_id", sa.Integer(), nullable=False),
        sa.Column("asset_id", sa.Integer(), nullable=True),
        sa.Column("loan_id", sa.Integer(), nullable=True),
        sa.Column("insurance_policy_id", sa.Integer(), nullable=True),
        sa.Column("filename", sa.String(length=120), nullable=False),
        sa.Column("original_name", sa.String(length=255), nullable=False),
        sa.Column("content_type", sa.String(length=100), nullable=False),
        sa.Column("size_bytes", sa.BigInteger(), nullable=False),
        sa.Column("uploaded_by", sa.String(length=120), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("CURRENT_TIMESTAMP"),
        ),
        sa.CheckConstraint(
            "(CASE WHEN asset_id IS NOT NULL THEN 1 ELSE 0 END + "
            "CASE WHEN loan_id IS NOT NULL THEN 1 ELSE 0 END + "
            "CASE WHEN insurance_policy_id IS NOT NULL THEN 1 ELSE 0 END) = 1",
            name="ck_entity_documents_one_entity",
        ),
        sa.CheckConstraint(
            "content_type IN ('application/pdf', 'image/jpeg', 'image/png', "
            "'image/webp', 'text/plain')",
            name="ck_entity_documents_content_type",
        ),
        sa.CheckConstraint("size_bytes > 0", name="ck_entity_documents_size_positive"),
        sa.ForeignKeyConstraint(["asset_id"], ["assets.id"]),
        sa.ForeignKeyConstraint(["household_id"], ["households.id"]),
        sa.ForeignKeyConstraint(["insurance_policy_id"], ["insurance_policies.id"]),
        sa.ForeignKeyConstraint(["loan_id"], ["loans.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("filename"),
    )
    op.create_index(
        op.f("ix_entity_documents_household_id"),
        "entity_documents",
        ["household_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_entity_documents_asset_id"),
        "entity_documents",
        ["asset_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_entity_documents_loan_id"),
        "entity_documents",
        ["loan_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_entity_documents_insurance_policy_id"),
        "entity_documents",
        ["insurance_policy_id"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index(
        op.f("ix_entity_documents_insurance_policy_id"), table_name="entity_documents"
    )
    op.drop_index(
        op.f("ix_entity_documents_loan_id"), table_name="entity_documents"
    )
    op.drop_index(
        op.f("ix_entity_documents_asset_id"), table_name="entity_documents"
    )
    op.drop_index(
        op.f("ix_entity_documents_household_id"), table_name="entity_documents"
    )
    op.drop_table("entity_documents")
