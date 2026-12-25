"""Net-worth aggregation service."""

from __future__ import annotations

from decimal import Decimal

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from wealthtracker.domain.formatting import format_percent
from wealthtracker.domain.networth import Liability, LiabilityBasis, emi_ratio, liability_total
from wealthtracker.models import Asset, IncomeRecord, Loan


async def compute_net_worth(
    session: AsyncSession, household_id: int, basis: LiabilityBasis = LiabilityBasis.REMAINING_TOTAL
) -> dict:
    """Aggregate active assets and loans into a net-worth summary."""
    asset_rows = (
        await session.execute(
            select(
                Asset.category,
                func.coalesce(func.sum(Asset.current_value_paise), 0),
                func.coalesce(func.sum(Asset.invested_paise), 0),
            )
            .where(Asset.household_id == household_id, Asset.status == "active")
            .group_by(Asset.category)
            .order_by(func.sum(Asset.current_value_paise).desc())
        )
    ).all()

    assets_paise = sum(int(row[1]) for row in asset_rows)
    invested_paise = sum(int(row[2]) for row in asset_rows)

    asset_lines = []
    for category, value, invested in asset_rows:
        share = (Decimal(int(value)) / Decimal(assets_paise) * 100) if assets_paise else Decimal(0)
        asset_lines.append(
            {
                "category": category,
                "value_paise": int(value),
                "invested_paise": int(invested),
                "share_pct": format_percent(share),
            }
        )

    loans = (
        (await session.execute(select(Loan).where(Loan.household_id == household_id, Loan.status == "active")))
        .scalars()
        .all()
    )
    liabilities = [
        Liability(principal=loan.outstanding_principal_paise, remaining_total=loan.remaining_total_paise)
        for loan in loans
    ]
    liabilities_paise = int(liability_total(liabilities, basis))
    monthly_emi_paise = sum(int(loan.emi_paise) for loan in loans)

    income_paise = (
        await session.scalar(
            select(IncomeRecord.take_home_paise)
            .where(IncomeRecord.household_id == household_id)
            .order_by(IncomeRecord.month.desc())
            .limit(1)
        )
    ) or 0

    ratio = emi_ratio(monthly_emi_paise, income_paise)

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
    }
