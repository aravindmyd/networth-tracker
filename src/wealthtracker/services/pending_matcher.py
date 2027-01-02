"""Fuzzy duplicate/match detection for pending inbox transactions.

Matches pending debit transactions against existing expenses, loan payments,
and active recurring expense templates using exact or rounded-up-to-nearest-₹10
matching (e.g. ₹478 matches ₹478–₹480; ₹1,131 matches ₹1,131–₹1,140) and date
windows so confirming an email/SMS debit does not accidentally double-count an
already-logged outflow.
"""

from __future__ import annotations

import calendar
from dataclasses import dataclass
from datetime import date, timedelta
from typing import Literal

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from wealthtracker.models import Expense, Loan, LoanPayment, PendingTransaction, RecurringExpense
from wealthtracker.schemas import PendingDuplicateMatchOut

ROUND_UP_UNIT_PAISE = 1000  # ₹10
EXPENSE_DAY_WINDOW = 3
LOAN_PAYMENT_DAY_WINDOW = 5
RECURRING_DUE_DAY_WINDOW = 5
RECURRING_DOM_DAY_WINDOW = 3
MAX_MATCHES_PER_ITEM = 3

MatchKind = Literal["expense", "loan_payment", "recurring_expense"]


@dataclass(frozen=True)
class CandidateExpense:
    id: int
    label: str
    amount_paise: int
    on: date
    external_ref: str | None = None


@dataclass(frozen=True)
class CandidateLoanPayment:
    id: int
    label: str
    amount_paise: int
    on: date


@dataclass(frozen=True)
class CandidateRecurringExpense:
    id: int
    label: str
    amount_paise: int
    day_of_month: int
    next_due_date: date
    active: bool = True


def round_up_10_paise(amount_paise: int) -> int:
    """Round ``amount_paise`` up to the nearest multiple of ₹10 (1000 paise)."""
    return ((amount_paise + ROUND_UP_UNIT_PAISE - 1) // ROUND_UP_UNIT_PAISE) * ROUND_UP_UNIT_PAISE


def amounts_match(pending_paise: int, candidate_paise: int) -> bool:
    """Return True if amounts match exactly or one equals the other rounded up to nearest ₹10."""
    if pending_paise <= 0 or candidate_paise <= 0:
        return False
    low = min(pending_paise, candidate_paise)
    high = max(pending_paise, candidate_paise)
    return high <= round_up_10_paise(low)


def _clamped_month_date(year: int, month: int, day_of_month: int) -> date:
    last_day = calendar.monthrange(year, month)[1]
    return date(year, month, min(max(day_of_month, 1), last_day))


def _nearest_dom_date(target: date, day_of_month: int) -> date:
    """Return the date with ``day_of_month`` closest to ``target`` across adjacent months."""
    candidates: list[date] = []
    for offset in (-1, 0, 1):
        month_index = (target.year * 12 + (target.month - 1)) + offset
        year, month0 = divmod(month_index, 12)
        candidates.append(_clamped_month_date(year, month0 + 1, day_of_month))
    return min(candidates, key=lambda d: abs((d - target).days))


def match_pending_item(
    *,
    pending_id: int,
    direction: str,
    amount_paise: int,
    occurred_on: date,
    expenses: list[CandidateExpense],
    loan_payments: list[CandidateLoanPayment],
    recurring_expenses: list[CandidateRecurringExpense],
    limit: int = MAX_MATCHES_PER_ITEM,
) -> list[PendingDuplicateMatchOut]:
    """Pure matcher returning up to ``limit`` closest matches for one pending item."""
    if direction != "debit" or amount_paise <= 0:
        return []

    skip_prefix = f"pending:{pending_id}:"
    matches: list[PendingDuplicateMatchOut] = []

    for exp in expenses:
        if exp.external_ref and exp.external_ref.startswith(skip_prefix):
            continue
        if not amounts_match(amount_paise, exp.amount_paise):
            continue
        delta = exp.amount_paise - amount_paise
        day_diff = (exp.on - occurred_on).days
        if abs(day_diff) > EXPENSE_DAY_WINDOW:
            continue
        matches.append(
            PendingDuplicateMatchOut(
                kind="expense",
                id=exp.id,
                label=exp.label,
                amount_paise=exp.amount_paise,
                delta_paise=delta,
                match_date=exp.on,
                day_diff=day_diff,
            )
        )

    for lp in loan_payments:
        if not amounts_match(amount_paise, lp.amount_paise):
            continue
        delta = lp.amount_paise - amount_paise
        day_diff = (lp.on - occurred_on).days
        if abs(day_diff) > LOAN_PAYMENT_DAY_WINDOW:
            continue
        matches.append(
            PendingDuplicateMatchOut(
                kind="loan_payment",
                id=lp.id,
                label=lp.label,
                amount_paise=lp.amount_paise,
                delta_paise=delta,
                match_date=lp.on,
                day_diff=day_diff,
            )
        )

    for rec in recurring_expenses:
        if not rec.active:
            continue
        if not amounts_match(amount_paise, rec.amount_paise):
            continue
        delta = rec.amount_paise - amount_paise
        due_diff = (rec.next_due_date - occurred_on).days
        if abs(due_diff) <= RECURRING_DUE_DAY_WINDOW:
            match_date = rec.next_due_date
            day_diff = due_diff
        else:
            nearest = _nearest_dom_date(occurred_on, rec.day_of_month)
            dom_diff = (nearest - occurred_on).days
            if abs(dom_diff) > RECURRING_DOM_DAY_WINDOW:
                continue
            match_date = nearest
            day_diff = dom_diff
        matches.append(
            PendingDuplicateMatchOut(
                kind="recurring_expense",
                id=rec.id,
                label=rec.label,
                amount_paise=rec.amount_paise,
                delta_paise=delta,
                match_date=match_date,
                day_diff=day_diff,
            )
        )

    matches.sort(key=lambda m: (abs(m.delta_paise), abs(m.day_diff), m.kind, m.id))
    return matches[:limit]


async def find_matches_for_pending(
    session: AsyncSession,
    household_id: int,
    rows: list[PendingTransaction],
) -> dict[int, list[PendingDuplicateMatchOut]]:
    """Batch-load candidate records and compute fuzzy matches for pending debit rows."""
    active_rows = [r for r in rows if r.status == "pending" and r.direction == "debit"]
    if not active_rows:
        return {}

    min_date = min(r.occurred_on for r in active_rows) - timedelta(days=LOAN_PAYMENT_DAY_WINDOW)
    max_date = max(r.occurred_on for r in active_rows) + timedelta(days=LOAN_PAYMENT_DAY_WINDOW)

    exp_rows = (
        await session.execute(
            select(
                Expense.id,
                Expense.label,
                Expense.amount_paise,
                Expense.on,
                Expense.external_ref,
            ).where(
                Expense.household_id == household_id,
                Expense.on >= min_date,
                Expense.on <= max_date,
            )
        )
    ).all()
    expenses = [
        CandidateExpense(
            id=int(r.id),
            label=str(r.label),
            amount_paise=int(r.amount_paise),
            on=r.on,
            external_ref=r.external_ref,
        )
        for r in exp_rows
    ]

    lp_rows = (
        await session.execute(
            select(
                LoanPayment.id,
                Loan.name,
                LoanPayment.amount_paise,
                LoanPayment.on,
            )
            .join(Loan, Loan.id == LoanPayment.loan_id)
            .where(
                Loan.household_id == household_id,
                LoanPayment.on >= min_date,
                LoanPayment.on <= max_date,
            )
        )
    ).all()
    loan_payments = [
        CandidateLoanPayment(
            id=int(r.id),
            label=str(r.name),
            amount_paise=int(r.amount_paise),
            on=r.on,
        )
        for r in lp_rows
    ]

    rec_rows = (
        await session.execute(
            select(
                RecurringExpense.id,
                RecurringExpense.label,
                RecurringExpense.amount_paise,
                RecurringExpense.day_of_month,
                RecurringExpense.next_due_date,
                RecurringExpense.active,
            ).where(
                RecurringExpense.household_id == household_id,
                RecurringExpense.active.is_(True),
            )
        )
    ).all()
    recurring_expenses = [
        CandidateRecurringExpense(
            id=int(r.id),
            label=str(r.label),
            amount_paise=int(r.amount_paise),
            day_of_month=int(r.day_of_month),
            next_due_date=r.next_due_date,
            active=bool(r.active),
        )
        for r in rec_rows
    ]

    result: dict[int, list[PendingDuplicateMatchOut]] = {}
    for row in active_rows:
        matches = match_pending_item(
            pending_id=row.id,
            direction=row.direction,
            amount_paise=row.amount_paise,
            occurred_on=row.occurred_on,
            expenses=expenses,
            loan_payments=loan_payments,
            recurring_expenses=recurring_expenses,
        )
        if matches:
            result[row.id] = matches
    return result
