"""Credit cards and monthly bills REST routes."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Response
from sqlalchemy.ext.asyncio import AsyncSession

from wealthtracker.api.deps import get_current_household, get_current_session, get_session
from wealthtracker.config import Settings
from wealthtracker.models import User, UserSession
from wealthtracker.schemas import (
    CreditCardBillMarkPaid,
    CreditCardBillOut,
    CreditCardBillSplitOut,
    CreditCardBillSplitUpdate,
    CreditCardBillStatus,
    CreditCardBillUpsert,
    CreditCardCreate,
    CreditCardOut,
    CreditCardStatementPasswordOut,
    CreditCardStatus,
    CreditCardUpdate,
)
from wealthtracker.services import credit_cards as credit_cards_service

router = APIRouter(prefix="/api/v1", tags=["credit-cards"])
settings = Settings()


@router.get("/credit-cards", response_model=list[CreditCardOut])
async def list_credit_cards(
    status: CreditCardStatus | None = None,
    household_id: int = Depends(get_current_household),
    session: AsyncSession = Depends(get_session),
) -> list[CreditCardOut]:
    return await credit_cards_service.list_cards(session, household_id, status=status)


@router.post("/credit-cards", response_model=CreditCardOut)
async def create_credit_card(
    payload: CreditCardCreate,
    household_id: int = Depends(get_current_household),
    session: AsyncSession = Depends(get_session),
) -> CreditCardOut:
    return await credit_cards_service.create_card(
        session, household_id, payload, secret_key=settings.secret_key
    )


@router.patch("/credit-cards/{card_id}", response_model=CreditCardOut)
async def update_credit_card(
    card_id: int,
    payload: CreditCardUpdate,
    household_id: int = Depends(get_current_household),
    session: AsyncSession = Depends(get_session),
) -> CreditCardOut:
    return await credit_cards_service.update_card(
        session, household_id, card_id, payload, secret_key=settings.secret_key
    )


@router.delete("/credit-cards/{card_id}")
async def delete_credit_card(
    card_id: int,
    household_id: int = Depends(get_current_household),
    session: AsyncSession = Depends(get_session),
) -> dict[str, str]:
    await credit_cards_service.delete_card(session, household_id, card_id)
    return {"status": "removed"}


@router.get(
    "/credit-cards/{card_id}/statement-password",
    response_model=CreditCardStatementPasswordOut,
)
async def reveal_statement_password(
    card_id: int,
    response: Response,
    pair: tuple[User, UserSession] = Depends(get_current_session),
    session: AsyncSession = Depends(get_session),
) -> CreditCardStatementPasswordOut:
    response.headers["Cache-Control"] = "no-store"
    user, _ = pair
    password = await credit_cards_service.get_statement_password(
        session, card_id, user.household_id, settings.secret_key
    )
    return CreditCardStatementPasswordOut(statement_password=password)


@router.get("/credit-card-bills", response_model=list[CreditCardBillOut])
async def list_credit_card_bills(
    billing_month: str | None = None,
    status: CreditCardBillStatus | None = None,
    household_id: int = Depends(get_current_household),
    session: AsyncSession = Depends(get_session),
) -> list[CreditCardBillOut]:
    return await credit_cards_service.list_bills(
        session, household_id, billing_month=billing_month, status=status
    )


@router.put(
    "/credit-cards/{card_id}/bills/{billing_month}",
    response_model=CreditCardBillOut,
)
async def upsert_credit_card_bill(
    card_id: int,
    billing_month: str,
    payload: CreditCardBillUpsert,
    household_id: int = Depends(get_current_household),
    session: AsyncSession = Depends(get_session),
) -> CreditCardBillOut:
    return await credit_cards_service.upsert_bill(
        session, household_id, card_id, billing_month, payload
    )


@router.post("/credit-card-bills/{bill_id}/pay", response_model=CreditCardBillOut)
async def pay_credit_card_bill(
    bill_id: int,
    payload: CreditCardBillMarkPaid,
    household_id: int = Depends(get_current_household),
    session: AsyncSession = Depends(get_session),
) -> CreditCardBillOut:
    return await credit_cards_service.mark_bill_paid(
        session,
        household_id,
        bill_id,
        paid_amount_paise=payload.paid_amount_paise,
        paid_on=payload.paid_on,
        paid_via_app=payload.paid_via_app,
        paid_from_asset_id=payload.paid_from_asset_id,
    )


@router.patch(
    "/credit-card-bills/{bill_id}/splits/{split_id}",
    response_model=CreditCardBillSplitOut,
)
async def toggle_credit_card_bill_split(
    bill_id: int,
    split_id: int,
    payload: CreditCardBillSplitUpdate,
    household_id: int = Depends(get_current_household),
    session: AsyncSession = Depends(get_session),
) -> CreditCardBillSplitOut:
    return await credit_cards_service.toggle_split_reimbursed(
        session, household_id, bill_id, split_id, payload.reimbursed
    )


@router.delete("/credit-card-bills/{bill_id}")
async def delete_credit_card_bill(
    bill_id: int,
    household_id: int = Depends(get_current_household),
    session: AsyncSession = Depends(get_session),
) -> dict[str, str]:
    await credit_cards_service.delete_bill(session, household_id, bill_id)
    return {"status": "removed"}
