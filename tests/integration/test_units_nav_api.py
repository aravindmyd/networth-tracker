"""Stocks & mutual funds units + NAV tracking: API, ledger, export/import, CSV and MCP."""

from __future__ import annotations

import copy
import csv
import hashlib
import inspect
import io
import json
import zipfile

import httpx
from httpx import ASGITransport
from sqlalchemy import select, text
from sqlalchemy.dialects import postgresql

from wealthtracker.auth.passwords import hash_password
from wealthtracker.main import app
from wealthtracker.mcp import server as mcp_server
from wealthtracker.models import ActivityEvent, Asset, Household, User
from wealthtracker.services import investments as investments_service

PASSWORD = "WealthLedger#2026"


async def register(client: httpx.AsyncClient, email: str = "units@example.com") -> dict:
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


def csrf(client: httpx.AsyncClient) -> dict[str, str]:
    token = client.cookies.get("wt_csrf")
    assert token
    return {"X-CSRF-Token": token}


def bearer(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


async def create_asset(client: httpx.AsyncClient, headers: dict[str, str], **payload) -> dict:
    response = await client.post("/api/v1/assets", json=payload, headers=headers)
    assert response.status_code == 200, response.text
    return response.json()


async def test_units_nav_create_update_history_ledger_and_audit(client, session):
    await register(client)
    headers = csrf(client)
    created = await create_asset(
        client,
        headers,
        category="stocks",
        name="Index ETF",
        invested_paise=100_000,
        acquired_on="2026-01-10",
        units="10.5",
        nav_paise="10000",
    )
    asset_id = created["id"]
    # 10.5 units × 10000 paise = 105000 paise.
    assert created["units"] == "10.5"
    assert created["nav_paise"] == "10000"
    assert created["current_value_paise"] == 105_000
    assert created["invested_paise"] == 100_000
    assert created["valuation_on"] == "2026-01-10"

    summary = (await client.get(f"/api/v1/assets/{asset_id}/investment")).json()
    assert summary["units"] == "10.5"
    assert summary["nav_paise"] == "10000"
    assert summary["current_value_paise"] == 105_000
    assert [t["kind"] for t in summary["transactions"]] == ["investment", "value_update"]
    assert summary["transactions"][0]["units"] is None
    assert summary["transactions"][0]["nav_paise"] is None
    value_row = summary["transactions"][1]
    assert value_row["amount_paise"] == 105_000
    assert value_row["units"] == "10.5"
    assert value_row["nav_paise"] == "10000"
    assert value_row["note"] == "Opening value"

    history = (await client.get(f"/api/v1/assets/{asset_id}/units-nav")).json()
    assert len(history) == 1
    assert history[0]["id"] == value_row["id"]
    assert history[0]["on"] == "2026-01-10"
    assert history[0]["units"] == "10.5"
    assert history[0]["nav_paise"] == "10000"
    assert history[0]["value_paise"] == 105_000
    assert history[0]["note"] == "Opening value"
    assert (await client.get("/api/v1/networth")).json()["assets_paise"] == 105_000

    # Updating units/NAV appends a value_update snapshot and recomputes current value.
    updated = await client.post(
        f"/api/v1/assets/{asset_id}/units-nav",
        json={
            "units": "12",
            "nav_paise": "12550.5",
            "on": "2026-02-01",
            "note": "Monthly NAV",
        },
        headers=headers,
    )
    assert updated.status_code == 200, updated.text
    body = updated.json()
    assert body["units"] == "12"
    assert body["nav_paise"] == "12550.5"
    assert body["current_value_paise"] == 150_606
    assert body["invested_paise"] == 100_000
    assert body["valuation_on"] == "2026-02-01"

    summary = (await client.get(f"/api/v1/assets/{asset_id}/investment")).json()
    assert summary["current_value_paise"] == 150_606
    assert summary["invested_paise"] == 100_000
    assert summary["xirr_pct"] is not None
    assert len(summary["transactions"]) == 3
    latest = summary["transactions"][-1]
    assert latest["kind"] == "value_update"
    assert latest["units"] == "12"
    assert latest["nav_paise"] == "12550.5"
    assert latest["amount_delta_paise"] == 45_606
    assert latest["note"] == "Monthly NAV"

    history = (await client.get(f"/api/v1/assets/{asset_id}/units-nav")).json()
    assert [(row["on"], row["units"], row["nav_paise"], row["value_paise"]) for row in history] == [
        ("2026-02-01", "12", "12550.5", 150_606),
        ("2026-01-10", "10.5", "10000", 105_000),
    ]
    events = (
        (
            await session.execute(
                select(ActivityEvent)
                .where(
                    ActivityEvent.action == "asset.units_nav_updated",
                    ActivityEvent.entity_id == asset_id,
                )
                .order_by(ActivityEvent.id)
            )
        )
        .scalars()
        .all()
    )
    assert len(events) == 1
    event = events[0]
    assert event.entity_type == "asset"
    assert "12 units × 12550.5 paise/unit" in event.summary
    assert event.before_json == {
        "units": "10.5",
        "nav_paise": "10000",
        "current_value_paise": 105_000,
        "valuation_on": "2026-01-10",
    }
    assert event.after_json == {
        "units": "12",
        "nav_paise": "12550.5",
        "current_value_paise": 150_606,
        "valuation_on": "2026-02-01",
        "transaction_id": latest["id"],
        "units_value_paise": 150_606,
    }

    # Existing contribution/redemption ledger behaviour continues; units/NAV snapshot remains
    # the latest valuation until the next units/NAV update.
    for payload in (
        {
            "kind": "investment",
            "amount_paise": 50_000,
            "on": "2026-03-01",
            "note": "Top-up",
        },
        {
            "kind": "redemption",
            "amount_paise": 40_000,
            "on": "2026-04-01",
            "note": "Partial withdrawal",
        },
    ):
        response = await client.post(
            f"/api/v1/assets/{asset_id}/investment-transactions",
            json=payload,
            headers=headers,
        )
        assert response.status_code == 200, response.text
    asset = (await client.get(f"/api/v1/assets/{asset_id}")).json()
    assert asset["current_value_paise"] == 160_606
    assert asset["units"] == "12"
    assert asset["nav_paise"] == "12550.5"
    assert asset["valuation_on"] == "2026-02-01"

    # A backdated units/NAV update that would break a later redemption is rejected by replay.
    backdated_low = await client.post(
        f"/api/v1/assets/{asset_id}/units-nav",
        json={"units": "0.1", "nav_paise": "10000", "on": "2026-03-15"},
        headers=headers,
    )
    assert backdated_low.status_code == 400
    assert "exceeds the account value" in backdated_low.json()["detail"]
    before_latest = await client.post(
        f"/api/v1/assets/{asset_id}/units-nav",
        json={"units": "12", "nav_paise": "12000", "on": "2026-01-15"},
        headers=headers,
    )
    assert before_latest.status_code == 400
    assert "before the latest value update" in before_latest.json()["detail"]

    # Newer valuation works after contributions/redemptions and resets current value.
    final = await client.post(
        f"/api/v1/assets/{asset_id}/units-nav",
        json={"units": "13", "nav_paise": "12550.5", "on": "2026-05-01"},
        headers=headers,
    )
    assert final.status_code == 200, final.text
    # 13 × 12550.5 = 163156.5 paise -> half-up 163157.
    assert final.json()["current_value_paise"] == 163_157
    assert final.json()["invested_paise"] > 0
    assert len((await client.get(f"/api/v1/assets/{asset_id}/units-nav")).json()) == 3


async def test_units_nav_validation_removal_fallback_and_mutual_fund_rounding(client):
    await register(client)
    headers = csrf(client)

    # Peak/tiny half-up rounding and explicit matching current value.
    mf = await create_asset(
        client,
        headers,
        category="mutual_funds",
        name="Liquid Fund",
        invested_paise=100,
        current_value_paise=2,
        acquired_on="2026-01-05",
        units="3",
        nav_paise="0.5",
    )
    # 3 × 0.5 = 1.5 paise -> 2 paise.
    assert mf["current_value_paise"] == 2
    assert mf["units"] == "3"
    assert mf["nav_paise"] == "0.5"

    for payload, message in (
        (
            {"category": "stocks", "name": "Pair", "units": "10", "current_value_paise": 100},
            "provided together",
        ),
        (
            {
                "category": "stocks",
                "name": "Mismatch",
                "units": "10",
                "nav_paise": "10000",
                "current_value_paise": 999,
            },
            "calculated as units × nav_paise",
        ),
        (
            {"category": "nps", "name": "NPS units", "units": "10", "nav_paise": "10000"},
            "only available for stocks and mutual funds",
        ),
        (
            {"category": "cash", "name": "Cash units", "units": "10", "nav_paise": "10000"},
            "only available for stocks and mutual funds",
        ),
        (
            {"category": "stocks", "name": "Bad decimals", "units": "1.1234567", "nav_paise": "100"},
            "at most 6 decimal places",
        ),
        (
            {"category": "stocks", "name": "Bad nav", "units": "1", "nav_paise": "100.12345"},
            "at most 4 decimal places",
        ),
        (
            {"category": "stocks", "name": "Zero", "units": "0", "nav_paise": "100"},
            "positive",
        ),
        (
            {"category": "stocks", "name": "Tiny", "units": "1", "nav_paise": "0.4"},
            "at least 1 paisa",
        ),
    ):
        response = await client.post("/api/v1/assets", json=payload, headers=headers)
        assert response.status_code == 400, (payload, response.text)
        assert message in response.json()["detail"]

    # Non-supported categories cannot read/update units history.
    nps = await create_asset(
        client, headers, category="nps", name="NPS Tier 1", invested_paise=1000
    )
    assert (await client.get(f"/api/v1/assets/{nps['id']}/units-nav")).status_code == 400
    response = await client.post(
        f"/api/v1/assets/{nps['id']}/units-nav",
        json={"units": "1", "nav_paise": "100"},
        headers=headers,
    )
    assert response.status_code == 400
    assert "only available for stocks and mutual funds" in response.json()["detail"]

    asset_id = mf["id"]
    # Generic PATCH cannot bypass valuation history.
    patched = await client.patch(
        f"/api/v1/assets/{asset_id}",
        json={"units": "4", "nav_paise": "500"},
        headers=headers,
    )
    assert patched.status_code == 400
    assert "units-nav" in patched.json()["detail"]

    # Manual value updates are blocked while units/NAV tracking is active.
    manual = await client.post(
        f"/api/v1/assets/{asset_id}/investment-transactions",
        json={"kind": "value_update", "amount_paise": 500, "on": "2026-02-01"},
        headers=headers,
    )
    assert manual.status_code == 400
    assert "tracked by units and NAV" in manual.json()["detail"]

    # Units/NAV snapshot rows are edited only by recording a new units/NAV update.
    history = (await client.get(f"/api/v1/assets/{asset_id}/units-nav")).json()
    snapshot_id = history[0]["id"]
    edited = await client.patch(
        f"/api/v1/assets/{asset_id}/investment-transactions/{snapshot_id}",
        json={"kind": "value_update", "amount_paise": 500, "on": "2026-01-05"},
        headers=headers,
    )
    assert edited.status_code == 400
    assert "cannot be edited" in edited.json()["detail"]

    # Removing the only units/NAV snapshot falls back to the legacy rupee-only ledger.
    removed = await client.delete(
        f"/api/v1/assets/{asset_id}/investment-transactions/{snapshot_id}",
        headers=headers,
    )
    assert removed.status_code == 200, removed.text
    asset = (await client.get(f"/api/v1/assets/{asset_id}")).json()
    assert asset["units"] is None
    assert asset["nav_paise"] is None
    assert asset["current_value_paise"] == 100  # opening investment only
    assert (await client.get(f"/api/v1/assets/{asset_id}/units-nav")).json() == []
    assert (
        await client.post(
            f"/api/v1/assets/{asset_id}/investment-transactions",
            json={"kind": "value_update", "amount_paise": 250, "on": "2026-02-01"},
            headers=headers,
        )
    ).status_code == 200

    # Archived assets are read-only for units/NAV updates but history remains readable.
    second = await create_asset(
        client,
        headers,
        category="stocks",
        name="Archived stock",
        invested_paise=1000,
        acquired_on="2026-01-05",
        units="2",
        nav_paise="1000",
    )
    archived = await client.patch(
        f"/api/v1/assets/{second['id']}",
        json={"status": "archived"},
        headers=csrf(client),
    )
    assert archived.status_code == 200
    denied = await client.post(
        f"/api/v1/assets/{second['id']}/units-nav",
        json={"units": "3", "nav_paise": "1000"},
        headers=csrf(client),
    )
    assert denied.status_code == 400
    assert "active investment" in denied.json()["detail"]
    assert len((await client.get(f"/api/v1/assets/{second['id']}/units-nav")).json()) == 1
    future = await client.post(
        f"/api/v1/assets/{mf['id']}/units-nav",
        json={"units": "1", "nav_paise": "100", "on": "2099-01-01"},
        headers=headers,
    )
    # mf was switched to legacy mode above; unsupported value update works but future rejected.
    assert future.status_code == 400
    assert "future" in future.json()["detail"]


async def test_units_nav_auth_tenant_and_agent_audit(client, session):
    await register(client)
    headers = csrf(client)
    asset = await create_asset(
        client,
        headers,
        category="stocks",
        name="Scoped stock",
        invested_paise=1000,
        acquired_on="2026-01-05",
        units="2",
        nav_paise="1000",
    )
    asset_id = asset["id"]

    read_token = (
        await client.post(
            "/api/v1/agent-tokens",
            json={"name": "Units Reader", "scopes": ["wealth:read"]},
            headers=headers,
        )
    ).json()["token"]
    write_token = (
        await client.post(
            "/api/v1/agent-tokens",
            json={"name": "Units Writer", "scopes": ["wealth:read", "wealth:write"]},
            headers=headers,
        )
    ).json()["token"]

    async with httpx.AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as anonymous:
        assert (await anonymous.get(f"/api/v1/assets/{asset_id}/units-nav")).status_code == 401
        assert (
            await anonymous.post(
                f"/api/v1/assets/{asset_id}/units-nav",
                json={"units": "3", "nav_paise": "1000"},
            )
        ).status_code == 401

    # Cookie writes need CSRF; bearer read scope is denied for POST but can read history.
    no_csrf = await client.post(
        f"/api/v1/assets/{asset_id}/units-nav",
        json={"units": "3", "nav_paise": "1000"},
    )
    assert no_csrf.status_code == 403
    denied = await client.post(
        f"/api/v1/assets/{asset_id}/units-nav",
        json={"units": "3", "nav_paise": "1000"},
        headers=bearer(read_token),
    )
    assert denied.status_code == 403
    assert "insufficient_scope" in denied.headers["www-authenticate"]
    read_history = await client.get(
        f"/api/v1/assets/{asset_id}/units-nav", headers=bearer(read_token)
    )
    assert read_history.status_code == 200

    agent_update = await client.post(
        f"/api/v1/assets/{asset_id}/units-nav",
        json={"units": "3", "nav_paise": "1000", "on": "2026-02-01"},
        headers=bearer(write_token),
    )
    assert agent_update.status_code == 200, agent_update.text
    event = await session.scalar(
        select(ActivityEvent)
        .where(
            ActivityEvent.action == "asset.units_nav_updated",
            ActivityEvent.entity_id == asset_id,
        )
        .order_by(ActivityEvent.id.desc())
    )
    assert event is not None
    assert event.source == "agent"
    assert event.actor == "Units Writer"

    # Cross-household assets and tokens remain isolated.
    other_household = Household(name="Other household")
    session.add(other_household)
    await session.flush()
    session.add(
        User(
            household_id=other_household.id,
            email="other-units@example.com",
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
            json={"email": "other-units@example.com", "password": PASSWORD},
        )
        assert login.status_code == 200, login.text
        other_headers = csrf(other)
        other_asset = await create_asset(
            other,
            other_headers,
            category="stocks",
            name="Other stock",
            invested_paise=500,
            acquired_on="2026-01-05",
            units="1",
            nav_paise="500",
        )
        assert (
            await other.get(f"/api/v1/assets/{asset_id}/units-nav")
        ).status_code == 404
        assert (
            await other.post(
                f"/api/v1/assets/{asset_id}/units-nav",
                json={"units": "1", "nav_paise": "100"},
                headers=other_headers,
            )
        ).status_code == 404
        cross = await other.post(
            f"/api/v1/assets/{other_asset['id']}/units-nav",
            json={"units": "2", "nav_paise": "500"},
            headers=bearer(write_token),
        )
        assert cross.status_code == 404
        untouched = await other.get(f"/api/v1/assets/{other_asset['id']}")
        assert untouched.json()["units"] == "1"
    unchanged = (await client.get(f"/api/v1/assets/{asset_id}")).json()
    assert unchanged["units"] == "3"
    assert unchanged["current_value_paise"] == 3000


def _csv_text(headers: list[str], rows: list[dict[str, str]]) -> str:
    buffer = io.StringIO(newline="")
    writer = csv.writer(buffer, lineterminator="\n")
    writer.writerow(headers)
    for row in rows:
        writer.writerow([row.get(header, "") for header in headers])
    return buffer.getvalue()


async def test_units_nav_export_import_csv_and_legacy_compatibility(client, session):
    await register(client)
    headers = csrf(client)
    created = await create_asset(
        client,
        headers,
        category="stocks",
        name="Export ETF",
        invested_paise=100_000,
        acquired_on="2026-01-10",
        units="10.5",
        nav_paise="10000",
    )
    asset_id = created["id"]
    updated = await client.post(
        f"/api/v1/assets/{asset_id}/units-nav",
        json={"units": "12", "nav_paise": "12550.5", "on": "2026-02-01", "note": "NAV"},
        headers=headers,
    )
    assert updated.status_code == 200
    exported_value = updated.json()["current_value_paise"]
    original = (await client.get("/api/v1/export")).json()
    exported = next(item for item in original["assets"] if item["name"] == "Export ETF")
    assert str(exported["units"]) == "12"
    assert str(exported["nav_paise"]) == "12550.5"
    assert exported["current_value_paise"] == exported_value
    txns = exported["investment_transactions"]
    assert txns[-1]["kind"] == "value_update"
    assert str(txns[-1]["units"]) == "12"
    assert str(txns[-1]["nav_paise"]) == "12550.5"
    assert txns[0]["units"] is None and txns[0]["nav_paise"] is None

    # CSV exports include the new columns and snapshot values.
    assets_csv = (await client.get("/api/v1/export/assets.csv")).text
    asset_rows = list(csv.DictReader(io.StringIO(assets_csv)))
    assert "units" in asset_rows[0] and "nav_paise" in asset_rows[0]
    row = next(item for item in asset_rows if item["name"] == "Export ETF")
    assert row["units"] == "12"
    assert row["nav_paise"] == "12550.5"
    assert row["current_value_paise"] == str(exported_value)
    txns_csv = (await client.get("/api/v1/export/investment_transactions.csv")).text
    txn_rows = list(csv.DictReader(io.StringIO(txns_csv)))
    snap = [item for item in txn_rows if item["kind"] == "value_update"][-1]
    assert snap["units"] == "12"
    assert snap["nav_paise"] == "12550.5"

    # JSON replace round-trip preserves units/NAV and valuation history.
    restored = await client.post(
        "/api/v1/import?mode=replace&confirm=replace", json=original, headers=headers
    )
    assert restored.status_code == 200, restored.text
    assets = (await client.get("/api/v1/assets?status=all")).json()
    imported = next(item for item in assets if item["name"] == "Export ETF")
    assert imported["units"] == "12"
    assert imported["nav_paise"] == "12550.5"
    assert imported["current_value_paise"] == exported_value
    history = (await client.get(f"/api/v1/assets/{imported['id']}/units-nav")).json()
    assert [(r["units"], r["nav_paise"]) for r in history] == [
        ("12", "12550.5"),
        ("10.5", "10000"),
    ]
    continue_update = await client.post(
        f"/api/v1/assets/{imported['id']}/units-nav",
        json={"units": "13", "nav_paise": "12550.5", "on": "2026-03-01"},
        headers=headers,
    )
    assert continue_update.status_code == 200, continue_update.text

    # Old backups without units/NAV keys remain importable as legacy rupee-only assets.
    legacy_backup = copy.deepcopy(original)
    legacy_asset = next(
        item for item in legacy_backup["assets"] if item["name"] == "Export ETF"
    )
    legacy_asset.pop("units")
    legacy_asset.pop("nav_paise")
    for txn in legacy_asset["investment_transactions"]:
        txn.pop("units", None)
        txn.pop("nav_paise", None)
    legacy_import = await client.post(
        "/api/v1/import?mode=replace&confirm=replace",
        json=legacy_backup,
        headers=headers,
    )
    assert legacy_import.status_code == 200, legacy_import.text
    legacy_row = next(
        item
        for item in (await client.get("/api/v1/assets?status=all")).json()
        if item["name"] == "Export ETF"
    )
    assert legacy_row["units"] is None
    assert legacy_row["nav_paise"] is None
    assert legacy_row["current_value_paise"] == exported_value

    # Invalid import payloads are rejected before mutation.
    for mutate, message in (
        (
            lambda b: next(i for i in b["assets"] if i["name"] == "Export ETF").pop(
                "nav_paise"
            ),
            "provided together",
        ),
        (
            lambda b: next(i for i in b["assets"] if i["name"] == "Export ETF").update(
                {"current_value_paise": 123}
            ),
            "investment ledger replay value",
        ),
        (
            lambda b: next(i for i in b["assets"] if i["name"] == "Export ETF")
            .update({"category": "nps"}),
            "only allowed for stocks and mutual funds",
        ),
        (
            lambda b: next(i for i in b["assets"] if i["name"] == "Export ETF")[
                "investment_transactions"
            ][-1].update({"amount_paise": 123}),
            "must equal units × nav_paise",
        ),
        (
            lambda b: next(i for i in b["assets"] if i["name"] == "Export ETF")
            .update({"units": "2", "nav_paise": "12000", "current_value_paise": 24000}),
            "must match the latest value_update snapshot",
        ),
    ):
        broken = copy.deepcopy(original)
        mutate(broken)
        rejected = await client.post(
            "/api/v1/import?mode=replace&confirm=replace",
            json=broken,
            headers=headers,
        )
        assert rejected.status_code == 400, rejected.text
        assert message in rejected.json()["detail"]

    # New CSV template includes units/nav and imports a computed value.
    template = await client.get("/api/v1/import/assets/template.csv")
    assert template.status_code == 200
    csv_headers = next(csv.reader(io.StringIO(template.text)))
    assert "units" in csv_headers and "nav_paise" in csv_headers
    csv_body = _csv_text(
        csv_headers,
        [
            {
                "category": "stocks",
                "name": "CSV Units",
                "acquired_on": "2026-01-05",
                "invested_paise": "10000",
                "units": "2.5",
                "nav_paise": "15000",
                "notes": "From CSV",
            }
        ],
    )
    preview = await client.post(
        "/api/v1/import/assets.csv?dry_run=true",
        content=csv_body,
        headers={**headers, "Content-Type": "text/csv"},
    )
    assert preview.status_code == 200, preview.text
    assert preview.json()["valid"] is True, preview.text
    commit = await client.post(
        "/api/v1/import/assets.csv?dry_run=false",
        content=csv_body,
        headers={**headers, "Content-Type": "text/csv"},
    )
    assert commit.status_code == 200, commit.text
    csv_asset = next(
        item
        for item in (await client.get("/api/v1/assets?status=all")).json()
        if item["name"] == "CSV Units"
    )
    assert csv_asset["units"] == "2.5"
    assert csv_asset["nav_paise"] == "15000"
    assert csv_asset["current_value_paise"] == 37_500

    # Invalid CSV row reports a row/column error and commits nothing.
    bad_body = _csv_text(
        csv_headers,
        [
            {
                "category": "stocks",
                "name": "Bad CSV Units",
                "acquired_on": "2026-01-05",
                "invested_paise": "10000",
                "units": "2.5",
                "nav_paise": "15000.12345",
            }
        ],
    )
    bad_preview = await client.post(
        "/api/v1/import/assets.csv?dry_run=true",
        content=bad_body,
        headers={**headers, "Content-Type": "text/csv"},
    )
    assert bad_preview.status_code == 200, bad_preview.text
    bad = bad_preview.json()
    assert bad["valid"] is False
    assert bad["errors"]
    assert any("nav" in str(issue.get("message", "")) for issue in bad["errors"])

    # Older CSV files without units/nav columns stay importable (required subset only).
    old_headers = [
        "category",
        "name",
        "acquired_on",
        "invested_paise",
        "current_value_paise",
    ]
    old_csv = _csv_text(
        old_headers,
        [
            {
                "category": "stocks",
                "name": "Legacy CSV Stock",
                "acquired_on": "2026-01-05",
                "invested_paise": "5000",
                "current_value_paise": "6000",
            }
        ],
    )
    old_commit = await client.post(
        "/api/v1/import/assets.csv?dry_run=false",
        content=old_csv,
        headers={**headers, "Content-Type": "text/csv"},
    )
    assert old_commit.status_code == 200, old_commit.text
    old_asset = next(
        item
        for item in (await client.get("/api/v1/assets?status=all")).json()
        if item["name"] == "Legacy CSV Stock"
    )
    assert old_asset["units"] is None
    assert old_asset["nav_paise"] is None
    assert old_asset["current_value_paise"] == 6000




async def _create_post_snapshot_units_asset(client: httpx.AsyncClient):
    headers = csrf(client)
    asset = await create_asset(
        client,
        headers,
        category="stocks",
        name="Activity ETF",
        invested_paise=100_000,
        acquired_on="2026-01-10",
        units="10",
        nav_paise="10000",
    )
    asset_id = asset["id"]
    snapshot_update = await client.post(
        f"/api/v1/assets/{asset_id}/units-nav",
        json={"units": "12", "nav_paise": "11000", "on": "2026-01-15", "note": "Jan NAV"},
        headers=headers,
    )
    assert snapshot_update.status_code == 200, snapshot_update.text
    plan = await client.patch(
        f"/api/v1/assets/{asset_id}",
        json={"monthly_investment_paise": 25_000},
        headers=headers,
    )
    assert plan.status_code == 200, plan.text
    for payload in (
        {
            "kind": "investment",
            "amount_paise": 50_000,
            "on": "2026-02-01",
            "note": "Top-up",
        },
        {
            "kind": "investment",
            "amount_paise": 25_000,
            "on": "2026-03-01",
            "note": "Monthly investment",
        },
        {
            "kind": "redemption",
            "amount_paise": 40_000,
            "on": "2026-04-01",
            "note": "Partial withdrawal",
        },
    ):
        response = await client.post(
            f"/api/v1/assets/{asset_id}/investment-transactions",
            json=payload,
            headers=headers,
        )
        assert response.status_code == 200, response.text
    asset_row = (await client.get(f"/api/v1/assets/{asset_id}")).json()
    # Snapshot value is 12 × 11000 = 132000, while ledger value reflects later cash flows.
    assert asset_row["units"] == "12"
    assert asset_row["nav_paise"] == "11000"
    assert asset_row["current_value_paise"] == 167_000
    assert asset_row["invested_paise"] == 141_184
    backup = (await client.get("/api/v1/export")).json()
    exported = next(item for item in backup["assets"] if item["name"] == "Activity ETF")
    assert exported["current_value_paise"] == 167_000
    assert exported["invested_paise"] == 141_184
    assert exported["current_value_paise"] != 132_000
    return asset_id, headers, backup, exported


async def test_units_nav_import_replays_ledger_after_snapshot_activity_and_rejects_tampering(
    client,
):
    await register(client)
    asset_id, headers, backup, exported = await _create_post_snapshot_units_asset(client)
    original_txns = copy.deepcopy(exported["investment_transactions"])
    assert len(original_txns) == 6

    # Tampered asset current value (set to latest units×NAV snapshot) is rejected; ledger replay
    # is authoritative and may legitimately differ from the latest snapshot.
    tampered_current = copy.deepcopy(backup)
    current_asset = next(
        item for item in tampered_current["assets"] if item["name"] == "Activity ETF"
    )
    current_asset["current_value_paise"] = 132_000
    rejected = await client.post(
        "/api/v1/import?mode=replace&confirm=replace",
        json=tampered_current,
        headers=headers,
    )
    assert rejected.status_code == 400, rejected.text
    assert "current_value_paise must equal the investment ledger replay value (167000 paise)" in (
        rejected.json()["detail"]
    )

    # Tampered invested cost basis is rejected.
    tampered_invested = copy.deepcopy(backup)
    invested_asset = next(
        item for item in tampered_invested["assets"] if item["name"] == "Activity ETF"
    )
    invested_asset["invested_paise"] = 100_000
    rejected = await client.post(
        "/api/v1/import?mode=replace&confirm=replace",
        json=tampered_invested,
        headers=headers,
    )
    assert rejected.status_code == 400, rejected.text
    assert "invested_paise must equal the investment ledger cost basis (141184 paise)" in (
        rejected.json()["detail"]
    )

    # Tampered over-redemption makes the ledger un-replayable and is rejected before mutation.
    tampered_replay = copy.deepcopy(backup)
    replay_asset = next(
        item for item in tampered_replay["assets"] if item["name"] == "Activity ETF"
    )
    replay_asset["investment_transactions"][-1]["amount_paise"] = 99_999_999
    rejected = await client.post(
        "/api/v1/import?mode=replace&confirm=replace",
        json=tampered_replay,
        headers=headers,
    )
    assert rejected.status_code == 400, rejected.text
    detail = rejected.json()["detail"]
    assert "investment_transactions" in detail and "exceeds the account value" in detail
    unchanged = (await client.get(f"/api/v1/assets/{asset_id}")).json()
    assert unchanged["current_value_paise"] == 167_000
    assert unchanged["units"] == "12"

    # Valid JSON replace restores the post-snapshot ledger values and snapshot history.
    restored = await client.post(
        "/api/v1/import?mode=replace&confirm=replace", json=backup, headers=headers
    )
    assert restored.status_code == 200, restored.text
    imported = next(
        item
        for item in (await client.get("/api/v1/assets?status=all")).json()
        if item["name"] == "Activity ETF"
    )
    assert imported["units"] == "12"
    assert imported["nav_paise"] == "11000"
    assert imported["current_value_paise"] == 167_000
    assert imported["invested_paise"] == 141_184
    summary = (await client.get(f"/api/v1/assets/{imported['id']}/investment")).json()
    assert len(summary["transactions"]) == 6
    assert summary["current_value_paise"] == 167_000
    assert summary["invested_paise"] == 141_184
    history = (await client.get(f"/api/v1/assets/{imported['id']}/units-nav")).json()
    assert [(row["units"], row["nav_paise"]) for row in history] == [
        ("12", "11000"),
        ("10", "10000"),
    ]
    next_update = await client.post(
        f"/api/v1/assets/{imported['id']}/units-nav",
        json={"units": "13", "nav_paise": "11000", "on": "2026-05-01"},
        headers=headers,
    )
    assert next_update.status_code == 200, next_update.text
    assert next_update.json()["current_value_paise"] == 143_000


def _resign_tampered_full_backup(content: bytes, mutate) -> bytes:
    with zipfile.ZipFile(io.BytesIO(content)) as archive:
        entries = {
            info.filename: archive.read(info)
            for info in archive.infolist()
            if not info.is_dir()
        }
    backup = json.loads(entries["backup.json"])
    mutate(backup)
    entries["backup.json"] = json.dumps(backup).encode("utf-8")
    manifest = json.loads(entries["manifest.json"])
    digest = hashlib.sha256(entries["backup.json"]).hexdigest()
    for entry in manifest["entries"]:
        if entry["path"] == "backup.json":
            entry["size_bytes"] = len(entries["backup.json"])
            entry["sha256"] = digest
    manifest["backup"]["size_bytes"] = len(entries["backup.json"])
    manifest["backup"]["sha256"] = digest
    entries["manifest.json"] = json.dumps(manifest).encode("utf-8")
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        for name, data in entries.items():
            archive.writestr(name, data)
    return buffer.getvalue()


async def test_units_nav_full_backup_restore_after_snapshot_activity_and_tamper_rejection(
    client, tmp_path, monkeypatch
):
    uploads = tmp_path / "uploads"
    uploads.mkdir()
    monkeypatch.setenv("WT_UPLOADS_DIR", str(uploads))
    await register(client)
    asset_id, headers, _backup, _exported = await _create_post_snapshot_units_asset(client)
    download = await client.get("/api/v1/backup/full")
    assert download.status_code == 200, download.text
    archive = download.content
    with zipfile.ZipFile(io.BytesIO(archive)) as zipped:
        backup_json = json.loads(zipped.read("backup.json"))
    saved = next(item for item in backup_json["assets"] if item["name"] == "Activity ETF")
    assert saved["current_value_paise"] == 167_000
    assert saved["units"] == "12"
    assert saved["nav_paise"] == "11000"

    tampered_zip = _resign_tampered_full_backup(
        archive,
        lambda payload: next(
            item for item in payload["assets"] if item["name"] == "Activity ETF"
        ).update({"current_value_paise": 132_000}),
    )
    tampered = await client.post(
        "/api/v1/restore/full",
        files={"file": ("backup.zip", tampered_zip, "application/zip")},
        data={"confirmation": "REPLACE", "password": PASSWORD},
        headers=headers,
    )
    assert tampered.status_code == 400, tampered.text
    assert "investment ledger replay value" in tampered.json()["detail"]
    unchanged = (await client.get(f"/api/v1/assets/{asset_id}")).json()
    assert unchanged["current_value_paise"] == 167_000

    restored = await client.post(
        "/api/v1/restore/full",
        files={"file": ("backup.zip", archive, "application/zip")},
        data={"confirmation": "REPLACE", "password": PASSWORD},
        headers=headers,
    )
    assert restored.status_code == 200, restored.text
    imported = next(
        item
        for item in (await client.get("/api/v1/assets?status=all")).json()
        if item["name"] == "Activity ETF"
    )
    assert imported["units"] == "12"
    assert imported["nav_paise"] == "11000"
    assert imported["current_value_paise"] == 167_000
    assert imported["invested_paise"] == 141_184
    summary = (await client.get(f"/api/v1/assets/{imported['id']}/investment")).json()
    assert len(summary["transactions"]) == 6
    history = (await client.get(f"/api/v1/assets/{imported['id']}/units-nav")).json()
    assert [(row["units"], row["nav_paise"]) for row in history] == [
        ("12", "11000"),
        ("10", "10000"),
    ]


async def test_units_nav_sqlite_exact_high_precision_and_boundary_roundtrip(client, session):
    await register(client)
    headers = csrf(client)
    high = await create_asset(
        client,
        headers,
        category="stocks",
        name="High precision units",
        invested_paise=100,
        acquired_on="2026-01-05",
        units="9223364999.999999",
        nav_paise="1000000000.0001",
    )
    assert high["units"] == "9223364999.999999"
    assert high["nav_paise"] == "1000000000.0001"
    assert high["current_value_paise"] == 9_223_365_000_000_921_336
    fetched = (await client.get(f"/api/v1/assets/{high['id']}")).json()
    assert fetched["units"] == "9223364999.999999"
    assert fetched["nav_paise"] == "1000000000.0001"
    assert fetched["current_value_paise"] == 9_223_365_000_000_921_336
    history = (await client.get(f"/api/v1/assets/{high['id']}/units-nav")).json()
    assert history[0]["units"] == "9223364999.999999"
    assert history[0]["nav_paise"] == "1000000000.0001"
    assert history[0]["value_paise"] == 9_223_365_000_000_921_336

    max_units = await create_asset(
        client,
        headers,
        category="mutual_funds",
        name="Max units",
        invested_paise=100,
        acquired_on="2026-01-05",
        units="1000000000000",
        nav_paise="0.0001",
    )
    assert max_units["units"] == "1000000000000"
    assert max_units["nav_paise"] == "0.0001"
    assert max_units["current_value_paise"] == 100_000_000

    max_nav = await create_asset(
        client,
        headers,
        category="stocks",
        name="Max nav",
        invested_paise=100,
        acquired_on="2026-01-05",
        units="0.000001",
        nav_paise="100000000000000",
    )
    assert max_nav["units"] == "0.000001"
    assert max_nav["nav_paise"] == "100000000000000"
    assert max_nav["current_value_paise"] == 100_000_000

    # SQLite stores canonical decimal text (no REAL/double rounding) and returns exact values.
    stored = (
        await session.execute(
            text(
                "SELECT units, nav_paise FROM assets WHERE id = :asset_id"
            ),
            {"asset_id": high["id"]},
        )
    ).one()
    assert stored == ("9223364999.999999", "1000000000.0001")
    stored_txn = (
        await session.execute(
            text(
                "SELECT units, nav_paise FROM investment_transactions "
                "WHERE asset_id = :asset_id AND kind = 'value_update'"
            ),
            {"asset_id": high["id"]},
        )
    ).all()
    assert stored_txn == [("9223364999.999999", "1000000000.0001")]
    exported = (await client.get("/api/v1/export")).json()
    high_exported = next(
        item for item in exported["assets"] if item["name"] == "High precision units"
    )
    assert str(high_exported["units"]) == "9223364999.999999"
    assert str(high_exported["nav_paise"]) == "1000000000.0001"
    assert high_exported["current_value_paise"] == 9_223_365_000_000_921_336


def test_investment_ledger_mutations_use_asset_for_update_statement():
    statement = investments_service._asset_lock_statement(42, 7)
    sql = str(statement.compile(dialect=postgresql.dialect()))
    assert "FROM assets" in sql
    assert "assets.household_id" in sql
    assert "FOR UPDATE" in sql
    assert statement._execution_options.get("populate_existing") is True


async def test_investment_ledger_add_edit_remove_paths_use_row_lock_helper(client, monkeypatch):
    await register(client)
    headers = csrf(client)
    asset = await create_asset(
        client,
        headers,
        category="stocks",
        name="Locked ledger stock",
        invested_paise=10_000,
        acquired_on="2026-01-05",
    )
    asset_id = asset["id"]
    lock_calls: list[tuple[int, int]] = []
    original = investments_service._get_asset_for_update

    async def spy(session, requested_asset_id, household_id):
        lock_calls.append((requested_asset_id, household_id))
        return await original(session, requested_asset_id, household_id)

    monkeypatch.setattr(investments_service, "_get_asset_for_update", spy)
    added = await client.post(
        f"/api/v1/assets/{asset_id}/investment-transactions",
        json={"kind": "investment", "amount_paise": 5000, "on": "2026-02-01"},
        headers=headers,
    )
    assert added.status_code == 200, added.text
    txn_id = added.json()["id"]
    edited = await client.patch(
        f"/api/v1/assets/{asset_id}/investment-transactions/{txn_id}",
        json={"kind": "investment", "amount_paise": 7000, "on": "2026-02-01"},
        headers=headers,
    )
    assert edited.status_code == 200, edited.text
    removed = await client.delete(
        f"/api/v1/assets/{asset_id}/investment-transactions/{txn_id}",
        headers=headers,
    )
    assert removed.status_code == 200, removed.text
    assert lock_calls == [(asset_id, 1), (asset_id, 1), (asset_id, 1)]


def test_mcp_units_nav_serializer_and_tools_contract():
    asset = Asset(
        id=9,
        household_id=1,
        category="stocks",
        name="MCP ETF",
        owner_allocations={},
        acquired_on=None,
        invested_paise=100_000,
        current_value_paise=150_000,
        monthly_investment_paise=0,
        units="12.5",
        nav_paise="12000",
        status="active",
        valuation_on=None,
        notes=None,
        details={},
    )
    payload = mcp_server._asset_dict(asset)
    assert payload["units"] == "12.5"
    assert payload["nav_paise"] == "12000"
    assert payload["current_value_paise"] == 150_000
    create_params = inspect.signature(mcp_server.create_asset).parameters
    assert "units" in create_params and "nav_paise" in create_params
    record_params = inspect.signature(mcp_server.record_units_nav).parameters
    assert {"asset_id", "units", "nav_paise", "on", "note"} <= set(record_params)
