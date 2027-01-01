from datetime import date, timedelta
from decimal import Decimal

import pytest
from sqlalchemy import select

from wealthtracker.domain.amortization import emi_amount
from wealthtracker.domain.dates import add_months, business_today
from wealthtracker.domain.gold_loan import gold_interest_paise
from wealthtracker.models import Household, Loan, LoanScheduleItem, Owner
from wealthtracker.schemas import (
    CloseLoanRequest,
    LoanCreate,
    LoanUpdate,
    PaymentCreate,
    PrepaymentCreate,
)
from wealthtracker.services import loans as loans_service
from wealthtracker.services.errors import DomainError


def gold_remaining(principal: int, rate: str, start: date) -> int:
    days = max((business_today() - start).days, 0)
    return principal + gold_interest_paise(principal, rate, days)


async def test_create_loan_builds_schedule(session):
    session.add(Household(id=1, name="Test household"))
    await session.flush()

    payload = LoanCreate(
        household_id=1,
        name="Axis 19L",
        type="shop",
        principal_paise=190_000_000,
        annual_rate_pct="12",
        tenure_months=60,
    )
    loan = await loans_service.create_loan(session, payload)

    assert loan.outstanding_principal_paise == 190_000_000
    assert loan.remaining_total_paise > 190_000_000  # includes future interest

    items = (
        (await session.execute(select(LoanScheduleItem).where(LoanScheduleItem.loan_id == loan.id)))
        .scalars()
        .all()
    )
    assert len(items) == 60
    assert items[-1].balance_paise == 0
    assert sum(int(i.principal_paise) for i in items) == 190_000_000


async def test_record_payment_reduces_outstanding(session):
    session.add(Household(id=1, name="Test household"))
    await session.flush()

    loan = await loans_service.create_loan(
        session,
        LoanCreate(
            household_id=1,
            name="Personal 1.2L",
            type="personal",
            principal_paise=12_000_000,
            annual_rate_pct="0",
            tenure_months=12,
        ),
    )
    await loans_service.record_payment(
        session, loan.id, PaymentCreate(amount_paise=1_000_000), household_id=1
    )

    refreshed = await session.get(Loan, loan.id)
    assert refreshed.outstanding_principal_paise == 11_000_000
    assert refreshed.remaining_total_paise == 11_000_000


async def test_partial_payment_split_matches_amount(session):
    session.add(Household(id=1, name="Test household"))
    await session.flush()

    loan = await loans_service.create_loan(
        session,
        LoanCreate(
            household_id=1,
            name="Partial payment loan",
            type="personal",
            principal_paise=12_000_000,
            annual_rate_pct="12",
            tenure_months=12,
            first_due_on=date(2026, 1, 5),
            opening_paid_instalments=0,
        ),
    )
    first = await session.scalar(
        select(LoanScheduleItem).where(
            LoanScheduleItem.loan_id == loan.id, LoanScheduleItem.number == 1
        )
    )
    assert first is not None
    partial = int(first.emi_paise) // 2
    initial_remaining = int(loan.remaining_total_paise)

    payment = await loans_service.record_payment(
        session,
        loan.id,
        PaymentCreate(amount_paise=partial, on=date(2026, 1, 3)),
        household_id=1,
    )

    assert payment.on == date(2026, 1, 3)
    assert payment.amount_paise == partial
    assert payment.principal_paise + payment.interest_paise == partial
    assert payment.principal_paise < int(first.principal_paise)
    refreshed = await session.get(Loan, loan.id)
    assert refreshed.outstanding_principal_paise == (
        int(loan.principal_paise) - payment.principal_paise
    )
    assert refreshed.remaining_total_paise == initial_remaining - partial


async def test_gold_payment_clears_accrued_interest_then_principal(session):
    session.add(Household(id=1, name="Test household"))
    await session.flush()

    start = business_today() - timedelta(days=365)
    loan = await loans_service.create_loan(
        session,
        LoanCreate(
            household_id=1,
            name="Gold pledge",
            type="gold",
            principal_paise=10_000_000,  # ₹1,00,000
            annual_rate_pct="10",
            start_on=start,
            maturity_on=start + timedelta(days=730),
        ),
    )
    # One full year of accrued interest is included in the remaining total.
    assert loan.remaining_total_paise == 11_000_000

    first_date = start + timedelta(days=182)  # about six months later
    first = await loans_service.record_payment(
        session,
        loan.id,
        PaymentCreate(amount_paise=5_000_000, on=first_date),
        household_id=1,
    )
    first_interest = gold_interest_paise(10_000_000, "10", 182)
    assert first.interest_paise == first_interest
    assert first.principal_paise == 5_000_000 - first_interest
    principal_after_first = 10_000_000 - first.principal_paise
    assert loan.outstanding_principal_paise == principal_after_first
    assert loan.remaining_total_paise == principal_after_first

    second_date = first_date + timedelta(days=60)
    second = await loans_service.record_payment(
        session,
        loan.id,
        PaymentCreate(amount_paise=1_000_000, on=second_date),
        household_id=1,
    )
    second_interest = gold_interest_paise(principal_after_first, "10", 60)
    assert second.interest_paise == second_interest
    assert second.principal_paise == 1_000_000 - second_interest
    principal_after_second = principal_after_first - second.principal_paise
    assert loan.outstanding_principal_paise == principal_after_second

    # Viewing the loan later refreshes remaining total with interest accrued since payment.
    await loans_service.refresh_loan_remaining(session, loan)
    days_since = (business_today() - second_date).days
    assert loan.remaining_total_paise == principal_after_second + gold_interest_paise(
        principal_after_second, "10", days_since
    )

    # A payment date before the last payment is rejected instead of rewriting history.
    with pytest.raises(DomainError, match="before the last payment date"):
        await loans_service.record_payment(
            session,
            loan.id,
            PaymentCreate(amount_paise=100_000, on=second_date - timedelta(days=1)),
            household_id=1,
        )


async def test_present_loan_reads_gold_accrual_without_mutating_orm(session):
    session.add(Household(id=1, name="Test household"))
    await session.flush()
    start = business_today() - timedelta(days=365)
    loan = await loans_service.create_loan(
        session,
        LoanCreate(
            household_id=1,
            name="Gold pledge",
            type="gold",
            principal_paise=10_000_000,
            annual_rate_pct="10",
            start_on=start,
            maturity_on=start + timedelta(days=730),
        ),
    )
    # Simulate a stale stored total (as if the loan had not been refreshed today).
    loan.remaining_total_paise = loan.principal_paise
    await session.commit()

    presented = await loans_service.present_loan(session, loan)

    assert presented.outstanding_principal_paise == 10_000_000
    assert presented.remaining_total_paise == 11_000_000
    # GET responses must stay read-only: no dirty ORM row that could autoflush on a later query.
    assert not session.dirty
    assert loan.remaining_total_paise == 10_000_000


async def test_gold_payment_below_accrued_interest_leaves_principal_unchanged(session):
    session.add(Household(id=1, name="Test household"))
    await session.flush()
    start = business_today() - timedelta(days=365)
    loan = await loans_service.create_loan(
        session,
        LoanCreate(
            household_id=1,
            name="Gold pledge",
            type="gold",
            principal_paise=10_000_000,
            annual_rate_pct="10",
            start_on=start,
            maturity_on=start + timedelta(days=730),
        ),
    )
    payment_date = start + timedelta(days=365)
    payment = await loans_service.record_payment(
        session,
        loan.id,
        PaymentCreate(amount_paise=500_000, on=payment_date),
        household_id=1,
    )
    # ₹5,000 paid against ₹10,000 accrued interest: all of it is interest, principal unchanged.
    assert payment.interest_paise == 500_000
    assert payment.principal_paise == 0
    assert loan.outstanding_principal_paise == 10_000_000
    assert loan.remaining_total_paise == 10_500_000


async def test_gold_prepayment_also_clears_interest_first(session):
    session.add(Household(id=1, name="Test household"))
    await session.flush()
    start = business_today() - timedelta(days=365)
    loan = await loans_service.create_loan(
        session,
        LoanCreate(
            household_id=1,
            name="Gold pledge",
            type="gold",
            principal_paise=10_000_000,
            annual_rate_pct="10",
            start_on=start,
            maturity_on=start + timedelta(days=730),
        ),
    )
    payment = await loans_service.record_prepayment(
        session,
        loan.id,
        PrepaymentCreate(
            amount_paise=2_000_000,
            on=start + timedelta(days=365),
            mode="reduce_tenure",
        ),
        household_id=1,
    )
    assert payment.is_prepayment is True
    assert payment.interest_paise == 1_000_000
    assert payment.principal_paise == 1_000_000
    assert loan.outstanding_principal_paise == 9_000_000


async def test_close_loan(session):
    session.add(Household(id=1, name="Test household"))
    await session.flush()

    loan = await loans_service.create_loan(
        session,
        LoanCreate(
            household_id=1,
            name="Small loan",
            type="personal",
            principal_paise=5_000_000,
            annual_rate_pct="0",
            tenure_months=5,
        ),
    )
    await loans_service.close_loan(session, loan.id, CloseLoanRequest(), household_id=1)

    refreshed = await session.get(Loan, loan.id)
    assert refreshed.status == "closed"
    assert refreshed.outstanding_principal_paise == 0
    assert refreshed.remaining_total_paise == 0


async def test_create_loan_skips_explicit_already_paid_instalments(session):
    session.add(Household(id=1, name="Test household"))
    await session.flush()

    loan = await loans_service.create_loan(
        session,
        LoanCreate(
            household_id=1,
            name="Old loan, Feb 2022",
            type="personal",
            principal_paise=12_000_000,
            annual_rate_pct="0",
            tenure_months=12,
            first_due_on=date(2022, 2, 5),
            opening_paid_instalments=10,
        ),
    )

    assert loan.opening_paid_instalments == 10
    assert loan.outstanding_principal_paise == 2_000_000
    assert loan.remaining_total_paise == 2_000_000

    items = list(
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
    assert [item.number for item in items] == [11, 12]


async def test_create_loan_auto_counts_past_due_instalments(session):
    session.add(Household(id=1, name="Test household"))
    await session.flush()

    first_due = business_today() - timedelta(days=5)
    loan = await loans_service.create_loan(
        session,
        LoanCreate(
            household_id=1,
            name="Running loan",
            type="personal",
            principal_paise=12_000_000,
            annual_rate_pct="0",
            tenure_months=12,
            first_due_on=first_due,
        ),
    )

    # Only the first due date is on/before today; the next one is about a month away.
    assert loan.opening_paid_instalments == 1
    assert loan.outstanding_principal_paise == 11_000_000
    assert loan.remaining_total_paise == 11_000_000

    items = list(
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
    assert [item.number for item in items] == list(range(2, 13))
    assert items[0].due_on == add_months(first_due, 1)


async def test_in_progress_payment_uses_the_next_original_instalment(session):
    session.add(Household(id=1, name="Test household"))
    await session.flush()

    loan = await loans_service.create_loan(
        session,
        LoanCreate(
            household_id=1,
            name="Feb 2022 loan",
            type="personal",
            principal_paise=190_000_000,
            annual_rate_pct="12",
            tenure_months=60,
            first_due_on=date(2022, 2, 5),
            opening_paid_instalments=57,
        ),
    )
    items = list(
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
    assert [item.number for item in items] == [58, 59, 60]
    first = items[0]

    payment = await loans_service.record_payment(
        session, loan.id, PaymentCreate(amount_paise=int(first.emi_paise)), household_id=1
    )
    assert payment.principal_paise == int(first.principal_paise)
    assert payment.interest_paise == int(first.interest_paise)

    refreshed = await session.get(Loan, loan.id)
    assert refreshed.outstanding_principal_paise == int(first.balance_paise)


async def test_in_progress_prepayment_reduces_tenure_and_renumbers(session):
    session.add(Household(id=1, name="Test household"))
    await session.flush()

    loan = await loans_service.create_loan(
        session,
        LoanCreate(
            household_id=1,
            name="Almost done",
            type="personal",
            principal_paise=12_000_000,
            annual_rate_pct="0",
            tenure_months=12,
            first_due_on=date(2022, 2, 5),
            opening_paid_instalments=10,
        ),
    )
    await loans_service.record_prepayment(
        session,
        loan.id,
        PrepaymentCreate(amount_paise=1_000_000, mode="reduce_tenure"),
        household_id=1,
    )
    refreshed = await session.get(Loan, loan.id)
    assert refreshed.outstanding_principal_paise == 1_000_000
    assert refreshed.remaining_total_paise == 1_000_000
    assert refreshed.tenure_months == 11

    items = list(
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
    assert [item.number for item in items] == [11]

    payment = await loans_service.record_payment(
        session, loan.id, PaymentCreate(amount_paise=1_000_000), household_id=1
    )
    assert payment.principal_paise == 1_000_000
    final = await session.get(Loan, loan.id)
    assert final.outstanding_principal_paise == 0
    assert final.remaining_total_paise == 0


async def test_prepayment_does_not_shift_the_instalment_lookup(session):
    session.add(Household(id=1, name="Test household"))
    await session.flush()

    principal = 12_000_000
    loan = await loans_service.create_loan(
        session,
        LoanCreate(
            household_id=1,
            name="12% loan",
            type="personal",
            principal_paise=principal,
            annual_rate_pct="12",
            tenure_months=12,
            first_due_on=date(2026, 1, 5),
            opening_paid_instalments=0,
        ),
    )
    emi = int(emi_amount(principal, Decimal("12"), 12))
    assert loan.emi_paise == emi

    await loans_service.record_payment(
        session, loan.id, PaymentCreate(amount_paise=emi), household_id=1
    )
    await loans_service.record_prepayment(
        session,
        loan.id,
        PrepaymentCreate(amount_paise=emi, mode="reduce_tenure"),
        household_id=1,
    )
    items = list(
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
    assert items[0].number == 2

    payment = await loans_service.record_payment(
        session, loan.id, PaymentCreate(amount_paise=emi), household_id=1
    )
    assert payment.principal_paise == int(items[0].principal_paise)
    assert payment.principal_paise < emi  # at 12%, part of the EMI is interest


async def test_opening_paid_instalments_must_be_less_than_tenure(session):
    session.add(Household(id=1, name="Test household"))
    await session.flush()

    with pytest.raises(DomainError):
        await loans_service.create_loan(
            session,
            LoanCreate(
                household_id=1,
                name="Ended loan",
                principal_paise=12_000_000,
                annual_rate_pct="0",
                tenure_months=12,
                opening_paid_instalments=12,
            ),
        )


async def test_update_loan_terms_rebuilds_schedule(session):
    session.add_all(
        [
            Household(id=1, name="Test household"),
            Owner(household_id=1, name="Asha", active=True),
        ]
    )
    await session.flush()
    loan = await loans_service.create_loan(
        session,
        LoanCreate(
            household_id=1,
            name="Draft loan",
            principal_paise=10_000_000,
            annual_rate_pct="0",
            tenure_months=10,
            opening_paid_instalments=0,
        ),
    )

    updated = await loans_service.update_loan(
        session,
        loan.id,
        1,
        LoanUpdate(
            name="Corrected loan",
            lender="HDFC",
            owner="Asha",
            principal_paise=24_000_000,
            annual_rate_pct="0",
            tenure_months=24,
            first_due_on=date(2026, 2, 5),
            opening_paid_instalments=4,
            emi_paise=None,
        ),
    )

    assert updated.name == "Corrected loan"
    assert updated.lender == "HDFC"
    assert updated.owner == "Asha"
    assert updated.principal_paise == 24_000_000
    assert updated.tenure_months == 24
    assert updated.opening_paid_instalments == 4
    assert updated.emi_paise == 1_000_000
    assert updated.outstanding_principal_paise == 20_000_000
    assert updated.remaining_total_paise == 20_000_000

    items = list(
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
    assert [item.number for item in items] == list(range(5, 25))


async def test_update_loan_terms_blocked_after_payment(session):
    session.add(Household(id=1, name="Test household"))
    await session.flush()
    loan = await loans_service.create_loan(
        session,
        LoanCreate(
            household_id=1,
            name="Original",
            principal_paise=12_000_000,
            annual_rate_pct="0",
            tenure_months=12,
            opening_paid_instalments=0,
        ),
    )
    await loans_service.record_payment(
        session, loan.id, PaymentCreate(amount_paise=1_000_000), household_id=1
    )

    with pytest.raises(DomainError):
        await loans_service.update_loan(
            session, loan.id, 1, LoanUpdate(principal_paise=24_000_000)
        )

    renamed = await loans_service.update_loan(
        session, loan.id, 1, LoanUpdate(name="Renamed", lender="Axis")
    )
    assert renamed.name == "Renamed"
    assert renamed.lender == "Axis"
    assert renamed.principal_paise == 12_000_000


async def test_update_loan_opening_paid_turns_it_into_an_in_progress_loan(session):
    session.add(Household(id=1, name="Test household"))
    await session.flush()
    loan = await loans_service.create_loan(
        session,
        LoanCreate(
            household_id=1,
            name="Loan from Feb 2022",
            principal_paise=12_000_000,
            annual_rate_pct="0",
            tenure_months=12,
            first_due_on=date(2022, 2, 5),
            opening_paid_instalments=0,
        ),
    )

    updated = await loans_service.update_loan(
        session,
        loan.id,
        1,
        LoanUpdate(first_due_on=date(2022, 2, 5), opening_paid_instalments=10),
    )

    assert updated.opening_paid_instalments == 10
    assert updated.outstanding_principal_paise == 2_000_000
    assert updated.remaining_total_paise == 2_000_000
    items = list(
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
    assert [item.number for item in items] == [11, 12]


async def test_gold_loan_start_closing_dates_and_rate(session):
    session.add(Household(id=1, name="Test household"))
    await session.flush()

    loan = await loans_service.create_loan(
        session,
        LoanCreate(
            household_id=1,
            name="Gold pledge",
            type="gold",
            principal_paise=10_000_000,
            annual_rate_pct="11.5",
            tenure_months=0,
            start_on=date(2026, 1, 15),
        ),
    )
    assert loan.tenure_months == 0
    assert loan.emi_paise == 0
    assert loan.first_due_on is None
    assert loan.start_on == date(2026, 1, 15)
    assert loan.maturity_on == date(2026, 12, 15)  # 11 months after pledging
    assert loan.annual_rate_pct == Decimal("11.5")
    assert loan.remaining_total_paise == gold_remaining(
        10_000_000, "11.5", date(2026, 1, 15)
    )
    items = (
        (await session.execute(select(LoanScheduleItem).where(LoanScheduleItem.loan_id == loan.id)))
        .scalars()
        .all()
    )
    assert items == []

    # A tenure passed for a gold loan is ignored: gold loans stay bullet (no EMI schedule).
    bullet = await loans_service.create_loan(
        session,
        LoanCreate(
            household_id=1,
            name="Gold pledge 2",
            type="gold",
            principal_paise=5_000_000,
            annual_rate_pct="10",
            tenure_months=12,
            start_on=date(2026, 3, 31),
            maturity_on=date(2027, 2, 28),
        ),
    )
    assert bullet.tenure_months == 0
    assert bullet.emi_paise == 0
    assert bullet.start_on == date(2026, 3, 31)
    assert bullet.maturity_on == date(2027, 2, 28)
    items = (
        (
            await session.execute(
                select(LoanScheduleItem).where(LoanScheduleItem.loan_id == bullet.id)
            )
        )
        .scalars()
        .all()
    )
    assert items == []

    with pytest.raises(DomainError, match="closing date must be after start date"):
        await loans_service.create_loan(
            session,
            LoanCreate(
                household_id=1,
                name="Bad gold loan",
                type="gold",
                principal_paise=5_000_000,
                annual_rate_pct="10",
                start_on=date(2026, 3, 31),
                maturity_on=date(2026, 3, 31),
            ),
        )

    # Edit terms before any payment: changing start date re-derives closing (+11 months).
    updated = await loans_service.update_loan(
        session,
        loan.id,
        1,
        LoanUpdate(
            principal_paise=9_000_000,
            annual_rate_pct="12.25",
            start_on=date(2026, 2, 10),
        ),
    )
    assert updated.principal_paise == 9_000_000
    assert updated.remaining_total_paise == gold_remaining(
        9_000_000, "12.25", date(2026, 2, 10)
    )
    assert updated.annual_rate_pct == Decimal("12.25")
    assert updated.start_on == date(2026, 2, 10)
    assert updated.maturity_on == date(2027, 1, 10)

    # Explicit closing date is respected.
    updated = await loans_service.update_loan(
        session,
        loan.id,
        1,
        LoanUpdate(start_on=date(2026, 4, 1), maturity_on=date(2027, 3, 31)),
    )
    assert updated.start_on == date(2026, 4, 1)
    assert updated.maturity_on == date(2027, 3, 31)

    with pytest.raises(DomainError, match="closing date must be after start date"):
        await loans_service.update_loan(
            session,
            loan.id,
            1,
            LoanUpdate(start_on=date(2026, 4, 1), maturity_on=date(2026, 3, 31)),
        )

    # Closing records the actual closing date.
    closed = await loans_service.close_loan(
        session,
        loan.id,
        CloseLoanRequest(on=date(2027, 1, 5), closure_type="foreclosed"),
        household_id=1,
    )
    assert closed.status == "closed"
    assert closed.closed_on == date(2027, 1, 5)
    assert closed.closure_type == "foreclosed"


async def test_mark_next_emi_paid_records_scheduled_emis(session):
    session.add(Household(id=1, name="Test household"))
    await session.flush()
    loan = await loans_service.create_loan(
        session,
        LoanCreate(
            household_id=1,
            name="Two EMI loan",
            type="personal",
            principal_paise=100_000,
            annual_rate_pct="12",
            tenure_months=2,
            first_due_on=date(2027, 1, 5),
            opening_paid_instalments=0,
        ),
    )
    items = (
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
    assert len(items) == 2

    first = await loans_service.mark_next_emi_paid(session, loan.id, household_id=1)
    assert first.amount_paise == int(items[0].emi_paise)
    assert first.principal_paise == int(items[0].principal_paise)
    assert first.interest_paise == int(items[0].interest_paise)
    assert loan.outstanding_principal_paise == 100_000 - int(items[0].principal_paise)
    assert loan.remaining_total_paise == int(items[1].emi_paise)

    second = await loans_service.mark_next_emi_paid(session, loan.id, household_id=1)
    assert second.amount_paise == int(items[1].emi_paise)
    assert second.principal_paise == int(items[1].principal_paise)
    assert second.interest_paise == int(items[1].interest_paise)
    assert loan.outstanding_principal_paise == 0
    assert loan.remaining_total_paise == 0

    with pytest.raises(DomainError, match="no pending EMI to mark paid"):
        await loans_service.mark_next_emi_paid(session, loan.id, household_id=1)

    # Gold (bullet) loans have no EMI schedule.
    gold = await loans_service.create_loan(
        session,
        LoanCreate(
            household_id=1,
            name="Gold pledge",
            type="gold",
            principal_paise=500_000,
            annual_rate_pct="11",
            start_on=date(2026, 1, 15),
        ),
    )
    with pytest.raises(DomainError, match="no EMI schedule"):
        await loans_service.mark_next_emi_paid(session, gold.id, household_id=1)


async def test_regular_payment_and_prepayment_date_and_overpayment_guards(session):
    session.add(Household(id=1, name="Test household"))
    await session.flush()
    today = business_today()
    loan = await loans_service.create_loan(
        session,
        LoanCreate(
            household_id=1,
            name="Guarded loan",
            type="personal",
            principal_paise=12_000_000,
            annual_rate_pct="0",
            tenure_months=12,
            first_due_on=today - timedelta(days=30),
            opening_paid_instalments=0,
        ),
    )
    future = today + timedelta(days=1)
    with pytest.raises(DomainError, match="future"):
        await loans_service.record_payment(
            session,
            loan.id,
            PaymentCreate(amount_paise=1_000_000, on=future),
            household_id=1,
        )
    with pytest.raises(DomainError, match="future"):
        await loans_service.record_prepayment(
            session,
            loan.id,
            PrepaymentCreate(amount_paise=1_000_000, on=future),
            household_id=1,
        )
    with pytest.raises(DomainError, match="positive"):
        await loans_service.record_payment(
            session,
            loan.id,
            PaymentCreate(amount_paise=0, on=today),
            household_id=1,
        )
    with pytest.raises(DomainError, match="positive"):
        await loans_service.record_prepayment(
            session,
            loan.id,
            PrepaymentCreate(amount_paise=0, on=today),
            household_id=1,
        )

    first_on = today - timedelta(days=2)
    paid = await loans_service.record_payment(
        session,
        loan.id,
        PaymentCreate(amount_paise=1_000_000, on=first_on),
        household_id=1,
    )
    assert paid.on == first_on
    earlier = first_on - timedelta(days=1)
    with pytest.raises(DomainError, match="before the last payment date"):
        await loans_service.record_payment(
            session,
            loan.id,
            PaymentCreate(amount_paise=1_000_000, on=earlier),
            household_id=1,
        )
    with pytest.raises(DomainError, match="before the last payment date"):
        await loans_service.record_prepayment(
            session,
            loan.id,
            PrepaymentCreate(amount_paise=1_000_000, on=earlier),
            household_id=1,
        )
    outstanding = int(loan.outstanding_principal_paise)
    with pytest.raises(DomainError, match="exceed outstanding"):
        await loans_service.record_prepayment(
            session,
            loan.id,
            PrepaymentCreate(amount_paise=outstanding + 1, on=today),
            household_id=1,
        )
    assert int(loan.outstanding_principal_paise) == outstanding


async def test_loan_owner_must_belong_to_household(session):
    session.add_all(
        [
            Household(id=1, name="Household A"),
            Household(id=2, name="Household B"),
            Owner(household_id=1, name="Alice", active=True),
            Owner(household_id=2, name="Bob", active=True),
        ]
    )
    await session.flush()

    # Non-existent owner on create is rejected.
    with pytest.raises(DomainError, match="owner not found"):
        await loans_service.create_loan(
            session,
            LoanCreate(
                household_id=1,
                name="Unknown owner loan",
                type="personal",
                owner="Nobody",
                principal_paise=100_000,
            ),
        )

    # Another household's owner on create is rejected.
    with pytest.raises(DomainError, match="owner not found"):
        await loans_service.create_loan(
            session,
            LoanCreate(
                household_id=1,
                name="Cross-household owner loan",
                type="personal",
                owner="Bob",
                principal_paise=100_000,
            ),
        )

    # Valid household owner succeeds and is canonicalized.
    loan = await loans_service.create_loan(
        session,
        LoanCreate(
            household_id=1,
            name="Alice loan",
            type="personal",
            owner="  alice  ",
            principal_paise=100_000,
        ),
    )
    assert loan.owner == "Alice"

    # Unassigned (None / blank) owner succeeds and stores None.
    unassigned = await loans_service.create_loan(
        session,
        LoanCreate(
            household_id=1,
            name="Unassigned loan",
            type="personal",
            owner="   ",
            principal_paise=100_000,
        ),
    )
    assert unassigned.owner is None

    # Updating to a non-existent or cross-household owner is rejected without mutation.
    for invalid_owner in ("Nobody", "Bob"):
        with pytest.raises(DomainError, match="owner not found"):
            await loans_service.update_loan(
                session,
                loan.id,
                1,
                LoanUpdate(name="Should not apply", owner=invalid_owner),
            )
    refreshed = await session.get(Loan, loan.id)
    assert refreshed.name == "Alice loan"
    assert refreshed.owner == "Alice"

    # Updating unassigned loan to valid household owner canonicalizes the name.
    updated = await loans_service.update_loan(
        session, unassigned.id, 1, LoanUpdate(owner="ALICE")
    )
    assert updated.owner == "Alice"

    # Updating owner to None clears it.
    cleared = await loans_service.update_loan(
        session, updated.id, 1, LoanUpdate(owner=None)
    )
    assert cleared.owner is None


async def test_present_loans_next_due_on_variants(session):
    today = business_today()
    first_due = add_months(today, 1)

    # 1. Active instalment loan: next_due_on starts at EMI #1 and advances after a payment.
    emi_loan = await loans_service.create_loan(
        session,
        LoanCreate(
            household_id=1,
            type="personal",
            name="Instalment Loan",
            principal_paise=120_000_00,
            annual_rate_pct="12",
            tenure_months=12,
            first_due_on=first_due,
            opening_paid_instalments=0,
        ),
    )

    # 2. Active instalment loan with opening_paid_instalments: skips already-paid EMIs.
    in_progress = await loans_service.create_loan(
        session,
        LoanCreate(
            household_id=1,
            type="personal",
            name="In-Progress Loan",
            principal_paise=120_000_00,
            annual_rate_pct="12",
            tenure_months=12,
            first_due_on=first_due,
            opening_paid_instalments=3,
        ),
    )

    # 3. Active gold (bullet) loan: next_due_on is maturity_on.
    gold_start = date(today.year, today.month, 1)
    gold_maturity = add_months(gold_start, 11)
    gold_loan = await loans_service.create_loan(
        session,
        LoanCreate(
            household_id=1,
            type="gold",
            name="Gold Bullet Loan",
            principal_paise=50_000_00,
            annual_rate_pct="10",
            start_on=gold_start,
            maturity_on=gold_maturity,
        ),
    )

    # 4. Closed loan: next_due_on is None.
    closed_loan = await loans_service.create_loan(
        session,
        LoanCreate(
            household_id=1,
            type="personal",
            name="Closed Loan",
            principal_paise=50_000_00,
            annual_rate_pct="10",
            tenure_months=6,
            first_due_on=first_due,
            opening_paid_instalments=0,
        ),
    )
    await loans_service.close_loan(
        session,
        closed_loan.id,
        CloseLoanRequest(on=today, closure_type="paid_off"),
        household_id=1,
    )

    # 5. Active bullet non-gold loan with maturity_on.
    bullet_maturity = add_months(today, 6)
    bullet_loan = await loans_service.create_loan(
        session,
        LoanCreate(
            household_id=1,
            type="shop",
            name="Bullet Shop Loan",
            principal_paise=80_000_00,
            annual_rate_pct="0",
            tenure_months=0,
            maturity_on=bullet_maturity,
        ),
    )

    presented = await loans_service.present_loans(
        session, [emi_loan, in_progress, gold_loan, closed_loan, bullet_loan], today
    )
    by_id = {loan.id: loan for loan in presented}
    assert by_id[emi_loan.id].next_due_on == first_due
    assert by_id[in_progress.id].next_due_on == add_months(first_due, 3)
    assert by_id[gold_loan.id].next_due_on == gold_maturity
    assert by_id[closed_loan.id].next_due_on is None
    assert by_id[bullet_loan.id].next_due_on == bullet_maturity

    # Recording a regular payment advances next_due_on to EMI #2.
    await loans_service.mark_next_emi_paid(session, emi_loan.id, on=today, household_id=1)
    after_payment = await loans_service.present_loan(session, emi_loan, today)
    assert after_payment.next_due_on == add_months(first_due, 1)
