"""Upcoming obligations: a read-only household view of EMIs, premiums and maturities.

The endpoint is the live in-app source for the Dashboard "Needs attention" list. The scheduled
``send_reminders`` job reuses this logic to persist in-app notifications and optional email
digests (see ``services/reminders.py``). ``next_due_on`` on an active insurance policy is
authoritative; recording a premium advances it by the policy's frequency. For scheduled
loans, the remaining schedule items after instalments already counted as paid are
authoritative, and overdue unpaid items are included.
"""

from __future__ import annotations

from collections import defaultdict
from datetime import date

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from wealthtracker.domain.dates import add_months, today_in
from wealthtracker.domain.upcoming import (
    DEFAULT_UPCOMING_DAYS,
    MAX_UPCOMING_DAYS,
    days_until,
    horizon_end,
)
from wealthtracker.models import (
    CreditCard,
    CreditCardBill,
    Household,
    InsurancePolicy,
    Loan,
    LoanPayment,
    LoanScheduleItem,
)
from wealthtracker.schemas import UpcomingItemOut, UpcomingKind
from wealthtracker.services import loans as loans_service
from wealthtracker.services.errors import DomainError


async def _household_today(
    session: AsyncSession, household_id: int, today: date | None
) -> date:
    if today is not None:
        return today
    timezone_name = await session.scalar(
        select(Household.timezone).where(Household.id == household_id)
    )
    return today_in(timezone_name)


async def list_upcoming(
    session: AsyncSession,
    household_id: int,
    *,
    days: int = DEFAULT_UPCOMING_DAYS,
    today: date | None = None,
) -> list[UpcomingItemOut]:
    """Return household obligations due within ``days`` (inclusive), including overdue ones.

    Sorted by due date, kind and source id so repeated calls are deterministic.
    """
    if days < 1 or days > MAX_UPCOMING_DAYS:
        raise DomainError(f"days must be between 1 and {MAX_UPCOMING_DAYS}")
    as_of = await _household_today(session, household_id, today)
    cutoff = horizon_end(as_of, days)
    items: list[UpcomingItemOut] = []

    loans = list(
        (
            await session.execute(
                select(Loan)
                .where(Loan.household_id == household_id, Loan.status == "active")
                .order_by(Loan.id)
            )
        )
        .scalars()
        .all()
    )
    if loans:
        loan_by_id = {loan.id: loan for loan in loans}
        payments_by_loan: dict[int, list[LoanPayment]] = defaultdict(list)
        payments = (
            (
                await session.execute(
                    select(LoanPayment)
                    .where(LoanPayment.loan_id.in_(loan_by_id))
                    .order_by(LoanPayment.loan_id, LoanPayment.on, LoanPayment.id)
                )
            )
            .scalars()
            .all()
        )
        for payment in payments:
            payments_by_loan[payment.loan_id].append(payment)
        applied_counts = {
            loan_id: sum(1 for payment in rows if not payment.is_prepayment)
            for loan_id, rows in payments_by_loan.items()
        }

        schedule_rows = (
            (
                await session.execute(
                    select(LoanScheduleItem)
                    .join(Loan, Loan.id == LoanScheduleItem.loan_id)
                    .where(
                        Loan.household_id == household_id,
                        Loan.status == "active",
                        LoanScheduleItem.due_on.is_not(None),
                    )
                    .order_by(LoanScheduleItem.loan_id, LoanScheduleItem.number)
                )
            )
            .scalars()
            .all()
        )
        pending_last_due: dict[int, date] = {}
        for row in schedule_rows:
            loan = loan_by_id.get(row.loan_id)
            if loan is None or row.due_on is None:
                continue
            paid_before = int(loan.opening_paid_instalments or 0) + applied_counts.get(
                loan.id, 0
            )
            if int(row.number) <= paid_before:
                continue
            due = row.due_on
            pending_last_due[loan.id] = max(pending_last_due.get(loan.id, due), due)
            if due > cutoff:
                continue
            items.append(
                UpcomingItemOut(
                    kind=UpcomingKind.emi,
                    title=f"{loan.name}: EMI #{row.number}",
                    due_date=due,
                    days_until=days_until(due, as_of),
                    overdue=due < as_of,
                    amount_paise=int(row.emi_paise),
                    source_type="loan",
                    source_id=loan.id,
                    loan_id=loan.id,
                )
            )

        for loan in loans:
            maturity_on = loan.maturity_on
            if maturity_on is None and loan.type == "gold" and loan.start_on is not None:
                # Legacy/imported gold loans may have NULL maturity_on; use the same
                # default (pledge date + 11 months) that create_loan applies.
                maturity_on = add_months(loan.start_on, 11)
            elif maturity_on is None and loan.type != "gold":
                # For scheduled loans without an explicit maturity date, the final pending
                # instalment is the maturity (recasts after prepayment move it automatically).
                maturity_on = pending_last_due.get(loan.id)
            # Gold loans with both maturity_on and start_on missing have no derivable
            # closing date and are skipped.
            if maturity_on is None or maturity_on > cutoff:
                continue
            if loan.type == "gold":
                kind = UpcomingKind.gold_loan_maturity
                title = f"{loan.name} closes"
                amount_paise = loans_service.gold_loan_remaining_total(
                    loan, payments_by_loan.get(loan.id, []), as_of
                )
            else:
                kind = UpcomingKind.loan_maturity
                title = f"{loan.name} matures"
                amount_paise = int(loan.remaining_total_paise)
            items.append(
                UpcomingItemOut(
                    kind=kind,
                    title=title,
                    due_date=maturity_on,
                    days_until=days_until(maturity_on, as_of),
                    overdue=maturity_on < as_of,
                    amount_paise=amount_paise,
                    source_type="loan",
                    source_id=loan.id,
                    loan_id=loan.id,
                )
            )

    policies = (
        (
            await session.execute(
                select(InsurancePolicy)
                .where(
                    InsurancePolicy.household_id == household_id,
                    InsurancePolicy.status == "active",
                    InsurancePolicy.next_due_on.is_not(None),
                    InsurancePolicy.next_due_on <= cutoff,
                )
                .order_by(InsurancePolicy.next_due_on, InsurancePolicy.id)
            )
        )
        .scalars()
        .all()
    )
    for policy in policies:
        policy_due = policy.next_due_on
        if policy_due is None:
            continue
        items.append(
            UpcomingItemOut(
                kind=UpcomingKind.insurance_premium,
                title=policy.name,
                due_date=policy_due,
                days_until=days_until(policy_due, as_of),
                overdue=policy_due < as_of,
                amount_paise=int(policy.premium_paise),
                source_type="insurance_policy",
                source_id=policy.id,
                policy_id=policy.id,
            )
        )

    bills = (
        await session.execute(
            select(CreditCardBill, CreditCard)
            .join(CreditCard, CreditCard.id == CreditCardBill.credit_card_id)
            .where(
                CreditCardBill.household_id == household_id,
                CreditCard.household_id == household_id,
                CreditCard.status == "active",
                CreditCardBill.status.in_(("unpaid", "partial")),
                CreditCardBill.statement_amount_paise > 0,
                CreditCardBill.due_date <= cutoff,
            )
            .order_by(CreditCardBill.due_date, CreditCardBill.id)
        )
    ).all()
    for bill, card in bills:
        remaining_paise = max(0, int(bill.statement_amount_paise) - int(bill.paid_amount_paise))
        if remaining_paise <= 0:
            continue
        items.append(
            UpcomingItemOut(
                kind=UpcomingKind.credit_card_bill,
                title=f"{card.name}: Bill {bill.billing_month}",
                due_date=bill.due_date,
                days_until=days_until(bill.due_date, as_of),
                overdue=bill.due_date < as_of,
                amount_paise=remaining_paise,
                source_type="credit_card_bill",
                source_id=bill.id,
                credit_card_id=card.id,
            )
        )

    items.sort(key=lambda item: (item.due_date, item.kind.value, item.source_id, item.title))
    return items
