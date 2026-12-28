"""Integration tests for bank/cash transaction ledger and balance reconciliation (#34)."""

from __future__ import annotations

from httpx import AsyncClient

PASSWORD = "WealthLedger#2026"


async def _register_with_csrf(client: AsyncClient) -> dict[str, str]:
    resp = await client.post(
        "/api/v1/auth/register",
        json={
            "household_name": "Cash Ledger Test",
            "name": "Asha",
            "email": "cashledger@example.com",
            "password": PASSWORD,
        },
    )
    assert resp.status_code == 200, resp.text
    token = client.cookies.get("wt_csrf")
    assert token
    return {"X-CSRF-Token": token}


async def test_cash_ledger_crud_replay_and_filters(client: AsyncClient) -> None:
    headers = await _register_with_csrf(client)
    bank = await client.post(
        "/api/v1/assets",
        json={
            "category": "bank",
            "name": "Primary Savings",
            "invested_paise": 0,
            "current_value_paise": 0,
        },
        headers=headers,
    )
    assert bank.status_code == 200, bank.text
    asset_id = bank.json()["id"]

    # Opening balance: +100_000
    opening = await client.post(
        f"/api/v1/assets/{asset_id}/cash-transactions",
        json={"kind": "opening", "amount_paise": 100_000, "on": "2026-12-01"},
        headers=headers,
    )
    assert opening.status_code == 200, opening.text

    # Deposit: +50_000
    dep = await client.post(
        f"/api/v1/assets/{asset_id}/cash-transactions",
        json={
            "kind": "deposit",
            "amount_paise": 50_000,
            "on": "2026-12-05",
            "counterparty": "Employer",
        },
        headers=headers,
    )
    assert dep.status_code == 200, dep.text
    dep_id = dep.json()["id"]

    # Withdrawal: -20_000
    wd = await client.post(
        f"/api/v1/assets/{asset_id}/cash-transactions",
        json={"kind": "withdrawal", "amount_paise": 20_000, "on": "2026-12-10"},
        headers=headers,
    )
    assert wd.status_code == 200, wd.text

    # Interest: +5_000
    intr = await client.post(
        f"/api/v1/assets/{asset_id}/cash-transactions",
        json={"kind": "interest", "amount_paise": 5_000, "on": "2026-12-15"},
        headers=headers,
    )
    assert intr.status_code == 200, intr.text

    # Adjustment: -2_000
    adj = await client.post(
        f"/api/v1/assets/{asset_id}/cash-transactions",
        json={"kind": "adjustment", "amount_paise": -2_000, "on": "2026-12-18"},
        headers=headers,
    )
    assert adj.status_code == 200, adj.text

    # Expected balance = 100_000 + 50_000 - 20_000 + 5_000 - 2_000 = 133_000
    ledger = (await client.get(f"/api/v1/assets/{asset_id}/cash-transactions")).json()
    assert ledger["balance_paise"] == 133_000
    assert len(ledger["entries"]) == 5

    asset = (await client.get(f"/api/v1/assets/{asset_id}")).json()
    assert asset["current_value_paise"] == 133_000

    # Filter by kind and date range
    filtered = (
        await client.get(
            f"/api/v1/assets/{asset_id}/cash-transactions",
            params={"kind": "deposit", "date_from": "2026-12-01", "date_to": "2026-12-10"},
        )
    ).json()
    assert filtered["balance_paise"] == 133_000
    assert len(filtered["entries"]) == 1
    assert filtered["entries"][0]["counterparty"] == "Employer"

    # Update deposit: 50_000 -> 60_000 (+10_000)
    upd = await client.patch(
        f"/api/v1/assets/{asset_id}/cash-transactions/{dep_id}",
        json={"amount_paise": 60_000},
        headers=headers,
    )
    assert upd.status_code == 200, upd.text
    assert (await client.get(f"/api/v1/assets/{asset_id}")).json()["current_value_paise"] == 143_000

    # Delete withdrawal (-20_000 removed -> +20_000)
    removed = await client.delete(
        f"/api/v1/assets/{asset_id}/cash-transactions/{wd.json()['id']}",
        headers=headers,
    )
    assert removed.status_code == 200, removed.text
    assert removed.json()["balance_paise"] == 163_000
    assert (await client.get(f"/api/v1/assets/{asset_id}")).json()["current_value_paise"] == 163_000

    # Reject non-positive deposit and zero adjustment
    bad_dep = await client.post(
        f"/api/v1/assets/{asset_id}/cash-transactions",
        json={"kind": "deposit", "amount_paise": 0},
        headers=headers,
    )
    assert bad_dep.status_code == 400
    bad_adj = await client.post(
        f"/api/v1/assets/{asset_id}/cash-transactions",
        json={"kind": "adjustment", "amount_paise": 0},
        headers=headers,
    )
    assert bad_adj.status_code == 400


async def test_cash_ledger_rejects_non_cash_asset(client: AsyncClient) -> None:
    headers = await _register_with_csrf(client)
    other = await client.post(
        "/api/v1/assets",
        json={
            "category": "other",
            "name": "Watch",
            "invested_paise": 10_000,
            "current_value_paise": 10_000,
        },
        headers=headers,
    )
    assert other.status_code == 200
    resp = await client.get(f"/api/v1/assets/{other.json()['id']}/cash-transactions")
    assert resp.status_code == 400
