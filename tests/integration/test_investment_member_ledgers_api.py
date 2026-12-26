"""Per-member investment sub-ledger API tests (derived from current owner shares)."""

from __future__ import annotations

import copy

import httpx
from httpx import ASGITransport

from wealthtracker.auth.passwords import hash_password
from wealthtracker.main import app
from wealthtracker.models import Household, User

PASSWORD = "WealthLedger#2026"


async def register(client, email="members@example.com", name="Aravindh"):
    response = await client.post(
        "/api/v1/auth/register",
        json={
            "household_name": "Our household",
            "name": name,
            "email": email,
            "password": PASSWORD,
        },
    )
    assert response.status_code == 200, response.text
    return response.json()


def csrf(client) -> dict[str, str]:
    token = client.cookies.get("wt_csrf")
    assert token
    return {"X-CSRF-Token": token}


async def add_owner(client, headers, name):
    response = await client.post("/api/v1/owners", json={"name": name}, headers=headers)
    assert response.status_code == 200, response.text
    return response.json()


async def create_asset(client, headers, **payload):
    response = await client.post("/api/v1/assets", json=payload, headers=headers)
    assert response.status_code == 200, response.text
    return response.json()


async def add_entry(client, headers, asset_id, **payload):
    response = await client.post(
        f"/api/v1/assets/{asset_id}/investment-transactions", json=payload, headers=headers
    )
    assert response.status_code == 200, response.text
    return response.json()


async def test_member_ledgers_split_reconcile_filter_history_and_ownership_change(client):
    await register(client)
    headers = csrf(client)
    await add_owner(client, headers, "Jothika")
    asset = await create_asset(
        client,
        headers,
        category="nps",
        name="NPS Tier 1",
        invested_paise=10_000_000,
        current_value_paise=10_000_000,
        acquired_on="2026-01-10",
        owner_allocations={"Aravindh": 60, "Jothika": 40},
    )
    asset_id = asset["id"]
    await add_entry(
        client,
        headers,
        asset_id,
        kind="investment",
        amount_paise=5_000_000,
        on="2026-02-10",
        note="Monthly contribution",
    )
    await add_entry(
        client,
        headers,
        asset_id,
        kind="value_update",
        amount_paise=18_000_000,
        on="2026-06-30",
        note="Annual statement value",
    )
    await add_entry(
        client,
        headers,
        asset_id,
        kind="redemption",
        amount_paise=6_000_000,
        on="2026-10-15",
        note="Partial withdrawal",
    )

    household_summary = (await client.get(f"/api/v1/assets/{asset_id}/investment")).json()
    response = await client.get(f"/api/v1/assets/{asset_id}/investment-ledger")
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["asset_id"] == asset_id
    assert body["asset_name"] == "NPS Tier 1"
    assert body["category"] == "nps"
    assert body["status"] == "active"
    assert body["ownership_state"] == "allocated"
    assert body["filtered_owner"] is None
    assert body["member_count"] == 2
    assert body["xirr_member_count"] == 2

    household = body["household"]
    for key in (
        "total_contributions_paise",
        "total_redemptions_paise",
        "total_realised_gain_paise",
        "invested_paise",
        "current_value_paise",
        "gain_paise",
        "simple_return_pct",
        "xirr_pct",
    ):
        assert household[key] == household_summary[key], key
    assert household["total_contributions_paise"] == 15_000_000
    assert household["total_redemptions_paise"] == 6_000_000
    assert household["invested_paise"] == 10_000_000
    assert household["current_value_paise"] == 12_000_000
    assert household["gain_paise"] == 3_000_000
    assert household["xirr_covered"] is True
    assert household["xirr_cash_flow_count"] == 4

    reconciliation = body["reconciliation"]
    assert reconciliation == {
        "share_total_pct": "100.0%",
        "unallocated_share_pct": "0.0%",
        "member_current_value_total_paise": 12_000_000,
        "member_invested_total_paise": 10_000_000,
        "value_difference_paise": 0,
        "invested_difference_paise": 0,
        "contributions_difference_paise": 0,
        "redemptions_difference_paise": 0,
        "gain_difference_paise": 0,
        "reconciles": True,
    }

    members = {row["owner"]: row for row in body["members"]}
    assert list(members) == ["Aravindh", "Jothika"]
    aravindh = members["Aravindh"]
    jothika = members["Jothika"]
    assert aravindh["share_pct"] == "60.0%"
    assert jothika["share_pct"] == "40.0%"
    assert aravindh["owner_active"] is True
    assert aravindh["total_contributions_paise"] == 9_000_000
    assert jothika["total_contributions_paise"] == 6_000_000
    assert aravindh["total_redemptions_paise"] == 3_600_000
    assert jothika["total_redemptions_paise"] == 2_400_000
    assert aravindh["total_realised_gain_paise"] == 600_000
    assert jothika["total_realised_gain_paise"] == 400_000
    assert aravindh["invested_paise"] == 6_000_000
    assert jothika["invested_paise"] == 4_000_000
    assert aravindh["current_value_paise"] == 7_200_000
    assert jothika["current_value_paise"] == 4_800_000
    assert aravindh["gain_paise"] == 1_800_000
    assert jothika["gain_paise"] == 1_200_000
    assert aravindh["simple_return_pct"] == "20.0%"
    assert jothika["simple_return_pct"] == "20.0%"
    assert aravindh["xirr_pct"] == household["xirr_pct"]
    assert jothika["xirr_pct"] == household["xirr_pct"]
    assert aravindh["xirr_covered"] is True
    assert aravindh["xirr_cash_flow_count"] == 4
    assert [row["kind"] for row in aravindh["transactions"]] == [
        "investment",
        "investment",
        "value_update",
        "redemption",
    ]
    assert aravindh["transactions"][0]["amount_paise"] == 6_000_000
    assert aravindh["transactions"][2]["amount_paise"] == 10_800_000
    assert aravindh["transactions"][2]["amount_delta_paise"] == 1_800_000
    assert aravindh["transactions"][-1]["amount_delta_paise"] == -3_600_000
    assert aravindh["transactions"][-1]["realised_gain_paise"] == 600_000

    # Alias path returns the same derived payload.
    alias = await client.get(f"/api/v1/assets/{asset_id}/investment-ledger/member-ledgers")
    assert alias.status_code == 200
    assert alias.json() == body

    # Optional owner filter is case-insensitive and only narrows the returned member list.
    filtered = await client.get(
        f"/api/v1/assets/{asset_id}/investment-ledger", params={"owner": " jothika "}
    )
    assert filtered.status_code == 200
    filtered_body = filtered.json()
    assert filtered_body["filtered_owner"] == "jothika"
    assert filtered_body["member_count"] == 1
    assert [row["owner"] for row in filtered_body["members"]] == ["Jothika"]
    assert filtered_body["household"] == household
    assert filtered_body["reconciliation"] == reconciliation

    unknown = await client.get(
        f"/api/v1/assets/{asset_id}/investment-ledger", params={"owner": "Nobody"}
    )
    assert unknown.status_code == 200
    assert unknown.json()["members"] == []
    assert unknown.json()["member_count"] == 0

    # Ownership edits rescale every historical member flow on read; household stays unchanged.
    changed = await client.patch(
        f"/api/v1/assets/{asset_id}/owners",
        json={"owner_allocations": {"Aravindh": 50, "Jothika": 50}},
        headers=headers,
    )
    assert changed.status_code == 200, changed.text
    rescaled = (await client.get(f"/api/v1/assets/{asset_id}/investment-ledger")).json()
    rescaled_members = {row["owner"]: row for row in rescaled["members"]}
    assert rescaled["household"]["current_value_paise"] == 12_000_000
    assert rescaled_members["Aravindh"]["total_contributions_paise"] == 7_500_000
    assert rescaled_members["Jothika"]["total_contributions_paise"] == 7_500_000
    assert rescaled_members["Aravindh"]["current_value_paise"] == 6_000_000
    assert rescaled_members["Jothika"]["current_value_paise"] == 6_000_000
    assert rescaled_members["Aravindh"]["share_pct"] == "50.0%"
    assert rescaled["reconciliation"]["reconciles"] is True

    # Clearing ownership -> explicit Unassigned: empty member list, identical household ledger.
    cleared = await client.patch(
        f"/api/v1/assets/{asset_id}/owners", json={"owner_allocations": {}}, headers=headers
    )
    assert cleared.status_code == 200, cleared.text
    unassigned = (await client.get(f"/api/v1/assets/{asset_id}/investment-ledger")).json()
    assert unassigned["ownership_state"] == "unassigned"
    assert unassigned["members"] == []
    assert unassigned["member_count"] == 0
    assert unassigned["household"]["current_value_paise"] == 12_000_000
    assert unassigned["reconciliation"]["share_total_pct"] == "0.0%"
    assert unassigned["reconciliation"]["unallocated_share_pct"] == "100.0%"
    assert unassigned["reconciliation"]["value_difference_paise"] == 12_000_000
    assert unassigned["reconciliation"]["reconciles"] is False
    unchanged = (await client.get(f"/api/v1/assets/{asset_id}/investment")).json()
    assert unchanged["current_value_paise"] == 12_000_000
    assert unchanged["invested_paise"] == 10_000_000


async def test_member_ledgers_three_owner_rounding_inactive_owner_and_archived_asset(client):
    await register(client)
    headers = csrf(client)
    asha = await add_owner(client, headers, "Asha")
    await add_owner(client, headers, "Ben")
    asset = await create_asset(
        client,
        headers,
        category="stocks",
        name="Index ETF",
        invested_paise=10_001,
        current_value_paise=15_005,
        acquired_on="2026-01-01",
        owner_allocations={"Aravindh": 33, "Asha": 33, "Ben": 34},
    )
    asset_id = asset["id"]
    await add_entry(
        client,
        headers,
        asset_id,
        kind="redemption",
        amount_paise=7_003,
        on="2026-10-01",
        note="Rebalance",
    )

    household = (await client.get(f"/api/v1/assets/{asset_id}/investment")).json()
    body = (await client.get(f"/api/v1/assets/{asset_id}/investment-ledger")).json()
    assert body["ownership_state"] == "allocated"
    assert body["member_count"] == 3
    assert body["reconciliation"]["reconciles"] is True
    assert body["reconciliation"]["share_total_pct"] == "100.0%"
    members = body["members"]
    assert [row["owner"] for row in members] == ["Aravindh", "Asha", "Ben"]
    assert [row["share_pct"] for row in members] == ["33.0%", "33.0%", "34.0%"]
    for key in (
        "total_contributions_paise",
        "total_redemptions_paise",
        "total_realised_gain_paise",
        "invested_paise",
        "current_value_paise",
        "gain_paise",
    ):
        assert sum(row[key] for row in members) == household[key], key
    for row in members:
        assert row["current_value_paise"] >= 0
        assert row["invested_paise"] >= 0
        assert all(txn["value_after_paise"] >= 0 for txn in row["transactions"])
        assert row["owner_active"] is True
    by_owner = {row["owner"]: row for row in members}
    assert by_owner["Aravindh"]["total_contributions_paise"] == 3_300
    assert by_owner["Asha"]["total_contributions_paise"] == 3_300
    assert by_owner["Ben"]["total_contributions_paise"] == 3_401

    # Deactivating an owner keeps their allocation/sub-ledger and marks owner_active=false.
    deactivated = await client.patch(
        f"/api/v1/owners/{asha['id']}", json={"active": False}, headers=headers
    )
    assert deactivated.status_code == 200, deactivated.text
    after = (await client.get(f"/api/v1/assets/{asset_id}/investment-ledger")).json()
    asha_after = {row["owner"]: row for row in after["members"]}["Asha"]
    assert asha_after["owner_active"] is False
    assert asha_after["current_value_paise"] == by_owner["Asha"]["current_value_paise"]
    assert after["reconciliation"]["reconciles"] is True
    inactive_filter = (
        await client.get(
            f"/api/v1/assets/{asset_id}/investment-ledger", params={"owner": "ASHA"}
        )
    ).json()
    assert [row["owner"] for row in inactive_filter["members"]] == ["Asha"]
    assert inactive_filter["members"][0]["owner_active"] is False

    # Archived assets remain readable with their member sub-ledgers and household totals.
    archived = await client.patch(
        f"/api/v1/assets/{asset_id}", json={"status": "archived"}, headers=headers
    )
    assert archived.status_code == 200, archived.text
    archived_body = (await client.get(f"/api/v1/assets/{asset_id}/investment-ledger")).json()
    assert archived_body["status"] == "archived"
    assert archived_body["household"] == after["household"]
    assert archived_body["reconciliation"]["reconciles"] is True
    assert len(archived_body["members"]) == 3


async def test_member_ledgers_unassigned_gift_zero_history_and_full_redemption(client):
    await register(client)
    headers = csrf(client)
    await add_owner(client, headers, "Jothika")

    gifted = await create_asset(
        client,
        headers,
        category="mutual_funds",
        name="Gifted units",
        invested_paise=0,
        current_value_paise=5_000_000,
        acquired_on="2026-01-01",
        owner_allocations={"Aravindh": 100},
    )
    gift_body = (
        await client.get(f"/api/v1/assets/{gifted['id']}/investment-ledger")
    ).json()
    assert gift_body["ownership_state"] == "allocated"
    assert gift_body["household"]["total_contributions_paise"] == 0
    assert gift_body["household"]["current_value_paise"] == 5_000_000
    assert gift_body["household"]["simple_return_pct"] is None
    assert gift_body["household"]["xirr_pct"] is None
    assert gift_body["household"]["xirr_covered"] is False
    assert gift_body["household"]["xirr_cash_flow_count"] == 1
    assert gift_body["xirr_member_count"] == 0
    gift_member = gift_body["members"][0]
    assert gift_member["simple_return_pct"] is None
    assert gift_member["xirr_pct"] is None
    assert gift_member["xirr_covered"] is False
    assert gift_member["xirr_cash_flow_count"] == 1
    assert gift_member["current_value_paise"] == 5_000_000
    assert gift_body["reconciliation"]["reconciles"] is True

    empty = await create_asset(
        client,
        headers,
        category="epf",
        name="Empty EPF",
        invested_paise=0,
        current_value_paise=0,
        acquired_on="2026-01-01",
        owner_allocations={"Aravindh": 100},
    )
    empty_body = (await client.get(f"/api/v1/assets/{empty['id']}/investment-ledger")).json()
    assert empty_body["members"][0]["transactions"] == []
    assert empty_body["members"][0]["current_value_paise"] == 0
    assert empty_body["members"][0]["xirr_pct"] is None
    assert empty_body["members"][0]["xirr_cash_flow_count"] == 0
    assert empty_body["household"]["xirr_covered"] is False
    assert empty_body["reconciliation"]["reconciles"] is True

    unassigned = await create_asset(
        client,
        headers,
        category="stocks",
        name="Unassigned shares",
        invested_paise=2_000_000,
        current_value_paise=2_500_000,
        acquired_on="2026-01-01",
        owner_allocations={},
    )
    unassigned_body = (
        await client.get(f"/api/v1/assets/{unassigned['id']}/investment-ledger")
    ).json()
    assert unassigned_body["ownership_state"] == "unassigned"
    assert unassigned_body["members"] == []
    assert unassigned_body["reconciliation"]["reconciles"] is False
    assert unassigned_body["household"]["current_value_paise"] == 2_500_000
    unassigned_household = (
        await client.get(f"/api/v1/assets/{unassigned['id']}/investment")
    ).json()
    assert unassigned_household["current_value_paise"] == 2_500_000

    redeemed = await create_asset(
        client,
        headers,
        category="stocks",
        name="Closed position",
        invested_paise=1_000_000,
        current_value_paise=1_000_000,
        acquired_on="2026-01-01",
        owner_allocations={"Aravindh": 50, "Jothika": 50},
    )
    await add_entry(
        client,
        headers,
        redeemed["id"],
        kind="value_update",
        amount_paise=2_000_000,
        on="2026-06-01",
    )
    await add_entry(
        client,
        headers,
        redeemed["id"],
        kind="redemption",
        amount_paise=2_000_000,
        on="2026-12-01",
    )
    redeemed_body = (
        await client.get(f"/api/v1/assets/{redeemed['id']}/investment-ledger")
    ).json()
    assert redeemed_body["household"]["current_value_paise"] == 0
    assert redeemed_body["household"]["invested_paise"] == 0
    assert redeemed_body["reconciliation"]["reconciles"] is True
    for member in redeemed_body["members"]:
        assert member["current_value_paise"] == 0
        assert member["invested_paise"] == 0
        assert member["total_contributions_paise"] == 500_000
        assert member["total_redemptions_paise"] == 1_000_000
        assert member["gain_paise"] == 500_000
        assert member["simple_return_pct"] == "100.0%"
        assert member["xirr_pct"] is not None
        assert member["xirr_covered"] is True
        assert all(txn["value_after_paise"] >= 0 for txn in member["transactions"])


async def test_member_ledgers_validation_tenant_isolation_and_bearer_scopes(client, session):
    await register(client)
    headers = csrf(client)
    asset = await create_asset(
        client,
        headers,
        category="nps",
        name="NPS",
        invested_paise=1_000_000,
        current_value_paise=1_000_000,
        acquired_on="2026-01-01",
        owner_allocations={"Aravindh": 100},
    )
    asset_id = asset["id"]
    other = await create_asset(
        client,
        headers,
        category="other",
        name="Other",
        invested_paise=100,
        current_value_paise=100,
    )

    non_ledger = await client.get(f"/api/v1/assets/{other['id']}/investment-ledger")
    assert non_ledger.status_code == 400
    assert "investment ledger is only available" in non_ledger.json()["detail"]
    missing = await client.get("/api/v1/assets/999999/investment-ledger")
    assert missing.status_code == 404

    # Unauthenticated request is rejected.
    transport = ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as anon:
        unauthenticated = await anon.get(f"/api/v1/assets/{asset_id}/investment-ledger")
        assert unauthenticated.status_code == 401

        # Second household cannot read the first household's asset.
        other_household = Household(name="Other household")
        session.add(other_household)
        await session.flush()
        session.add(
            User(
                household_id=other_household.id,
                email="other@example.com",
                name="Other",
                password_hash=hash_password(PASSWORD),
                role="owner",
            )
        )
        await session.commit()
        other_login = await anon.post(
            "/api/v1/auth/login", json={"email": "other@example.com", "password": PASSWORD}
        )
        assert other_login.status_code == 200
        cross = await anon.get(f"/api/v1/assets/{asset_id}/investment-ledger")
        assert cross.status_code == 404

    read_token = (
        await client.post(
            "/api/v1/agent-tokens",
            json={"name": "Read Agent", "scopes": ["wealth:read"]},
            headers=headers,
        )
    ).json()["token"]
    write_token = (
        await client.post(
            "/api/v1/agent-tokens",
            json={"name": "Write Agent", "scopes": ["wealth:write"]},
            headers=headers,
        )
    ).json()["token"]
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as bearer:
        read_ok = await bearer.get(
            f"/api/v1/assets/{asset_id}/investment-ledger",
            headers={"Authorization": f"Bearer {read_token}"},
        )
        assert read_ok.status_code == 200
        assert read_ok.json()["reconciliation"]["reconciles"] is True
        forbidden = await bearer.get(
            f"/api/v1/assets/{asset_id}/investment-ledger",
            headers={"Authorization": f"Bearer {write_token}"},
        )
        assert forbidden.status_code == 403
        assert "wealth:read" in forbidden.json()["detail"]
        malformed = await bearer.get(
            f"/api/v1/assets/{asset_id}/investment-ledger",
            headers={"Authorization": "Bearer not-a-token"},
        )
        assert malformed.status_code == 401


async def test_member_ledgers_export_import_contract_and_roundtrip(client):
    await register(client)
    headers = csrf(client)
    await add_owner(client, headers, "Jothika")
    asset = await create_asset(
        client,
        headers,
        category="stocks",
        name="Index ETF",
        invested_paise=300_000,
        current_value_paise=360_000,
        acquired_on="2026-01-01",
        owner_allocations={"Aravindh": 60, "Jothika": 40},
    )
    await add_entry(
        client,
        headers,
        asset["id"],
        kind="investment",
        amount_paise=120_000,
        on="2026-02-01",
        note="Top-up",
    )
    before = (await client.get(f"/api/v1/assets/{asset['id']}/investment-ledger")).json()
    backup = (await client.get("/api/v1/export")).json()
    exported_asset = next(
        row for row in backup["assets"] if row["name"] == "Index ETF"
    )
    assert exported_asset["owner_allocations"] == {"Aravindh": 60, "Jothika": 40}
    assert len(exported_asset["investment_transactions"]) == 3
    assert "member_ledgers" not in exported_asset
    assert "member_ledgers" not in backup

    csv_text = (await client.get("/api/v1/export/investment_transactions.csv")).text
    assert csv_text.splitlines()[0] == "id,asset_id,asset_name,kind,on,amount_paise,note"

    restored = await client.post(
        "/api/v1/import?mode=replace&confirm=replace", json=backup, headers=headers
    )
    assert restored.status_code == 200, restored.text
    after = (await client.get(f"/api/v1/assets/{asset['id']}/investment-ledger")).json()
    assert after["household"] == before["household"]
    assert after["members"] == before["members"]
    assert after["reconciliation"] == before["reconciliation"]


async def test_member_ledgers_legacy_partial_and_over_allocated_imports(client):
    await register(client)
    headers = csrf(client)
    await add_owner(client, headers, "Jothika")
    asset = await create_asset(
        client,
        headers,
        category="stocks",
        name="Legacy split ETF",
        invested_paise=1_000_000,
        current_value_paise=1_250_000,
        acquired_on="2026-01-01",
        owner_allocations={"Aravindh": 60, "Jothika": 40},
    )
    baseline = (await client.get(f"/api/v1/assets/{asset['id']}/investment-ledger")).json()
    backup = (await client.get("/api/v1/export")).json()

    partial_backup = copy.deepcopy(backup)
    partial_asset = next(
        row for row in partial_backup["assets"] if row["name"] == "Legacy split ETF"
    )
    partial_asset["owner_allocations"] = {"Aravindh": 60, "Jothika": 25}
    imported = await client.post(
        "/api/v1/import?mode=replace&confirm=replace", json=partial_backup, headers=headers
    )
    assert imported.status_code == 200, imported.text
    partial = (await client.get(f"/api/v1/assets/{asset['id']}/investment-ledger")).json()
    assert partial["ownership_state"] == "partial"
    assert partial["reconciliation"]["share_total_pct"] == "85.0%"
    assert partial["reconciliation"]["unallocated_share_pct"] == "15.0%"
    assert partial["reconciliation"]["reconciles"] is False
    assert partial["household"] == baseline["household"]
    assert partial["household"]["current_value_paise"] == 1_250_000
    assert 0 < partial["reconciliation"]["member_current_value_total_paise"] < 1_250_000
    assert all(member["current_value_paise"] >= 0 for member in partial["members"])
    filtered = (
        await client.get(
            f"/api/v1/assets/{asset['id']}/investment-ledger", params={"owner": "jothika"}
        )
    ).json()
    assert filtered["members"][0]["share_pct"] == "25.0%"

    over_backup = copy.deepcopy(backup)
    over_asset = next(
        row for row in over_backup["assets"] if row["name"] == "Legacy split ETF"
    )
    over_asset["owner_allocations"] = {"Aravindh": 60, "Jothika": 60}
    imported = await client.post(
        "/api/v1/import?mode=replace&confirm=replace", json=over_backup, headers=headers
    )
    assert imported.status_code == 200, imported.text
    over = (await client.get(f"/api/v1/assets/{asset['id']}/investment-ledger")).json()
    assert over["ownership_state"] == "over_allocated"
    assert over["reconciliation"]["share_total_pct"] == "120.0%"
    assert over["reconciliation"]["unallocated_share_pct"] == "0.0%"
    assert over["reconciliation"]["reconciles"] is True
    assert over["reconciliation"]["member_current_value_total_paise"] == 1_250_000
    assert over["household"] == baseline["household"]


async def test_member_ledgers_fractional_partial_and_over_share_formatting(client):
    await register(client)
    headers = csrf(client)
    await add_owner(client, headers, "Jothika")
    await add_owner(client, headers, "Asha")
    asset = await create_asset(
        client,
        headers,
        category="stocks",
        name="Fractional split ETF",
        invested_paise=1_000_000,
        current_value_paise=1_000_000,
        acquired_on="2026-01-01",
        owner_allocations={"Aravindh": 34, "Jothika": 33, "Asha": 33},
    )
    backup = (await client.get("/api/v1/export")).json()

    partial_backup = copy.deepcopy(backup)
    partial_asset = next(
        row for row in partial_backup["assets"] if row["name"] == "Fractional split ETF"
    )
    partial_asset["owner_allocations"] = {
        "Aravindh": 33.33,
        "Jothika": 33.33,
        "Asha": 33.33,
    }
    imported = await client.post(
        "/api/v1/import?mode=replace&confirm=replace", json=partial_backup, headers=headers
    )
    assert imported.status_code == 200, imported.text
    partial = (await client.get(f"/api/v1/assets/{asset['id']}/investment-ledger")).json()
    assert partial["ownership_state"] == "partial"
    assert partial["reconciliation"]["share_total_pct"] == "99.99%"
    assert partial["reconciliation"]["unallocated_share_pct"] == "0.01%"
    assert partial["reconciliation"]["reconciles"] is False
    assert [member["share_pct"] for member in partial["members"]] == [
        "33.33%",
        "33.33%",
        "33.33%",
    ]
    assert partial["household"]["current_value_paise"] == 1_000_000

    over_backup = copy.deepcopy(backup)
    over_asset = next(
        row for row in over_backup["assets"] if row["name"] == "Fractional split ETF"
    )
    over_asset["owner_allocations"] = {
        "Aravindh": 33.35,
        "Jothika": 33.35,
        "Asha": 33.35,
    }
    imported = await client.post(
        "/api/v1/import?mode=replace&confirm=replace", json=over_backup, headers=headers
    )
    assert imported.status_code == 200, imported.text
    over = (await client.get(f"/api/v1/assets/{asset['id']}/investment-ledger")).json()
    assert over["ownership_state"] == "over_allocated"
    assert over["reconciliation"]["share_total_pct"] == "100.05%"
    assert over["reconciliation"]["unallocated_share_pct"] == "0.0%"
    assert over["reconciliation"]["reconciles"] is True
    assert [member["share_pct"] for member in over["members"]] == [
        "33.35%",
        "33.35%",
        "33.35%",
    ]
    assert over["household"]["current_value_paise"] == 1_000_000
