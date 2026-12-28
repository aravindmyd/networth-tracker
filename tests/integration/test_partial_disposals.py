"""Integration tests for quantity-aware partial disposals (#36)."""

from __future__ import annotations

from httpx import AsyncClient

PASSWORD = "WealthLedger#2026"


async def _register_with_csrf(client: AsyncClient) -> dict[str, str]:
    resp = await client.post(
        "/api/v1/auth/register",
        json={
            "household_name": "Disposals Test",
            "name": "Asha",
            "email": "disposals@example.com",
            "password": PASSWORD,
        },
    )
    assert resp.status_code == 200, resp.text
    token = client.cookies.get("wt_csrf")
    assert token
    return {"X-CSRF-Token": token}


async def test_partial_disposal_proportional_basis_and_final_sale(client: AsyncClient) -> None:
    headers = await _register_with_csrf(client)
    create = await client.post(
        "/api/v1/assets",
        json={
            "category": "other",
            "name": "Silver Bars",
            "invested_paise": 100_000,
            "current_value_paise": 140_000,
            "quantity_total": "10",
            "quantity_unit": "bars",
        },
        headers=headers,
    )
    assert create.status_code == 200, create.text
    asset_id = create.json()["id"]
    assert create.json()["quantity_total"] == "10"
    assert create.json()["quantity_unit"] == "bars"

    # Reject zero or excessive quantity_sold
    too_zero = await client.post(
        f"/api/v1/assets/{asset_id}/disposals",
        json={"proceeds_paise": 10_000, "quantity_sold": "0"},
        headers=headers,
    )
    assert too_zero.status_code == 400

    too_many = await client.post(
        f"/api/v1/assets/{asset_id}/disposals",
        json={"proceeds_paise": 100_000, "quantity_sold": "11"},
        headers=headers,
    )
    assert too_many.status_code == 400

    # Partial sale: sell 4 of 10 bars (40% cost basis = 40_000 paise)
    partial = await client.post(
        f"/api/v1/assets/{asset_id}/disposals",
        json={"proceeds_paise": 60_000, "expenses_paise": 1_000, "quantity_sold": "4"},
        headers=headers,
    )
    assert partial.status_code == 200, partial.text
    p_body = partial.json()
    assert p_body["cost_basis_paise"] == 40_000
    assert p_body["realised_gain_paise"] == 19_000
    assert p_body["remaining_quantity"] == "6"
    assert p_body["status"] == "active"

    after_partial = (await client.get(f"/api/v1/assets/{asset_id}")).json()
    assert after_partial["status"] == "active"
    assert after_partial["quantity_total"] == "6"
    assert after_partial["invested_paise"] == 60_000
    assert after_partial["current_value_paise"] == 84_000

    # Final sale: sell remaining 6 bars -> status becomes sold
    final = await client.post(
        f"/api/v1/assets/{asset_id}/disposals",
        json={"proceeds_paise": 90_000, "quantity_sold": "6"},
        headers=headers,
    )
    assert final.status_code == 200, final.text
    f_body = final.json()
    assert f_body["cost_basis_paise"] == 60_000
    assert f_body["realised_gain_paise"] == 30_000
    assert f_body["remaining_quantity"] == "0"
    assert f_body["status"] == "sold"


async def test_full_disposal_without_quantity_unchanged(client: AsyncClient) -> None:
    headers = await _register_with_csrf(client)
    create = await client.post(
        "/api/v1/assets",
        json={
            "category": "other",
            "name": "Vintage Camera",
            "invested_paise": 50_000,
            "current_value_paise": 70_000,
        },
        headers=headers,
    )
    assert create.status_code == 200, create.text
    asset_id = create.json()["id"]

    sold = await client.post(
        f"/api/v1/assets/{asset_id}/disposals",
        json={"proceeds_paise": 65_000},
        headers=headers,
    )
    assert sold.status_code == 200, sold.text
    body = sold.json()
    assert body["cost_basis_paise"] == 50_000
    assert body["realised_gain_paise"] == 15_000
    assert body["status"] == "sold"
