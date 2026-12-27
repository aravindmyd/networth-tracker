"""Jewellery (category=jewellery) validation, live valuation, net worth, reminders and export."""

from __future__ import annotations

from datetime import timedelta

import httpx
from sqlalchemy import select

from wealthtracker.config import Settings
from wealthtracker.domain.dates import business_today
from wealthtracker.models import Asset, Household, MetalRate
from wealthtracker.services import assets as assets_service
from wealthtracker.services import reminders as reminders_service

PASSWORD = "WealthLedger#2026"


async def register(client: httpx.AsyncClient, email: str = "jewel@example.com") -> dict:
    response = await client.post(
        "/api/v1/auth/register",
        json={
            "household_name": "Jewellery Household",
            "name": "Asha",
            "email": email,
            "password": PASSWORD,
        },
    )
    assert response.status_code == 200, response.text
    return response.json()


def csrf(client: httpx.AsyncClient) -> dict[str, str]:
    token = client.cookies.get("wt_csrf")
    assert token
    return {"X-CSRF-Token": token}


async def override_rates(client: httpx.AsyncClient, **rates: str) -> dict:
    response = await client.put(
        "/api/v1/metal-rates/override", json=rates, headers=csrf(client)
    )
    assert response.status_code == 200, response.text
    return response.json()


async def create_jewellery(client: httpx.AsyncClient, **overrides):
    payload = {
        "category": "jewellery",
        "name": "Gold chain",
        "invested_paise": 5_000_000,
        "acquired_on": (business_today() - timedelta(days=100)).isoformat(),
        "details": {"metal_type": "gold", "quality": "22K", "weight_gms": 10},
    }
    payload.update(overrides)
    return await client.post("/api/v1/assets", json=payload, headers=csrf(client))


ALL_RATES = {
    "gold24k_per_gram": "10000.00",
    "gold22k_per_gram": "9160.00",
    "gold18k_per_gram": "7500.00",
    "silver999_per_gram": "999.00",
    "platinum999_per_gram": "2700.00",
}


async def test_jewellery_create_valuation_quality_combinations_and_validation(client):
    signup = await register(client)
    owner = signup["user"]["name"]
    await override_rates(client, **ALL_RATES)

    gold = await create_jewellery(client, owner_allocations={owner: 100})
    assert gold.status_code == 200, gold.text
    body = gold.json()
    assert body["category"] == "jewellery"
    assert body["current_value_paise"] == 9_160_000  # 10 g × ₹9,160
    assert body["valuation_on"] is not None
    assert body["current_value_available"] is True
    assert body["details"]["metal_type"] == "gold"
    assert body["details"]["quality"] == "22K"
    assert body["details"]["weight_gms"] == "10"
    detail = await client.get(f"/api/v1/assets/{body['id']}")
    assert detail.json()["xirr_pct"] is not None

    # Defaults: omitted metal/quality default to gold 22K.
    defaulted = await create_jewellery(
        client,
        name="Defaulted",
        details={"weight_gms": 2},
    )
    assert defaulted.status_code == 200, defaulted.text
    defaulted_body = defaulted.json()
    assert defaulted_body["details"]["metal_type"] == "gold"
    assert defaulted_body["details"]["quality"] == "22K"
    assert defaulted_body["current_value_paise"] == 1_832_000

    silver = await create_jewellery(
        client,
        name="Silver bangle 800",
        details={"metal_type": "silver", "quality": "800", "weight_gms": 10},
        invested_paise=0,
        acquired_on=None,
    )
    assert silver.status_code == 200, silver.text
    assert silver.json()["current_value_paise"] == 800_000  # 10 g × (999 × 800/999)
    assert silver.json()["invested_paise"] == 0

    platinum = await create_jewellery(
        client,
        name="Platinum ring",
        details={"metal_type": "platinum", "quality": "950", "weight_gms": 4},
    )
    assert platinum.status_code == 200, platinum.text
    # 2700 × 950/999 = 2567.5675... * 4 * 100 paise rounds to 1,027,027 paise
    assert platinum.json()["current_value_paise"] == int(
        round(4 * 2700 * 950 / 999 * 100)
    )

    # Validation: incompatible metal/quality, bad weight, negative buy price, future date,
    # oversized notes, manual current value and manual valuation are rejected.
    bad_cases = [
        {"details": {"metal_type": "gold", "quality": "925", "weight_gms": 10}},
        {"details": {"metal_type": "silver", "quality": "22K", "weight_gms": 10}},
        {"details": {"metal_type": "platinum", "quality": "800", "weight_gms": 10}},
        {"details": {"metal_type": "copper", "quality": "999", "weight_gms": 10}},
        {"details": {"metal_type": "gold", "quality": "22K", "weight_gms": 0}},
        {"details": {"metal_type": "gold", "quality": "22K", "weight_gms": -2}},
        {"details": {"metal_type": "gold", "quality": "22K"}},
        {"details": {"metal_type": "gold", "quality": "22K", "weight_gms": 10}, "invested_paise": -1},
        {
            "details": {"metal_type": "gold", "quality": "22K", "weight_gms": 10},
            "acquired_on": (business_today() + timedelta(days=1)).isoformat(),
        },
        {"notes": "x" * 1001},
        {"current_value_paise": 12345},
        {"name": "   "},
    ]
    for override in bad_cases:
        response = await create_jewellery(client, **override)
        assert response.status_code == 400, (override, response.text)

    valuation = await client.post(
        f"/api/v1/assets/{body['id']}/valuations",
        json={"value_paise": 123},
        headers=csrf(client),
    )
    assert valuation.status_code == 400
    assert "jewellery" in valuation.json()["detail"].lower()


async def test_jewellery_update_revalues_and_rejects_manual_fields(client):
    await register(client)
    await override_rates(client, **ALL_RATES)
    created = (await create_jewellery(client)).json()

    updated = await client.patch(
        f"/api/v1/assets/{created['id']}",
        json={
            "details": {"metal_type": "platinum", "quality": "900", "weight_gms": 5},
            "invested_paise": 12_000_00,
            "acquired_on": None,
            "notes": "Updated note",
        },
        headers=csrf(client),
    )
    assert updated.status_code == 200, updated.text
    body = updated.json()
    assert body["details"]["metal_type"] == "platinum"
    assert body["details"]["quality"] == "900"
    assert body["details"]["weight_gms"] == "5"
    assert body["current_value_paise"] == int(round(5 * 2700 * 900 / 999 * 100))
    assert body["acquired_on"] is None
    assert body["notes"] == "Updated note"

    for field in (
        {"details": {"metal_type": "gold", "quality": "22K", "weight_gms": 5}, "current_value_paise": 5},
        {"valuation_on": "2026-01-01"},
        {"details": {"metal_type": "gold", "quality": "925", "weight_gms": 5}},
    ):
        rejected = await client.patch(
            f"/api/v1/assets/{created['id']}", json=field, headers=csrf(client)
        )
        assert rejected.status_code == 400, (field, rejected.text)

    # Updating only notes keeps the computed value and can clear optional fields.
    cleared = await client.patch(
        f"/api/v1/assets/{created['id']}",
        json={"invested_paise": 0, "notes": None},
        headers=csrf(client),
    )
    assert cleared.status_code == 200, cleared.text
    assert cleared.json()["invested_paise"] == 0
    assert cleared.json()["notes"] is None


async def test_jewellery_missing_rate_is_unavailable_and_excluded_from_networth(
    client, session
):
    signup = await register(client)
    # Only gold/silver rates: platinum is unavailable.
    await override_rates(
        client,
        gold24k_per_gram="10000.00",
        gold22k_per_gram="9160.00",
        gold18k_per_gram="7500.00",
        silver999_per_gram="999.00",
    )
    platinum = await create_jewellery(
        client,
        name="Platinum ring",
        invested_paise=8_000_000,
        acquired_on=(business_today() - timedelta(days=100)).isoformat(),
        details={"metal_type": "platinum", "quality": "950", "weight_gms": 5},
    )
    assert platinum.status_code == 200, platinum.text
    p = platinum.json()
    assert p["current_value_paise"] == 0
    assert p["valuation_on"] is None
    assert p["current_value_available"] is False
    assert "Platinum" in p["valuation_message"]

    # Gold jewellery is available and net worth includes only the available item.
    gold = (await create_jewellery(client, name="Gold chain")).json()
    assert gold["current_value_available"] is True
    networth = (await client.get("/api/v1/networth")).json()
    assert networth["assets_paise"] == gold["current_value_paise"]
    assert networth["invested_paise"] == gold["invested_paise"]
    assert {line["category"] for line in networth["asset_lines"]} == {"jewellery"}

    # Owner-filtered net worth uses the owner allocation share and still excludes unavailable.
    owner = signup["user"]["name"]
    second = await client.post(
        "/api/v1/owners", json={"name": "Maya"}, headers=csrf(client)
    )
    assert second.status_code == 200, second.text
    split = await client.patch(
        f"/api/v1/assets/{gold['id']}",
        json={"owner_allocations": {owner: 50, "Maya": 50}},
        headers=csrf(client),
    )
    assert split.status_code == 200, split.text
    owner_nw = (await client.get("/api/v1/networth", params={"owner": owner})).json()
    assert owner_nw["assets_paise"] == gold["current_value_paise"] // 2

    # Snapshot uses the same net worth (unavailable excluded).
    snapshot = await client.post(
        "/api/v1/history/snapshots",
        json={"month": "2026-12"},
        headers=csrf(client),
    )
    assert snapshot.status_code == 200, snapshot.text
    assert snapshot.json()["assets_paise"] == gold["current_value_paise"]

    # Adding a platinum override revalues the platinum item and it enters net worth.
    await override_rates(client, **ALL_RATES)
    refreshed = (await client.get(f"/api/v1/assets/{p['id']}")).json()
    assert refreshed["current_value_available"] is True
    assert refreshed["current_value_paise"] == int(round(5 * 2700 * 950 / 999 * 100))
    after = (await client.get("/api/v1/networth")).json()
    assert after["assets_paise"] == gold["current_value_paise"] + refreshed["current_value_paise"]

    # Missing rate must not create a misleading "valuation due" reminder.
    session.add(Household(id=999, name="No rate household"))
    await session.flush()
    asset = Asset(
        household_id=999,
        category="jewellery",
        name="No rate ring",
        owner_allocations={},
        invested_paise=100_000,
        current_value_paise=0,
        valuation_on=None,
        status="active",
        details={"metal_type": "gold", "quality": "22K", "weight_gms": 2},
    )
    session.add(asset)
    session.add(
        Asset(
            household_id=999,
            category="jewellery",
            name="Old rate ring",
            owner_allocations={},
            invested_paise=100_000,
            current_value_paise=500_000,
            valuation_on=business_today() - timedelta(days=200),
            status="active",
            details={"metal_type": "gold", "quality": "22K", "weight_gms": 2},
        )
    )
    await session.commit()
    summary = await reminders_service.run_daily_reminders(
        session, Settings(_env_file=None), today=business_today()
    )
    assert summary.reminders_created == 0


async def test_jewellery_archive_restore_filter_export_import_and_csv(client):
    await register(client)
    await override_rates(client, **ALL_RATES)
    created = (await create_jewellery(client, name="Wedding chain", notes="Wedding chain")).json()
    asset_id = created["id"]

    archived = await client.patch(
        f"/api/v1/assets/{asset_id}", json={"status": "archived"}, headers=csrf(client)
    )
    assert archived.status_code == 200
    assert (await client.get("/api/v1/networth")).json()["assets_paise"] == 0
    restored = await client.patch(
        f"/api/v1/assets/{asset_id}", json={"status": "active"}, headers=csrf(client)
    )
    assert restored.status_code == 200
    assert (await client.get("/api/v1/networth")).json()["assets_paise"] == created["current_value_paise"]

    listed = (await client.get("/api/v1/assets", params={"category": "jewellery"})).json()
    assert [row["id"] for row in listed] == [asset_id]
    activity = (await client.get("/api/v1/activity?limit=100")).json()
    assert any(item["action"] == "asset.created" for item in activity)
    assert any(item["action"] == "asset.updated" for item in activity)

    # JSON export preserves jewellery fields; import recomputes and round-trips.
    backup = (await client.get("/api/v1/export")).json()
    exported = next(item for item in backup["assets"] if item["name"] == "Wedding chain")
    assert exported["details"]["metal_type"] == "gold"
    assert exported["details"]["quality"] == "22K"
    assert exported["details"]["weight_gms"] == "10"
    # Re-import merge creates another copy with the same computed value.
    merged = await client.post("/api/v1/import?mode=merge", json=backup, headers=csrf(client))
    assert merged.status_code == 200, merged.text
    assets = (await client.get("/api/v1/assets", params={"category": "jewellery"})).json()
    assert len(assets) == 2
    assert {item["current_value_paise"] for item in assets} == {created["current_value_paise"]}

    # CSV export includes details; CSV import creates jewellery via the shared assets module.
    csv_response = await client.get("/api/v1/export/assets.csv")
    assert csv_response.status_code == 200
    assert "Wedding chain" in csv_response.text
    assert "weight_gms" in csv_response.text
    template = await client.get("/api/v1/import/assets/template.csv")
    headers = template.text.splitlines()[0]
    row = (
        'jewellery,Imported Ring,{},2026-01-01,500000,0,0,,,,,'
        '"{""metal_type"":""silver"",""quality"":""925"",""weight_gms"":8}"'
    )
    csv_body = f"{headers}\n{row}\n"
    preview = await client.post(
        "/api/v1/import/assets.csv?dry_run=true",
        content=csv_body,
        headers={**csrf(client), "Content-Type": "text/csv"},
    )
    assert preview.status_code == 200, preview.text
    assert preview.json()["valid"] is True, preview.text
    committed = await client.post(
        "/api/v1/import/assets.csv?dry_run=false",
        content=csv_body,
        headers={**csrf(client), "Content-Type": "text/csv"},
    )
    assert committed.status_code == 200, committed.text
    assert committed.json()["valid"] is True
    imported = (
        await client.get("/api/v1/assets", params={"category": "jewellery"})
    ).json()
    imported_ring = next(item for item in imported if item["name"] == "Imported Ring")
    assert imported_ring["details"]["quality"] == "925"
    assert imported_ring["current_value_paise"] > 0


async def test_jewellery_refresh_clears_unavailable_platinum_and_direct_revalue(client, session):
    await register(client)
    create = await create_jewellery(
        client,
        name="Platinum ring",
        details={"metal_type": "platinum", "quality": "999", "weight_gms": 2},
    )
    assert create.json()["current_value_available"] is False
    await override_rates(client, **ALL_RATES)
    available = (await client.get(f"/api/v1/assets/{create.json()['id']}")).json()
    assert available["current_value_available"] is True
    assert available["current_value_paise"] == 540_000  # 2 g × ₹2,700

    # A later override without platinum marks the asset unavailable again.
    await override_rates(
        client,
        gold24k_per_gram="10000.00",
        gold22k_per_gram="9160.00",
        gold18k_per_gram="7500.00",
        silver999_per_gram="999.00",
    )
    cleared = (await client.get(f"/api/v1/assets/{create.json()['id']}")).json()
    assert cleared["current_value_available"] is False
    assert cleared["current_value_paise"] == 0

    # Direct service revalue with no rate leaves the asset unavailable.
    asset = await session.get(Asset, create.json()["id"])
    assert asset is not None
    updated = await assets_service.revalue_metal_assets(session)
    assert updated >= 1
    latest = await session.scalar(select(MetalRate).order_by(MetalRate.id.desc()).limit(1))
    assert latest is not None and latest.platinum999_per_gram is None


async def test_jewellery_archive_restore_revalues_and_handles_missing_rate(client):
    await register(client)
    await override_rates(client, **ALL_RATES)
    created = (await create_jewellery(client)).json()
    asset_id = created["id"]
    assert created["current_value_paise"] == 9_160_000

    archived = await client.patch(
        f"/api/v1/assets/{asset_id}", json={"status": "archived"}, headers=csrf(client)
    )
    assert archived.status_code == 200
    assert (await client.get("/api/v1/networth")).json()["assets_paise"] == 0

    # Change gold 22K while archived, then restore: value must be recomputed on restore.
    await override_rates(
        client,
        gold24k_per_gram="10000.00",
        gold22k_per_gram="9500.00",
        gold18k_per_gram="7500.00",
        silver999_per_gram="999.00",
        platinum999_per_gram="2700.00",
    )
    restored = await client.patch(
        f"/api/v1/assets/{asset_id}", json={"status": "active"}, headers=csrf(client)
    )
    assert restored.status_code == 200, restored.text
    body = restored.json()
    assert body["current_value_paise"] == 9_500_000  # 10 g × ₹9,500
    assert body["current_value_available"] is True
    assert (await client.get("/api/v1/networth")).json()["assets_paise"] == 9_500_000

    # Archive again, then remove gold rates entirely; restoring must be unavailable, not stale.
    await client.patch(
        f"/api/v1/assets/{asset_id}", json={"status": "archived"}, headers=csrf(client)
    )
    await override_rates(client, silver999_per_gram="999.00")
    restored_missing = await client.patch(
        f"/api/v1/assets/{asset_id}", json={"status": "active"}, headers=csrf(client)
    )
    assert restored_missing.status_code == 200
    missing = restored_missing.json()
    assert missing["current_value_paise"] == 0
    assert missing["valuation_on"] is None
    assert missing["current_value_available"] is False
    assert "Gold" in missing["valuation_message"]
    assert (await client.get("/api/v1/networth")).json()["assets_paise"] == 0


async def test_jewellery_partial_details_patch_preserves_fields_and_override(client):
    await register(client)
    await override_rates(client, **ALL_RATES)
    created = (
        await create_jewellery(
            client,
            name="Silver override chain",
            details={
                "metal_type": "silver",
                "quality": "800",
                "weight_gms": 10,
                "asset_class": "debt",
            },
        )
    ).json()
    assert created["current_value_paise"] == 800_000

    # Partial details PATCH merges over existing details (does not default to gold 22K).
    patched = await client.patch(
        f"/api/v1/assets/{created['id']}",
        json={"details": {"weight_gms": 12}},
        headers=csrf(client),
    )
    assert patched.status_code == 200, patched.text
    body = patched.json()
    assert body["details"]["metal_type"] == "silver"
    assert body["details"]["quality"] == "800"
    assert body["details"]["weight_gms"] == "12"
    assert body["details"]["asset_class"] == "debt"
    assert body["current_value_paise"] == 960_000

    # Explicit null clears the chart class override while preserving item fields.
    cleared = await client.patch(
        f"/api/v1/assets/{created['id']}",
        json={"details": {"asset_class": None}},
        headers=csrf(client),
    )
    assert cleared.status_code == 200, cleared.text
    assert "asset_class" not in cleared.json()["details"]
    assert cleared.json()["details"]["metal_type"] == "silver"
    assert cleared.json()["details"]["quality"] == "800"
    assert cleared.json()["details"]["weight_gms"] == "12"


async def test_jewellery_owner_and_view_filtered_lists_keep_unavailable_state(client):
    signup = await register(client)
    owner = signup["user"]["name"]
    await override_rates(client, **ALL_RATES)
    created = (
        await create_jewellery(
            client,
            name="Owner Platinum Ring",
            invested_paise=8_000_000,
            owner_allocations={owner: 100},
            details={"metal_type": "platinum", "quality": "950", "weight_gms": 5},
        )
    ).json()
    view = await client.post(
        "/api/v1/views",
        json={"name": "Owner View", "members": [owner]},
        headers=csrf(client),
    )
    assert view.status_code == 200, view.text
    view_id = view.json()["id"]

    # Remove platinum rate -> asset becomes unavailable.
    await override_rates(
        client,
        gold24k_per_gram="10000.00",
        gold22k_per_gram="9160.00",
        gold18k_per_gram="7500.00",
        silver999_per_gram="999.00",
    )
    for params in (
        {"status": "active", "category": "jewellery"},
        {"status": "active", "category": "jewellery", "owner": owner},
        {"status": "active", "category": "jewellery", "view_id": view_id},
    ):
        rows = await client.get("/api/v1/assets", params=params)
        assert rows.status_code == 200, rows.text
        matching = [row for row in rows.json() if row["id"] == created["id"]]
        assert len(matching) == 1, (params, rows.json())
        row = matching[0]
        assert row["current_value_paise"] == 0
        assert row["current_value_available"] is False
        assert "Platinum" in row["valuation_message"]
    owner_nw = (await client.get("/api/v1/networth", params={"owner": owner})).json()
    view_nw = (await client.get("/api/v1/networth", params={"view_id": view_id})).json()
    assert owner_nw["assets_paise"] == 0
    assert owner_nw["invested_paise"] == 0
    assert view_nw["assets_paise"] == 0
    assert view_nw["invested_paise"] == 0


async def test_metal_rate_override_validation_rejects_bad_values(client):
    await register(client)
    await override_rates(client, **ALL_RATES)
    latest_before = (await client.get("/api/v1/metal-rates/latest")).json()
    for key in (
        "gold24k_per_gram",
        "gold22k_per_gram",
        "gold18k_per_gram",
        "silver999_per_gram",
        "platinum999_per_gram",
    ):
        for bad in ("", "   ", "0", "-1", "1.234", "abc", "NaN", "Infinity"):
            response = await client.put(
                "/api/v1/metal-rates/override",
                json={key: bad},
                headers=csrf(client),
            )
            assert response.status_code == 400, (key, bad, response.text)
    latest_after = (await client.get("/api/v1/metal-rates/latest")).json()
    assert latest_after["fetched_at"] == latest_before["fetched_at"]
    assert latest_after["gold22k_per_gram"] == latest_before["gold22k_per_gram"]
    assert latest_after["platinum999_per_gram"] == latest_before["platinum999_per_gram"]


async def test_jewellery_weight_precision_disposal_rules_and_sold_import(client):
    await register(client)
    await override_rates(client, **ALL_RATES)
    created = (
        await create_jewellery(
            client,
            name="Precision chain",
            invested_paise=0,
            details={"metal_type": "gold", "quality": "24K", "weight_gms": "1.111"},
        )
    ).json()
    assert created["details"]["weight_gms"] == "1.111"
    # 1.111 g × ₹10,000/g = ₹11,110 = 1,111,000 paise exactly (decimal string, no float drift).
    assert created["current_value_paise"] == 1_111_000

    # Disposal without buy price is rejected (would otherwise report 100% realised gain).
    blocked = await client.post(
        f"/api/v1/assets/{created['id']}/disposals",
        json={"proceeds_paise": 1_200_000},
        headers=csrf(client),
    )
    assert blocked.status_code == 400
    assert "buy price" in blocked.json()["detail"].lower()

    priced = (
        await create_jewellery(
            client,
            name="Sold gold ring",
            invested_paise=5_000_000,
            details={"metal_type": "gold", "quality": "22K", "weight_gms": 10},
        )
    ).json()
    sold = await client.post(
        f"/api/v1/assets/{priced['id']}/disposals",
        json={"proceeds_paise": 9_500_000, "on": business_today().isoformat()},
        headers=csrf(client),
    )
    assert sold.status_code == 200, sold.text
    sold_asset = (await client.get(f"/api/v1/assets/{priced['id']}")).json()
    assert sold_asset["status"] == "sold"
    assert sold_asset["current_value_paise"] == 0
    assert sold_asset["valuation_on"] is None
    assert sold_asset["current_value_available"] is True

    # Editing metadata/details on a sold piece must not resurrect a valuation.
    patched = await client.patch(
        f"/api/v1/assets/{priced['id']}",
        json={
            "notes": "after sale",
            "details": {"metal_type": "gold", "quality": "22K", "weight_gms": 10},
        },
        headers=csrf(client),
    )
    assert patched.status_code == 200, patched.text
    patched_asset = (await client.get(f"/api/v1/assets/{priced['id']}")).json()
    assert patched_asset["status"] == "sold"
    assert patched_asset["current_value_paise"] == 0
    assert patched_asset["valuation_on"] is None

    backup = (await client.get("/api/v1/export")).json()
    exported = next(item for item in backup["assets"] if item["name"] == "Sold gold ring")
    assert exported["status"] == "sold"
    assert exported["current_value_paise"] == 0
    assert exported["valuation_on"] is None
    # Raise the rate before importing; sold jewellery must not be revalued on import.
    await override_rates(
        client,
        gold24k_per_gram="12000.00",
        gold22k_per_gram="11000.00",
        gold18k_per_gram="9000.00",
        silver999_per_gram="999.00",
        platinum999_per_gram="2700.00",
    )
    merged = await client.post("/api/v1/import?mode=merge", json=backup, headers=csrf(client))
    assert merged.status_code == 200, merged.text
    all_assets = (
        await client.get("/api/v1/assets", params={"status": "all", "category": "jewellery"})
    ).json()
    sold_copies = [row for row in all_assets if row["name"] == "Sold gold ring"]
    assert len(sold_copies) == 2
    for row in sold_copies:
        assert row["status"] == "sold"
        assert row["current_value_paise"] == 0
        assert row["valuation_on"] is None
