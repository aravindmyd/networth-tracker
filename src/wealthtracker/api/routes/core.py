"""Core REST routes: net worth, assets, loans."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from pydantic import StrictInt
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from wealthtracker import __version__
from wealthtracker.api.deps import get_current_household, get_session
from wealthtracker.config import Settings
from wealthtracker.models import Asset, Loan, LoanScheduleItem
from wealthtracker.schemas import (
    AssetCreate,
    AssetGroup,
    AssetOut,
    AssetOwnersUpdate,
    AssetStatusFilter,
    AssetUpdate,
    AssetXirrOut,
    BusinessSummaryOut,
    BusinessTransactionCreate,
    BusinessTransactionOut,
    CloseLoanRequest,
    DisposalCreate,
    EmiPaidRequest,
    InvestmentMemberLedgersOut,
    InvestmentSummaryOut,
    InvestmentTransactionCreate,
    InvestmentTransactionOut,
    LoanCreate,
    LoanOut,
    LoanUpdate,
    MetalPurchaseCreate,
    NetWorthOut,
    PaymentCreate,
    PaymentOut,
    PaymentUpdate,
    PrepaymentCreate,
    ScheduleItemOut,
    UnitsNavSnapshotOut,
    UnitsNavUpdate,
    ValuationCreate,
    ValuationOut,
    VersionOut,
)
from wealthtracker.services import app_updates as app_updates_service
from wealthtracker.services import assets as assets_service
from wealthtracker.services import investments as investments_service
from wealthtracker.services import loans as loans_service
from wealthtracker.services import networth as networth_service
from wealthtracker.services import views as views_service

router = APIRouter(prefix="/api/v1")
settings = Settings()


async def _get_asset(session: AsyncSession, asset_id: int, household_id: int) -> Asset:
    asset = await session.get(Asset, asset_id)
    if asset is None or asset.household_id != household_id:
        raise HTTPException(status_code=404, detail="asset not found")
    return asset


async def _get_loan(session: AsyncSession, loan_id: int, household_id: int) -> Loan:
    loan = await session.get(Loan, loan_id)
    if loan is None or loan.household_id != household_id:
        raise HTTPException(status_code=404, detail="loan not found")
    return loan


def _reject_owner_and_view(owner: str | None, view_id: int | None) -> None:
    if owner and owner.strip() and view_id is not None:
        raise HTTPException(status_code=400, detail="use either owner or view_id, not both")


@router.get("/version", response_model=VersionOut)
async def get_version(refresh: bool = False) -> VersionOut:
    """Public package version and cached latest-release check; security middleware marks it no-store."""
    result = await app_updates_service.fetch_latest_release(__version__, refresh=refresh)
    return VersionOut(
        version=__version__,
        latest_version=result.latest_version,
        release_url=result.release_url,
        update_available=result.update_available,
        release_check_status=result.release_check_status,
        release_check_error=result.release_check_error,
        checked_at=result.checked_at,
    )


@router.get("/networth", response_model=NetWorthOut)
async def get_networth(
    owner: str | None = None,
    view_id: int | None = None,
    household_id: int = Depends(get_current_household),
    session: AsyncSession = Depends(get_session),
) -> dict:
    _reject_owner_and_view(owner, view_id)
    include_card_bills = await networth_service.household_includes_card_bills(
        session, household_id
    )
    if view_id is not None:
        members = await views_service.view_members(session, view_id, household_id)
        return await networth_service.compute_net_worth(
            session, household_id, owners=members, include_card_bills=include_card_bills
        )
    return await networth_service.compute_net_worth(
        session, household_id, owner=owner, include_card_bills=include_card_bills
    )


@router.get("/assets", response_model=list[AssetOut])
async def list_assets(
    status: str = "active",
    owner: str | None = None,
    category: str | None = None,
    view_id: int | None = None,
    household_id: int = Depends(get_current_household),
    session: AsyncSession = Depends(get_session),
) -> list[AssetOut]:
    _reject_owner_and_view(owner, view_id)
    if view_id is not None:
        members = await views_service.view_members(session, view_id, household_id)
        return await assets_service.list_assets_for_owner(
            session,
            household_id,
            status,
            "",
            category,
            owners=members,
            stale_days=settings.stale_valuation_days,
        )
    return await assets_service.list_assets_for_owner(
        session,
        household_id,
        status,
        owner or "",
        category,
        stale_days=settings.stale_valuation_days,
    )


@router.get("/assets/xirr", response_model=AssetXirrOut)
async def get_asset_xirr(
    status: AssetStatusFilter = AssetStatusFilter.active,
    group: AssetGroup = AssetGroup.all,
    search: str | None = None,
    owner: str | None = None,
    view_id: int | None = None,
    household_id: int = Depends(get_current_household),
    session: AsyncSession = Depends(get_session),
) -> dict:
    """Filtered money-weighted XIRR for the Assets summary card.

    Scoped by owner/view plus the Assets page group pill, search query and status filter.
    Only active assets produce XIRR; sold/archived/all statuses return ``xirr_pct=null``
    and ``xirr_applicable=false`` with the matching asset count.
    """
    _reject_owner_and_view(owner, view_id)
    if view_id is not None:
        members = await views_service.view_members(session, view_id, household_id)
        return await assets_service.filtered_asset_xirr(
            session,
            household_id,
            status=status.value,
            group=group.value,
            search=search,
            owners=members,
        )
    return await assets_service.filtered_asset_xirr(
        session,
        household_id,
        status=status.value,
        group=group.value,
        search=search,
        owner=owner or "",
    )


@router.post("/assets", response_model=AssetOut)
async def create_asset(
    payload: AssetCreate,
    household_id: int = Depends(get_current_household),
    session: AsyncSession = Depends(get_session),
) -> AssetOut:
    payload = payload.model_copy(update={"household_id": household_id})
    asset = await assets_service.create_asset(session, payload)
    return assets_service.present_asset(
        asset, stale_days=settings.stale_valuation_days
    )


@router.get("/assets/{asset_id}", response_model=AssetOut)
async def get_asset(
    asset_id: int,
    household_id: int = Depends(get_current_household),
    session: AsyncSession = Depends(get_session),
) -> AssetOut:
    asset = await _get_asset(session, asset_id, household_id)
    return assets_service.present_asset(
        asset,
        xirr_pct=await assets_service.asset_xirr_pct(session, asset),
        stale_days=settings.stale_valuation_days,
    )


@router.patch("/assets/{asset_id}", response_model=AssetOut)
async def update_asset(
    asset_id: int,
    payload: AssetUpdate,
    household_id: int = Depends(get_current_household),
    session: AsyncSession = Depends(get_session),
) -> AssetOut:
    asset = await assets_service.update_asset(session, asset_id, household_id, payload)
    return assets_service.present_asset(
        asset, stale_days=settings.stale_valuation_days
    )


@router.get("/assets/{asset_id}/owners", response_model=AssetOut)
async def get_asset_owners(
    asset_id: int,
    household_id: int = Depends(get_current_household),
    session: AsyncSession = Depends(get_session),
) -> AssetOut:
    """Return the existing asset record including its canonical owner split."""
    asset = await _get_asset(session, asset_id, household_id)
    return assets_service.present_asset(
        asset,
        xirr_pct=await assets_service.asset_xirr_pct(session, asset),
        stale_days=settings.stale_valuation_days,
    )


@router.patch("/assets/{asset_id}/owners", response_model=AssetOut)
async def update_asset_owners(
    asset_id: int,
    payload: AssetOwnersUpdate | dict[str, StrictInt],
    household_id: int = Depends(get_current_household),
    session: AsyncSession = Depends(get_session),
) -> AssetOut:
    """Update an existing asset's owner split; accepts ``{owner_allocations: {...}}`` or a
    direct owner-name mapping (``{}`` marks the asset Unassigned)."""
    allocations = (
        payload.owner_allocations if isinstance(payload, AssetOwnersUpdate) else payload
    )
    asset = await assets_service.update_asset_owners(
        session, asset_id, household_id, allocations
    )
    return assets_service.present_asset(
        asset,
        xirr_pct=await assets_service.asset_xirr_pct(session, asset),
        stale_days=settings.stale_valuation_days,
    )


@router.get("/assets/{asset_id}/valuations", response_model=list[ValuationOut])
async def list_valuations(
    asset_id: int,
    household_id: int = Depends(get_current_household),
    session: AsyncSession = Depends(get_session),
):
    return await assets_service.list_valuations(session, asset_id, household_id)


@router.post("/assets/{asset_id}/metal-purchases", response_model=AssetOut)
async def add_metal_purchase(
    asset_id: int,
    payload: MetalPurchaseCreate,
    household_id: int = Depends(get_current_household),
    session: AsyncSession = Depends(get_session),
) -> AssetOut:
    asset = await assets_service.add_metal_purchase(session, asset_id, household_id, payload)
    return assets_service.present_asset(
        asset,
        xirr_pct=await assets_service.asset_xirr_pct(session, asset),
        stale_days=settings.stale_valuation_days,
    )


@router.delete("/assets/{asset_id}/metal-purchases/{purchase_id}", response_model=AssetOut)
async def remove_metal_purchase(
    asset_id: int,
    purchase_id: int,
    household_id: int = Depends(get_current_household),
    session: AsyncSession = Depends(get_session),
) -> AssetOut:
    asset = await assets_service.remove_metal_purchase(
        session, asset_id, purchase_id, household_id
    )
    return assets_service.present_asset(
        asset,
        xirr_pct=await assets_service.asset_xirr_pct(session, asset),
        stale_days=settings.stale_valuation_days,
    )


@router.get("/assets/{asset_id}/business", response_model=BusinessSummaryOut)
async def get_business_summary(
    asset_id: int,
    household_id: int = Depends(get_current_household),
    session: AsyncSession = Depends(get_session),
) -> dict:
    return await assets_service.get_business_summary(session, asset_id, household_id)


@router.post("/assets/{asset_id}/business-transactions", response_model=BusinessTransactionOut)
async def add_business_transaction(
    asset_id: int,
    payload: BusinessTransactionCreate,
    household_id: int = Depends(get_current_household),
    session: AsyncSession = Depends(get_session),
):
    return await assets_service.add_business_transaction(session, asset_id, household_id, payload)


@router.patch(
    "/assets/{asset_id}/business-transactions/{transaction_id}",
    response_model=BusinessTransactionOut,
)
async def update_business_transaction(
    asset_id: int,
    transaction_id: int,
    payload: BusinessTransactionCreate,
    household_id: int = Depends(get_current_household),
    session: AsyncSession = Depends(get_session),
):
    return await assets_service.update_business_transaction(
        session, asset_id, transaction_id, household_id, payload
    )


@router.delete("/assets/{asset_id}/business-transactions/{transaction_id}")
async def delete_business_transaction(
    asset_id: int,
    transaction_id: int,
    household_id: int = Depends(get_current_household),
    session: AsyncSession = Depends(get_session),
) -> dict[str, str]:
    await assets_service.remove_business_transaction(session, asset_id, transaction_id, household_id)
    return {"status": "removed"}


@router.get("/assets/{asset_id}/investment", response_model=InvestmentSummaryOut)
async def get_investment_summary(
    asset_id: int,
    household_id: int = Depends(get_current_household),
    session: AsyncSession = Depends(get_session),
) -> dict:
    return await investments_service.get_investment_summary(session, asset_id, household_id)


@router.get(
    "/assets/{asset_id}/investment-ledger", response_model=InvestmentMemberLedgersOut
)
@router.get(
    "/assets/{asset_id}/investment-ledger/member-ledgers",
    response_model=InvestmentMemberLedgersOut,
)
async def get_investment_member_ledgers(
    asset_id: int,
    owner: str | None = None,
    household_id: int = Depends(get_current_household),
    session: AsyncSession = Depends(get_session),
) -> dict:
    """Read derived per-member investment sub-ledgers for the asset ledger."""
    return await investments_service.get_investment_member_ledgers(
        session, asset_id, household_id, owner=owner
    )


@router.post(
    "/assets/{asset_id}/investment-transactions", response_model=InvestmentTransactionOut
)
async def add_investment_transaction(
    asset_id: int,
    payload: InvestmentTransactionCreate,
    household_id: int = Depends(get_current_household),
    session: AsyncSession = Depends(get_session),
):
    transaction = await investments_service.add_investment_transaction(
        session, asset_id, household_id, payload
    )
    summary = await investments_service.get_investment_summary(session, asset_id, household_id)
    return next(row for row in summary["transactions"] if row["id"] == transaction.id)


@router.patch(
    "/assets/{asset_id}/investment-transactions/{transaction_id}",
    response_model=InvestmentTransactionOut,
)
async def update_investment_transaction(
    asset_id: int,
    transaction_id: int,
    payload: InvestmentTransactionCreate,
    household_id: int = Depends(get_current_household),
    session: AsyncSession = Depends(get_session),
):
    transaction = await investments_service.update_investment_transaction(
        session, asset_id, transaction_id, household_id, payload
    )
    summary = await investments_service.get_investment_summary(session, asset_id, household_id)
    return next(row for row in summary["transactions"] if row["id"] == transaction.id)


@router.delete("/assets/{asset_id}/investment-transactions/{transaction_id}")
async def delete_investment_transaction(
    asset_id: int,
    transaction_id: int,
    household_id: int = Depends(get_current_household),
    session: AsyncSession = Depends(get_session),
) -> dict[str, str]:
    await investments_service.remove_investment_transaction(
        session, asset_id, transaction_id, household_id
    )
    return {"status": "removed"}


@router.get("/assets/{asset_id}/units-nav", response_model=list[UnitsNavSnapshotOut])
async def list_units_nav_history(
    asset_id: int,
    household_id: int = Depends(get_current_household),
    session: AsyncSession = Depends(get_session),
) -> list[dict]:
    """Units/NAV valuation snapshots (newest first) for a stocks/mutual-fund asset."""
    return await investments_service.get_units_nav_history(session, asset_id, household_id)


@router.post("/assets/{asset_id}/units-nav", response_model=AssetOut)
async def update_units_nav(
    asset_id: int,
    payload: UnitsNavUpdate,
    household_id: int = Depends(get_current_household),
    session: AsyncSession = Depends(get_session),
) -> AssetOut:
    """Record a stocks/mutual-fund valuation from units × NAV per unit."""
    asset = await investments_service.record_units_nav_update(
        session, asset_id, household_id, payload
    )
    return assets_service.present_asset(
        asset,
        xirr_pct=await assets_service.asset_xirr_pct(session, asset),
        stale_days=settings.stale_valuation_days,
    )


@router.post("/assets/{asset_id}/valuations")
async def record_valuation(
    asset_id: int,
    payload: ValuationCreate,
    household_id: int = Depends(get_current_household),
    session: AsyncSession = Depends(get_session),
) -> dict:
    await _get_asset(session, asset_id, household_id)
    valuation = await assets_service.record_valuation(
        session, asset_id, payload, household_id=household_id
    )
    return {"id": valuation.id, "value_paise": valuation.value_paise}


@router.post("/assets/{asset_id}/disposals")
async def dispose_asset(
    asset_id: int,
    payload: DisposalCreate,
    household_id: int = Depends(get_current_household),
    session: AsyncSession = Depends(get_session),
) -> dict:
    await _get_asset(session, asset_id, household_id)
    disposal = await assets_service.dispose_asset(
        session, asset_id, payload, household_id=household_id
    )
    asset = await _get_asset(session, asset_id, household_id)
    gain = disposal.proceeds_paise - disposal.expenses_paise - disposal.cost_basis_paise
    return {
        "id": disposal.id,
        "cost_basis_paise": disposal.cost_basis_paise,
        "quantity_sold": str(disposal.quantity_sold) if disposal.quantity_sold is not None else None,
        "remaining_quantity": str(asset.quantity_total) if asset.quantity_total is not None else None,
        "realised_gain_paise": gain,
        "status": asset.status,
    }


@router.get("/loans", response_model=list[LoanOut])
async def list_loans(
    status: str = "active",
    owner: str | None = None,
    type: str | None = None,
    view_id: int | None = None,
    household_id: int = Depends(get_current_household),
    session: AsyncSession = Depends(get_session),
) -> list[LoanOut]:
    _reject_owner_and_view(owner, view_id)
    owner_names: list[str] | None = None
    if view_id is not None:
        owner_names = [
            name.lower() for name in await views_service.view_members(session, view_id, household_id)
        ]
    elif owner and owner.strip():
        owner_names = [owner.strip().lower()]
    query = select(Loan).where(Loan.household_id == household_id)
    if status != "all":
        query = query.where(Loan.status == status)
    if owner_names is not None:
        query = query.where(func.lower(Loan.owner).in_(owner_names))
    if type and type.strip():
        query = query.where(Loan.type == type.strip().lower())
    query = query.order_by(Loan.remaining_total_paise.desc())
    loans = list((await session.execute(query)).scalars().all())
    # Read-only presentation: never mutate ORM rows during GETs (concurrent reads would
    # otherwise autoflush competing UPDATEs and can deadlock under PostgreSQL).
    as_of = await loans_service.household_today(session, household_id)
    presented = [
        await loans_service.present_loan(session, loan, as_of) for loan in loans
    ]
    presented.sort(key=lambda loan: -int(loan.remaining_total_paise))
    return presented


@router.post("/loans", response_model=LoanOut)
async def create_loan(
    payload: LoanCreate,
    household_id: int = Depends(get_current_household),
    session: AsyncSession = Depends(get_session),
) -> Loan:
    payload = payload.model_copy(update={"household_id": household_id})
    return await loans_service.create_loan(session, payload)


@router.get("/loans/{loan_id}", response_model=LoanOut)
async def get_loan(
    loan_id: int,
    household_id: int = Depends(get_current_household),
    session: AsyncSession = Depends(get_session),
) -> LoanOut:
    loan = await _get_loan(session, loan_id, household_id)
    as_of = await loans_service.household_today(session, household_id)
    return await loans_service.present_loan(session, loan, as_of)


@router.patch("/loans/{loan_id}", response_model=LoanOut)
async def update_loan(
    loan_id: int,
    payload: LoanUpdate,
    household_id: int = Depends(get_current_household),
    session: AsyncSession = Depends(get_session),
) -> LoanOut:
    loan = await loans_service.update_loan(session, loan_id, household_id, payload)
    as_of = await loans_service.household_today(session, household_id)
    return await loans_service.present_loan(session, loan, as_of)


@router.get("/loans/{loan_id}/payments", response_model=list[PaymentOut])
async def list_payments(
    loan_id: int,
    household_id: int = Depends(get_current_household),
    session: AsyncSession = Depends(get_session),
):
    return await loans_service.list_payments(session, loan_id, household_id)


@router.get("/loans/{loan_id}/schedule", response_model=list[ScheduleItemOut])
async def loan_schedule(
    loan_id: int,
    household_id: int = Depends(get_current_household),
    session: AsyncSession = Depends(get_session),
):
    await _get_loan(session, loan_id, household_id)
    return list(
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


@router.patch("/loans/{loan_id}/payments/{payment_id}", response_model=PaymentOut)
async def update_loan_payment(
    loan_id: int,
    payment_id: int,
    payload: PaymentUpdate,
    household_id: int = Depends(get_current_household),
    session: AsyncSession = Depends(get_session),
) -> PaymentOut:
    payment = await loans_service.update_loan_payment(
        session, loan_id, payment_id, household_id, payload
    )
    return PaymentOut.model_validate(payment)


@router.patch("/loans/{loan_id}/prepayments/{payment_id}", response_model=PaymentOut)
async def update_loan_prepayment(
    loan_id: int,
    payment_id: int,
    payload: PaymentUpdate,
    household_id: int = Depends(get_current_household),
    session: AsyncSession = Depends(get_session),
) -> PaymentOut:
    payment = await loans_service.update_loan_payment(
        session, loan_id, payment_id, household_id, payload, prepayment_only=True
    )
    return PaymentOut.model_validate(payment)


@router.delete("/loans/{loan_id}/payments/{payment_id}", response_model=LoanOut)
async def delete_loan_payment(
    loan_id: int,
    payment_id: int,
    household_id: int = Depends(get_current_household),
    session: AsyncSession = Depends(get_session),
) -> LoanOut:
    loan = await loans_service.remove_loan_payment(session, loan_id, payment_id, household_id)
    as_of = await loans_service.household_today(session, household_id)
    return await loans_service.present_loan(session, loan, as_of)


@router.delete("/loans/{loan_id}/prepayments/{payment_id}", response_model=LoanOut)
async def delete_loan_prepayment(
    loan_id: int,
    payment_id: int,
    household_id: int = Depends(get_current_household),
    session: AsyncSession = Depends(get_session),
) -> LoanOut:
    loan = await loans_service.remove_loan_payment(
        session, loan_id, payment_id, household_id, prepayment_only=True
    )
    as_of = await loans_service.household_today(session, household_id)
    return await loans_service.present_loan(session, loan, as_of)


@router.post("/loans/{loan_id}/payments")
async def record_payment(
    loan_id: int,
    payload: PaymentCreate,
    household_id: int = Depends(get_current_household),
    session: AsyncSession = Depends(get_session),
) -> dict:
    await _get_loan(session, loan_id, household_id)
    payment = await loans_service.record_payment(
        session, loan_id, payload, household_id=household_id
    )
    return {"id": payment.id, "amount_paise": payment.amount_paise}


@router.post("/loans/{loan_id}/emi-paid")
async def mark_emi_paid(
    loan_id: int,
    payload: EmiPaidRequest | None = None,
    household_id: int = Depends(get_current_household),
    session: AsyncSession = Depends(get_session),
) -> dict:
    """Record the next unpaid scheduled EMI (quick "Mark EMI paid" action)."""
    await _get_loan(session, loan_id, household_id)
    payment = await loans_service.mark_next_emi_paid(
        session,
        loan_id,
        on=payload.on if payload else None,
        household_id=household_id,
    )
    return {
        "id": payment.id,
        "on": payment.on,
        "amount_paise": payment.amount_paise,
        "principal_paise": payment.principal_paise,
        "interest_paise": payment.interest_paise,
    }


@router.post("/loans/{loan_id}/prepayments")
async def record_prepayment(
    loan_id: int,
    payload: PrepaymentCreate,
    household_id: int = Depends(get_current_household),
    session: AsyncSession = Depends(get_session),
) -> dict:
    await _get_loan(session, loan_id, household_id)
    payment = await loans_service.record_prepayment(
        session, loan_id, payload, household_id=household_id
    )
    return {"id": payment.id, "amount_paise": payment.amount_paise}


@router.post("/loans/{loan_id}/close", response_model=LoanOut)
async def close_loan(
    loan_id: int,
    payload: CloseLoanRequest,
    household_id: int = Depends(get_current_household),
    session: AsyncSession = Depends(get_session),
) -> LoanOut:
    await _get_loan(session, loan_id, household_id)
    loan = await loans_service.close_loan(
        session, loan_id, payload, household_id=household_id
    )
    return await loans_service.present_loan(session, loan)


@router.delete("/loans/{loan_id}")
async def delete_loan(
    loan_id: int,
    household_id: int = Depends(get_current_household),
    session: AsyncSession = Depends(get_session),
) -> dict[str, str]:
    await loans_service.remove_loan(session, loan_id, household_id)
    return {"status": "removed"}
