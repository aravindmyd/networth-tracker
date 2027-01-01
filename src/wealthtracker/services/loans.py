"""Loan service: create, pay, prepay, close.

Supports loans that are already running when they are added: ``opening_paid_instalments``
(or an automatic count from ``first_due_on`` up to today) skips the instalments that were
already paid, so outstanding principal, remaining total and the schedule reflect only what
is still owed. Original instalment numbers are preserved; prepayment recasts continue from
the next unpaid instalment number.
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, replace
from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import Any

from sqlalchemy import case, delete, func, select, tuple_
from sqlalchemy.ext.asyncio import AsyncSession

from wealthtracker.config import Settings
from wealthtracker.domain.amortization import (
    MAX_LOAN_TENURE_MONTHS,
    ScheduleLine,
    auto_payment_split,
    build_schedule,
    emi_amount,
    recast_reduce_tenure,
)
from wealthtracker.domain.dates import add_months, business_today, today_in
from wealthtracker.domain.formatting import format_inr
from wealthtracker.domain.gold_loan import gold_interest_paise
from wealthtracker.domain.money import paise
from wealthtracker.models import Household, Loan, LoanPayment, LoanScheduleItem
from wealthtracker.schemas import (
    CloseLoanRequest,
    LoanCreate,
    LoanOut,
    LoanUpdate,
    PaymentCreate,
    PaymentUpdate,
    PrepaymentCreate,
)
from wealthtracker.services import entity_documents as entity_documents_service
from wealthtracker.services.accounts import resolve_owner_name
from wealthtracker.services.audit import record_activity
from wealthtracker.services.errors import DomainError, NotFoundError


def _auto_paid_instalments(lines: list[ScheduleLine], on: date) -> int:
    """Count instalments whose due date is on or before ``on``."""
    return sum(1 for line in lines if line.due_date is not None and line.due_date <= on)


async def create_loan(
    session: AsyncSession,
    payload: LoanCreate,
    *,
    commit: bool = True,
    audit: bool = True,
    actor: str | None = None,
    source: str = "web",
) -> Loan:
    principal = payload.principal_paise
    rate = Decimal(payload.annual_rate_pct)
    if rate < 0:
        raise DomainError("annual_rate_pct cannot be negative")
    owner = await resolve_owner_name(session, payload.household_id, payload.owner)
    is_gold = payload.type.value == "gold"
    start_on = payload.start_on
    maturity_on = payload.maturity_on
    tenure = payload.tenure_months
    if tenure > MAX_LOAN_TENURE_MONTHS:
        raise DomainError(
            f"tenure_months must be at most {MAX_LOAN_TENURE_MONTHS}"
        )

    if is_gold:
        # Gold loans are bullet loans (no EMI schedule) with a pledge date, a closing date
        # (default 11 months from pledging) and an interest rate.
        start_on = start_on or business_today()
        if maturity_on is None:
            maturity_on = add_months(start_on, 11)
        if maturity_on <= start_on:
            raise DomainError("closing date must be after start date")
        tenure = 0
        emi = 0
        lines = []
        opening_paid = 0
        outstanding = principal
        accrued = gold_interest_paise(
            principal, rate, max((business_today() - start_on).days, 0)
        )
        remaining_total = principal + accrued
    elif start_on is not None and maturity_on is not None and maturity_on <= start_on:
        raise DomainError("closing date must be after start date")
    elif tenure > 0:
        emi = (
            payload.emi_paise
            if payload.emi_paise
            else int(emi_amount(paise(principal), rate, tenure))
        )
        full_schedule = build_schedule(
            paise(principal), rate, tenure, emi=paise(emi), first_due_date=payload.first_due_on
        )
        if payload.opening_paid_instalments is None:
            opening_paid = _auto_paid_instalments(full_schedule, business_today())
        else:
            opening_paid = payload.opening_paid_instalments
        if opening_paid < 0:
            raise DomainError("opening_paid_instalments cannot be negative")
        if opening_paid >= tenure:
            raise DomainError("all instalments are already paid; the loan would be closed")
        # Keep only what is still owed. Original instalment numbers are preserved.
        lines = full_schedule[opening_paid:]
        outstanding = int(full_schedule[opening_paid - 1].balance) if opening_paid > 0 else principal
        remaining_total = sum(int(line.emi) for line in lines)
    else:
        # Other bullet / interest-only loans: no schedule; track principal only.
        emi = 0
        lines = []
        opening_paid = 0
        outstanding = principal
        remaining_total = principal

    loan = Loan(
        household_id=payload.household_id,
        type=payload.type.value,
        name=payload.name,
        lender=payload.lender,
        owner=owner,
        principal_paise=principal,
        annual_rate_pct=rate,
        tenure_months=tenure,
        emi_paise=emi,
        base_tenure_months=tenure,
        base_emi_paise=emi,
        first_due_on=None if is_gold else payload.first_due_on,
        start_on=start_on,
        maturity_on=maturity_on,
        opening_paid_instalments=opening_paid,
        outstanding_principal_paise=outstanding,
        remaining_total_paise=remaining_total,
        status="active",
        collateral=payload.collateral,
    )
    session.add(loan)
    await session.flush()
    await _insert_schedule(session, loan.id, lines)
    if audit:
        await record_activity(
            session,
            household_id=payload.household_id,
            action="loan.created",
            summary=(
                f"{loan.name} created"
                if opening_paid == 0
                else f"{loan.name} created with {opening_paid} of {tenure} EMIs already paid"
            ),
            entity_type="loan",
            entity_id=loan.id,
            actor=actor,
            source=source,
        )
    if commit:
        await session.commit()
    else:
        await session.flush()
    return loan


async def _insert_schedule(session: AsyncSession, loan_id: int, lines: list[ScheduleLine]) -> None:
    for line in lines:
        session.add(
            LoanScheduleItem(
                loan_id=loan_id,
                number=line.number,
                due_on=line.due_date,
                emi_paise=int(line.emi),
                principal_paise=int(line.principal),
                interest_paise=int(line.interest),
                balance_paise=int(line.balance),
            )
        )


def _renumber(lines: list[ScheduleLine], start: int) -> list[ScheduleLine]:
    return [replace(line, number=start + index) for index, line in enumerate(lines)]


async def _replace_schedule(
    session: AsyncSession,
    loan: Loan,
    balance: int,
    emi: int,
    *,
    number_start: int,
    first_due_date: date | None,
) -> list[ScheduleLine]:
    await session.execute(delete(LoanScheduleItem).where(LoanScheduleItem.loan_id == loan.id))
    if balance <= 0:
        return []
    lines = recast_reduce_tenure(
        paise(balance), loan.annual_rate_pct, paise(emi), first_due_date=first_due_date
    )
    lines = _renumber(lines, number_start)
    await _insert_schedule(session, loan.id, lines)
    return lines


async def _applied_instalment_count(session: AsyncSession, loan_id: int) -> int:
    """Instalment payments recorded in the app (prepayments do not advance the schedule)."""
    return int(
        (
            await session.scalar(
                select(func.count())
                .select_from(LoanPayment)
                .where(LoanPayment.loan_id == loan_id, LoanPayment.is_prepayment.is_(False))
            )
        )
        or 0
    )


async def _next_due_date(session: AsyncSession, loan_id: int, number: int) -> date | None:
    return await session.scalar(
        select(LoanScheduleItem.due_on).where(
            LoanScheduleItem.loan_id == loan_id, LoanScheduleItem.number == number
        )
    )


async def _lock_loan(
    session: AsyncSession, loan_id: int, household_id: int
) -> Loan | None:
    """Fetch a household-scoped loan with a row lock for serialising mutations."""
    return await session.scalar(
        select(Loan)
        .where(Loan.id == loan_id, Loan.household_id == household_id)
        .with_for_update()
    )


async def _loan_payments(session: AsyncSession, loan_id: int) -> list[LoanPayment]:
    return list(
        (
            await session.execute(
                select(LoanPayment)
                .where(LoanPayment.loan_id == loan_id)
                .order_by(LoanPayment.on, LoanPayment.id)
            )
        )
        .scalars()
        .all()
    )


async def _validate_payment_date(
    session: AsyncSession, loan: Loan, on_date: date
) -> None:
    """Reject future payment dates and dates earlier than the latest recorded payment."""
    if on_date > business_today():
        raise DomainError("payment date cannot be in the future")
    last_payment_on = await session.scalar(
        select(func.max(LoanPayment.on)).where(LoanPayment.loan_id == loan.id)
    )
    if last_payment_on is not None and on_date < last_payment_on:
        raise DomainError(
            "payment date cannot be before the last payment date "
            f"({last_payment_on.isoformat()})"
        )


def _validate_payment_text(mode: str | None, note: str | None) -> None:
    if mode is not None and len(mode) > 40:
        raise DomainError("mode must be at most 40 characters")
    if note is not None and len(note) > 500:
        raise DomainError("note must be at most 500 characters")


def _gold_principal_and_interest(
    loan: Loan, payments: list[LoanPayment], as_of: date
) -> tuple[int, int]:
    """Replay gold-loan payments and accrue simple interest through ``as_of``.

    Returns ``(outstanding_principal_paise, unpaid_interest_paise)``. Each payment clears the
    interest accrued since the previous payment date first; only the excess reduces principal.
    """
    principal = int(loan.principal_paise)
    interest_due = 0
    last_date = loan.start_on or business_today()
    for payment in sorted(payments, key=lambda item: (item.on, item.id or 0)):
        if payment.on > as_of:
            break
        days = (payment.on - last_date).days
        if days > 0:
            interest_due += gold_interest_paise(principal, loan.annual_rate_pct, days)
        # Stored allocations are authoritative for replay; cap interest paid at what is due.
        interest_due -= min(int(payment.interest_paise), interest_due)
        principal = max(principal - int(payment.principal_paise), 0)
        last_date = payment.on
    if as_of > last_date:
        interest_due += gold_interest_paise(
            principal, loan.annual_rate_pct, (as_of - last_date).days
        )
    return principal, interest_due


def gold_loan_remaining_total(loan: Loan, payments: list[LoanPayment], as_of: date) -> int:
    """Principal plus unpaid interest accrued to ``as_of`` for an active gold loan."""
    principal, interest_due = _gold_principal_and_interest(loan, payments, as_of)
    return principal + interest_due


async def household_today(session: AsyncSession, household_id: int) -> date:
    """Current calendar date in the household's timezone (default Asia/Kolkata)."""
    timezone_name = await session.scalar(
        select(Household.timezone).where(Household.id == household_id)
    )
    return today_in(timezone_name)


async def loan_balances(
    session: AsyncSession, loan: Loan, as_of: date | None = None
) -> tuple[int, int]:
    """Return ``(outstanding_principal_paise, remaining_total_paise)`` for presentation.

    For active gold loans the remaining total includes interest accrued through ``as_of``
    (default: today in the loan household's timezone, matching upcoming obligations). This
    is a read-only calculation and never mutates the ORM object.
    """
    if loan.type != "gold" or loan.status != "active":
        return int(loan.outstanding_principal_paise), int(loan.remaining_total_paise)
    effective_as_of = as_of or await household_today(session, loan.household_id)
    payments = await _loan_payments(session, loan.id)
    principal, interest_due = _gold_principal_and_interest(
        loan, payments, effective_as_of
    )
    return principal, principal + interest_due


def _gold_next_due_date(loan: Loan) -> date | None:
    """Closing/maturity date for an active gold loan (default pledge date + 11 months)."""
    if loan.maturity_on is not None:
        return loan.maturity_on
    if loan.start_on is not None:
        return add_months(loan.start_on, 11)
    return None


async def next_due_dates(
    session: AsyncSession,
    loans: list[Loan],
    *,
    applied_counts: dict[int, int] | None = None,
) -> dict[int, date | None]:
    """Batch-compute ``next_due_on`` for each loan without mutating ORM objects.

    - Closed / non-active loans: ``None``.
    - Active gold loans: ``maturity_on`` (or ``start_on + 11 months`` when missing).
    - Active instalment loans (``tenure_months > 0``): ``due_on`` of the next unpaid
      scheduled instalment (``opening_paid_instalments + applied_count + 1``).
    - Active bullet / non-schedule loans: ``maturity_on``.
    """
    result: dict[int, date | None] = {}
    if not loans:
        return result

    scheduled_loans: list[Loan] = []
    for loan in loans:
        if loan.status != "active":
            result[loan.id] = None
        elif loan.type == "gold":
            result[loan.id] = _gold_next_due_date(loan)
        elif int(loan.tenure_months or 0) > 0:
            scheduled_loans.append(loan)
        else:
            result[loan.id] = loan.maturity_on

    if not scheduled_loans:
        return result

    counts = applied_counts
    if counts is None:
        sched_ids = [loan.id for loan in scheduled_loans]
        count_rows = (
            await session.execute(
                select(LoanPayment.loan_id, func.count())
                .where(
                    LoanPayment.loan_id.in_(sched_ids),
                    LoanPayment.is_prepayment.is_(False),
                )
                .group_by(LoanPayment.loan_id)
            )
        ).all()
        counts = {int(loan_id): int(count) for loan_id, count in count_rows}

    next_pairs = [
        (loan.id, int(loan.opening_paid_instalments or 0) + counts.get(loan.id, 0) + 1)
        for loan in scheduled_loans
    ]
    due_rows = (
        await session.execute(
            select(LoanScheduleItem.loan_id, LoanScheduleItem.due_on).where(
                tuple_(LoanScheduleItem.loan_id, LoanScheduleItem.number).in_(next_pairs)
            )
        )
    ).all()
    due_by_loan = {int(loan_id): due_on for loan_id, due_on in due_rows}
    for loan in scheduled_loans:
        result[loan.id] = due_by_loan.get(loan.id)
    return result


async def present_loans(
    session: AsyncSession, loans: list[Loan], as_of: date | None = None
) -> list[LoanOut]:
    """Batch-serialize loans with live gold accrual, last-payment and next-due dates.

    ``as_of`` defaults to today in each loan household's timezone for active gold loans.
    Never mutates ORM rows.
    """
    if not loans:
        return []

    loan_ids = [loan.id for loan in loans]
    stats_rows = (
        await session.execute(
            select(
                LoanPayment.loan_id,
                func.max(LoanPayment.on),
                func.coalesce(
                    func.sum(case((LoanPayment.is_prepayment.is_(False), 1), else_=0)), 0
                ),
                func.coalesce(
                    func.sum(
                        case(
                            (
                                LoanPayment.is_prepayment.is_(True)
                                & LoanPayment.recast_snapshot.is_(None),
                                1,
                            ),
                            else_=0,
                        )
                    ),
                    0,
                ),
            )
            .where(LoanPayment.loan_id.in_(loan_ids))
            .group_by(LoanPayment.loan_id)
        )
    ).all()
    last_payment_by_loan: dict[int, date | None] = {}
    applied_counts: dict[int, int] = {}
    legacy_prepayment_by_loan: dict[int, bool] = {}
    for loan_id, last_on, applied_count, legacy_count in stats_rows:
        lid = int(loan_id)
        last_payment_by_loan[lid] = last_on
        applied_counts[lid] = int(applied_count or 0)
        legacy_prepayment_by_loan[lid] = bool(legacy_count)

    due_by_loan = await next_due_dates(session, loans, applied_counts=applied_counts)

    active_gold = [loan for loan in loans if loan.type == "gold" and loan.status == "active"]
    gold_payments_by_loan: dict[int, list[LoanPayment]] = defaultdict(list)
    today_by_household: dict[int, date] = {}
    if active_gold:
        gold_ids = [loan.id for loan in active_gold]
        gold_payments = (
            (
                await session.execute(
                    select(LoanPayment)
                    .where(LoanPayment.loan_id.in_(gold_ids))
                    .order_by(LoanPayment.loan_id, LoanPayment.on, LoanPayment.id)
                )
            )
            .scalars()
            .all()
        )
        for payment in gold_payments:
            gold_payments_by_loan[payment.loan_id].append(payment)
        if as_of is None:
            for hid in {loan.household_id for loan in active_gold}:
                today_by_household[hid] = await household_today(session, hid)

    presented: list[LoanOut] = []
    for loan in loans:
        out = LoanOut.model_validate(loan)
        updates: dict[str, Any] = {
            "last_payment_on": last_payment_by_loan.get(loan.id),
            "next_due_on": due_by_loan.get(loan.id),
        }
        if loan.type != "gold":
            updates["has_legacy_prepayment"] = legacy_prepayment_by_loan.get(loan.id, False)
        if loan.type == "gold" and loan.status == "active":
            effective_as_of = as_of or today_by_household[loan.household_id]
            principal, interest_due = _gold_principal_and_interest(
                loan, gold_payments_by_loan.get(loan.id, []), effective_as_of
            )
            updates["outstanding_principal_paise"] = principal
            updates["remaining_total_paise"] = principal + interest_due
        presented.append(out.model_copy(update=updates))
    return presented


async def present_loan(
    session: AsyncSession, loan: Loan, as_of: date | None = None
) -> LoanOut:
    """Serialize a loan with live gold accrual, last-payment and next-due dates."""
    return (await present_loans(session, [loan], as_of))[0]


async def refresh_loan_remaining(
    session: AsyncSession, loan: Loan, as_of: date | None = None
) -> None:
    """Persist accrued interest on an active gold loan after a write (payment/term edit)."""
    if loan.type != "gold" or loan.status != "active":
        return
    principal, remaining = await loan_balances(session, loan, as_of)
    loan.outstanding_principal_paise = principal
    loan.remaining_total_paise = remaining


async def _record_gold_payment(
    session: AsyncSession,
    loan: Loan,
    payload: PaymentCreate,
    *,
    is_prepayment: bool = False,
    commit: bool = True,
    audit: bool = True,
    actor: str | None = None,
    source: str = "web",
) -> LoanPayment:
    """Record a gold-loan payment: accrued interest first, then principal."""
    if payload.amount_paise <= 0:
        raise DomainError("amount must be positive")
    on_date = payload.on or business_today()
    if on_date > business_today():
        raise DomainError("payment date cannot be in the future")
    payments = await _loan_payments(session, loan.id)
    first_date = loan.start_on or business_today()
    last_event = max([first_date, *(payment.on for payment in payments)])
    if on_date < last_event:
        raise DomainError(
            f"payment date cannot be before the last payment date ({last_event.isoformat()})"
        )

    principal_before, interest_due = _gold_principal_and_interest(loan, payments, on_date)
    total_due = principal_before + interest_due
    if payload.amount_paise > total_due:
        raise DomainError(
            f"payment cannot exceed total outstanding of {format_inr(paise(total_due))}"
        )

    interest_part = min(payload.amount_paise, interest_due)
    principal_part = payload.amount_paise - interest_part
    principal_after = principal_before - principal_part
    interest_after = interest_due - interest_part

    payment = LoanPayment(
        loan_id=loan.id,
        on=on_date,
        amount_paise=payload.amount_paise,
        principal_paise=principal_part,
        interest_paise=interest_part,
        fees_paise=payload.fees_paise,
        mode=payload.mode,
        note=payload.note,
        is_prepayment=is_prepayment,
        split_explicit=False,
    )
    loan.outstanding_principal_paise = principal_after
    loan.remaining_total_paise = principal_after + interest_after
    session.add(payment)
    label = "Prepayment" if is_prepayment else "Payment"
    if audit:
        await record_activity(
            session,
            household_id=loan.household_id,
            action="loan.prepayment" if is_prepayment else "loan.payment",
            summary=(
                f"{label} of {format_inr(paise(payload.amount_paise))} on {loan.name} "
                f"({format_inr(paise(interest_part))} interest, "
                f"{format_inr(paise(principal_part))} principal)"
            ),
            entity_type="loan",
            entity_id=loan.id,
            actor=actor,
            source=source,
        )
    if commit:
        await session.commit()
    else:
        await session.flush()
    return payment


async def record_payment(
    session: AsyncSession,
    loan_id: int,
    payload: PaymentCreate,
    *,
    household_id: int,
    explicit_split: bool | None = None,
    commit: bool = True,
    audit: bool = True,
    actor: str | None = None,
    source: str = "web",
) -> LoanPayment:
    loan = await _lock_loan(session, loan_id, household_id)
    if loan is None:
        raise NotFoundError("loan not found")
    if loan.status != "active":
        raise DomainError("loan is closed")
    if payload.amount_paise <= 0:
        raise DomainError("amount must be positive")
    _validate_payment_text(payload.mode, payload.note)
    if loan.type == "gold":
        return await _record_gold_payment(
            session, loan, payload, commit=commit, audit=audit, actor=actor, source=source
        )
    if (payload.principal_paise is None) != (payload.interest_paise is None):
        raise DomainError("principal_paise and interest_paise must be provided together")

    on_date = payload.on or business_today()
    await _validate_payment_date(session, loan, on_date)
    paid_before = int(loan.opening_paid_instalments) + await _applied_instalment_count(session, loan_id)
    next_number = paid_before + 1

    split_is_explicit = False
    if payload.principal_paise is not None and payload.interest_paise is not None:
        principal_part = int(payload.principal_paise)
        interest_part = int(payload.interest_paise)
        if principal_part < 0 or interest_part < 0:
            raise DomainError("principal_paise and interest_paise cannot be negative")
        if principal_part + interest_part != payload.amount_paise:
            raise DomainError("principal_paise + interest_paise must equal amount_paise")
        split_is_explicit = True if explicit_split is None else explicit_split
        if split_is_explicit and principal_part > int(loan.outstanding_principal_paise):
            raise DomainError("principal_paise cannot exceed outstanding principal")
    else:
        item = await session.scalar(
            select(LoanScheduleItem).where(
                LoanScheduleItem.loan_id == loan_id, LoanScheduleItem.number == next_number
            )
        )
        if item is not None:
            scheduled_emi = int(item.emi_paise)
            scheduled_principal = int(item.principal_paise)
            scheduled_interest = int(item.interest_paise)
            if payload.amount_paise == scheduled_emi:
                principal_part = scheduled_principal
                interest_part = scheduled_interest
            elif payload.amount_paise < scheduled_emi:
                # Partial payment: split the amount received in the same proportion as the
                # scheduled instalment so principal + interest always equals the payment.
                principal_part = (
                    round(scheduled_principal * payload.amount_paise / scheduled_emi)
                    if scheduled_emi > 0
                    else 0
                )
                interest_part = payload.amount_paise - principal_part
            else:
                # Extra amount paid with the instalment goes entirely to principal.
                interest_part = scheduled_interest
                principal_part = payload.amount_paise - interest_part
        else:
            principal_part = min(payload.amount_paise, int(loan.outstanding_principal_paise))
            interest_part = payload.amount_paise - principal_part

    payment = LoanPayment(
        loan_id=loan.id,
        on=on_date,
        amount_paise=payload.amount_paise,
        principal_paise=principal_part,
        interest_paise=interest_part,
        fees_paise=payload.fees_paise,
        mode=payload.mode,
        note=payload.note,
        split_explicit=split_is_explicit,
    )
    loan.outstanding_principal_paise = max(int(loan.outstanding_principal_paise) - principal_part, 0)
    loan.remaining_total_paise = max(int(loan.remaining_total_paise) - payload.amount_paise, 0)
    session.add(payment)
    if audit:
        await record_activity(
            session,
            household_id=loan.household_id,
            action="loan.payment",
            summary=f"Payment of {format_inr(paise(payload.amount_paise))} on {loan.name}",
            entity_type="loan",
            entity_id=loan.id,
            actor=actor,
            source=source,
        )
    if commit:
        await session.commit()
    else:
        await session.flush()
    return payment


async def mark_next_emi_paid(
    session: AsyncSession,
    loan_id: int,
    on: date | None = None,
    *,
    household_id: int,
) -> LoanPayment:
    """Record the next unpaid scheduled EMI with its scheduled principal/interest split."""
    loan = await _lock_loan(session, loan_id, household_id)
    if loan is None:
        raise NotFoundError("loan not found")
    if loan.status != "active":
        raise DomainError("loan is closed")
    if loan.tenure_months <= 0:
        raise DomainError("this loan has no EMI schedule; record a payment instead")
    paid_before = int(loan.opening_paid_instalments) + await _applied_instalment_count(session, loan_id)
    next_number = paid_before + 1
    item = await session.scalar(
        select(LoanScheduleItem).where(
            LoanScheduleItem.loan_id == loan_id, LoanScheduleItem.number == next_number
        )
    )
    if item is None:
        raise DomainError("no pending EMI to mark paid")
    return await record_payment(
        session,
        loan_id,
        PaymentCreate(
            amount_paise=int(item.emi_paise),
            on=on,
            principal_paise=int(item.principal_paise),
            interest_paise=int(item.interest_paise),
        ),
        household_id=household_id,
        explicit_split=False,
    )


async def _restore_regular_balances(
    session: AsyncSession, loan: Loan, removed_payment_id: int
) -> None:
    """Recompute stored regular-loan balances after removing the latest payment.

    Regular payments do not change the schedule. Recompute from the current schedule
    baseline (original terms after opening paid instalments, or the latest prepayment
    recast) minus the regular payments that remain after that baseline.
    """
    payments = await _loan_payments(session, loan.id)
    remaining = [payment for payment in payments if payment.id != removed_payment_id]
    schedule = list(
        (
            await session.execute(
                select(LoanScheduleItem)
                .where(LoanScheduleItem.loan_id == loan.id)
                .order_by(LoanScheduleItem.number)
            )
        )
        .scalars()
        .all()
    )
    last_prepayment_id = max(
        (int(payment.id) for payment in payments if payment.is_prepayment), default=None
    )

    if schedule:
        first = schedule[0]
        base_outstanding = int(first.balance_paise) + int(first.principal_paise)
        base_remaining = sum(int(line.emi_paise) for line in schedule)
        applied = [
            payment
            for payment in remaining
            if not payment.is_prepayment
            and (last_prepayment_id is None or int(payment.id) > last_prepayment_id)
        ]
        loan.outstanding_principal_paise = max(
            base_outstanding - sum(int(payment.principal_paise) for payment in applied), 0
        )
        loan.remaining_total_paise = max(
            base_remaining - sum(int(payment.amount_paise) for payment in applied), 0
        )
        return

    # Bullet loans have no schedule; without prepayments their starting balance is the
    # principal. A prepayment-drawn-down bullet loan has no recoverable baseline.
    if any(payment.is_prepayment for payment in payments):
        raise DomainError(
            "this payment cannot be reversed because the loan has no schedule baseline"
        )
    applied = [payment for payment in remaining if not payment.is_prepayment]
    base = int(loan.principal_paise)
    loan.outstanding_principal_paise = max(
        base - sum(int(payment.principal_paise) for payment in applied), 0
    )
    loan.remaining_total_paise = max(
        base - sum(int(payment.amount_paise) for payment in applied), 0
    )


async def _schedule_lines(session: AsyncSession, loan_id: int) -> list[ScheduleLine]:
    items = list(
        (
            await session.execute(
                select(LoanScheduleItem)
                .where(LoanScheduleItem.loan_id == loan_id)
                .order_by(LoanScheduleItem.number)
            )
        )
        .scalars()
        .all()
    )
    return [
        ScheduleLine(
            number=int(item.number),
            emi=paise(int(item.emi_paise)),
            principal=paise(int(item.principal_paise)),
            interest=paise(int(item.interest_paise)),
            balance=paise(int(item.balance_paise)),
            due_date=item.due_on,
        )
        for item in items
    ]


def _snapshot_state(
    emi_paise: int,
    tenure_months: int,
    outstanding_principal_paise: int,
    remaining_total_paise: int,
    lines: list[ScheduleLine],
) -> dict[str, Any]:
    return {
        "version": 1,
        "emi_paise": int(emi_paise),
        "tenure_months": int(tenure_months),
        "outstanding_principal_paise": int(outstanding_principal_paise),
        "remaining_total_paise": int(remaining_total_paise),
        "schedule": [
            {
                "number": int(line.number),
                "due_on": line.due_date.isoformat() if line.due_date else None,
                "emi_paise": int(line.emi),
                "principal_paise": int(line.principal),
                "interest_paise": int(line.interest),
                "balance_paise": int(line.balance),
            }
            for line in lines
        ],
    }


def _make_recast_snapshot(loan: Loan, lines: list[ScheduleLine]) -> dict[str, Any]:
    return _snapshot_state(
        int(loan.emi_paise),
        int(loan.tenure_months),
        int(loan.outstanding_principal_paise),
        int(loan.remaining_total_paise),
        lines,
    )


@dataclass
class _PaymentEvent:
    payment: LoanPayment
    on: date
    amount_paise: int
    is_prepayment: bool
    mode: str | None
    split_explicit: bool
    principal_override: int | None = None
    interest_override: int | None = None


@dataclass
class _RegularPlan:
    schedule: list[ScheduleLine]
    emi_paise: int
    tenure_months: int
    outstanding_principal_paise: int
    remaining_total_paise: int
    allocations: list[tuple[LoanPayment, int, int, bool]]
    snapshots: list[tuple[LoanPayment, dict[str, Any]]]


@dataclass
class _GoldPlan:
    allocations: list[tuple[LoanPayment, int, int]]
    outstanding_principal_paise: int


def _payment_events(
    payments: list[LoanPayment], overrides: dict[int, dict[str, Any]] | None = None
) -> list[_PaymentEvent]:
    overrides = overrides or {}
    events: list[_PaymentEvent] = []
    for payment in payments:
        values = overrides.get(int(payment.id or 0), {})
        events.append(
            _PaymentEvent(
                payment=payment,
                on=values.get("on", payment.on),
                amount_paise=int(values.get("amount_paise", int(payment.amount_paise))),
                is_prepayment=bool(payment.is_prepayment),
                mode=values.get("mode", payment.mode),
                split_explicit=bool(
                    values.get("split_explicit", getattr(payment, "split_explicit", False))
                ),
                principal_override=values.get("principal_paise"),
                interest_override=values.get("interest_paise"),
            )
        )
    events.sort(key=lambda event: (event.on, int(event.payment.id or 0)))
    return events


def _base_regular_state(
    loan: Loan, *, has_schedule: bool = False
) -> tuple[int, int, int, int, list[ScheduleLine]]:
    """Rebuild the pre-history baseline from original base terms.

    Base terms are set at creation and refreshed by term edits while no payments exist.
    If a corrupted/legacy row lacks base tenure but still has schedule rows, fall back to
    the current loan tenure/EMI rather than treating the loan as a bullet loan.
    """
    principal = int(loan.principal_paise)
    base_tenure = max(int(loan.base_tenure_months or 0), 0)
    if base_tenure <= 0 and has_schedule and loan.type != "gold":
        base_tenure = max(int(loan.tenure_months or 0), 0)
    if base_tenure > 0:
        base_emi = int(loan.base_emi_paise or 0)
        if base_emi <= 0:
            base_emi = int(loan.emi_paise or 0)
        if base_emi <= 0:
            base_emi = int(emi_amount(paise(principal), loan.annual_rate_pct, base_tenure))
        full_schedule = build_schedule(
            paise(principal),
            loan.annual_rate_pct,
            base_tenure,
            emi=paise(base_emi),
            first_due_date=loan.first_due_on,
        )
        opening = min(max(int(loan.opening_paid_instalments or 0), 0), base_tenure)
        lines = list(full_schedule[opening:])
        outstanding = int(lines[0].balance) + int(lines[0].principal) if lines else 0
        remaining = sum(int(line.emi) for line in lines)
        return base_emi, base_tenure, outstanding, remaining, lines
    return 0, 0, principal, principal, []


def _plan_regular_replay(
    loan: Loan,
    payments: list[LoanPayment],
    overrides: dict[int, dict[str, Any]] | None = None,
    *,
    has_schedule: bool = False,
) -> _RegularPlan:
    """Deterministically replay regular-loan history from its original baseline.

    Explicit principal/interest splits are retained when they remain valid against the
    replayed outstanding principal; auto-derived splits are regenerated for each replay.
    """
    emi, tenure, outstanding, remaining, schedule = _base_regular_state(
        loan, has_schedule=has_schedule
    )
    allocations: list[tuple[LoanPayment, int, int, bool]] = []
    snapshots: list[tuple[LoanPayment, dict[str, Any]]] = []
    regular_count = 0
    today = business_today()

    for event in _payment_events(payments, overrides):
        if event.on > today:
            raise DomainError("payment date cannot be in the future")
        if event.amount_paise <= 0:
            raise DomainError("amount must be positive")
        amount = event.amount_paise
        if event.is_prepayment:
            if event.mode not in {"reduce_tenure", "reduce_emi"}:
                raise DomainError("prepayment mode must be reduce_tenure or reduce_emi")
            snapshots.append(
                (
                    event.payment,
                    _snapshot_state(emi, tenure, outstanding, remaining, schedule),
                )
            )
            if amount > outstanding:
                raise DomainError(
                    "prepayment cannot exceed outstanding principal at that payment date"
                )
            new_balance = outstanding - amount
            paid_before = int(loan.opening_paid_instalments or 0) + regular_count
            next_number = paid_before + 1
            if tenure > 0:
                if new_balance <= 0:
                    schedule = []
                    remaining = 0
                else:
                    next_due = next(
                        (line.due_date for line in schedule if line.number == next_number),
                        None,
                    )
                    if event.mode == "reduce_emi":
                        months_left = tenure - paid_before
                        if months_left <= 0:
                            raise DomainError("no remaining instalments to recast")
                        emi = int(
                            emi_amount(paise(new_balance), loan.annual_rate_pct, months_left)
                        )
                        lines = recast_reduce_tenure(
                            paise(new_balance),
                            loan.annual_rate_pct,
                            paise(emi),
                            first_due_date=next_due,
                        )
                    else:
                        lines = recast_reduce_tenure(
                            paise(new_balance),
                            loan.annual_rate_pct,
                            paise(emi),
                            first_due_date=next_due,
                        )
                    schedule = _renumber(lines, next_number)
                    tenure = paid_before + len(schedule)
                    remaining = sum(int(line.emi) for line in schedule)
                outstanding = new_balance
            else:
                remaining = max(remaining - amount, 0)
                outstanding = new_balance
            allocations.append((event.payment, amount, 0, False))
            continue

        paid_before = int(loan.opening_paid_instalments or 0) + regular_count
        next_number = paid_before + 1
        explicit = False
        if event.principal_override is not None or event.interest_override is not None:
            if event.principal_override is None or event.interest_override is None:
                raise DomainError("principal_paise and interest_paise must be provided together")
            principal_part = int(event.principal_override)
            interest_part = int(event.interest_override)
            if principal_part < 0 or interest_part < 0:
                raise DomainError("principal_paise and interest_paise cannot be negative")
            if principal_part + interest_part != amount:
                raise DomainError("principal_paise + interest_paise must equal amount_paise")
            if principal_part > outstanding:
                raise DomainError(
                    "explicit principal_paise on payment dated "
                    f"{event.on.isoformat()} exceeds outstanding principal at that date"
                )
            explicit = True
        elif event.split_explicit:
            principal_part = int(event.payment.principal_paise)
            interest_part = int(event.payment.interest_paise)
            if principal_part < 0 or interest_part < 0:
                raise DomainError(
                    "explicit split on payment dated "
                    f"{event.on.isoformat()} cannot be negative"
                )
            if principal_part + interest_part != amount:
                raise DomainError(
                    "explicit split on payment dated "
                    f"{event.on.isoformat()} must have principal_paise + interest_paise "
                    "equal to amount_paise"
                )
            if principal_part > outstanding:
                raise DomainError(
                    "explicit principal_paise on payment dated "
                    f"{event.on.isoformat()} exceeds outstanding principal at that date"
                )
            explicit = True
        else:
            item = next((line for line in schedule if line.number == next_number), None)
            if item is not None:
                principal_part, interest_part = auto_payment_split(
                    amount,
                    scheduled_emi=int(item.emi),
                    scheduled_principal=int(item.principal),
                    scheduled_interest=int(item.interest),
                )
            else:
                principal_part, interest_part = auto_payment_split(
                    amount, outstanding_principal=outstanding
                )
        outstanding = max(outstanding - principal_part, 0)
        remaining = max(remaining - amount, 0)
        allocations.append((event.payment, principal_part, interest_part, explicit))
        regular_count += 1

    return _RegularPlan(
        schedule=schedule,
        emi_paise=emi,
        tenure_months=tenure,
        outstanding_principal_paise=outstanding,
        remaining_total_paise=remaining,
        allocations=allocations,
        snapshots=snapshots,
    )


def _plan_gold_replay(
    loan: Loan,
    payments: list[LoanPayment],
    overrides: dict[int, dict[str, Any]] | None = None,
) -> _GoldPlan:
    """Replay gold-loan payments from the pledge date, recalculating interest splits."""
    principal = int(loan.principal_paise)
    last_date = loan.start_on or business_today()
    interest_due = 0
    allocations: list[tuple[LoanPayment, int, int]] = []
    today = business_today()

    for event in _payment_events(payments, overrides):
        if event.on > today:
            raise DomainError("payment date cannot be in the future")
        if event.on < last_date:
            label = "start date" if not allocations else "last payment date"
            raise DomainError(
                f"payment date cannot be before the {label} ({last_date.isoformat()})"
            )
        if event.amount_paise <= 0:
            raise DomainError("amount must be positive")
        days = (event.on - last_date).days
        if days > 0:
            interest_due += gold_interest_paise(principal, loan.annual_rate_pct, days)
        total_due = principal + interest_due
        if event.amount_paise > total_due:
            raise DomainError(
                "payment cannot exceed total outstanding of "
                f"{format_inr(paise(total_due))} on {event.on.isoformat()}"
            )
        interest_part = min(event.amount_paise, interest_due)
        principal_part = event.amount_paise - interest_part
        principal -= principal_part
        interest_due -= interest_part
        last_date = event.on
        allocations.append((event.payment, principal_part, interest_part))
    return _GoldPlan(
        allocations=allocations,
        outstanding_principal_paise=principal,
    )


async def _apply_regular_plan(
    session: AsyncSession, loan: Loan, plan: _RegularPlan
) -> None:
    await session.execute(delete(LoanScheduleItem).where(LoanScheduleItem.loan_id == loan.id))
    await _insert_schedule(session, loan.id, plan.schedule)
    loan.emi_paise = plan.emi_paise
    loan.tenure_months = plan.tenure_months
    loan.outstanding_principal_paise = plan.outstanding_principal_paise
    loan.remaining_total_paise = plan.remaining_total_paise
    for payment, principal_part, interest_part, split_explicit in plan.allocations:
        payment.principal_paise = principal_part
        payment.interest_paise = interest_part
        payment.split_explicit = split_explicit
    for payment, snapshot in plan.snapshots:
        if payment.recast_snapshot != snapshot:
            payment.recast_snapshot = snapshot
    await session.flush()


def _apply_gold_plan(plan: _GoldPlan) -> None:
    for payment, principal_part, interest_part in plan.allocations:
        payment.principal_paise = principal_part
        payment.interest_paise = interest_part
        payment.split_explicit = False


def _has_legacy_prepayment(loan: Loan, payments: list[LoanPayment]) -> bool:
    return loan.type != "gold" and any(
        payment.is_prepayment and not payment.recast_snapshot for payment in payments
    )


async def remove_loan_payment(
    session: AsyncSession,
    loan_id: int,
    payment_id: int,
    household_id: int,
    *,
    prepayment_only: bool = False,
    audit: bool = True,
    actor: str | None = None,
    source: str = "web",
) -> Loan:
    """Remove any recorded payment on an active loan and replay remaining history.

    Regular-loan edits/removals replay from the original pre-recast terms so downstream
    recasts, schedules and balances stay consistent. Legacy prepayments without a stored
    recast snapshot cannot be reversed; only latest regular-payment removal keeps the old
    baseline fallback. Gold-loan payments replay accrued interest from the pledge date.
    """
    loan = await _lock_loan(session, loan_id, household_id)
    if loan is None or loan.household_id != household_id:
        raise NotFoundError("loan not found")
    payment = await session.get(LoanPayment, payment_id)
    if payment is None or payment.loan_id != loan.id:
        raise NotFoundError("payment not found")
    if prepayment_only and not payment.is_prepayment:
        raise DomainError("payment is not a prepayment")
    if loan.status != "active":
        raise DomainError("payments on a closed loan cannot be removed")

    payments = await _loan_payments(session, loan.id)
    remaining = [entry for entry in payments if entry.id != payment.id]
    amount_paise = int(payment.amount_paise)
    payment_on = payment.on
    was_prepayment = bool(payment.is_prepayment)

    if loan.type == "gold":
        gold_plan = _plan_gold_replay(loan, remaining)
        await session.delete(payment)
        _apply_gold_plan(gold_plan)
        await session.flush()
        await refresh_loan_remaining(session, loan)
    else:
        legacy = _has_legacy_prepayment(loan, payments)
        if legacy:
            if was_prepayment:
                raise DomainError(
                    "prepayment cannot be reversed because it was recorded before "
                    "recast snapshots were stored"
                )
            latest_payment_id = max(int(entry.id) for entry in payments)
            if latest_payment_id != int(payment.id):
                raise DomainError(
                    "only the latest payment can be removed on a loan with a legacy "
                    "prepayment that has no recast snapshot"
                )
            await _restore_regular_balances(session, loan, int(payment.id))
            await session.delete(payment)
        else:
            has_schedule = bool(
                await session.scalar(
                    select(LoanScheduleItem.id)
                    .where(LoanScheduleItem.loan_id == loan.id)
                    .limit(1)
                )
            )
            regular_plan = _plan_regular_replay(
                loan, remaining, has_schedule=has_schedule
            )
            await _apply_regular_plan(session, loan, regular_plan)
            await session.delete(payment)
            await session.flush()

    if audit:
        action = "loan.payment_removed"
        if was_prepayment:
            summary = (
                f"Removed payment (reversed prepayment) of "
                f"{format_inr(paise(amount_paise))} on {payment_on.isoformat()} from "
                f"{loan.name}"
            )
        else:
            summary = f"Removed payment of {format_inr(paise(amount_paise))} on {loan.name}"
        await record_activity(
            session,
            household_id=household_id,
            action=action,
            summary=summary,
            entity_type="loan",
            entity_id=loan.id,
            actor=actor,
            source=source,
        )
        if was_prepayment:
            await record_activity(
                session,
                household_id=household_id,
                action="loan.prepayment_reversed",
                summary=(
                    f"Prepayment of {format_inr(paise(amount_paise))} on "
                    f"{payment_on.isoformat()} reversed on {loan.name}; balances and "
                    "schedule recalculated"
                ),
                entity_type="loan",
                entity_id=loan.id,
                actor=actor,
                source=source,
            )
    await session.commit()
    return loan


async def update_loan_payment(
    session: AsyncSession,
    loan_id: int,
    payment_id: int,
    household_id: int,
    payload: PaymentUpdate,
    *,
    prepayment_only: bool = False,
    commit: bool = True,
    audit: bool = True,
    actor: str | None = None,
    source: str = "web",
) -> LoanPayment:
    """Edit a recorded payment/prepayment and deterministically replay later history."""
    loan = await _lock_loan(session, loan_id, household_id)
    if loan is None or loan.household_id != household_id:
        raise NotFoundError("loan not found")
    payment = await session.get(LoanPayment, payment_id)
    if payment is None or payment.loan_id != loan.id:
        raise NotFoundError("payment not found")
    if prepayment_only and not payment.is_prepayment:
        raise DomainError("payment is not a prepayment")
    if loan.status != "active":
        raise DomainError("payments on a closed loan cannot be edited")

    fields = payload.model_dump(exclude_unset=True)
    if not fields:
        raise DomainError("no payment fields to update")
    for key in ("on", "amount_paise", "principal_paise", "interest_paise", "fees_paise"):
        if key in fields and fields[key] is None:
            raise DomainError(f"{key} cannot be null")
    if "amount_paise" in fields and int(fields["amount_paise"]) <= 0:
        raise DomainError("amount must be positive")
    if "principal_paise" in fields or "interest_paise" in fields:
        if loan.type == "gold":
            raise DomainError(
                "gold-loan payment principal/interest are recalculated and cannot be set directly"
            )
        if payment.is_prepayment:
            raise DomainError("prepayment principal/interest cannot be edited directly")
        if ("principal_paise" in fields) != ("interest_paise" in fields):
            raise DomainError("principal_paise and interest_paise must be provided together")
        if int(fields["principal_paise"]) < 0 or int(fields["interest_paise"]) < 0:
            raise DomainError("principal_paise and interest_paise cannot be negative")
    if "fees_paise" in fields:
        if payment.is_prepayment:
            raise DomainError("prepayments do not support fees_paise")
        if int(fields["fees_paise"]) < 0:
            raise DomainError("fees_paise cannot be negative")
    if "mode" in fields:
        mode_value = fields["mode"]
        if (
            payment.is_prepayment
            and loan.type != "gold"
            and mode_value not in {"reduce_tenure", "reduce_emi"}
        ):
            raise DomainError("prepayment mode must be reduce_tenure or reduce_emi")
        if mode_value is not None and len(str(mode_value)) > 40:
            raise DomainError("mode must be at most 40 characters")
    if "note" in fields and fields["note"] is not None and len(str(fields["note"])) > 500:
        raise DomainError("note must be at most 500 characters")
    explicit_split_supplied = (
        "principal_paise" in fields and "interest_paise" in fields
    )
    if explicit_split_supplied:
        effective_amount = int(fields.get("amount_paise", payment.amount_paise))
        if int(fields["principal_paise"]) + int(fields["interest_paise"]) != effective_amount:
            raise DomainError("principal_paise + interest_paise must equal amount_paise")

    new_on = fields.get("on", payment.on)
    if new_on > business_today():
        raise DomainError("payment date cannot be in the future")
    all_payments = await _loan_payments(session, loan.id)
    ordered = sorted(all_payments, key=lambda entry: (entry.on, int(entry.id or 0)))
    index = next(i for i, entry in enumerate(ordered) if entry.id == payment.id)
    previous_payment = ordered[index - 1] if index > 0 else None
    next_payment = ordered[index + 1] if index + 1 < len(ordered) else None
    if loan.type == "gold":
        start_on = loan.start_on or business_today()
        if previous_payment is not None:
            if new_on < previous_payment.on:
                raise DomainError(
                    "payment date cannot be before the previous payment date "
                    f"({previous_payment.on.isoformat()})"
                )
        elif new_on < start_on:
            raise DomainError(
                f"payment date cannot be before the loan start date ({start_on.isoformat()})"
            )
    elif previous_payment is not None and new_on < previous_payment.on:
        raise DomainError(
            "payment date cannot be before the previous payment date "
            f"({previous_payment.on.isoformat()})"
        )
    if next_payment is not None and new_on > next_payment.on:
        raise DomainError(
            "payment date cannot be after the next payment date "
            f"({next_payment.on.isoformat()})"
        )

    old_amount = int(payment.amount_paise)
    old_on = payment.on
    financial_fields = {"on", "amount_paise", "principal_paise", "interest_paise"}
    if payment.is_prepayment and loan.type != "gold":
        financial_fields.add("mode")
    needs_replay = bool(fields.keys() & financial_fields)

    if needs_replay and loan.type != "gold" and _has_legacy_prepayment(loan, all_payments):
        raise DomainError(
            "this loan has a prepayment recorded before recast snapshots were stored; "
            "payments cannot be recalculated safely"
        )

    if needs_replay:
        if loan.type == "gold":
            gold_override: dict[str, Any] = {
                key: fields[key] for key in ("on", "amount_paise") if key in fields
            }
            gold_plan = _plan_gold_replay(
                loan, all_payments, {int(payment.id): gold_override}
            )
            _apply_gold_plan(gold_plan)
            loan.outstanding_principal_paise = gold_plan.outstanding_principal_paise
        else:
            regular_override: dict[str, Any] = {
                key: fields[key]
                for key in (
                    "on",
                    "amount_paise",
                    "principal_paise",
                    "interest_paise",
                    "mode",
                )
                if key in fields
            }
            if explicit_split_supplied:
                regular_override["split_explicit"] = True
            elif (
                "amount_paise" in fields
                and not payment.is_prepayment
                and int(fields["amount_paise"]) != old_amount
            ):
                regular_override["split_explicit"] = False
            has_schedule = bool(
                await session.scalar(
                    select(LoanScheduleItem.id)
                    .where(LoanScheduleItem.loan_id == loan.id)
                    .limit(1)
                )
            )
            regular_plan = _plan_regular_replay(
                loan,
                all_payments,
                {int(payment.id): regular_override},
                has_schedule=has_schedule,
            )
            await _apply_regular_plan(session, loan, regular_plan)

    for key in ("on", "amount_paise", "fees_paise", "mode", "note"):
        if key in fields:
            setattr(payment, key, fields[key])
    if loan.type == "gold" and needs_replay:
        await session.flush()
        await refresh_loan_remaining(session, loan)

    if audit:
        new_amount = int(fields.get("amount_paise", old_amount))
        label = "Prepayment" if payment.is_prepayment else "Payment"
        await record_activity(
            session,
            household_id=household_id,
            action="loan.payment_updated",
            summary=(
                f"{label} on {loan.name} updated from {format_inr(paise(old_amount))} on "
                f"{old_on.isoformat()} to {format_inr(paise(new_amount))} on "
                f"{new_on.isoformat()}"
            ),
            entity_type="loan",
            entity_id=loan.id,
            actor=actor,
            source=source,
        )
    if commit:
        await session.commit()
    else:
        await session.flush()
    return payment


async def record_prepayment(
    session: AsyncSession,
    loan_id: int,
    payload: PrepaymentCreate,
    *,
    household_id: int,
    commit: bool = True,
    audit: bool = True,
    actor: str | None = None,
    source: str = "web",
) -> LoanPayment:
    loan = await _lock_loan(session, loan_id, household_id)
    if loan is None:
        raise NotFoundError("loan not found")
    if loan.status != "active":
        raise DomainError("loan is closed")
    extra = payload.amount_paise
    if extra <= 0:
        raise DomainError("amount must be positive")
    _validate_payment_text(payload.mode, payload.note)
    if payload.mode not in {"reduce_tenure", "reduce_emi"}:
        raise DomainError("prepayment mode must be reduce_tenure or reduce_emi")
    on_date = payload.on or business_today()

    if loan.type == "gold":
        # Gold loans have no EMI schedule to recast. Any payment, including one entered from
        # the prepayment form, clears accrued interest first and then reduces principal.
        return await _record_gold_payment(
            session,
            loan,
            PaymentCreate(
                amount_paise=extra,
                on=on_date,
                note=payload.note,
            ),
            is_prepayment=True,
            commit=commit,
            audit=audit,
            actor=actor,
            source=source,
        )

    await _validate_payment_date(session, loan, on_date)
    outstanding = int(loan.outstanding_principal_paise)
    if extra > outstanding:
        raise DomainError("prepayment cannot exceed outstanding principal")
    recast_snapshot = _make_recast_snapshot(
        loan, await _schedule_lines(session, loan.id)
    )
    new_balance = outstanding - extra
    paid_before = int(loan.opening_paid_instalments) + await _applied_instalment_count(session, loan_id)
    next_number = paid_before + 1

    if loan.tenure_months > 0:
        if new_balance <= 0:
            await session.execute(delete(LoanScheduleItem).where(LoanScheduleItem.loan_id == loan.id))
            loan.remaining_total_paise = 0
        else:
            next_due = await _next_due_date(session, loan.id, next_number)
            if payload.mode == "reduce_emi":
                remaining = loan.tenure_months - paid_before
                if remaining <= 0:
                    raise DomainError("no remaining instalments to recast")
                new_emi = int(emi_amount(paise(new_balance), loan.annual_rate_pct, remaining))
                loan.emi_paise = new_emi
                lines = await _replace_schedule(
                    session,
                    loan,
                    new_balance,
                    new_emi,
                    number_start=next_number,
                    first_due_date=next_due,
                )
            else:
                lines = await _replace_schedule(
                    session,
                    loan,
                    new_balance,
                    loan.emi_paise,
                    number_start=next_number,
                    first_due_date=next_due,
                )
            loan.tenure_months = paid_before + len(lines)
            loan.remaining_total_paise = sum(int(line.emi) for line in lines)
    else:
        loan.remaining_total_paise = max(int(loan.remaining_total_paise) - extra, 0)

    loan.outstanding_principal_paise = new_balance

    payment = LoanPayment(
        loan_id=loan.id,
        on=on_date,
        amount_paise=extra,
        principal_paise=extra,
        interest_paise=0,
        mode=payload.mode,
        note=payload.note,
        is_prepayment=True,
        recast_snapshot=recast_snapshot,
        split_explicit=False,
    )
    session.add(payment)
    if audit:
        await record_activity(
            session,
            household_id=loan.household_id,
            action="loan.prepayment",
            summary=f"Prepayment of {format_inr(paise(extra))} on {loan.name}",
            entity_type="loan",
            entity_id=loan.id,
            actor=actor,
            source=source,
        )
    if commit:
        await session.commit()
    else:
        await session.flush()
    return payment


async def close_loan(
    session: AsyncSession,
    loan_id: int,
    payload: CloseLoanRequest,
    *,
    household_id: int,
    actor: str | None = None,
    source: str = "web",
) -> Loan:
    loan = await _lock_loan(session, loan_id, household_id)
    if loan is None:
        raise NotFoundError("loan not found")
    if loan.status != "active":
        raise DomainError("loan is already closed")

    if payload.final_payment_paise > 0:
        session.add(
            LoanPayment(
                loan_id=loan.id,
                on=payload.on or business_today(),
                amount_paise=payload.final_payment_paise,
                principal_paise=int(loan.outstanding_principal_paise),
                interest_paise=max(
                    payload.final_payment_paise - int(loan.outstanding_principal_paise), 0
                ),
                note=payload.note or "final settlement",
            )
        )

    loan.status = "closed"
    loan.closed_on = payload.on or business_today()
    loan.closure_type = payload.closure_type
    loan.outstanding_principal_paise = 0
    loan.remaining_total_paise = 0

    await record_activity(
        session,
        household_id=loan.household_id,
        action="loan.closed",
        summary=f"{loan.name} closed ({payload.closure_type})",
        entity_type="loan",
        entity_id=loan.id,
        actor=actor,
        source=source,
    )
    await session.commit()
    return loan


async def update_loan(
    session: AsyncSession, loan_id: int, household_id: int, payload: LoanUpdate
) -> Loan:
    loan = await _lock_loan(session, loan_id, household_id)
    if loan is None or loan.household_id != household_id:
        raise NotFoundError("loan not found")

    data = payload.model_dump(exclude_unset=True)
    has_owner = "owner" in data
    resolved_owner = (
        await resolve_owner_name(session, household_id, data.pop("owner"))
        if has_owner
        else None
    )
    term_keys = _TERM_FIELDS & data.keys()
    if term_keys:
        if loan.status != "active":
            raise DomainError("a closed loan cannot be re-termed")
        payment_count = int(
            (
                await session.scalar(
                    select(func.count())
                    .select_from(LoanPayment)
                    .where(LoanPayment.loan_id == loan.id)
                )
            )
            or 0
        )
        if payment_count:
            raise DomainError("loan terms cannot be changed after payments have been recorded")
        await _apply_terms(session, loan, data)

    if has_owner:
        loan.owner = resolved_owner
    for key in ("name", "lender", "type", "collateral"):
        if key not in data or data[key] is None:
            continue
        value = data[key]
        if key == "type":
            loan.type = value.value if hasattr(value, "value") else str(value)
        elif key == "lender":
            setattr(loan, key, str(value).strip() or None)
        else:
            setattr(loan, key, value)

    # Gold-loan remaining total includes interest accrued to date on the current principal.
    await refresh_loan_remaining(session, loan)

    await record_activity(
        session,
        household_id=household_id,
        action="loan.updated",
        summary=f"{loan.name} {'terms' if term_keys else 'details'} updated",
        entity_type="loan",
        entity_id=loan.id,
    )
    await session.commit()
    return loan


_TERM_FIELDS = {
    "principal_paise",
    "annual_rate_pct",
    "tenure_months",
    "emi_paise",
    "first_due_on",
    "start_on",
    "maturity_on",
    "opening_paid_instalments",
}


async def _apply_terms(session: AsyncSession, loan: Loan, data: dict) -> None:
    """Rebuild a loan's schedule from edited original terms (no payments recorded yet)."""
    principal = int(data.get("principal_paise", loan.principal_paise) or 0)
    if principal <= 0:
        raise DomainError("principal must be positive")

    rate_text = data.get("annual_rate_pct")
    if "annual_rate_pct" in data and rate_text not in (None, ""):
        try:
            rate = Decimal(rate_text)
        except Exception as exc:  # noqa: BLE001
            raise DomainError("annual_rate_pct must be a number") from exc
    else:
        rate = loan.annual_rate_pct
    if rate < 0:
        raise DomainError("annual_rate_pct cannot be negative")

    effective_type = data.get("type", loan.type)
    if hasattr(effective_type, "value"):
        effective_type = effective_type.value
    is_gold = str(effective_type) == "gold"

    if is_gold:
        # Gold loan: bullet repayment, pledge start date + closing date (default start + 11
        # months), interest rate stored, no EMI schedule.
        start_on = data.get("start_on") if "start_on" in data else loan.start_on
        if start_on is None:
            start_on = business_today()
        if "maturity_on" in data and data.get("maturity_on") is not None:
            maturity_on = data["maturity_on"]
        elif "start_on" not in data and loan.maturity_on is not None:
            maturity_on = loan.maturity_on
        else:
            maturity_on = add_months(start_on, 11)
        if maturity_on <= start_on:
            raise DomainError("closing date must be after start date")
        await session.execute(delete(LoanScheduleItem).where(LoanScheduleItem.loan_id == loan.id))
        loan.principal_paise = principal
        loan.annual_rate_pct = rate
        loan.tenure_months = 0
        loan.emi_paise = 0
        loan.base_tenure_months = 0
        loan.base_emi_paise = 0
        loan.first_due_on = None
        loan.start_on = start_on
        loan.maturity_on = maturity_on
        loan.opening_paid_instalments = 0
        loan.outstanding_principal_paise = principal
        loan.remaining_total_paise = principal
        return

    tenure = int(data["tenure_months"]) if data.get("tenure_months") is not None else loan.tenure_months
    if tenure < 0:
        raise DomainError("tenure_months cannot be negative")
    if tenure > MAX_LOAN_TENURE_MONTHS:
        raise DomainError(
            f"tenure_months must be at most {MAX_LOAN_TENURE_MONTHS}"
        )
    first_due = data.get("first_due_on", loan.first_due_on)
    opening_raw = (
        data.get("opening_paid_instalments", loan.opening_paid_instalments)
    )
    emi_provided = "emi_paise" in data
    emi_override = data.get("emi_paise")

    if tenure > 0:
        auto_emi = int(emi_amount(paise(principal), rate, tenure))
        if emi_provided:
            emi = int(emi_override) if emi_override is not None else auto_emi
        elif any(key in data for key in ("principal_paise", "annual_rate_pct", "tenure_months")):
            emi = auto_emi
        else:
            emi = int(loan.emi_paise) or auto_emi
        if emi <= 0:
            raise DomainError("emi_paise must be positive")
        full_schedule = build_schedule(
            paise(principal), rate, tenure, emi=paise(emi), first_due_date=first_due
        )
        opening_paid = (
            _auto_paid_instalments(full_schedule, business_today())
            if opening_raw is None
            else int(opening_raw)
        )
        if opening_paid < 0:
            raise DomainError("opening_paid_instalments cannot be negative")
        if opening_paid >= tenure:
            raise DomainError("all instalments are already paid; the loan would be closed")
        lines = full_schedule[opening_paid:]
        outstanding = int(full_schedule[opening_paid - 1].balance) if opening_paid > 0 else principal
        remaining_total = sum(int(line.emi) for line in lines)
    else:
        # Other bullet / interest-only loan: no schedule, principal only.
        emi = 0
        lines = []
        opening_paid = 0
        outstanding = principal
        remaining_total = principal

    await session.execute(delete(LoanScheduleItem).where(LoanScheduleItem.loan_id == loan.id))
    await _insert_schedule(session, loan.id, lines)
    loan.principal_paise = principal
    loan.annual_rate_pct = rate
    loan.tenure_months = tenure
    loan.emi_paise = emi
    loan.base_tenure_months = tenure
    loan.base_emi_paise = emi
    loan.first_due_on = first_due
    loan.start_on = None
    loan.maturity_on = None
    loan.opening_paid_instalments = opening_paid
    loan.outstanding_principal_paise = outstanding
    loan.remaining_total_paise = remaining_total


async def list_payments(
    session: AsyncSession, loan_id: int, household_id: int
) -> list[LoanPayment]:
    loan = await session.get(Loan, loan_id)
    if loan is None or loan.household_id != household_id:
        raise NotFoundError("loan not found")
    query = (
        select(LoanPayment)
        .where(LoanPayment.loan_id == loan_id)
        .order_by(LoanPayment.on, LoanPayment.id)
    )
    return list((await session.execute(query)).scalars().all())


async def remove_loan(
    session: AsyncSession,
    loan_id: int,
    household_id: int,
    *,
    uploads_dir: str | Path | None = None,
) -> None:
    """Permanently remove a loan along with its schedule, payments and documents."""
    loan = await _lock_loan(session, loan_id, household_id)
    if loan is None or loan.household_id != household_id:
        raise NotFoundError("loan not found")
    removed_document_files = await entity_documents_service.stage_delete_entity_documents(
        session,
        "loan",
        loan.id,
        household_id,
        uploads_dir=uploads_dir or Settings().uploads_dir,
    )
    await session.execute(delete(LoanPayment).where(LoanPayment.loan_id == loan.id))
    await session.execute(delete(LoanScheduleItem).where(LoanScheduleItem.loan_id == loan.id))
    await record_activity(
        session,
        household_id=household_id,
        action="loan.removed",
        summary=f"{loan.name} removed",
        entity_type="loan",
        entity_id=loan.id,
    )
    await session.delete(loan)
    await session.commit()
    entity_documents_service.remove_files(removed_document_files)
