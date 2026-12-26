"""Asset multi-owner split editing: validation, net worth, audit, auth and round-trip."""

from __future__ import annotations

import csv
import io

import httpx
import pytest
from httpx import ASGITransport
from sqlalchemy import func, select
from sqlalchemy.dialects import postgresql

from wealthtracker.db import session_factory
from wealthtracker.main import app
from wealthtracker.models import ActivityEvent, Asset, Household, Owner
from wealthtracker.services import assets as assets_service
from wealthtracker.services.errors import DomainError

PASSWORD = "WealthLedger#2026"


async def register(client, email="owners@example.com"):
    response = await client.post(
        "/api/v1/auth/register",
        json={
            "household_name": "Our household",
            "name": "Aravindh",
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
    body = {
        "category": "real_estate",
        "name": "Shared flat",
        "invested_paise": 8_000_000,
        "current_value_paise": 10_000_000,
        "acquired_on": "2020-04-01",
        **payload,
    }
    response = await client.post("/api/v1/assets", json=body, headers=headers)
    return response


async def owner_events(household_id: int) -> list[ActivityEvent]:
    async with session_factory()() as fresh:
        rows = (
            await fresh.execute(
                select(ActivityEvent)
                .where(
                    ActivityEvent.household_id == household_id,
                    ActivityEvent.action == "asset.owners_updated",
                )
                .order_by(ActivityEvent.id)
            )
        ).scalars().all()
        return list(rows)


async def test_edit_owner_splits_updates_networth_filters_and_audits(client):
    signup = await register(client)
    household_id = signup["user"]["household_id"]
    headers = csrf(client)
    await add_owner(client, headers, "Jothika")
    await add_owner(client, headers, "Joint")

    created = await create_asset(
        client,
        headers,
        owner_allocations={"Aravindh": 60, "Jothika": 40},
    )
    assert created.status_code == 200, created.text
    asset_id = created.json()["id"]

    # Baseline owner-filtered net worth and lists use the stored percentages.
    assert (await client.get("/api/v1/networth")).json()["assets_paise"] == 10_000_000
    assert (
        await client.get("/api/v1/networth", params={"owner": "Aravindh"})
    ).json()["assets_paise"] == 6_000_000
    assert (
        await client.get("/api/v1/networth", params={"owner": "Jothika"})
    ).json()["assets_paise"] == 4_000_000
    assert (
        await client.get("/api/v1/networth", params={"owner": "Joint"})
    ).json()["assets_paise"] == 0

    # Record a historical snapshot before correcting the split.
    snapshot = await client.post(
        "/api/v1/history/snapshots",
        json={"month": "2026-12", "note": "Before split correction"},
        headers=headers,
    )
    assert snapshot.status_code == 200, snapshot.text
    original_snapshot = snapshot.json()

    # Edit via the existing asset PATCH route; owner names canonicalize case-insensitively.
    edited = await client.patch(
        f"/api/v1/assets/{asset_id}",
        json={"owner_allocations": {"aravindh": 30, " jothika ": 70}},
        headers=headers,
    )
    assert edited.status_code == 200, edited.text
    body = edited.json()
    assert body["owner_allocations"] == {"Aravindh": 30, "Jothika": 70}
    assert body["current_value_paise"] == 10_000_000

    # Household total is unchanged; member views and lists reflect the new split immediately.
    assert (await client.get("/api/v1/networth")).json()["assets_paise"] == 10_000_000
    own_a = (await client.get("/api/v1/networth", params={"owner": "Aravindh"})).json()
    own_j = (await client.get("/api/v1/networth", params={"owner": "Jothika"})).json()
    own_joint = (await client.get("/api/v1/networth", params={"owner": "Joint"})).json()
    assert own_a["assets_paise"] == 3_000_000
    assert own_j["assets_paise"] == 7_000_000
    assert own_joint["assets_paise"] == 0

    assets_a = (await client.get("/api/v1/assets", params={"owner": "Aravindh"})).json()
    assets_j = (await client.get("/api/v1/assets", params={"owner": "Jothika"})).json()
    assets_joint = (await client.get("/api/v1/assets", params={"owner": "Joint"})).json()
    assert [(row["id"], row["current_value_paise"]) for row in assets_a] == [(asset_id, 3_000_000)]
    assert [(row["id"], row["current_value_paise"]) for row in assets_j] == [(asset_id, 7_000_000)]
    assert assets_joint == []
    detail = (await client.get(f"/api/v1/assets/{asset_id}")).json()
    assert detail["owner_allocations"] == {"Aravindh": 30, "Jothika": 70}
    owners_read = await client.get(f"/api/v1/assets/{asset_id}/owners")
    assert owners_read.status_code == 200
    assert owners_read.json()["owner_allocations"] == {"Aravindh": 30, "Jothika": 70}

    # Historical snapshot data stays as recorded (no per-owner snapshot rewrite).
    history = (await client.get("/api/v1/history")).json()
    stored = next(row for row in history if row["month"] == "2026-12")
    assert stored["assets_paise"] == original_snapshot["assets_paise"]
    assert stored["net_worth_paise"] == original_snapshot["net_worth_paise"]

    events = await owner_events(household_id)
    assert len(events) == 1
    event = events[0]
    assert event.entity_type == "asset" and event.entity_id == asset_id
    assert event.source == "web"
    assert event.summary == (
        "Shared flat ownership updated to Aravindh 30%, Jothika 70% "
        "(was Aravindh 60%, Jothika 40%)"
    )
    assert event.before_json == {"owner_allocations": {"Aravindh": 60, "Jothika": 40}}
    assert event.after_json == {"owner_allocations": {"Aravindh": 30, "Jothika": 70}}
    # Ownership-only PATCH writes the dedicated audit event rather than a generic asset.updated.
    async with session_factory()() as fresh:
        updated_events = (
            await fresh.execute(
                select(func.count())
                .select_from(ActivityEvent)
                .where(
                    ActivityEvent.household_id == household_id,
                    ActivityEvent.action == "asset.updated",
                )
            )
        ).scalar_one()
        assert updated_events == 0

    # Dedicated endpoint accepts the documented wrapper shape.
    changed = await client.patch(
        f"/api/v1/assets/{asset_id}/owners",
        json={"owner_allocations": {"Joint": 100}},
        headers=headers,
    )
    assert changed.status_code == 200, changed.text
    assert changed.json()["owner_allocations"] == {"Joint": 100}
    assert (
        await client.get("/api/v1/networth", params={"owner": "Aravindh"})
    ).json()["assets_paise"] == 0
    assert (
        await client.get("/api/v1/networth", params={"owner": "Jothika"})
    ).json()["assets_paise"] == 0
    assert (
        await client.get("/api/v1/networth", params={"owner": "Joint"})
    ).json()["assets_paise"] == 10_000_000

    # Dedicated endpoint also accepts a direct owner-name mapping (multi-owner back).
    changed_direct = await client.patch(
        f"/api/v1/assets/{asset_id}/owners",
        json={"Aravindh": 55, "Joint": 45},
        headers=headers,
    )
    assert changed_direct.status_code == 200, changed_direct.text
    assert changed_direct.json()["owner_allocations"] == {"Aravindh": 55, "Joint": 45}

    # Convert back to a single owner, then intentionally clear to Unassigned.
    single = await client.patch(
        f"/api/v1/assets/{asset_id}/owners",
        json={"owner_allocations": {"Aravindh": 100}},
        headers=headers,
    )
    assert single.status_code == 200, single.text
    assert single.json()["owner_allocations"] == {"Aravindh": 100}

    cleared = await client.patch(
        f"/api/v1/assets/{asset_id}/owners",
        json={"owner_allocations": {}},
        headers=headers,
    )
    assert cleared.status_code == 200, cleared.text
    assert cleared.json()["owner_allocations"] == {}
    assert (await client.get("/api/v1/networth")).json()["assets_paise"] == 10_000_000
    assert (
        await client.get("/api/v1/networth", params={"owner": "Aravindh"})
    ).json()["assets_paise"] == 0
    assert (await client.get("/api/v1/assets", params={"owner": "Aravindh"})).json() == []
    assert len((await client.get("/api/v1/assets")).json()) == 1

    # No-op update does not write another audit event.
    events_before = len(await owner_events(household_id))
    unchanged = await client.patch(
        f"/api/v1/assets/{asset_id}/owners",
        json={"owner_allocations": {}},
        headers=headers,
    )
    assert unchanged.status_code == 200
    assert len(await owner_events(household_id)) == events_before

    # JSON export/import round-trips the edited split.
    reassigned = await client.patch(
        f"/api/v1/assets/{asset_id}/owners",
        json={"owner_allocations": {"Aravindh": 25, "Jothika": 75}},
        headers=headers,
    )
    assert reassigned.status_code == 200
    backup = (await client.get("/api/v1/export")).json()
    backup_asset = next(asset for asset in backup["assets"] if asset["name"] == "Shared flat")
    assert backup_asset["owner_allocations"] == {"Aravindh": 25, "Jothika": 75}
    imported = await client.post(
        "/api/v1/import?mode=replace&confirm=replace", json=backup, headers=headers
    )
    assert imported.status_code == 200, imported.text
    listed_after_import = (await client.get("/api/v1/assets?status=all")).json()
    roundtrip = next(asset for asset in listed_after_import if asset["name"] == "Shared flat")
    assert roundtrip["owner_allocations"] == {"Aravindh": 25, "Jothika": 75}


async def test_owner_split_validation_and_household_isolation(client, session):
    signup = await register(client)
    household_id = signup["user"]["household_id"]
    headers = csrf(client)
    await add_owner(client, headers, "Jothika")

    created = await create_asset(client, headers, owner_allocations={"Aravindh": 100})
    assert created.status_code == 200, created.text
    asset_id = created.json()["id"]
    original_events = len(await owner_events(household_id))

    # Cross-household owner and asset fixtures.
    other = Household(name="Other household")
    session.add(other)
    await session.flush()
    other_owner = Owner(household_id=other.id, name="Stranger")
    other_asset = Asset(
        household_id=other.id,
        category="other",
        name="Other asset",
        owner_allocations={"Stranger": 100},
        invested_paise=100,
        current_value_paise=100,
    )
    session.add_all([other_owner, other_asset])
    await session.commit()
    other_id = other.id
    other_asset_id = other_asset.id

    invalid_bodies = [
        ({"owner_allocations": {"Aravindh": 60, "Jothika": 30}}, "total 100%"),
        ({"owner_allocations": {"Aravindh": 60, "Jothika": 50}}, "total 100%"),
        ({"owner_allocations": {"Aravindh": 0}}, "greater than 0"),
        ({"owner_allocations": {"Aravindh": -10, "Jothika": 110}}, "negative"),
        ({"owner_allocations": {"Aravindh": 100, "Jothika": 0}}, "greater than 0"),
        ({"owner_allocations": {"Aravindh": -1, "Jothika": 101}}, "negative"),
        ({"owner_allocations": {"Aravindh": 101, "Jothika": 0}}, "at most 100"),
        ({"owner_allocations": {"Aravindh": 50, "aravindh": 50}}, "duplicate owner"),
        ({"owner_allocations": {"Aravindh": 50, " Aravindh ": 50}}, "duplicate owner"),
        ({"owner_allocations": {"Ghost": 100}}, "owner not found"),
        ({"owner_allocations": {"Stranger": 100}}, "owner not found"),
        ({"owner_allocations": {"   ": 100}}, "non-empty"),
        ({"owner_allocations": {"x" * 81: 100}}, "too long"),
        (
            {"owner_allocations": {f"Owner {index}": 1 for index in range(101)}},
            "too many owner allocations",
        ),
    ]
    for body, expected in invalid_bodies:
        for path in (
            f"/api/v1/assets/{asset_id}/owners",
            f"/api/v1/assets/{asset_id}",
        ):
            response = await client.patch(path, json=body, headers=headers)
            assert response.status_code == 400, (path, body, response.text)
            assert expected in response.json()["detail"], (body, response.text)

    # Fractions, strings and booleans are rejected by strict integer percentage validation.
    for bad_share in (50.5, "50", True, False, None):
        for body in (
            {"owner_allocations": {"Aravindh": bad_share, "Jothika": 50}},
            {"Aravindh": bad_share, "Jothika": 50},
        ):
            for path in (
                f"/api/v1/assets/{asset_id}/owners",
                f"/api/v1/assets/{asset_id}",
            ):
                # The raw mapping shape is accepted by the dedicated /owners route only.
                if path.endswith(f"/{asset_id}") and "owner_allocations" not in body:
                    continue
                response = await client.patch(path, json=body, headers=headers)
                assert response.status_code == 422, (path, body, response.text)

    # Failed edits never mutate the stored split, net worth, or audit trail.
    unchanged = (await client.get(f"/api/v1/assets/{asset_id}")).json()
    assert unchanged["owner_allocations"] == {"Aravindh": 100}
    assert (
        await client.get("/api/v1/networth", params={"owner": "Aravindh"})
    ).json()["assets_paise"] == 10_000_000
    assert len(await owner_events(household_id)) == original_events

    # Create path shares the same validation rules.
    for payload, status, expected in [
        ({"owner_allocations": {"Aravindh": 50}}, 400, "total 100%"),
        ({"owner_allocations": {"Ghost": 100}}, 400, "owner not found"),
        ({"owner_allocations": {"Aravindh": 50.5, "Jothika": 49.5}}, 422, None),
        ({"owner_allocations": {"Aravindh": "100"}}, 422, None),
        ({"owner_allocations": {"Aravindh": 60, "Jothika": 40}}, 200, None),
    ]:
        response = await create_asset(client, headers, name="Create check", **payload)
        assert response.status_code == status, (payload, response.text)
        if expected:
            assert expected in response.json()["detail"]

    # CSRF and tenant isolation apply to owner split edits/reads.
    no_csrf = await client.patch(
        f"/api/v1/assets/{asset_id}/owners",
        json={"owner_allocations": {"Jothika": 100}},
    )
    assert no_csrf.status_code == 403
    cross_read = await client.get(f"/api/v1/assets/{other_asset_id}/owners")
    assert cross_read.status_code == 404
    cross_write = await client.patch(
        f"/api/v1/assets/{other_asset_id}/owners",
        json={"owner_allocations": {"Aravindh": 100}},
        headers=headers,
    )
    assert cross_write.status_code == 404
    missing = await client.patch(
        "/api/v1/assets/999999/owners",
        json={"owner_allocations": {"Aravindh": 100}},
        headers=headers,
    )
    assert missing.status_code == 404

    # Inactive existing household owners remain valid split references (consistent with
    # ledger/CSV owner resolution); deactivating does not rewrite existing allocations.
    owner_id = next(
        row["id"]
        for row in (await client.get("/api/v1/owners")).json()
        if row["name"] == "Jothika"
    )
    deactivated = await client.patch(
        f"/api/v1/owners/{owner_id}", json={"active": False}, headers=headers
    )
    assert deactivated.status_code == 200
    retained = await client.patch(
        f"/api/v1/assets/{asset_id}/owners",
        json={"owner_allocations": {"Aravindh": 40, "Jothika": 60}},
        headers=headers,
    )
    assert retained.status_code == 200, retained.text
    assert retained.json()["owner_allocations"] == {"Aravindh": 40, "Jothika": 60}
    # Existing inactive household owners are valid on create as well as update, matching
    # resolve_owner_name/ledger/CSV resolution (the UI only offers active members for new rows).
    inactive_created = await create_asset(
        client,
        headers,
        name="Inactive owner asset",
        owner_allocations={"Jothika": 100},
    )
    assert inactive_created.status_code == 200, inactive_created.text
    assert inactive_created.json()["owner_allocations"] == {"Jothika": 100}
    assert other_id != household_id


async def test_archived_asset_owner_split_edit_and_restore(client):
    signup = await register(client)
    headers = csrf(client)
    await add_owner(client, headers, "Jothika")
    await add_owner(client, headers, "Joint")

    created = await create_asset(
        client, headers, owner_allocations={"Aravindh": 100}
    )
    asset_id = created.json()["id"]
    archived = await client.patch(
        f"/api/v1/assets/{asset_id}", json={"status": "archived"}, headers=headers
    )
    assert archived.status_code == 200
    assert (await client.get("/api/v1/networth")).json()["assets_paise"] == 0

    # Archived assets remain editable like other asset metadata; they stay out of active net worth.
    edited = await client.patch(
        f"/api/v1/assets/{asset_id}/owners",
        json={"owner_allocations": {"Joint": 60, "Jothika": 40}},
        headers=headers,
    )
    assert edited.status_code == 200, edited.text
    assert edited.json()["status"] == "archived"
    assert edited.json()["owner_allocations"] == {"Joint": 60, "Jothika": 40}
    assert (await client.get("/api/v1/networth")).json()["assets_paise"] == 0
    assert (await client.get("/api/v1/assets", params={"status": "active"})).json() == []
    assert (
        await client.get("/api/v1/networth", params={"owner": "Joint"})
    ).json()["assets_paise"] == 0
    archived_joint = (
        await client.get(
            "/api/v1/assets", params={"status": "archived", "owner": "Joint"}
        )
    ).json()
    assert [(row["id"], row["current_value_paise"]) for row in archived_joint] == [
        (asset_id, 6_000_000)
    ]

    restored = await client.patch(
        f"/api/v1/assets/{asset_id}", json={"status": "active"}, headers=headers
    )
    assert restored.status_code == 200
    assert (
        await client.get("/api/v1/networth", params={"owner": "Joint"})
    ).json()["assets_paise"] == 6_000_000
    assert (
        await client.get("/api/v1/networth", params={"owner": "Jothika"})
    ).json()["assets_paise"] == 4_000_000
    assert (
        await client.get("/api/v1/networth", params={"owner": "Aravindh"})
    ).json()["assets_paise"] == 0
    assert signup["user"]["household_id"] > 0


async def test_owner_split_bearer_scope_and_agent_audit(client):
    signup = await register(client)
    household_id = signup["user"]["household_id"]
    headers = csrf(client)
    await add_owner(client, headers, "Jothika")
    created = await create_asset(client, headers, owner_allocations={"Aravindh": 100})
    asset_id = created.json()["id"]

    async def token(payload):
        response = await client.post("/api/v1/agent-tokens", json=payload, headers=headers)
        assert response.status_code == 200, response.text
        return response.json()["token"]

    read_token = await token({"name": "Read Agent", "scopes": ["wealth:read"]})
    write_token = await token(
        {"name": "Split Agent", "scopes": ["wealth:read", "wealth:write"]}
    )
    read_headers = {"Authorization": f"Bearer {read_token}"}
    write_headers = {"Authorization": f"Bearer {write_token}"}

    transport = ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as bearer:
        read_ok = await bearer.get(f"/api/v1/assets/{asset_id}/owners", headers=read_headers)
        assert read_ok.status_code == 200
        assert read_ok.json()["owner_allocations"] == {"Aravindh": 100}

        forbidden = await bearer.patch(
            f"/api/v1/assets/{asset_id}/owners",
            json={"owner_allocations": {"Jothika": 100}},
            headers=read_headers,
        )
        assert forbidden.status_code == 403
        assert "wealth:write" in forbidden.json()["detail"]

        # Write-scoped bearer PATCH works without a session cookie or CSRF header.
        written = await bearer.patch(
            f"/api/v1/assets/{asset_id}/owners",
            json={"owner_allocations": {"Aravindh": 20, "Jothika": 80}},
            headers=write_headers,
        )
        assert written.status_code == 200, written.text
        assert written.json()["owner_allocations"] == {"Aravindh": 20, "Jothika": 80}

        # Existing asset PATCH via bearer also validates and attributes ownership edits.
        patched = await bearer.patch(
            f"/api/v1/assets/{asset_id}",
            json={"owner_allocations": {"Jothika": 100}, "notes": "Agent corrected"},
            headers=write_headers,
        )
        assert patched.status_code == 200, patched.text

    events = await owner_events(household_id)
    assert len(events) == 2
    assert all(event.actor == "Split Agent" and event.source == "agent" for event in events)
    assert events[0].after_json == {
        "owner_allocations": {"Aravindh": 20, "Jothika": 80}
    }
    assert events[1].after_json == {"owner_allocations": {"Jothika": 100}}


async def test_owner_split_service_normalizes_and_validates(session):
    household = Household(name="Service household")
    session.add(household)
    await session.flush()
    session.add_all(
        [
            Owner(household_id=household.id, name="Asha"),
            Owner(household_id=household.id, name="Ben", active=False),
        ]
    )
    asset = Asset(
        household_id=household.id,
        category="other",
        name="Service plot",
        owner_allocations={},
        invested_paise=100,
        current_value_paise=100,
    )
    session.add(asset)
    await session.commit()

    updated = await assets_service.update_asset_owners(
        session,
        asset.id,
        household.id,
        {" asha ": 60, "BEN": 40},
        actor="Service Test",
        source="test",
    )
    assert updated.owner_allocations == {"Asha": 60, "Ben": 40}
    events = (
        await session.execute(
            select(ActivityEvent).where(
                ActivityEvent.household_id == household.id,
                ActivityEvent.action == "asset.owners_updated",
            )
        )
    ).scalars().all()
    assert len(events) == 1
    assert events[0].actor == "Service Test" and events[0].source == "test"

    # A no-op or audit-disabled call does not add another event.
    noop = await assets_service.update_asset_owners(
        session, asset.id, household.id, {"Asha": 60, "Ben": 40}, audit=False
    )
    assert noop.owner_allocations == {"Asha": 60, "Ben": 40}
    assert len(
        (
            await session.execute(
                select(ActivityEvent).where(ActivityEvent.action == "asset.owners_updated")
            )
        ).scalars().all()
    ) == 1

    for invalid in (
        {"Asha": 60},
        {"Asha": 0, "Ben": 100},
        {"Asha": 50, "asha": 50},
        {"Asha": 50, "Ghost": 50},
    ):
        with pytest.raises(DomainError):
            await assets_service.update_asset_owners(
                session, asset.id, household.id, invalid
            )
    assert (await session.get(Asset, asset.id)).owner_allocations == {"Asha": 60, "Ben": 40}

async def test_owner_split_rounding_and_custom_view_update(client):
    await register(client)
    headers = csrf(client)
    await add_owner(client, headers, "Jothika")
    view = await client.post(
        "/api/v1/views",
        json={"name": "Both", "members": ["Aravindh", "Jothika"]},
        headers=headers,
    )
    assert view.status_code == 200, view.text
    view_id = view.json()["id"]
    only_a = await client.post(
        "/api/v1/views",
        json={"name": "Only Aravindh", "members": ["Aravindh"]},
        headers=headers,
    )
    assert only_a.status_code == 200, only_a.text
    only_a_id = only_a.json()["id"]

    created = await create_asset(
        client,
        headers,
        name="Odd paise asset",
        invested_paise=101,
        current_value_paise=101,
        owner_allocations={"Aravindh": 50, "Jothika": 50},
    )
    assert created.status_code == 200, created.text
    asset_id = created.json()["id"]

    # Existing owner views round each member's share half-up to whole paise; combined view
    # sums the selected shares before rounding.
    aravindh = (
        await client.get("/api/v1/networth", params={"view_id": only_a_id})
    ).json()
    both = (await client.get("/api/v1/networth", params={"view_id": view_id})).json()
    assert aravindh["assets_paise"] == 51  # 101 * 50% = 50.5 -> 51
    assert both["assets_paise"] == 101
    jothika = (await client.get("/api/v1/networth", params={"owner": "Jothika"})).json()
    assert jothika["assets_paise"] == 51

    edited = await client.patch(
        f"/api/v1/assets/{asset_id}/owners",
        json={"owner_allocations": {"Aravindh": 70, "Jothika": 30}},
        headers=headers,
    )
    assert edited.status_code == 200, edited.text
    view_a = (
        await client.get("/api/v1/networth", params={"view_id": only_a_id})
    ).json()
    view_both = (
        await client.get("/api/v1/networth", params={"view_id": view_id})
    ).json()
    assert view_a["assets_paise"] == 71  # 101 * 70% = 70.7 -> 71
    assert view_both["assets_paise"] == 101
    assert (
        await client.get("/api/v1/networth", params={"owner": "Jothika"})
    ).json()["assets_paise"] == 30  # 101 * 30% = 30.3 -> 30
    listed_view = await client.get("/api/v1/assets", params={"view_id": view_id})
    assert listed_view.status_code == 200, listed_view.text
    assert [
        (row["id"], row["current_value_paise"])
        for row in listed_view.json()
    ] == [(asset_id, 101)]
    listed_owner = await client.get("/api/v1/assets", params={"owner": "Aravindh"})
    assert listed_owner.status_code == 200, listed_owner.text
    assert [
        (row["id"], row["current_value_paise"])
        for row in listed_owner.json()
    ] == [(asset_id, 71)]
    conflict = await client.get(
        "/api/v1/assets", params={"owner": "Aravindh", "view_id": view_id}
    )
    assert conflict.status_code == 400

async def test_owner_split_csv_import_rules(client):
    await register(client)
    headers = csrf(client)
    await add_owner(client, headers, "Jothika")
    template = await client.get("/api/v1/import/assets/template.csv", headers=headers)
    assert template.status_code == 200
    assert '"owner_allocations"' in template.text

    def csv_bytes(rows):
        buffer = io.StringIO(newline="")
        writer = csv.writer(buffer, lineterminator="\n")
        writer.writerow(["category", "name", "owner_allocations"])
        for row in rows:
            writer.writerow(row)
        return buffer.getvalue().encode("utf-8")

    invalid = await client.post(
        "/api/v1/import/assets.csv?dry_run=true",
        content=csv_bytes(
            [
                ["other", "Zero share", '{"Aravindh": 0, "Jothika": 100}'],
                ["other", "Partial share", '{"Aravindh": 60}'],
                ["other", "Bad total", '{"Aravindh": 60, "Jothika": 30}'],
                ["other", "Duplicate canonical", '{"Aravindh": 60, "aravindh": 40}'],
            ]
        ),
        headers={**headers, "Content-Type": "text/csv; charset=utf-8"},
    )
    assert invalid.status_code == 200, invalid.text
    body = invalid.json()
    assert body["valid"] is False
    by_row = {(issue["row"], issue["column"]): issue["message"] for issue in body["errors"]}
    assert "greater than 0" in by_row[(2, "owner_allocations")]
    assert "total 100%" in by_row[(3, "owner_allocations")]
    assert "total 100%" in by_row[(4, "owner_allocations")]
    assert "duplicate owner allocation" in by_row[(5, "owner_allocations")]

    valid = await client.post(
        "/api/v1/import/assets.csv?dry_run=false",
        content=csv_bytes(
            [["other", "Split CSV asset", '{"aravindh": 60, "Jothika": 40}']]
        ),
        headers={**headers, "Content-Type": "text/csv; charset=utf-8"},
    )
    assert valid.status_code == 200, valid.text
    assert valid.json()["valid"] is True
    assets = (await client.get("/api/v1/assets?status=all")).json()
    assert [(row["name"], row["owner_allocations"]) for row in assets] == [
        ("Split CSV asset", {"Aravindh": 60, "Jothika": 40})
    ]

async def asset_edit_actions(household_id: int) -> list[str]:
    async with session_factory()() as fresh:
        rows = (
            await fresh.execute(
                select(ActivityEvent)
                .where(
                    ActivityEvent.household_id == household_id,
                    ActivityEvent.action.in_(["asset.updated", "asset.owners_updated"]),
                )
                .order_by(ActivityEvent.id)
            )
        ).scalars().all()
        return [row.action for row in rows]


async def test_ownership_patch_audit_noop_and_combined(client):
    signup = await register(client)
    household_id = signup["user"]["household_id"]
    headers = csrf(client)
    await add_owner(client, headers, "Jothika")
    created = await create_asset(
        client,
        headers,
        owner_allocations={"Aravindh": 60, "Jothika": 40},
    )
    assert created.status_code == 200, created.text
    asset_id = created.json()["id"]
    assert await asset_edit_actions(household_id) == []

    # Ownership-only no-ops (equivalent canonical split) and empty PATCHes write no audit event.
    for path, body in (
        (f"/api/v1/assets/{asset_id}", {"owner_allocations": {"aravindh": 60, " jothika ": 40}}),
        (f"/api/v1/assets/{asset_id}", {"owner_allocations": {"Aravindh": 60, "Jothika": 40}}),
        (f"/api/v1/assets/{asset_id}", {}),
        (
            f"/api/v1/assets/{asset_id}/owners",
            {"owner_allocations": {"Aravindh": 60, "Jothika": 40}},
        ),
    ):
        response = await client.patch(path, json=body, headers=headers)
        assert response.status_code == 200, (path, body, response.text)
        assert await asset_edit_actions(household_id) == [], (path, body)

    # Metadata-only PATCH writes only asset.updated.
    metadata = await client.patch(
        f"/api/v1/assets/{asset_id}",
        json={"notes": "metadata only"},
        headers=headers,
    )
    assert metadata.status_code == 200, metadata.text
    assert await asset_edit_actions(household_id) == ["asset.updated"]

    # Combined metadata + ownership change writes both events (metadata first, ownership second).
    before = len(await asset_edit_actions(household_id))
    combined = await client.patch(
        f"/api/v1/assets/{asset_id}",
        json={
            "name": "Combined rename",
            "owner_allocations": {"Aravindh": 70, "Jothika": 30},
        },
        headers=headers,
    )
    assert combined.status_code == 200, combined.text
    assert (await asset_edit_actions(household_id))[before:] == [
        "asset.updated",
        "asset.owners_updated",
    ]
    events = await owner_events(household_id)
    assert len(events) == 1
    assert events[0].entity_id == asset_id
    assert events[0].before_json == {"owner_allocations": {"Aravindh": 60, "Jothika": 40}}
    assert events[0].after_json == {"owner_allocations": {"Aravindh": 70, "Jothika": 30}}

    # Metadata + unchanged ownership writes only asset.updated (never a duplicate ownership audit).
    before = len(await asset_edit_actions(household_id))
    metadata_same = await client.patch(
        f"/api/v1/assets/{asset_id}",
        json={
            "notes": "still same split",
            "owner_allocations": {"Aravindh": 70, "Jothika": 30},
        },
        headers=headers,
    )
    assert metadata_same.status_code == 200, metadata_same.text
    assert (await asset_edit_actions(household_id))[before:] == ["asset.updated"]
    assert len(await owner_events(household_id)) == 1

    # Ownership-only changed PATCH writes only asset.owners_updated.
    before = len(await asset_edit_actions(household_id))
    owners_changed = await client.patch(
        f"/api/v1/assets/{asset_id}/owners",
        json={"owner_allocations": {"Aravindh": 55, "Jothika": 45}},
        headers=headers,
    )
    assert owners_changed.status_code == 200, owners_changed.text
    assert (await asset_edit_actions(household_id))[before:] == ["asset.owners_updated"]
    assert len(await owner_events(household_id)) == 2


def test_asset_update_lock_statement_compiles_for_postgres():
    statement = assets_service._asset_lock_statement(7, 3)
    sql = str(statement.compile(dialect=postgresql.dialect()))
    assert "FOR UPDATE" in sql
    assert "assets.id" in sql
    assert "assets.household_id" in sql


async def test_sold_asset_and_business_owner_metadata_edits(client):
    await register(client)
    headers = csrf(client)
    await add_owner(client, headers, "Jothika")

    # Sold assets remain editable metadata, including ownership, but stay out of active totals.
    sold = await create_asset(
        client,
        headers,
        name="Sold plot",
        invested_paise=1_000_000,
        current_value_paise=1_000_000,
        owner_allocations={"Aravindh": 100},
    )
    assert sold.status_code == 200, sold.text
    sold_id = sold.json()["id"]
    disposed = await client.post(
        f"/api/v1/assets/{sold_id}/disposals",
        json={"proceeds_paise": 1_200_000, "on": "2026-01-15"},
        headers=headers,
    )
    assert disposed.status_code == 200, disposed.text
    sold_edit = await client.patch(
        f"/api/v1/assets/{sold_id}/owners",
        json={"owner_allocations": {"Jothika": 100}},
        headers=headers,
    )
    assert sold_edit.status_code == 200, sold_edit.text
    assert sold_edit.json()["status"] == "sold"
    assert sold_edit.json()["owner_allocations"] == {"Jothika": 100}
    assert sold_edit.json()["current_value_paise"] == 0
    assert (await client.get("/api/v1/networth")).json()["assets_paise"] == 0
    restore = await client.patch(
        f"/api/v1/assets/{sold_id}", json={"status": "active"}, headers=headers
    )
    assert restore.status_code == 400
    assert "sold assets cannot be restored" in restore.json()["detail"]

    # Business owner_allocations edits are metadata only and never redistribute ledger capital.
    business = await create_asset(
        client,
        headers,
        category="business",
        name="Shared shop",
        acquired_on="2026-01-10",
        invested_paise=100_000_000,
        current_value_paise=10_000_000,
        owner_allocations={"Aravindh": 100},
    )
    assert business.status_code == 200, business.text
    business_id = business.json()["id"]
    assert business.json()["current_value_paise"] == 100_000_000
    assert business.json()["invested_paise"] == 100_000_000
    before_summary = (await client.get(f"/api/v1/assets/{business_id}/business")).json()
    assert before_summary["capital_balance_paise"] == 100_000_000
    before_members = {row["owner"]: row for row in before_summary["by_owner"]}
    assert before_members["Aravindh"]["capital_balance_paise"] == 100_000_000
    assert "Jothika" not in before_members
    assert (
        await client.get("/api/v1/networth", params={"owner": "Aravindh"})
    ).json()["assets_paise"] == 100_000_000
    assert (
        await client.get("/api/v1/networth", params={"owner": "Jothika"})
    ).json()["assets_paise"] == 0

    business_edit = await client.patch(
        f"/api/v1/assets/{business_id}/owners",
        json={"owner_allocations": {"Jothika": 100}},
        headers=headers,
    )
    assert business_edit.status_code == 200, business_edit.text
    assert business_edit.json()["owner_allocations"] == {"Jothika": 100}
    assert business_edit.json()["current_value_paise"] == 100_000_000
    assert business_edit.json()["invested_paise"] == 100_000_000
    after_summary = (await client.get(f"/api/v1/assets/{business_id}/business")).json()
    assert after_summary["capital_balance_paise"] == 100_000_000
    after_members = {row["owner"]: row for row in after_summary["by_owner"]}
    assert after_members["Aravindh"]["capital_balance_paise"] == 100_000_000
    assert "Jothika" not in after_members
    assert (
        await client.get("/api/v1/networth", params={"owner": "Aravindh"})
    ).json()["assets_paise"] == 100_000_000
    assert (
        await client.get("/api/v1/networth", params={"owner": "Jothika"})
    ).json()["assets_paise"] == 0
    assert (
        await client.get("/api/v1/assets", params={"owner": "Jothika"})
    ).json() == []


async def test_json_import_legacy_allocations_and_explicit_unassigned_create(client):
    await register(client)
    headers = csrf(client)
    await add_owner(client, headers, "Jothika")

    explicit_unassigned = await client.post(
        "/api/v1/assets",
        json={
            "category": "other",
            "name": "Explicit unassigned",
            "invested_paise": 1000,
            "current_value_paise": 1000,
            "owner_allocations": {},
        },
        headers=headers,
    )
    assert explicit_unassigned.status_code == 200, explicit_unassigned.text
    assert explicit_unassigned.json()["owner_allocations"] == {}
    assert (await client.get("/api/v1/networth")).json()["assets_paise"] == 1000
    assert (
        await client.get("/api/v1/networth", params={"owner": "Aravindh"})
    ).json()["assets_paise"] == 0
    assert (await client.get("/api/v1/assets", params={"owner": "Aravindh"})).json() == []

    # JSON backup import intentionally accepts any finite numeric shares 0–100 and preserves
    # them as-is, including zero/partial/fractional allocations from new or legacy backups.
    backup = (await client.get("/api/v1/export")).json()
    target = next(asset for asset in backup["assets"] if asset["name"] == "Explicit unassigned")
    target["owner_allocations"] = {"Aravindh": 0, "Jothika": 50.5}
    imported = await client.post(
        "/api/v1/import?mode=replace&confirm=replace", json=backup, headers=headers
    )
    assert imported.status_code == 200, imported.text
    rows = (await client.get("/api/v1/assets?status=all")).json()
    imported_row = next(asset for asset in rows if asset["name"] == "Explicit unassigned")
    assert imported_row["owner_allocations"] == {"Aravindh": 0, "Jothika": 50.5}
    assert (await client.get("/api/v1/networth")).json()["assets_paise"] == 1000
    assert (
        await client.get("/api/v1/networth", params={"owner": "Jothika"})
    ).json()["assets_paise"] == 505

    # Editing that legacy split through the validated API rejects it until corrected.
    invalid_edit = await client.patch(
        f"/api/v1/assets/{imported_row['id']}/owners",
        json={"owner_allocations": imported_row["owner_allocations"]},
        headers=headers,
    )
    assert invalid_edit.status_code == 422  # fractional legacy share fails strict integer schema
    invalid_zero = await client.patch(
        f"/api/v1/assets/{imported_row['id']}/owners",
        json={"owner_allocations": {"Aravindh": 0}},
        headers=headers,
    )
    assert invalid_zero.status_code == 400


async def test_owner_unicode_casefold_and_ambiguous_legacy_names(client, session):
    signup = await register(client)
    household_id = signup["user"]["household_id"]
    headers = csrf(client)

    created_owner = await client.post(
        "/api/v1/owners", json={"name": "Élise"}, headers=headers
    )
    assert created_owner.status_code == 200, created_owner.text
    duplicate = await client.post(
        "/api/v1/owners", json={"name": "élise"}, headers=headers
    )
    assert duplicate.status_code == 400
    assert "already exists" in duplicate.json()["detail"]
    bob = await client.post("/api/v1/owners", json={"name": "Bob"}, headers=headers)
    assert bob.status_code == 200
    rename = await client.patch(
        f"/api/v1/owners/{bob.json()['id']}", json={"name": "ÉLISE"}, headers=headers
    )
    assert rename.status_code == 400
    assert "already exists" in rename.json()["detail"]

    created = await create_asset(
        client,
        headers,
        name="Unicode split",
        owner_allocations={"ÉLISE": 100},
    )
    assert created.status_code == 200, created.text
    asset_id = created.json()["id"]
    assert created.json()["owner_allocations"] == {"Élise": 100}

    # Legacy rows may contain casefold-duplicate owner names; rejecting ambiguous references is
    # deterministic (independent of DB row order) instead of silently picking one identity.
    session.add_all(
        [
            Owner(household_id=household_id, name="É"),
            Owner(household_id=household_id, name="é"),
        ]
    )
    await session.commit()
    ambiguous = await client.patch(
        f"/api/v1/assets/{asset_id}/owners",
        json={"owner_allocations": {"É": 100}},
        headers=headers,
    )
    assert ambiguous.status_code == 400
    assert "ambiguous" in ambiguous.json()["detail"]
    ambiguous_income = await client.put(
        "/api/v1/income/2026-12",
        json={"take_home_paise": 1000, "owner": "é"},
        headers=headers,
    )
    assert ambiguous_income.status_code == 400
    assert "ambiguous" in ambiguous_income.json()["detail"]

async def test_single_lot_metal_ownership_audit_semantics(client):
    signup = await register(client)
    household_id = signup["user"]["household_id"]
    headers = csrf(client)
    await add_owner(client, headers, "Jothika")
    gold = await create_asset(
        client,
        headers,
        category="gold",
        name="Single-lot gold",
        invested_paise=500_000,
        current_value_paise=550_000,
        acquired_on="2024-01-10",
        details={"grams": 10, "purity": "916"},
        owner_allocations={"Aravindh": 60, "Jothika": 40},
    )
    assert gold.status_code == 200, gold.text
    gold_id = gold.json()["id"]
    assert len(gold.json()["details"]["metal_purchases"]) == 1
    assert await asset_edit_actions(household_id) == []

    # Ownership-only no-op on a single-lot metal must not look like a metadata edit because of
    # internal metal-lot details synchronization.
    for path, body in (
        (f"/api/v1/assets/{gold_id}", {"owner_allocations": {"aravindh": 60, " jothika ": 40}}),
        (
            f"/api/v1/assets/{gold_id}/owners",
            {"owner_allocations": {"Aravindh": 60, "Jothika": 40}},
        ),
    ):
        noop = await client.patch(path, json=body, headers=headers)
        assert noop.status_code == 200, (path, noop.text)
        assert await asset_edit_actions(household_id) == [], path

    # Ownership-only changed PATCH writes only asset.owners_updated (not asset.updated).
    changed = await client.patch(
        f"/api/v1/assets/{gold_id}",
        json={"owner_allocations": {"Aravindh": 70, "Jothika": 30}},
        headers=headers,
    )
    assert changed.status_code == 200, changed.text
    assert await asset_edit_actions(household_id) == ["asset.owners_updated"]

    # Combined metadata + ownership change still writes both events.
    before = len(await asset_edit_actions(household_id))
    combined = await client.patch(
        f"/api/v1/assets/{gold_id}",
        json={"notes": "Metal combined", "owner_allocations": {"Aravindh": 75, "Jothika": 25}},
        headers=headers,
    )
    assert combined.status_code == 200, combined.text
    assert (await asset_edit_actions(household_id))[before:] == [
        "asset.updated",
        "asset.owners_updated",
    ]

    # Ordinary metal edit (grams/invested/name) still syncs its single lot and writes only
    # asset.updated, without touching ownership.
    before = len(await asset_edit_actions(household_id))
    metal_edit = await client.patch(
        f"/api/v1/assets/{gold_id}",
        json={
            "name": "Gold renamed",
            "invested_paise": 600_000,
            "details": {"grams": 12, "purity": "999"},
        },
        headers=headers,
    )
    assert metal_edit.status_code == 200, metal_edit.text
    edited = metal_edit.json()
    assert edited["name"] == "Gold renamed"
    assert edited["invested_paise"] == 600_000
    assert edited["owner_allocations"] == {"Aravindh": 75, "Jothika": 25}
    assert edited["details"]["grams"] == 12
    assert edited["details"]["purity"] == "999"
    assert len(edited["details"]["metal_purchases"]) == 1
    assert edited["details"]["metal_purchases"][0]["grams"] == 12.0
    assert edited["details"]["metal_purchases"][0]["amount_paise"] == 600_000
    assert (await asset_edit_actions(household_id))[before:] == ["asset.updated"]

    # Metadata-only note edit on the metal writes only asset.updated.
    before = len(await asset_edit_actions(household_id))
    note_edit = await client.patch(
        f"/api/v1/assets/{gold_id}",
        json={"notes": "Metadata only metal"},
        headers=headers,
    )
    assert note_edit.status_code == 200, note_edit.text
    assert (await asset_edit_actions(household_id))[before:] == ["asset.updated"]
