"""seed default expense categories for existing households

Revision ID: 5c9e2a7d4b18
Revises: 24e55c2c7add
Create Date: 2026-12-29 10:00:00.000000
"""

from typing import Any

import sqlalchemy as sa
from alembic import op

revision = "5c9e2a7d4b18"
down_revision = "24e55c2c7add"
branch_labels = None
depends_on: dict[str, Any] | None = None

# Keep in sync with DEFAULT_EXPENSE_CATEGORIES in wealthtracker.services.expenses.
# Investments are excluded from Spent; no default Loan category is seeded because manual
# Loan-bucket expenses are disallowed and loans come from the Loans ledger.
_DEFAULT_CATEGORIES: tuple[tuple[str, str, int], ...] = (
    ("Housing", "needs", 10),
    ("Groceries", "needs", 20),
    ("Utilities", "needs", 30),
    ("Transport", "needs", 40),
    ("Health", "needs", 50),
    ("Outside Food", "wants", 60),
    ("Shopping", "wants", 70),
    ("Entertainment", "wants", 80),
    ("Investments", "investment", 90),
)


def upgrade() -> None:
    # Pure INSERT ... SELECT works identically on SQLite and PostgreSQL (including offline
    # SQL generation) and skips existing categories case-insensitively, preserving custom
    # names and bucket mappings.
    for name, bucket, sort_order in _DEFAULT_CATEGORIES:
        safe_name = name.replace("'", "''")
        safe_bucket = bucket.replace("'", "''")
        op.execute(
            sa.text(
                "INSERT INTO expense_categories "
                "(household_id, name, bucket, color, monthly_budget_paise, sort_order) "
                "SELECT h.id, "
                f"'{safe_name}', '{safe_bucket}', NULL, NULL, {int(sort_order)} "
                "FROM households h "
                "WHERE NOT EXISTS ("
                "SELECT 1 FROM expense_categories c "
                "WHERE c.household_id = h.id "
                f"AND lower(trim(c.name)) = lower('{safe_name}')"
                ")"
            )
        )


def downgrade() -> None:
    # Seeded defaults are ordinary user-editable categories once written. Do not delete
    # them on downgrade, since they may have been reclassified, renamed, or referenced by
    # expenses; leaving the rows in place is the safe data-preserving behavior.
    pass
