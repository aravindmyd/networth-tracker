"""Loan service: create, pay, prepay, close.

Supports loans that are already running when they are added: ``opening_paid_instalments``
(or an automatic count from ``first_due_on`` up to today) skips the instalments that were
already paid, so outstanding principal, remaining total and the schedule reflect only what
is still owed. Original instalment numbers are preserved; prepayment recasts continue from
the next unpaid instalment number.
"""

from __future__ import annotations

from dataclasses import replace
from datetime import date
from decimal import Decimal

from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from wealthtracker.domain.amortization import (
    ScheduleLine,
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
    PrepaymentCreate,
)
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
    is_gold = payload.type.value == "gold"
    start_on = payload.start_on
    maturity_on = payload.maturity_on
    tenure = payload.tenure_months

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
        owner=payload.owner,
        principal_paise=principal,
        annual_rate_pct=rate,
        tenure_months=tenure,
        emi_paise=emi,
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


async def _lock_loan(session: AsyncSession, loan_id: int) -> Loan | None:
    """Fetch a loan with a row lock for serialising balance/schedule mutations."""
    return await session.scalar(
        select(Loan).where(Loan.id == loan_id).with_for_update()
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


async def present_loan(
    session: AsyncSession, loan: Loan, as_of: date | None = None
) -> LoanOut:
    """Serialize a loan with live gold accrual and last-payment date, without DB writes.

    ``as_of`` defaults to today in the loan household's timezone for active gold loans.
    """
    out = LoanOut.model_validate(loan)
    updates: dict = {
        "last_payment_on": await session.scalar(
            select(func.max(LoanPayment.on)).where(LoanPayment.loan_id == loan.id)
        )
    }
    if loan.type == "gold" and loan.status == "active":
        principal, remaining = await loan_balances(session, loan, as_of)
        updates["outstanding_principal_paise"] = principal
        updates["remaining_total_paise"] = remaining
    return out.model_copy(update=updates)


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
    commit: bool = True,
    audit: bool = True,
    actor: str | None = None,
    source: str = "web",
) -> LoanPayment:
    loan = await _lock_loan(session, loan_id)
    if loan is None:
        raise NotFoundError("loan not found")
    if loan.status != "active":
        raise DomainError("loan is closed")
    if payload.amount_paise <= 0:
        raise DomainError("amount must be positive")
    if loan.type == "gold":
        return await _record_gold_payment(
            session, loan, payload, commit=commit, audit=audit, actor=actor, source=source
        )

    on_date = payload.on or business_today()
    await _validate_payment_date(session, loan, on_date)
    paid_before = int(loan.opening_paid_instalments) + await _applied_instalment_count(session, loan_id)
    next_number = paid_before + 1

    if payload.principal_paise is not None and payload.interest_paise is not None:
        principal_part = payload.principal_paise
        interest_part = payload.interest_paise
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
    session: AsyncSession, loan_id: int, on: date | None = None
) -> LoanPayment:
    """Record the next unpaid scheduled EMI with its scheduled principal/interest split."""
    loan = await _lock_loan(session, loan_id)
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


async def remove_loan_payment(
    session: AsyncSession, loan_id: int, payment_id: int, household_id: int
) -> Loan:
    """Remove the most recently recorded payment and restore the loan's balances.

    Safe correction rules: the loan must be active and the payment must be the latest
    payment recorded on it. Regular-loan prepayments are rejected because reversing them
    would require the pre-recast schedule; gold-loan payments replay from history and can
    be removed. Balances are recalculated rather than naively added back so overpayment
    and final-instalment clamping stay correct.
    """
    loan = await _lock_loan(session, loan_id)
    if loan is None or loan.household_id != household_id:
        raise NotFoundError("loan not found")
    payment = await session.get(LoanPayment, payment_id)
    if payment is None or payment.loan_id != loan.id:
        raise NotFoundError("payment not found")
    if loan.status != "active":
        raise DomainError("payments on a closed loan cannot be removed")
    latest_payment_id = await session.scalar(
        select(func.max(LoanPayment.id)).where(LoanPayment.loan_id == loan.id)
    )
    if latest_payment_id != payment.id:
        raise DomainError("only the most recent payment can be removed")
    if loan.type != "gold" and payment.is_prepayment:
        raise DomainError("prepayments cannot be removed because they recast the loan schedule")

    amount_paise = int(payment.amount_paise)
    if loan.type == "gold":
        await session.delete(payment)
        await session.flush()
        await refresh_loan_remaining(session, loan)
    else:
        await _restore_regular_balances(session, loan, int(payment.id))
        await session.delete(payment)

    await record_activity(
        session,
        household_id=household_id,
        action="loan.payment_removed",
        summary=f"Removed payment of {format_inr(paise(amount_paise))} on {loan.name}",
        entity_type="loan",
        entity_id=loan.id,
    )
    await session.commit()
    return loan


async def record_prepayment(
    session: AsyncSession,
    loan_id: int,
    payload: PrepaymentCreate,
    *,
    commit: bool = True,
    audit: bool = True,
    actor: str | None = None,
    source: str = "web",
) -> LoanPayment:
    loan = await _lock_loan(session, loan_id)
    if loan is None:
        raise NotFoundError("loan not found")
    if loan.status != "active":
        raise DomainError("loan is closed")
    extra = payload.amount_paise
    if extra <= 0:
        raise DomainError("amount must be positive")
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
    actor: str | None = None,
    source: str = "web",
) -> Loan:
    loan = await _lock_loan(session, loan_id)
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
    loan = await _lock_loan(session, loan_id)
    if loan is None or loan.household_id != household_id:
        raise NotFoundError("loan not found")

    data = payload.model_dump(exclude_unset=True)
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

    for key in ("name", "lender", "owner", "type", "collateral"):
        if key not in data or data[key] is None:
            continue
        value = data[key]
        if key == "type":
            loan.type = value.value if hasattr(value, "value") else str(value)
        elif key in ("lender", "owner"):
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


async def remove_loan(session: AsyncSession, loan_id: int, household_id: int) -> None:
    """Permanently remove a loan along with its schedule and payment history."""
    loan = await _lock_loan(session, loan_id)
    if loan is None or loan.household_id != household_id:
        raise NotFoundError("loan not found")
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
