from datetime import date

import pytest

from wealthtracker.models import Asset, Household, Loan
from wealthtracker.schemas import (
    AssetCreate,
    CloseLoanRequest,
    DisposalCreate,
    LoanCreate,
    PaymentCreate,
    PrepaymentCreate,
    ValuationCreate,
)
from wealthtracker.services import assets as assets_service
from wealthtracker.services import loans as loans_service
from wealthtracker.services.errors import NotFoundError


async def test_asset_mutation_helpers_enforce_household_id(session):
    session.add_all(
        [
            Household(id=1, name="Household A"),
            Household(id=2, name="Household B"),
        ]
    )
    await session.flush()

    asset = await assets_service.create_asset(
        session,
        AssetCreate(
            household_id=1,
            name="Cash Reserve",
            category="cash",
            invested_paise=100_000,
            current_value_paise=100_000,
        ),
    )

    with pytest.raises(NotFoundError, match="asset not found"):
        await assets_service.record_valuation(
            session,
            asset.id,
            ValuationCreate(value_paise=250_000, on=date(2026, 1, 10)),
            household_id=2,
        )

    with pytest.raises(NotFoundError, match="asset not found"):
        await assets_service.dispose_asset(
            session,
            asset.id,
            DisposalCreate(proceeds_paise=250_000, on=date(2026, 1, 10)),
            household_id=2,
        )

    refreshed = await session.get(Asset, asset.id)
    assert refreshed is not None
    assert refreshed.status == "active"
    assert refreshed.current_value_paise == 100_000


async def test_loan_mutation_helpers_enforce_household_id(session):
    session.add_all(
        [
            Household(id=1, name="Household A"),
            Household(id=2, name="Household B"),
        ]
    )
    await session.flush()

    loan = await loans_service.create_loan(
        session,
        LoanCreate(
            household_id=1,
            name="Household A Loan",
            type="personal",
            principal_paise=1_200_000,
            annual_rate_pct="12",
            tenure_months=12,
            first_due_on=date(2026, 1, 5),
            opening_paid_instalments=0,
        ),
    )

    with pytest.raises(NotFoundError, match="loan not found"):
        await loans_service.record_payment(
            session,
            loan.id,
            PaymentCreate(amount_paise=100_000, on=date(2026, 1, 5)),
            household_id=2,
        )

    with pytest.raises(NotFoundError, match="loan not found"):
        await loans_service.mark_next_emi_paid(
            session,
            loan.id,
            on=date(2026, 1, 5),
            household_id=2,
        )

    with pytest.raises(NotFoundError, match="loan not found"):
        await loans_service.record_prepayment(
            session,
            loan.id,
            PrepaymentCreate(amount_paise=100_000, on=date(2026, 1, 10)),
            household_id=2,
        )

    with pytest.raises(NotFoundError, match="loan not found"):
        await loans_service.close_loan(
            session,
            loan.id,
            CloseLoanRequest(on=date(2026, 1, 10)),
            household_id=2,
        )

    refreshed = await session.get(Loan, loan.id)
    assert refreshed is not None
    assert refreshed.status == "active"
    assert refreshed.outstanding_principal_paise == 1_200_000
    assert await loans_service.list_payments(session, loan.id, 1) == []
