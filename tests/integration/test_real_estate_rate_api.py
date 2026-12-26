"""Real-estate area × current-rate valuation, rate history, import/export and isolation."""

from __future__ import annotations

import copy
import csv
import io
import json
from datetime import timedelta

import httpx
from httpx import ASGITransport
from sqlalchemy import select
from sqlalchemy.dialects import postgresql

from wealthtracker.auth.passwords import hash_password
from wealthtracker.domain.dates import business_today
from wealthtracker.main import app
from wealthtracker.models import ActivityEvent, Household, User
from wealthtracker.services.assets import _asset_for_update_query
from wealthtracker.services.csv_import import CSV_IMPORT_HEADERS

PASSWORD = "WealthLedger#2026"


async def register(client, name="Alex", email="alex@example.com"):
    response = await client.post(
        "/api/v1/auth/register",
        json={
            "household_name": "Demo Household",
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


async def add_owner(client, name: str) -> None:
    response = await client.post("/api/v1/owners", json={"name": name}, headers=csrf(client))
    assert response.status_code == 200, response.text


async def create_asset(client, payload: dict):
    return await client.post("/api/v1/assets", json=payload, headers=csrf(client))


def csv_bytes(headers: list[str], rows: list[dict[str, str]]) -> bytes:
    buffer = io.StringIO(newline="")
    writer = csv.writer(buffer, lineterminator="\n")
    writer.writerow(headers)
    for row in rows:
        writer.writerow([row.get(header, "") for header in headers])
    return buffer.getvalue().encode("utf-8")


async def post_csv(client, content: bytes, *, dry_run: bool):
    url = f"/api/v1/import/assets.csv?dry_run={'true' if dry_run else 'false'}"
    return await client.post(
        url,
        content=content,
        headers={**csrf(client), "Content-Type": "text/csv; charset=utf-8"},
    )


async def test_rate_driven_valuation_net_worth_owner_filter_and_audit(client, session):
    signup = await register(client)
    owner_name = signup["user"]["name"]
    await add_owner(client, "Sam")
    today = business_today()
    valued_on = today - timedelta(days=30)

    created = await create_asset(
        client,
        {
            "category": "real_estate",
            "name": "Rate Flat",
            "acquired_on": "2020-04-01",
            "invested_paise": 520_000_000,
            "valuation_on": valued_on.isoformat(),
            "owner_allocations": {owner_name: 60, "Sam": 40},
            "details": {
                "area_sqft": "1200.5",
                "rate_paise_per_sqft": 500_000,
                "base_price_paise": 500_000_000,
                "registration_paise": 15_000_000,
                "brokerage_paise": 5_000_000,
            },
        },
    )
    assert created.status_code == 200, created.text
    body = created.json()
    # 1200.5 sq.ft × ₹5,000/sq.ft (500,000 paise) = 600,250,000 paise.
    assert body["current_value_paise"] == 600_250_000
    assert body["valuation_on"] == valued_on.isoformat()
    assert body["details"] == {
        "area_sqft": 1200.5,
        "rate_paise_per_sqft": 500_000,
        "base_price_paise": 500_000_000,
        "registration_paise": 15_000_000,
        "brokerage_paise": 5_000_000,
        "rate_history": [
            {"on": valued_on.isoformat(), "rate_paise_per_sqft": 500_000}
        ],
    }

    networth = (await client.get("/api/v1/networth")).json()
    assert networth["assets_paise"] == 600_250_000
    assert networth["net_worth_paise"] == 600_250_000
    assert networth["invested_paise"] == 520_000_000
    line = next(row for row in networth["asset_lines"] if row["category"] == "real_estate")
    assert line["value_paise"] == 600_250_000
    assert line["invested_paise"] == 520_000_000

    alex_rows = (
        await client.get("/api/v1/assets", params={"owner": owner_name, "category": "real_estate"})
    ).json()
    assert len(alex_rows) == 1
    assert alex_rows[0]["current_value_paise"] == 360_150_000
    assert alex_rows[0]["invested_paise"] == 312_000_000
    sam_rows = (await client.get("/api/v1/assets", params={"owner": "Sam"})).json()
    assert len(sam_rows) == 1
    assert sam_rows[0]["current_value_paise"] == 240_100_000
    assert sam_rows[0]["invested_paise"] == 208_000_000

    events = (
        (
            await session.execute(
                select(ActivityEvent).where(ActivityEvent.action == "asset.created")
            )
        )
        .scalars()
        .all()
    )
    assert len(events) == 1
    assert events[0].entity_id == body["id"]


async def test_create_rate_validation_rejects_bad_inputs(client):
    await register(client)
    today = business_today()
    base = {
        "category": "real_estate",
        "name": "Bad rate",
        "invested_paise": 500_000_000,
        "details": {"area_sqft": 100, "rate_paise_per_sqft": 100_000},
    }
    invalid_details = [
        {"rate_paise_per_sqft": 100_000},
        {"area_sqft": 0, "rate_paise_per_sqft": 100_000},
        {"area_sqft": -5, "rate_paise_per_sqft": 100_000},
        {"area_sqft": "1.1234567", "rate_paise_per_sqft": 100_000},
        {"area_sqft": "abc", "rate_paise_per_sqft": 100_000},
        {"area_sqft": 10_000_001, "rate_paise_per_sqft": 100_000},
        {"area_sqft": 100, "rate_paise_per_sqft": 0},
        {"area_sqft": 100, "rate_paise_per_sqft": -1},
        {"area_sqft": 100, "rate_paise_per_sqft": 1.5},
        {"area_sqft": 100, "rate_paise_per_sqft": "abc"},
        {"area_sqft": 100, "rate_paise_per_sqft": 1_000_000_001},
        {"area_sqft": 10_000_000, "rate_paise_per_sqft": 1_000_000_000},
        {
            "area_sqft": 100,
            "rate_paise_per_sqft": 100_000,
            "rate_history": [
                {"on": (today + timedelta(days=1)).isoformat(), "rate_paise_per_sqft": 100_000}
            ],
        },
        {
            "area_sqft": 100,
            "rate_paise_per_sqft": 100_000,
            "rate_history": [
                {"on": "2025-01-01", "rate_paise_per_sqft": 100_000},
                {"on": "2025-01-01", "rate_paise_per_sqft": 110_000},
            ],
        },
        {
            "area_sqft": 100,
            "rate_paise_per_sqft": 100_000,
            "rate_history": [
                {"on": "2025-01-01", "rate_paise_per_sqft": 100_000, "note": "x" * 201}
            ],
        },
    ]
    for details in invalid_details:
        response = await create_asset(client, {**base, "details": details})
        assert response.status_code == 400, (details, response.text)

    mismatch = await create_asset(
        client, {**base, "current_value_paise": 9_999_999}
    )
    assert mismatch.status_code == 400
    assert "calculated" in mismatch.json()["detail"]

    matching = await create_asset(
        client, {**base, "current_value_paise": 10_000_000}
    )
    assert matching.status_code == 200, matching.text
    assert matching.json()["current_value_paise"] == 10_000_000
    # Only the valid asset exists.
    assert len((await client.get("/api/v1/assets?status=all")).json()) == 1


async def test_legacy_real_estate_without_rate_keeps_manual_value_and_valuations(client):
    await register(client)
    created = await create_asset(
        client,
        {
            "category": "real_estate",
            "name": "Legacy Home",
            "acquired_on": "2018-01-01",
            "invested_paise": 500_000_000,
            "current_value_paise": 650_000_000,
            "details": {"area_sqft": 1200, "base_price_paise": 480_000_000},
        },
    )
    assert created.status_code == 200, created.text
    asset_id = created.json()["id"]
    assert created.json()["current_value_paise"] == 650_000_000
    assert "rate_paise_per_sqft" not in created.json()["details"]

    renamed = await client.patch(
        f"/api/v1/assets/{asset_id}",
        json={"name": "Legacy Home renamed", "notes": "metadata only"},
        headers=csrf(client),
    )
    assert renamed.status_code == 200, renamed.text
    assert renamed.json()["current_value_paise"] == 650_000_000
    assert "rate_paise_per_sqft" not in renamed.json()["details"]

    valued = await client.post(
        f"/api/v1/assets/{asset_id}/valuations",
        json={"value_paise": 660_000_000, "note": "Broker estimate"},
        headers=csrf(client),
    )
    assert valued.status_code == 200, valued.text
    assert len((await client.get(f"/api/v1/assets/{asset_id}/valuations")).json()) == 1

    manual_patch = await client.patch(
        f"/api/v1/assets/{asset_id}",
        json={"details": {"area_sqft": 1200}, "current_value_paise": 670_000_000},
        headers=csrf(client),
    )
    assert manual_patch.status_code == 200, manual_patch.text
    assert manual_patch.json()["current_value_paise"] == 670_000_000
    assert "rate_paise_per_sqft" not in manual_patch.json()["details"]


async def test_rate_update_recomputes_value_history_valuations_and_audit(client, session):
    await register(client)
    today = business_today()
    old_date = today - timedelta(days=30)
    created = await create_asset(
        client,
        {
            "category": "real_estate",
            "name": "Appreciating Flat",
            "acquired_on": "2020-04-01",
            "invested_paise": 500_000_000,
            "valuation_on": old_date.isoformat(),
            "details": {
                "area_sqft": 1200,
                "rate_paise_per_sqft": 500_000,
                "base_price_paise": 500_000_000,
            },
        },
    )
    assert created.status_code == 200, created.text
    asset_id = created.json()["id"]
    assert created.json()["current_value_paise"] == 600_000_000

    blocked = await client.post(
        f"/api/v1/assets/{asset_id}/valuations",
        json={"value_paise": 700_000_000},
        headers=csrf(client),
    )
    assert blocked.status_code == 400
    assert "calculated from area × rate" in blocked.json()["detail"]

    # Raising the rate recalculates the value from area × rate and records rate history.
    updated = await client.patch(
        f"/api/v1/assets/{asset_id}",
        json={
            "details": {
                "area_sqft": 1200,
                "rate_paise_per_sqft": 600_000,
                "base_price_paise": 500_000_000,
            }
        },
        headers=csrf(client),
    )
    assert updated.status_code == 200, updated.text
    body = updated.json()
    assert body["current_value_paise"] == 720_000_000
    assert body["valuation_on"] == today.isoformat()
    assert body["details"]["rate_history"] == [
        {"on": old_date.isoformat(), "rate_paise_per_sqft": 500_000},
        {"on": today.isoformat(), "rate_paise_per_sqft": 600_000},
    ]

    valuations = (await client.get(f"/api/v1/assets/{asset_id}/valuations")).json()
    assert len(valuations) == 1
    assert valuations[0]["on"] == today.isoformat()
    assert valuations[0]["value_paise"] == 720_000_000
    assert valuations[0]["source"] == "rate"
    assert "Area 1200 sq.ft" in valuations[0]["note"]
    assert "₹6,000/sq.ft" in valuations[0]["note"]

    metadata = await client.patch(
        f"/api/v1/assets/{asset_id}",
        json={"name": "Appreciating Flat 2", "notes": "renamed"},
        headers=csrf(client),
    )
    assert metadata.status_code == 200, metadata.text
    assert metadata.json()["current_value_paise"] == 720_000_000
    assert metadata.json()["valuation_on"] == today.isoformat()
    assert len(metadata.json()["details"]["rate_history"]) == 2
    assert len((await client.get(f"/api/v1/assets/{asset_id}/valuations")).json()) == 1

    # Changing area with the same rate recomputes value but does not add a rate entry.
    area_change = await client.patch(
        f"/api/v1/assets/{asset_id}",
        json={
            "details": {
                "area_sqft": 1300,
                "rate_paise_per_sqft": 600_000,
                "base_price_paise": 500_000_000,
            }
        },
        headers=csrf(client),
    )
    assert area_change.status_code == 200, area_change.text
    assert area_change.json()["current_value_paise"] == 780_000_000
    assert len(area_change.json()["details"]["rate_history"]) == 2
    assert len((await client.get(f"/api/v1/assets/{asset_id}/valuations")).json()) == 2

    divergent = await client.patch(
        f"/api/v1/assets/{asset_id}",
        json={
            "details": {"area_sqft": 1300, "rate_paise_per_sqft": 600_000},
            "current_value_paise": 1,
        },
        headers=csrf(client),
    )
    assert divergent.status_code == 400
    assert "calculated" in divergent.json()["detail"]

    matching = await client.patch(
        f"/api/v1/assets/{asset_id}",
        json={
            "details": {"area_sqft": 1300, "rate_paise_per_sqft": 600_000},
            "current_value_paise": 780_000_000,
        },
        headers=csrf(client),
    )
    assert matching.status_code == 200, matching.text

    # Same-day rate correction replaces that date's history entry instead of duplicating it.
    corrected = await client.patch(
        f"/api/v1/assets/{asset_id}",
        json={
            "details": {"area_sqft": 1300, "rate_paise_per_sqft": 650_000},
            "valuation_on": today.isoformat(),
        },
        headers=csrf(client),
    )
    assert corrected.status_code == 200, corrected.text
    assert corrected.json()["current_value_paise"] == 845_000_000
    assert corrected.json()["details"]["rate_history"] == [
        {"on": old_date.isoformat(), "rate_paise_per_sqft": 500_000},
        {"on": today.isoformat(), "rate_paise_per_sqft": 650_000},
    ]
    assert corrected.json()["details"]["base_price_paise"] == 500_000_000
    assert len((await client.get(f"/api/v1/assets/{asset_id}/valuations")).json()) == 3

    # Removing the rate explicitly returns the property to a manually valued asset.
    manual = await client.patch(
        f"/api/v1/assets/{asset_id}",
        json={
            "details": {"rate_paise_per_sqft": None},
            "current_value_paise": 900_000_000,
        },
        headers=csrf(client),
    )
    assert manual.status_code == 200, manual.text
    assert manual.json()["current_value_paise"] == 900_000_000
    assert "rate_paise_per_sqft" not in manual.json()["details"]
    assert manual.json()["details"]["rate_history"] == [
        {"on": old_date.isoformat(), "rate_paise_per_sqft": 500_000},
        {"on": today.isoformat(), "rate_paise_per_sqft": 650_000},
    ]
    manual_val = await client.post(
        f"/api/v1/assets/{asset_id}/valuations",
        json={"value_paise": 910_000_000},
        headers=csrf(client),
    )
    assert manual_val.status_code == 200, manual_val.text

    events = (
        (await session.execute(select(ActivityEvent).order_by(ActivityEvent.id)))
        .scalars()
        .all()
    )
    valued_events = [event for event in events if event.action == "asset.valued"]
    assert len(valued_events) >= 3
    assert any(
        event.action == "asset.updated" and "from area × rate" in event.summary
        for event in events
    )


async def test_explicit_rate_history_sorting_upsert_and_disposal(client):
    await register(client)
    today = business_today()
    first = today - timedelta(days=100)
    second = today - timedelta(days=50)
    current = today - timedelta(days=10)
    created = await create_asset(
        client,
        {
            "category": "real_estate",
            "name": "History Plot",
            "acquired_on": "2021-04-01",
            "invested_paise": 100_000_000,
            "valuation_on": current.isoformat(),
            "owner_allocations": {"Alex": 100},
            "details": {
                "area_sqft": 100,
                "rate_paise_per_sqft": 500_000,
                "rate_history": [
                    {"on": second.isoformat(), "rate_paise_per_sqft": 450_000},
                    {
                        "on": first.isoformat(),
                        "rate_paise_per_sqft": 400_000,
                        "note": " Purchase ",
                    },
                ],
            },
        },
    )
    assert created.status_code == 200, created.text
    body = created.json()
    assert body["current_value_paise"] == 50_000_000
    assert body["details"]["rate_history"] == [
        {"on": first.isoformat(), "rate_paise_per_sqft": 400_000, "note": "Purchase"},
        {"on": second.isoformat(), "rate_paise_per_sqft": 450_000},
        {"on": current.isoformat(), "rate_paise_per_sqft": 500_000},
    ]

    disposed = await client.post(
        f"/api/v1/assets/{body['id']}/disposals",
        json={"proceeds_paise": 60_000_000, "on": today.isoformat()},
        headers=csrf(client),
    )
    assert disposed.status_code == 200, disposed.text
    sold = (await client.get(f"/api/v1/assets/{body['id']}")).json()
    assert sold["status"] == "sold"
    assert sold["current_value_paise"] == 0
    networth = (await client.get("/api/v1/networth")).json()
    assert networth["assets_paise"] == 0


async def test_rate_update_requires_csrf_and_isolates_households(client, session):
    await register(client)
    today = business_today()
    created = await create_asset(
        client,
        {
            "category": "real_estate",
            "name": "Secure Flat",
            "acquired_on": "2020-04-01",
            "invested_paise": 100_000_000,
            "details": {"area_sqft": 100, "rate_paise_per_sqft": 100_000},
        },
    )
    assert created.status_code == 200, created.text
    asset_id = created.json()["id"]

    no_csrf = await client.patch(
        f"/api/v1/assets/{asset_id}",
        json={"details": {"area_sqft": 100, "rate_paise_per_sqft": 200_000}},
    )
    assert no_csrf.status_code == 403

    # Bearer agent token applies to the domain API without CSRF; audit records agent source.
    token_response = await client.post(
        "/api/v1/agent-tokens",
        json={"name": "Rate Agent", "scopes": ["wealth:write"]},
        headers=csrf(client),
    )
    assert token_response.status_code == 200, token_response.text
    token = token_response.json()["token"]
    async with httpx.AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as agent:
        patched = await agent.patch(
            f"/api/v1/assets/{asset_id}",
            json={"details": {"area_sqft": 100, "rate_paise_per_sqft": 200_000}},
            headers={"Authorization": f"Bearer {token}"},
        )
        assert patched.status_code == 200, patched.text
        assert patched.json()["current_value_paise"] == 20_000_000
        assert patched.json()["valuation_on"] == today.isoformat()
    agent_event = (
        await session.execute(
            select(ActivityEvent)
            .where(ActivityEvent.action == "asset.updated", ActivityEvent.source == "agent")
            .order_by(ActivityEvent.id.desc())
        )
    ).scalars().first()
    assert agent_event is not None
    assert agent_event.actor == "Rate Agent"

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

    async with httpx.AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as other:
        login = await other.post(
            "/api/v1/auth/login",
            json={"email": "other@example.com", "password": PASSWORD},
        )
        assert login.status_code == 200, login.text
        other_headers = csrf(other)
        cross_get = await other.get(f"/api/v1/assets/{asset_id}")
        assert cross_get.status_code == 404
        cross_patch = await other.patch(
            f"/api/v1/assets/{asset_id}",
            json={"details": {"area_sqft": 100, "rate_paise_per_sqft": 300_000}},
            headers=other_headers,
        )
        assert cross_patch.status_code == 404


async def test_json_export_import_round_trip_and_legacy_backup_compatibility(client):
    await register(client)
    today = business_today()
    old = today - timedelta(days=20)
    rate_asset = await create_asset(
        client,
        {
            "category": "real_estate",
            "name": "Rate Flat",
            "acquired_on": "2020-04-01",
            "invested_paise": 500_000_000,
            "valuation_on": old.isoformat(),
            "owner_allocations": {"Alex": 100},
            "details": {
                "area_sqft": 1200,
                "rate_paise_per_sqft": 500_000,
                "base_price_paise": 500_000_000,
                "registration_paise": 10_000_000,
                "brokerage_paise": 5_000_000,
            },
        },
    )
    assert rate_asset.status_code == 200, rate_asset.text
    legacy = await create_asset(
        client,
        {
            "category": "real_estate",
            "name": "Legacy Plot",
            "acquired_on": "2018-01-01",
            "invested_paise": 100_000_000,
            "current_value_paise": 250_000_000,
            "owner_allocations": {"Alex": 100},
            "details": {"area_sqft": 900},
        },
    )
    assert legacy.status_code == 200, legacy.text

    backup = (await client.get("/api/v1/export")).json()
    assets_by_name = {asset["name"]: asset for asset in backup["assets"]}
    assert assets_by_name["Rate Flat"]["details"]["rate_paise_per_sqft"] == 500_000
    assert assets_by_name["Rate Flat"]["details"]["rate_history"] == [
        {"on": old.isoformat(), "rate_paise_per_sqft": 500_000}
    ]
    assert assets_by_name["Rate Flat"]["current_value_paise"] == 600_000_000
    assert "rate_paise_per_sqft" not in assets_by_name["Legacy Plot"]["details"]
    assert assets_by_name["Legacy Plot"]["current_value_paise"] == 250_000_000

    replaced = await client.post(
        "/api/v1/import?mode=replace&confirm=replace", json=backup, headers=csrf(client)
    )
    assert replaced.status_code == 200, replaced.text
    after = {asset["name"]: asset for asset in (await client.get("/api/v1/assets?status=all")).json()}
    assert after["Rate Flat"]["current_value_paise"] == 600_000_000
    assert after["Rate Flat"]["details"]["rate_paise_per_sqft"] == 500_000
    assert after["Rate Flat"]["details"]["rate_history"] == [
        {"on": old.isoformat(), "rate_paise_per_sqft": 500_000}
    ]
    assert after["Legacy Plot"]["current_value_paise"] == 250_000_000

    # Older backups without rate fields continue to import with manual values intact.
    legacy_backup = copy.deepcopy(backup)
    for asset in legacy_backup["assets"]:
        if asset["category"] == "real_estate":
            asset["details"].pop("rate_paise_per_sqft", None)
            asset["details"].pop("rate_history", None)
    for asset in legacy_backup["assets"]:
        if asset["name"] == "Rate Flat":
            asset["current_value_paise"] = 610_000_000
    imported_legacy = await client.post(
        "/api/v1/import?mode=replace&confirm=replace",
        json=legacy_backup,
        headers=csrf(client),
    )
    assert imported_legacy.status_code == 200, imported_legacy.text
    legacy_after = {
        asset["name"]: asset for asset in (await client.get("/api/v1/assets?status=all")).json()
    }
    assert legacy_after["Rate Flat"]["current_value_paise"] == 610_000_000
    assert "rate_paise_per_sqft" not in legacy_after["Rate Flat"]["details"]

    # Import rejects a rate-driven asset whose stored current value diverges from area × rate.
    divergent = copy.deepcopy(backup)
    for asset in divergent["assets"]:
        if asset["name"] == "Rate Flat":
            asset["current_value_paise"] += 1
    rejected = await client.post(
        "/api/v1/import?mode=replace&confirm=replace",
        json=divergent,
        headers=csrf(client),
    )
    assert rejected.status_code == 400
    assert "current_value_paise must equal area_sqft × rate_paise_per_sqft" in rejected.json()[
        "detail"
    ]


async def test_csv_export_import_and_template_carry_rate_details(client):
    await register(client)
    today = business_today()
    created = await create_asset(
        client,
        {
            "category": "real_estate",
            "name": "CSV Flat",
            "acquired_on": "2020-04-01",
            "invested_paise": 500_000_000,
            "owner_allocations": {"Alex": 100},
            "details": {
                "area_sqft": 1200,
                "rate_paise_per_sqft": 500_000,
                "base_price_paise": 500_000_000,
            },
        },
    )
    assert created.status_code == 200, created.text

    template = await client.get("/api/v1/import/assets/template.csv")
    assert template.status_code == 200
    template_headers = next(csv.reader(io.StringIO(template.text)))
    assert template_headers == CSV_IMPORT_HEADERS["assets"]
    assert "details" in template_headers

    exported = await client.get("/api/v1/export/assets.csv")
    assert exported.status_code == 200
    rows = list(csv.DictReader(io.StringIO(exported.text)))
    flat = next(row for row in rows if row["name"] == "CSV Flat")
    exported_details = json.loads(flat["details"])
    assert exported_details["rate_paise_per_sqft"] == 500_000
    assert exported_details["rate_history"] == [
        {"on": today.isoformat(), "rate_paise_per_sqft": 500_000}
    ]
    assert int(flat["current_value_paise"]) == 600_000_000

    # CSV import recomputes rate-driven value server-side from area × rate.
    headers = CSV_IMPORT_HEADERS["assets"]
    rate_csv = csv_bytes(
        headers,
        [
            {
                "category": "real_estate",
                "name": "CSV Rate New",
                "owner_allocations": '{"Alex": 100}',
                "acquired_on": "2021-04-01",
                "invested_paise": "200000000",
                "current_value_paise": "",
                "monthly_investment_paise": "0",
                "valuation_on": (today - timedelta(days=15)).isoformat(),
                "notes": "",
                "details": json.dumps(
                    {
                        "area_sqft": 1500.5,
                        "rate_paise_per_sqft": 400_000,
                        "base_price_paise": 200_000_000,
                    }
                ),
            },
            {
                "category": "real_estate",
                "name": "CSV Legacy Manual",
                "owner_allocations": '{"Alex": 100}',
                "acquired_on": "2019-04-01",
                "invested_paise": "100000000",
                "current_value_paise": "180000000",
                "monthly_investment_paise": "0",
                "valuation_on": "2026-01-01",
                "notes": "",
                "details": '{"area_sqft": 900}',
            },
        ],
    )
    preview = await post_csv(client, rate_csv, dry_run=True)
    assert preview.status_code == 200, preview.text
    assert preview.json()["valid"] is True, preview.json()
    assert preview.json()["counts"] == {"assets": 2}
    commit = await post_csv(client, rate_csv, dry_run=False)
    assert commit.status_code == 200, commit.text
    assets = {
        asset["name"]: asset
        for asset in (await client.get("/api/v1/assets?status=all")).json()
    }
    assert assets["CSV Rate New"]["current_value_paise"] == 600_200_000
    assert assets["CSV Rate New"]["details"]["rate_paise_per_sqft"] == 400_000
    assert assets["CSV Rate New"]["details"]["area_sqft"] == 1500.5
    assert assets["CSV Rate New"]["details"]["rate_history"] == [
        {
            "on": (today - timedelta(days=15)).isoformat(),
            "rate_paise_per_sqft": 400_000,
        }
    ]
    assert assets["CSV Legacy Manual"]["current_value_paise"] == 180_000_000
    assert "rate_paise_per_sqft" not in assets["CSV Legacy Manual"]["details"]

    # Rate-without-area and divergent current value are rejected with row/column errors.
    bad_rows = [
        {
            "category": "real_estate",
            "name": "Rate no area",
            "owner_allocations": '{"Alex": 100}',
            "acquired_on": "2021-04-01",
            "invested_paise": "100000000",
            "details": '{"rate_paise_per_sqft": 100000}',
        },
        {
            "category": "real_estate",
            "name": "Rate mismatch",
            "owner_allocations": '{"Alex": 100}',
            "acquired_on": "2021-04-01",
            "invested_paise": "100000000",
            "current_value_paise": "1",
            "details": '{"area_sqft": 100, "rate_paise_per_sqft": 100000}',
        },
    ]
    bad_preview = await post_csv(client, csv_bytes(headers, bad_rows), dry_run=True)
    assert bad_preview.status_code == 200, bad_preview.text
    bad_body = bad_preview.json()
    assert bad_body["valid"] is False
    errors_by_row = {error["row"]: error for error in bad_body["errors"]}
    assert errors_by_row[2]["column"] == "details"
    assert "requires details.area_sqft" in errors_by_row[2]["message"]
    assert errors_by_row[3]["column"] == "current_value_paise"
    assert "calculated" in errors_by_row[3]["message"]
    failed_commit = await post_csv(client, csv_bytes(headers, bad_rows), dry_run=False)
    assert failed_commit.status_code == 400
    assert len((await client.get("/api/v1/assets?status=all")).json()) == 3


async def test_sold_rate_property_not_resurrected_and_export_import_round_trip(client, session):
    await register(client)
    today = business_today()
    created = await create_asset(
        client,
        {
            "category": "real_estate",
            "name": "Sold Rate Flat",
            "acquired_on": "2020-04-01",
            "invested_paise": 8_000_000,
            "owner_allocations": {"Alex": 100},
            "details": {
                "area_sqft": 100,
                "rate_paise_per_sqft": 100_000,
                "base_price_paise": 8_000_000,
            },
        },
    )
    assert created.status_code == 200, created.text
    asset_id = created.json()["id"]
    assert created.json()["current_value_paise"] == 10_000_000
    disposed = await client.post(
        f"/api/v1/assets/{asset_id}/disposals",
        json={"proceeds_paise": 12_000_000, "on": today.isoformat()},
        headers=csrf(client),
    )
    assert disposed.status_code == 200, disposed.text

    metadata = await client.patch(
        f"/api/v1/assets/{asset_id}",
        json={
            "name": "Sold Rate Flat",
            "notes": "after sale",
            "acquired_on": "2020-04-02",
            "owner_allocations": {"Alex": 100},
        },
        headers=csrf(client),
    )
    assert metadata.status_code == 200, metadata.text
    body = metadata.json()
    assert body["status"] == "sold"
    assert body["notes"] == "after sale"
    assert body["acquired_on"] == "2020-04-02"
    assert body["owner_allocations"] == {"Alex": 100}
    assert body["current_value_paise"] == 0
    assert body["details"]["rate_paise_per_sqft"] == 100_000
    assert body["details"]["rate_history"] == [
        {"on": today.isoformat(), "rate_paise_per_sqft": 100_000}
    ]
    assert (await client.get(f"/api/v1/assets/{asset_id}/valuations")).json() == []

    for payload in (
        {"details": {"rate_paise_per_sqft": 200_000}},
        {"current_value_paise": 1},
        {"valuation_on": today.isoformat()},
        {"details": None},
        {"current_value_paise": None},
        {"valuation_on": None},
    ):
        rejected = await client.patch(
            f"/api/v1/assets/{asset_id}", json=payload, headers=csrf(client)
        )
        assert rejected.status_code == 400, (payload, rejected.text)
        assert "sold assets cannot be revalued" in rejected.json()["detail"]
    after_reject = (await client.get(f"/api/v1/assets/{asset_id}")).json()
    assert after_reject["current_value_paise"] == 0
    assert after_reject["details"]["rate_paise_per_sqft"] == 100_000

    events = (
        (await session.execute(select(ActivityEvent).order_by(ActivityEvent.id)))
        .scalars()
        .all()
    )
    assert [event.action for event in events if event.action == "asset.valued"] == []
    assert any(
        event.action == "asset.updated" and "from area × rate" not in event.summary
        for event in events
    )

    backup = (await client.get("/api/v1/export")).json()
    sold = next(asset for asset in backup["assets"] if asset["name"] == "Sold Rate Flat")
    assert sold["status"] == "sold"
    assert sold["current_value_paise"] == 0
    assert sold["details"]["rate_paise_per_sqft"] == 100_000
    restored = await client.post(
        "/api/v1/import?mode=replace&confirm=replace", json=backup, headers=csrf(client)
    )
    assert restored.status_code == 200, restored.text
    after_restore = (await client.get(f"/api/v1/assets/{asset_id}")).json()
    assert after_restore["status"] == "sold"
    assert after_restore["current_value_paise"] == 0
    assert after_restore["details"]["rate_paise_per_sqft"] == 100_000

    bad_backup = copy.deepcopy(backup)
    for asset in bad_backup["assets"]:
        if asset["name"] == "Sold Rate Flat":
            asset["current_value_paise"] = 1
    rejected_import = await client.post(
        "/api/v1/import?mode=replace&confirm=replace",
        json=bad_backup,
        headers=csrf(client),
    )
    assert rejected_import.status_code == 400
    assert "must be 0 for a sold asset" in rejected_import.json()["detail"]


async def test_future_valuation_on_rejected_for_rate_driven_assets(client):
    await register(client)
    today = business_today()
    future = (today + timedelta(days=3)).isoformat()
    rejected_create = await create_asset(
        client,
        {
            "category": "real_estate",
            "name": "Future rate property",
            "acquired_on": "2020-04-01",
            "invested_paise": 1_000_000,
            "valuation_on": future,
            "details": {"area_sqft": 100, "rate_paise_per_sqft": 100_000},
        },
    )
    assert rejected_create.status_code == 400
    assert "valuation_on cannot be in the future" in rejected_create.json()["detail"]
    assert (await client.get("/api/v1/assets?status=all")).json() == []

    created = await create_asset(
        client,
        {
            "category": "real_estate",
            "name": "Rate property",
            "acquired_on": "2020-04-01",
            "invested_paise": 1_000_000,
            "details": {"area_sqft": 100, "rate_paise_per_sqft": 100_000},
        },
    )
    assert created.status_code == 200, created.text
    asset_id = created.json()["id"]
    rejected_patch = await client.patch(
        f"/api/v1/assets/{asset_id}",
        json={
            "details": {"rate_paise_per_sqft": 200_000},
            "valuation_on": future,
        },
        headers=csrf(client),
    )
    assert rejected_patch.status_code == 400
    assert "valuation_on cannot be in the future" in rejected_patch.json()["detail"]
    rejected_metadata_date = await client.patch(
        f"/api/v1/assets/{asset_id}",
        json={"valuation_on": future},
        headers=csrf(client),
    )
    assert rejected_metadata_date.status_code == 400
    unchanged = (await client.get(f"/api/v1/assets/{asset_id}")).json()
    assert unchanged["current_value_paise"] == 10_000_000
    assert unchanged["details"]["rate_paise_per_sqft"] == 100_000
    assert unchanged["valuation_on"] == today.isoformat()

    legacy_future = await create_asset(
        client,
        {
            "category": "real_estate",
            "name": "Legacy future",
            "acquired_on": "2020-04-01",
            "invested_paise": 1_000_000,
            "current_value_paise": 2_000_000,
            "valuation_on": future,
            "details": {"area_sqft": 100},
        },
    )
    assert legacy_future.status_code == 200, legacy_future.text
    assert legacy_future.json()["valuation_on"] == future


async def test_category_switch_recomputes_rate_valuation_without_bypass(client):
    await register(client)
    created = await create_asset(
        client,
        {
            "category": "real_estate",
            "name": "Switch Flat",
            "acquired_on": "2020-04-01",
            "invested_paise": 5_000_000,
            "details": {
                "area_sqft": 100,
                "rate_paise_per_sqft": 100_000,
                "base_price_paise": 5_000_000,
            },
        },
    )
    assert created.status_code == 200, created.text
    asset_id = created.json()["id"]

    moved = await client.patch(
        f"/api/v1/assets/{asset_id}",
        json={"category": "other", "current_value_paise": 1},
        headers=csrf(client),
    )
    assert moved.status_code == 200, moved.text
    assert moved.json()["category"] == "other"
    assert moved.json()["current_value_paise"] == 1
    assert moved.json()["details"]["rate_paise_per_sqft"] == 100_000

    returned = await client.patch(
        f"/api/v1/assets/{asset_id}",
        json={"category": "real_estate"},
        headers=csrf(client),
    )
    assert returned.status_code == 200, returned.text
    assert returned.json()["category"] == "real_estate"
    assert returned.json()["current_value_paise"] == 10_000_000
    valuations = (await client.get(f"/api/v1/assets/{asset_id}/valuations")).json()
    assert len(valuations) == 1
    assert valuations[0]["source"] == "rate"
    assert valuations[0]["value_paise"] == 10_000_000

    moved_again = await client.patch(
        f"/api/v1/assets/{asset_id}",
        json={"category": "other", "current_value_paise": 1},
        headers=csrf(client),
    )
    assert moved_again.status_code == 200, moved_again.text
    divergent = await client.patch(
        f"/api/v1/assets/{asset_id}",
        json={"category": "real_estate", "current_value_paise": 1},
        headers=csrf(client),
    )
    assert divergent.status_code == 400
    assert "calculated" in divergent.json()["detail"]
    still_other = (await client.get(f"/api/v1/assets/{asset_id}")).json()
    assert still_other["category"] == "other"
    assert still_other["current_value_paise"] == 1


async def test_patch_details_merges_real_estate_fields_and_explicit_null_clears(client):
    await register(client)
    created = await create_asset(
        client,
        {
            "category": "real_estate",
            "name": "Merge Flat",
            "acquired_on": "2020-04-01",
            "invested_paise": 10_500_000,
            "details": {
                "area_sqft": 1000,
                "rate_paise_per_sqft": 100_000,
                "base_price_paise": 10_000_000,
                "registration_paise": 300_000,
                "brokerage_paise": 200_000,
            },
        },
    )
    assert created.status_code == 200, created.text
    asset_id = created.json()["id"]
    assert created.json()["current_value_paise"] == 100_000_000

    area_only = await client.patch(
        f"/api/v1/assets/{asset_id}",
        json={"details": {"area_sqft": 1300}},
        headers=csrf(client),
    )
    assert area_only.status_code == 200, area_only.text
    body = area_only.json()
    assert body["current_value_paise"] == 130_000_000
    assert body["details"]["area_sqft"] == 1300
    assert body["details"]["rate_paise_per_sqft"] == 100_000
    assert body["details"]["base_price_paise"] == 10_000_000
    assert body["details"]["registration_paise"] == 300_000
    assert body["details"]["brokerage_paise"] == 200_000
    assert body["details"]["rate_history"] == [
        {"on": business_today().isoformat(), "rate_paise_per_sqft": 100_000}
    ]

    area_and_rate = await client.patch(
        f"/api/v1/assets/{asset_id}",
        json={"details": {"area_sqft": 1400, "rate_paise_per_sqft": 200_000}},
        headers=csrf(client),
    )
    assert area_and_rate.status_code == 200, area_and_rate.text
    body = area_and_rate.json()
    assert body["current_value_paise"] == 280_000_000
    assert body["details"]["area_sqft"] == 1400
    assert body["details"]["rate_paise_per_sqft"] == 200_000
    assert body["details"]["base_price_paise"] == 10_000_000
    assert body["details"]["registration_paise"] == 300_000
    assert body["details"]["brokerage_paise"] == 200_000
    assert body["details"]["rate_history"] == [
        {"on": business_today().isoformat(), "rate_paise_per_sqft": 200_000}
    ]

    cleared = await client.patch(
        f"/api/v1/assets/{asset_id}",
        json={
            "details": {"rate_paise_per_sqft": None, "registration_paise": None},
            "current_value_paise": 300_000_000,
        },
        headers=csrf(client),
    )
    assert cleared.status_code == 200, cleared.text
    body = cleared.json()
    assert body["current_value_paise"] == 300_000_000
    assert "rate_paise_per_sqft" not in body["details"]
    assert "registration_paise" not in body["details"]
    assert body["details"]["area_sqft"] == 1400
    assert body["details"]["base_price_paise"] == 10_000_000
    assert body["details"]["brokerage_paise"] == 200_000
    assert body["details"]["rate_history"] == [
        {"on": business_today().isoformat(), "rate_paise_per_sqft": 200_000}
    ]

    area_manual = await client.patch(
        f"/api/v1/assets/{asset_id}",
        json={"details": {"area_sqft": 1500}},
        headers=csrf(client),
    )
    assert area_manual.status_code == 200, area_manual.text
    assert area_manual.json()["current_value_paise"] == 300_000_000
    assert area_manual.json()["details"]["area_sqft"] == 1500
    assert "rate_paise_per_sqft" not in area_manual.json()["details"]


async def test_archived_rate_change_appends_valuation_and_audit(client, session):
    await register(client)
    created = await create_asset(
        client,
        {
            "category": "real_estate",
            "name": "Archived Flat",
            "acquired_on": "2020-04-01",
            "invested_paise": 1_000_000,
            "owner_allocations": {"Alex": 100},
            "details": {"area_sqft": 100, "rate_paise_per_sqft": 100_000},
        },
    )
    assert created.status_code == 200, created.text
    asset_id = created.json()["id"]
    archived = await client.patch(
        f"/api/v1/assets/{asset_id}", json={"status": "archived"}, headers=csrf(client)
    )
    assert archived.status_code == 200, archived.text
    assert archived.json()["status"] == "archived"
    assert (await client.get("/api/v1/networth")).json()["assets_paise"] == 0

    revalued = await client.patch(
        f"/api/v1/assets/{asset_id}",
        json={"details": {"rate_paise_per_sqft": 200_000}},
        headers=csrf(client),
    )
    assert revalued.status_code == 200, revalued.text
    assert revalued.json()["status"] == "archived"
    assert revalued.json()["current_value_paise"] == 20_000_000
    valuations = (await client.get(f"/api/v1/assets/{asset_id}/valuations")).json()
    assert len(valuations) == 1
    assert valuations[0]["source"] == "rate"
    assert valuations[0]["value_paise"] == 20_000_000
    events = (
        (await session.execute(select(ActivityEvent)))
        .scalars()
        .all()
    )
    assert any(event.action == "asset.valued" for event in events)
    assert (await client.get("/api/v1/networth")).json()["assets_paise"] == 0


async def test_rate_history_cap_rejects_automatic_append_without_partial_write(client):
    await register(client)
    today = business_today()
    entries = [
        {
            "on": (today - timedelta(days=index + 1)).isoformat(),
            "rate_paise_per_sqft": 100_000 + index,
        }
        for index in range(500)
    ]
    created = await create_asset(
        client,
        {
            "category": "real_estate",
            "name": "Capped History Flat",
            "acquired_on": "2020-04-01",
            "invested_paise": 5_000_000,
            "current_value_paise": 5_000_000,
            "details": {"area_sqft": 100, "rate_history": entries},
        },
    )
    assert created.status_code == 200, created.text
    asset_id = created.json()["id"]
    assert len(created.json()["details"]["rate_history"]) == 500

    rejected = await client.patch(
        f"/api/v1/assets/{asset_id}",
        json={"details": {"rate_paise_per_sqft": 100_000}},
        headers=csrf(client),
    )
    assert rejected.status_code == 400
    assert "at most 500 entries" in rejected.json()["detail"]
    unchanged = (await client.get(f"/api/v1/assets/{asset_id}")).json()
    assert unchanged["current_value_paise"] == 5_000_000
    assert "rate_paise_per_sqft" not in unchanged["details"]
    assert len(unchanged["details"]["rate_history"]) == 500

    entries_with_today = list(entries[:499])
    entries_with_today.append({"on": today.isoformat(), "rate_paise_per_sqft": 100_000})
    allowed = await create_asset(
        client,
        {
            "category": "real_estate",
            "name": "Capped Today Flat",
            "acquired_on": "2020-04-01",
            "invested_paise": 5_000_000,
            "valuation_on": today.isoformat(),
            "details": {
                "area_sqft": 100,
                "rate_paise_per_sqft": 100_000,
                "rate_history": entries_with_today,
            },
        },
    )
    assert allowed.status_code == 200, allowed.text
    assert len(allowed.json()["details"]["rate_history"]) == 500
    assert allowed.json()["current_value_paise"] == 10_000_000


async def test_same_date_rate_update_preserves_history_note_and_zero_current_value(client):
    await register(client)
    today = business_today()
    old = today - timedelta(days=10)
    created = await create_asset(
        client,
        {
            "category": "real_estate",
            "name": "Note Flat",
            "acquired_on": "2020-04-01",
            "invested_paise": 5_000_000,
            "valuation_on": old.isoformat(),
            "details": {
                "area_sqft": 100,
                "rate_paise_per_sqft": 100_000,
                "rate_history": [
                    {
                        "on": old.isoformat(),
                        "rate_paise_per_sqft": 100_000,
                        "note": "Purchase quote",
                    }
                ],
            },
        },
    )
    assert created.status_code == 200, created.text
    asset_id = created.json()["id"]
    assert created.json()["details"]["rate_history"] == [
        {
            "on": old.isoformat(),
            "rate_paise_per_sqft": 100_000,
            "note": "Purchase quote",
        }
    ]

    updated = await client.patch(
        f"/api/v1/assets/{asset_id}",
        json={
            "details": {"rate_paise_per_sqft": 120_000},
            "valuation_on": old.isoformat(),
        },
        headers=csrf(client),
    )
    assert updated.status_code == 200, updated.text
    assert updated.json()["current_value_paise"] == 12_000_000
    assert updated.json()["details"]["rate_history"] == [
        {
            "on": old.isoformat(),
            "rate_paise_per_sqft": 120_000,
            "note": "Purchase quote",
        }
    ]

    zero_current = await client.patch(
        f"/api/v1/assets/{asset_id}",
        json={"details": {"rate_paise_per_sqft": 130_000}, "current_value_paise": 0},
        headers=csrf(client),
    )
    assert zero_current.status_code == 200, zero_current.text
    assert zero_current.json()["current_value_paise"] == 13_000_000
    assert zero_current.json()["details"]["rate_history"] == [
        {
            "on": old.isoformat(),
            "rate_paise_per_sqft": 120_000,
            "note": "Purchase quote",
        },
        {"on": today.isoformat(), "rate_paise_per_sqft": 130_000},
    ]


async def test_json_import_accepts_legacy_invalid_area_without_rate_fields(client):
    await register(client)
    created = await create_asset(
        client,
        {
            "category": "real_estate",
            "name": "Legacy Base",
            "acquired_on": "2018-01-01",
            "invested_paise": 10_000_000,
            "current_value_paise": 20_000_000,
            "owner_allocations": {"Alex": 100},
            "details": {"area_sqft": 900},
        },
    )
    assert created.status_code == 200, created.text
    backup = (await client.get("/api/v1/export")).json()
    base = next(asset for asset in backup["assets"] if asset["name"] == "Legacy Base")
    variants = [
        ("Legacy Text", {"area_sqft": "not-a-number", "legacy": True}),
        ("Legacy Precision", {"area_sqft": "1.1234567"}),
        ("Legacy Zero", {"area_sqft": 0}),
    ]
    legacy_assets = []
    for name, details in variants:
        asset = copy.deepcopy(base)
        asset["name"] = name
        asset["details"] = details
        asset["current_value_paise"] = 123_000_000
        asset["status"] = "active"
        asset["valuations"] = []
        asset["disposals"] = []
        asset["business_transactions"] = []
        asset["investment_transactions"] = []
        legacy_assets.append(asset)
    legacy_backup = copy.deepcopy(backup)
    legacy_backup["assets"] = legacy_assets
    imported = await client.post(
        "/api/v1/import?mode=replace&confirm=replace",
        json=legacy_backup,
        headers=csrf(client),
    )
    assert imported.status_code == 200, imported.text
    assets = {
        asset["name"]: asset
        for asset in (await client.get("/api/v1/assets?status=all")).json()
    }
    for name, details in variants:
        assert assets[name]["current_value_paise"] == 123_000_000
        assert assets[name]["details"] == details

    malformed_rate_backup = copy.deepcopy(legacy_backup)
    malformed_rate_backup["assets"][0]["details"] = {
        "area_sqft": "not-a-number",
        "rate_paise_per_sqft": 100_000,
    }
    rejected = await client.post(
        "/api/v1/import?mode=replace&confirm=replace",
        json=malformed_rate_backup,
        headers=csrf(client),
    )
    assert rejected.status_code == 400
    assert "area_sqft" in rejected.json()["detail"]


async def test_category_switch_to_real_estate_rejects_malformed_stored_details(client):
    await register(client)
    created = await create_asset(
        client,
        {
            "category": "other",
            "name": "Malformed Other",
            "invested_paise": 1_000_000,
            "current_value_paise": 2_000_000,
            "details": {"area_sqft": "bad", "rate_paise_per_sqft": "bad"},
        },
    )
    assert created.status_code == 200, created.text
    asset_id = created.json()["id"]

    rejected = await client.patch(
        f"/api/v1/assets/{asset_id}",
        json={"category": "real_estate"},
        headers=csrf(client),
    )
    assert rejected.status_code == 400
    assert "details.area_sqft" in rejected.json()["detail"]
    unchanged = (await client.get(f"/api/v1/assets/{asset_id}")).json()
    assert unchanged["category"] == "other"
    assert unchanged["current_value_paise"] == 2_000_000
    assert unchanged["details"] == {
        "area_sqft": "bad",
        "rate_paise_per_sqft": "bad",
    }


async def test_category_switch_to_real_estate_rejects_stored_future_valuation_on(client):
    await register(client)
    today = business_today()
    future = today + timedelta(days=5)
    created = await create_asset(
        client,
        {
            "category": "real_estate",
            "name": "Future Stored Flat",
            "acquired_on": "2020-04-01",
            "invested_paise": 5_000_000,
            "valuation_on": today.isoformat(),
            "details": {"area_sqft": 100, "rate_paise_per_sqft": 100_000},
        },
    )
    assert created.status_code == 200, created.text
    asset_id = created.json()["id"]
    assert created.json()["current_value_paise"] == 10_000_000

    moved = await client.patch(
        f"/api/v1/assets/{asset_id}",
        json={"category": "other"},
        headers=csrf(client),
    )
    assert moved.status_code == 200, moved.text
    assert moved.json()["category"] == "other"
    future_patch = await client.patch(
        f"/api/v1/assets/{asset_id}",
        json={"valuation_on": future.isoformat()},
        headers=csrf(client),
    )
    assert future_patch.status_code == 200, future_patch.text
    assert future_patch.json()["category"] == "other"
    assert future_patch.json()["valuation_on"] == future.isoformat()

    rejected = await client.patch(
        f"/api/v1/assets/{asset_id}",
        json={"category": "real_estate"},
        headers=csrf(client),
    )
    assert rejected.status_code == 400
    assert "valuation_on cannot be in the future" in rejected.json()["detail"]
    still_other = (await client.get(f"/api/v1/assets/{asset_id}")).json()
    assert still_other["category"] == "other"
    assert still_other["valuation_on"] == future.isoformat()
    assert still_other["current_value_paise"] == 10_000_000

    corrected = await client.patch(
        f"/api/v1/assets/{asset_id}",
        json={"category": "real_estate", "valuation_on": today.isoformat()},
        headers=csrf(client),
    )
    assert corrected.status_code == 200, corrected.text
    assert corrected.json()["category"] == "real_estate"
    assert corrected.json()["valuation_on"] == today.isoformat()
    assert corrected.json()["current_value_paise"] == 10_000_000
    valuations = (await client.get(f"/api/v1/assets/{asset_id}/valuations")).json()
    assert len(valuations) == 1
    assert valuations[0]["source"] == "rate"
    assert valuations[0]["value_paise"] == 10_000_000


def test_asset_update_query_uses_postgres_row_lock():
    statement = _asset_for_update_query(42, 7)
    sql = str(
        statement.compile(
            dialect=postgresql.dialect(), compile_kwargs={"literal_binds": True}
        )
    )
    assert "FOR UPDATE" in sql
    assert "assets.id = 42" in sql
    assert "assets.household_id = 7" in sql
