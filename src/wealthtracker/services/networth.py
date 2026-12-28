"""Net-worth aggregation service."""

from __future__ import annotations

from collections.abc import Sequence
from decimal import Decimal

from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from wealthtracker.domain.dates import business_today
from wealthtracker.domain.formatting import format_percent
from wealthtracker.domain.money import paise, round_paise
from wealthtracker.domain.networth import Liability, LiabilityBasis, emi_ratio, liability_total
from wealthtracker.models import (
    Asset,
    BusinessTransaction,
    CreditCard,
    CreditCardBill,
    Household,
    Loan,
)
from wealthtracker.services import assets as assets_service
from wealthtracker.services import income as income_service
from wealthtracker.services import loans as loans_service


async def household_includes_card_bills(session: AsyncSession, household_id: int) -> bool:
    flag = await session.scalar(
        select(Household.include_card_bills_in_liabilities).where(Household.id == household_id)
    )
    return bool(flag)


async def _card_bills_unpaid_paise(
    session: AsyncSession, household_id: int, selected_owners: list[str] | None
) -> int:
    """Return the unpaid remainder of every household credit card bill (all months)."""
    query = (
        select(func.sum(CreditCardBill.statement_amount_paise - CreditCardBill.paid_amount_paise))
        .join(CreditCard, CreditCard.id == CreditCardBill.credit_card_id)
        .where(
            CreditCardBill.household_id == household_id,
            CreditCardBill.statement_amount_paise > CreditCardBill.paid_amount_paise,
        )
    )
    if selected_owners is not None:
        lowered = [name.lower() for name in selected_owners]
        query = query.where(func.lower(CreditCard.owner).in_(lowered))
    return int(await session.scalar(query) or 0)


async def _asset_rows(
    session: AsyncSession, household_id: int, owners: Sequence[str] | None
) -> list[tuple[str, int, int]]:
    """Return ``(category, value_paise, invested_paise)`` rows.

    ``owners`` is ``None`` for the whole household. Otherwise rows cover only the selected
    members: non-business assets at the sum of their ``owner_allocations`` shares; business
    assets at the sum of their ledger capital balances / contributed investments.
    """
    if owners is None:
        rows = (
            await session.execute(
                select(
                    Asset.category,
                    func.coalesce(func.sum(Asset.current_value_paise), 0),
                    func.coalesce(func.sum(Asset.invested_paise), 0),
                )
                .where(Asset.household_id == household_id, Asset.status == "active")
                # Term deposits accrue daily and are computed below from details as of today.
                .where(Asset.category.not_in(["fd", "rd"]))
                # Never sum negative values (e.g. legacy bad rate overrides).
                .where(Asset.current_value_paise >= 0)
                # Live-priced jewellery with a missing metal rate is explicitly unavailable
                # (current_value_paise = 0) and excluded from net worth, snapshots and
                # allocation instead of reporting a misleading buy-price or zero value.
                .where(
                    or_(
                        Asset.category != "jewellery",
                        Asset.current_value_paise > 0,
                    )
                )
                .group_by(Asset.category)
                .order_by(func.sum(Asset.current_value_paise).desc())
            )
        ).all()
        today = business_today()
        household_aggregated: dict[str, tuple[int, int]] = {
            category: (int(value), int(invested))
            for category, value, invested in rows
        }
        deposit_assets = (
            (
                await session.execute(
                    select(Asset).where(
                        Asset.household_id == household_id,
                        Asset.status == "active",
                        Asset.category.in_(["fd", "rd"]),
                    )
                )
            )
            .scalars()
            .all()
        )
        for asset in deposit_assets:
            current_value, invested_value = assets_service.effective_asset_values(
                asset, today=today
            )
            if current_value < 0:
                continue
            previous_value, previous_invested = household_aggregated.get(
                asset.category, (0, 0)
            )
            household_aggregated[asset.category] = (
                previous_value + current_value,
                previous_invested + invested_value,
            )
        return sorted(
            [
                (category, value, invested)
                for category, (value, invested) in household_aggregated.items()
            ],
            key=lambda row: row[1],
            reverse=True,
        )

    selected = {name.strip().lower() for name in owners if name and name.strip()}
    if not selected:
        return []
    today = business_today()
    assets = (
        (
            await session.execute(
                select(Asset).where(Asset.household_id == household_id, Asset.status == "active")
            )
        )
        .scalars()
        .all()
    )
    aggregated: dict[str, tuple[int, int]] = {}
    for asset in assets:
        if asset.category == "business":
            # Business value for selected members is the sum of their ledger capital balances.
            transactions = (
                (
                    await session.execute(
                        select(BusinessTransaction).where(
                            BusinessTransaction.asset_id == asset.id
                        )
                    )
                )
                .scalars()
                .all()
            )
            capital = 0
            contributed = 0
            for txn in transactions:
                if (txn.owner or "").strip().lower() not in selected:
                    continue
                amount = int(txn.amount_paise)
                if txn.kind == "investment":
                    capital += amount
                    contributed += amount
                elif txn.kind == "profit":
                    capital += int(txn.reinvested_paise or 0)
                elif txn.kind == "capital_withdrawal":
                    capital -= amount
            if capital > 0:
                previous_value, previous_invested = aggregated.get("business", (0, 0))
                aggregated["business"] = (
                    previous_value + capital,
                    previous_invested + contributed,
                )
            continue

        share = Decimal(0)
        for key, value in (asset.owner_allocations or {}).items():
            if str(key).strip().lower() in selected and value not in (None, ""):
                share += Decimal(str(value))
        if share <= 0:
            continue
        current_value, invested_value = assets_service.effective_asset_values(
            asset, today=today
        )
        if current_value < 0:
            continue
        if asset.category == "jewellery" and current_value <= 0:
            continue
        value = int(
            round_paise(Decimal(current_value) * share / Decimal(100))
        )
        invested = int(
            round_paise(Decimal(invested_value) * share / Decimal(100))
        )
        previous_value, previous_invested = aggregated.get(asset.category, (0, 0))
        aggregated[asset.category] = (previous_value + value, previous_invested + invested)
    return sorted(
        [(category, value, invested) for category, (value, invested) in aggregated.items()],
        key=lambda row: row[1],
        reverse=True,
    )


async def compute_net_worth(
    session: AsyncSession,
    household_id: int,
    basis: LiabilityBasis = LiabilityBasis.REMAINING_TOTAL,
    owner: str | None = None,
    owners: Sequence[str] | None = None,
    include_card_bills: bool = False,
) -> dict:
    """Aggregate active assets and loans into a net-worth summary.

    With ``owner`` or ``owners`` (a custom view), assets are included at the selected members'
    shares (non-business ``owner_allocations``; business ledger capital), loans are limited to
    loans tagged to those members, and income is the sum of each selected owner's latest
    recorded month. With neither, the whole household is used (unassigned records included).

    ``include_card_bills`` adds the unpaid remainder of credit card bills (cards limited to the
    selected members when filtered) to liabilities; it is off for snapshots and exports.
    """
    selected_owners: list[str] | None = None
    if owners is not None:
        selected_owners = [str(name).strip() for name in owners if str(name).strip()] or None
    elif owner is not None and owner.strip():
        selected_owners = [owner.strip()]

    rows = await _asset_rows(session, household_id, selected_owners)
    assets_paise = sum(value for _, value, _ in rows)
    invested_paise = sum(invested for _, _, invested in rows)

    asset_lines = []
    for category, value, invested in rows:
        share = (Decimal(value) / Decimal(assets_paise) * 100) if assets_paise else Decimal(0)
        asset_lines.append(
            {
                "category": category,
                "value_paise": value,
                "invested_paise": invested,
                "share_pct": format_percent(share),
            }
        )

    loan_query = select(Loan).where(Loan.household_id == household_id, Loan.status == "active")
    if selected_owners is not None:
        lowered = [name.lower() for name in selected_owners]
        loan_query = loan_query.where(func.lower(Loan.owner).in_(lowered))
    loans = list((await session.execute(loan_query)).scalars().all())
    liabilities = []
    gold_as_of = (
        await loans_service.household_today(session, household_id)
        if any(loan.type == "gold" for loan in loans)
        else None
    )
    for loan in loans:
        principal_paise, remaining_paise = await loans_service.loan_balances(
            session, loan, gold_as_of
        )
        liabilities.append(
            Liability(
                principal=paise(principal_paise),
                remaining_total=paise(remaining_paise),
            )
        )
    card_bills_unpaid_paise = 0
    if include_card_bills:
        card_bills_unpaid_paise = await _card_bills_unpaid_paise(
            session, household_id, selected_owners
        )
    liabilities_paise = int(liability_total(liabilities, basis)) + card_bills_unpaid_paise
    monthly_emi_paise = sum(int(loan.emi_paise) for loan in loans)

    if selected_owners is None:
        income_paise = await income_service.income_for_networth(session, household_id)
    else:
        income_paise = await income_service.income_for_networth(
            session, household_id, owners=selected_owners
        )

    ratio = emi_ratio(paise(monthly_emi_paise), paise(income_paise))
    portfolio = await assets_service.portfolio_xirr(session, household_id, selected_owners)

    return {
        "household_id": household_id,
        "assets_paise": assets_paise,
        "liabilities_paise": liabilities_paise,
        "net_worth_paise": assets_paise - liabilities_paise,
        "invested_paise": invested_paise,
        "monthly_emi_paise": monthly_emi_paise,
        "monthly_income_paise": int(income_paise),
        "emi_ratio_pct": format_percent(ratio) if ratio is not None else None,
        "asset_lines": asset_lines,
        "card_bills_unpaid_paise": card_bills_unpaid_paise,
        **portfolio,
    }
