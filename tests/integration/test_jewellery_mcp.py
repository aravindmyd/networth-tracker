"""MCP asset serializer/tool parity for jewellery availability and purchase dates."""

from __future__ import annotations

import inspect
from datetime import date

from wealthtracker.mcp import server as mcp_server
from wealthtracker.models import Asset


def test_mcp_asset_dict_includes_availability_purchase_date_and_details():
    asset = Asset(
        id=7,
        household_id=1,
        category="jewellery",
        name="Platinum ring",
        owner_allocations={"Asha": 100},
        acquired_on=date(2024, 2, 1),
        invested_paise=5_000_000,
        current_value_paise=0,
        monthly_investment_paise=0,
        status="active",
        valuation_on=None,
        notes="Family ring",
        details={
            "metal_type": "platinum",
            "quality": "950",
            "weight_gms": "4",
        },
    )
    payload = mcp_server._asset_dict(asset)
    assert payload["acquired_on"] == "2024-02-01"
    assert payload["current_value_paise"] == 0
    assert payload["current_value_available"] is False
    assert "Platinum" in payload["valuation_message"]
    assert payload["details"]["weight_gms"] == "4"
    assert payload["monthly_investment_paise"] == 0
    assert "valuation_age_days" in payload
    assert "valuation_stale" in payload


def test_mcp_create_asset_accepts_purchase_date_and_details():
    params = inspect.signature(mcp_server.create_asset).parameters
    assert "acquired_on" in params
    assert "details" in params
