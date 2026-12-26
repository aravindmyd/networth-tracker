from wealthtracker.domain.networth import LiabilityBasis
from wealthtracker.models import Asset, Household, IncomeRecord, Loan
from wealthtracker.services import networth as networth_service


async def test_networth_totals(session):
    session.add(Household(id=1, name="Test household"))
    await session.flush()

    session.add(
        Asset(
            household_id=1,
            category="business",
            name="CBE Shop",
            invested_paise=880_000_000,
            current_value_paise=1_144_000_000,
            status="active",
        )
    )
    session.add(
        Asset(
            household_id=1,
            category="gold",
            name="Gold 22K",
            invested_paise=32_846_500,
            current_value_paise=35_952_000,
            status="active",
        )
    )
    session.add(
        Loan(
            household_id=1,
            type="shop",
            name="Axis Shop Loan",
            principal_paise=190_000_000,
            outstanding_principal_paise=180_000_000,
            remaining_total_paise=269_455_200,
            emi_paise=4_811_700,
            status="active",
        )
    )
    session.add(IncomeRecord(household_id=1, month="2026-12", take_home_paise=23_843_400))
    await session.commit()

    result = await networth_service.compute_net_worth(session, 1)

    assert result["assets_paise"] == 1_144_000_000 + 35_952_000
    assert result["liabilities_paise"] == 269_455_200
    assert result["net_worth_paise"] == (1_144_000_000 + 35_952_000) - 269_455_200
    assert result["invested_paise"] == 880_000_000 + 32_846_500
    assert result["monthly_emi_paise"] == 4_811_700
    assert result["monthly_income_paise"] == 23_843_400
    assert result["emi_ratio_pct"] == "20.2%"
    assert len(result["asset_lines"]) == 2


async def test_networth_principal_basis(session):
    session.add(Household(id=1, name="Test household"))
    await session.flush()
    session.add(
        Loan(
            household_id=1,
            type="personal",
            name="P",
            principal_paise=100_000_000,
            outstanding_principal_paise=90_000_000,
            remaining_total_paise=110_000_000,
            status="active",
        )
    )
    await session.commit()

    remaining = await networth_service.compute_net_worth(session, 1, LiabilityBasis.REMAINING_TOTAL)
    principal = await networth_service.compute_net_worth(session, 1, LiabilityBasis.PRINCIPAL)
    assert remaining["liabilities_paise"] == 110_000_000
    assert principal["liabilities_paise"] == 90_000_000


async def test_networth_excludes_negative_asset_values(session):
    session.add(Household(id=1, name="Test household"))
    await session.flush()
    session.add(
        Asset(
            household_id=1,
            category="gold",
            name="Bad negative gold",
            invested_paise=500_000,
            current_value_paise=-100_000,
            status="active",
            owner_allocations={"Asha": 100},
        )
    )
    await session.commit()
    result = await networth_service.compute_net_worth(session, 1)
    assert result["assets_paise"] == 0
    assert result["invested_paise"] == 0
    assert result["asset_lines"] == []
    filtered = await networth_service.compute_net_worth(session, 1, owner="Asha")
    assert filtered["assets_paise"] == 0
    assert filtered["invested_paise"] == 0
