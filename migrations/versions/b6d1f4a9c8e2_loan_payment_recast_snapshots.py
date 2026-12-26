"""loan payment recast snapshots, split markers and original base terms

Revision ID: b6d1f4a9c8e2
Revises: 9f4c2a7b1e5d
Create Date: 2026-12-26 15:45:00.000000
"""
from typing import Any

import sqlalchemy as sa
from alembic import op

from wealthtracker.domain.amortization import (
    ScheduleLine,
    StoredPaymentSplit,
    infer_legacy_explicit_splits,
)
from wealthtracker.domain.money import paise

revision = "b6d1f4a9c8e2"
down_revision = "9f4c2a7b1e5d"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "loans",
        sa.Column(
            "base_tenure_months",
            sa.Integer(),
            nullable=False,
            server_default=sa.text("0"),
        ),
    )
    op.add_column(
        "loans",
        sa.Column(
            "base_emi_paise",
            sa.BigInteger(),
            nullable=False,
            server_default=sa.text("0"),
        ),
    )
    op.add_column(
        "loan_payments",
        sa.Column("recast_snapshot", sa.JSON(), nullable=True),
    )
    op.add_column(
        "loan_payments",
        sa.Column(
            "split_explicit",
            sa.Boolean(),
            nullable=False,
            server_default=sa.false(),
        ),
    )
    # Best-effort base terms for existing loans. Loans with legacy prepayments (no
    # snapshot stored) remain protected from reversal by the service layer.
    op.execute(
        "UPDATE loans SET base_tenure_months = tenure_months, "
        "base_emi_paise = emi_paise"
    )
    _backfill_split_explicit()


def _backfill_split_explicit() -> None:
    """Infer explicit splits for pre-existing non-gold, no-prepayment loan history.

    Auto-derived payment allocations stay split_explicit=false; rows whose stored
    principal/interest differ from an auto replay are marked explicit so later edits
    preserve them instead of silently rewriting historical splits. Loans with
    prepayments are skipped (legacy prepayment guard keeps them intact); gold ignores
    the marker; bullet loans use the outstanding-principal rule.
    """
    bind = op.get_bind()
    loan_rows = (
        bind.execute(
            sa.text(
                "SELECT id, type, principal_paise, opening_paid_instalments FROM loans"
            )
        )
        .mappings()
        .all()
    )
    payment_rows = (
        bind.execute(
            sa.text(
                'SELECT id, loan_id, "on", amount_paise, principal_paise, '
                "interest_paise, is_prepayment FROM loan_payments "
                'ORDER BY loan_id, "on", id'
            )
        )
        .mappings()
        .all()
    )
    schedule_rows = (
        bind.execute(
            sa.text(
                "SELECT loan_id, number, emi_paise, principal_paise, interest_paise, "
                "balance_paise FROM loan_schedule_items ORDER BY loan_id, number"
            )
        )
        .mappings()
        .all()
    )
    payments_by_loan: dict[int, list[Any]] = {}
    for row in payment_rows:
        payments_by_loan.setdefault(int(row["loan_id"]), []).append(row)
    schedule_by_loan: dict[int, list[Any]] = {}
    for row in schedule_rows:
        schedule_by_loan.setdefault(int(row["loan_id"]), []).append(row)

    for loan_row in loan_rows:
        if str(loan_row["type"]).lower() == "gold":
            continue
        loan_id = int(loan_row["id"])
        rows = payments_by_loan.get(loan_id, [])
        if not rows:
            continue
        if any(bool(row["is_prepayment"]) for row in rows):
            continue
        schedule = [
            ScheduleLine(
                number=int(row["number"]),
                emi=paise(int(row["emi_paise"])),
                principal=paise(int(row["principal_paise"])),
                interest=paise(int(row["interest_paise"])),
                balance=paise(int(row["balance_paise"])),
            )
            for row in schedule_by_loan.get(loan_id, [])
        ]
        stored = [
            StoredPaymentSplit(
                amount_paise=int(row["amount_paise"]),
                principal_paise=int(row["principal_paise"]),
                interest_paise=int(row["interest_paise"]),
            )
            for row in rows
        ]
        flags = infer_legacy_explicit_splits(
            opening_paid_instalments=int(loan_row["opening_paid_instalments"] or 0),
            principal_paise=int(loan_row["principal_paise"]),
            schedule=schedule,
            payments=stored,
        )
        for row, explicit in zip(rows, flags, strict=True):
            if explicit:
                bind.execute(
                    sa.text(
                        "UPDATE loan_payments SET split_explicit = :explicit "
                        "WHERE id = :payment_id"
                    ),
                    {"explicit": True, "payment_id": int(row["id"])},
                )


def downgrade() -> None:
    # Use batch mode so SQLite versions without ALTER TABLE DROP COLUMN still work.
    with op.batch_alter_table("loan_payments") as batch_op:
        batch_op.drop_column("split_explicit")
        batch_op.drop_column("recast_snapshot")
    with op.batch_alter_table("loans") as batch_op:
        batch_op.drop_column("base_emi_paise")
        batch_op.drop_column("base_tenure_months")
