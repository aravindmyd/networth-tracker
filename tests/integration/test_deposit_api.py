"""FD/RD deposit terms, server-side accrual, net worth/views/snapshots, import/export/CSV/MCP."""

from __future__ import annotations

import copy
import csv
import io
import json
from datetime import date, timedelta
from decimal import Decimal

import httpx

from wealthtracker.domain.dates import add_months, business_today
from wealthtracker.domain.deposits import (
    compute_deposit_summary,
    deposit_cash_flows,
    normalize_deposit_details,
)
from wealthtracker.domain.formatting import format_percent
from wealthtracker.domain.returns import xirr
from wealthtracker.mcp import server as mcp_server
from wealthtracker.models import Asset
from wealthtracker.schemas import AssetCategory
from wealthtracker.services.csv_import import CSV_IMPORT_HEADERS
from wealthtracker.services.history import current_month_ist

PASSWORD = "WealthLedger#2026"


async def register(client: httpx.AsyncClient, email: str = "deposit@example.com") -> dict:
    response = await client.post(
        "/api/v1/auth/register",
        json={
            "household_name": "Deposit Household",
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


async def add_owner(client: httpx.AsyncClient, name: str) -> None:
    response = await client.post("/api/v1/owners", json={"name": name}, headers=csrf(client))
    assert response.status_code == 200, response.text


async def create_asset(client: httpx.AsyncClient, payload: dict):
    return await client.post("/api/v1/assets", json=payload, headers=csrf(client))


def expected_summary(details: dict, category: str) -> dict:
    normalized = normalize_deposit_details(
        details, category=category, today=business_today()
    )
    summary = compute_deposit_summary(normalized, category, as_of=business_today())
    assert summary is not None
    return summary


def fd_payload(**overrides) -> dict:
    today = business_today()
    payload = {
        "category": "fd",
        "name": "SBI FD",
        "invested_paise": 0,
        "details": {
            "principal_paise": 10_000_000,
            "annual_rate_pct": "7.25",
            "start_on": (today - timedelta(days=180)).isoformat(),
            "tenure_months": 12,
            "compounding_frequency": "quarterly",
            "payout_frequency": "cumulative",
        },
    }
    payload.update(overrides)
    return payload


def rd_payload(**overrides) -> dict:
    today = business_today()
    payload = {
        "category": "rd",
        "name": "HDFC RD",
        "invested_paise": 0,
        "details": {
            "monthly_installment_paise": 500_000,
            "annual_rate_pct": "7",
            "start_on": add_months(today, -5).isoformat(),
            "tenure_months": 12,
        },
    }
    payload.update(overrides)
    return payload


def csv_bytes(headers: list[str], rows: list[dict[str, str]]) -> bytes:
    buffer = io.StringIO(newline="")
    writer = csv.writer(buffer, lineterminator="\n")
    writer.writerow(headers)
    for row in rows:
        writer.writerow([row.get(header, "") for header in headers])
    return buffer.getvalue().encode("utf-8")


async def post_csv(client: httpx.AsyncClient, content: bytes, *, dry_run: bool):
    return await client.post(
        f"/api/v1/import/assets.csv?dry_run={'true' if dry_run else 'false'}",
        content=content,
        headers={**csrf(client), "Content-Type": "text/csv; charset=utf-8"},
    )


async def test_fd_rd_create_summary_validation_and_legacy_manual(client):
    signup = await register(client)
    today = business_today()

    fd = await create_asset(client, fd_payload())
    assert fd.status_code == 200, fd.text
    body = fd.json()
    expected_fd = expected_summary(fd_payload()["details"], "fd")
    assert body["current_value_paise"] == expected_fd["current_value_paise"]
    assert body["invested_paise"] == expected_fd["invested_paise"] == 10_000_000
    assert body["deposit_summary"] == expected_fd
    assert body["acquired_on"] == body["details"]["start_on"]
    assert body["valuation_on"] is None
    assert body["details"]["maturity_on"] == add_months(
        date.fromisoformat(body["details"]["start_on"]), 12
    ).isoformat()
    assert body["current_value_paise"] > 10_000_000
    assert body["deposit_summary"]["maturity_value_paise"] > body["current_value_paise"]
    assert body["deposit_summary"]["status"] == "active"

    rd = await create_asset(
        client,
        rd_payload(
            owner_allocations={signup["user"]["name"]: 100},
        ),
    )
    assert rd.status_code == 200, rd.text
    rd_body = rd.json()
    expected_rd = expected_summary(rd_payload()["details"], "rd")
    assert rd_body["current_value_paise"] == expected_rd["current_value_paise"]
    assert rd_body["invested_paise"] == expected_rd["invested_paise"]
    assert expected_rd["installments_paid"] == 6
    assert rd_body["deposit_summary"] == expected_rd
    assert rd_body["deposit_summary"]["status"] == "active"
    assert rd_body["deposit_summary"]["maturity_on"] == add_months(
        date.fromisoformat(rd_body["details"]["start_on"]), 12
    ).isoformat()

    # Server-authoritative current value: divergent manual value is rejected; matching or 0 ok.
    divergent = await create_asset(
        client, fd_payload(name="Bad FD", current_value_paise=1)
    )
    assert divergent.status_code == 400
    assert "calculated from the deposit terms" in divergent.json()["detail"]
    matching = await create_asset(
        client,
        fd_payload(
            name="Matched FD",
            current_value_paise=expected_fd["current_value_paise"],
            invested_paise=123,  # derived invested overwrites manual value
        ),
    )
    assert matching.status_code == 200, matching.text
    assert matching.json()["invested_paise"] == 10_000_000

    # Maturity-date-only input derives tenure; RD periodic payout and bad terms fail.
    maturity_only = await create_asset(
        client,
        fd_payload(
            name="Maturity only",
            details={
                "principal_paise": 1_000_000,
                "annual_rate_pct": 6.5,
                "start_on": (today - timedelta(days=30)).isoformat(),
                "maturity_on": add_months(today - timedelta(days=30), 6).isoformat(),
            },
        ),
    )
    assert maturity_only.status_code == 200, maturity_only.text
    assert maturity_only.json()["deposit_summary"]["tenure_months"] == 6

    base_details = fd_payload()["details"]
    invalid_payloads = [
        fd_payload(details={**base_details, "principal_paise": 0}),
        fd_payload(details={**base_details, "annual_rate_pct": 101}),
        fd_payload(details={**base_details, "annual_rate_pct": "7.12345"}),
        fd_payload(details={**base_details, "start_on": (today + timedelta(days=1)).isoformat()}),
        fd_payload(details={**base_details, "tenure_months": 0}),
        fd_payload(details={**base_details, "tenure_months": 601}),
        fd_payload(details={k: v for k, v in base_details.items() if k != "principal_paise"}),
        fd_payload(
            details={
                **base_details,
                "payout_frequency": "periodic",
                "compounding_frequency": "quarterly",
            }
        ),
        fd_payload(details={**base_details, "monthly_installment_paise": 100}),
        rd_payload(
            details={
                "monthly_installment_paise": 500_000,
                "annual_rate_pct": 7,
                "start_on": today.isoformat(),
                "tenure_months": 12,
                "payout_frequency": "periodic",
            }
        ),
        fd_payload(details="not-an-object"),
    ]
    for payload in invalid_payloads:
        response = await create_asset(client, payload)
        assert response.status_code in (400, 422), (payload, response.text)

    # Legacy manual FD/RD still works with manual current value and manual valuations.
    legacy = await create_asset(
        client,
        {
            "category": "fd",
            "name": "Legacy manual FD",
            "acquired_on": (today - timedelta(days=400)).isoformat(),
            "invested_paise": 2_000_000,
            "current_value_paise": 2_300_000,
            "details": {"branch": "main"},
        },
    )
    assert legacy.status_code == 200, legacy.text
    legacy_body = legacy.json()
    assert legacy_body["current_value_paise"] == 2_300_000
    assert legacy_body["deposit_summary"] is None
    assert legacy_body["valuation_on"] == today.isoformat()
    valued = await client.post(
        f"/api/v1/assets/{legacy_body['id']}/valuations",
        json={"value_paise": 2_350_000},
        headers=csrf(client),
    )
    assert valued.status_code == 200, valued.text
    # Term-driven deposit rejects manual valuation.
    blocked = await client.post(
        f"/api/v1/assets/{body['id']}/valuations",
        json={"value_paise": 1},
        headers=csrf(client),
    )
    assert blocked.status_code == 400
    assert "deposit terms" in blocked.json()["detail"]


async def test_deposit_accrual_net_worth_owner_views_and_snapshots(client, session):
    signup = await register(client)
    owner_name = signup["user"]["name"]
    await add_owner(client, "Sam")

    fd_details = fd_payload()["details"]
    rd_details = rd_payload()["details"]
    fd = await create_asset(
        client,
        fd_payload(owner_allocations={owner_name: 60, "Sam": 40}),
    )
    assert fd.status_code == 200, fd.text
    fd_id = fd.json()["id"]
    rd = await create_asset(
        client, rd_payload(owner_allocations={owner_name: 100})
    )
    assert rd.status_code == 200, rd.text
    rd_id = rd.json()["id"]
    legacy = await create_asset(
        client,
        {
            "category": "fd",
            "name": "Manual FD",
            "acquired_on": (business_today() - timedelta(days=100)).isoformat(),
            "invested_paise": 2_000_000,
            "current_value_paise": 2_100_000,
            "owner_allocations": {owner_name: 100},
        },
    )
    assert legacy.status_code == 200, legacy.text

    expected_fd = expected_summary(fd_details, "fd")
    expected_rd = expected_summary(rd_details, "rd")
    fd_current = expected_fd["current_value_paise"]
    fd_invested = expected_fd["invested_paise"]
    rd_current = expected_rd["current_value_paise"]
    rd_invested = expected_rd["invested_paise"]

    # Stale stored columns must not affect reads/net worth; GET must not mutate the row.
    stored = await session.get(Asset, fd_id)
    assert stored is not None
    stored.current_value_paise = 1
    stored.invested_paise = 1
    await session.commit()

    detail = (await client.get(f"/api/v1/assets/{fd_id}")).json()
    assert detail["current_value_paise"] == fd_current
    assert detail["invested_paise"] == fd_invested
    assert detail["deposit_summary"]["current_value_paise"] == fd_current
    await session.refresh(stored)
    assert stored.current_value_paise == 1  # no GET side effect
    assert stored.invested_paise == 1

    listed = (await client.get("/api/v1/assets")).json()
    by_id = {row["id"]: row for row in listed}
    assert by_id[fd_id]["current_value_paise"] == fd_current
    assert by_id[rd_id]["current_value_paise"] == rd_current
    # Sorted by effective current value descending (FD current > RD current > legacy).
    assert [row["id"] for row in listed][:2] == [fd_id, rd_id]

    # Metadata edit persists refreshed stored values.
    renamed = await client.patch(
        f"/api/v1/assets/{fd_id}",
        json={"name": "SBI FD renamed"},
        headers=csrf(client),
    )
    assert renamed.status_code == 200, renamed.text
    assert renamed.json()["current_value_paise"] == fd_current
    await session.refresh(stored)
    assert stored.current_value_paise == fd_current
    assert stored.invested_paise == fd_invested

    networth = (await client.get("/api/v1/networth")).json()
    total_current = fd_current + rd_current + 2_100_000
    total_invested = fd_invested + rd_invested + 2_000_000
    assert networth["assets_paise"] == total_current
    assert networth["invested_paise"] == total_invested
    lines = {line["category"]: line for line in networth["asset_lines"]}
    assert lines["fd"]["value_paise"] == fd_current + 2_100_000
    assert lines["fd"]["invested_paise"] == fd_invested + 2_000_000
    assert lines["rd"]["value_paise"] == rd_current
    assert lines["rd"]["invested_paise"] == rd_invested

    # Owner filter and custom view scale effective value + invested and summary paise.
    fd_alex_value = round(fd_current * 60 / 100)
    fd_alex_invested = round(fd_invested * 60 / 100)
    alex_networth = (await client.get("/api/v1/networth", params={"owner": owner_name})).json()
    assert alex_networth["assets_paise"] == (
        fd_alex_value + rd_current + 2_100_000
    )
    assert alex_networth["invested_paise"] == (
        fd_alex_invested + rd_invested + 2_000_000
    )
    alex_fd_rows = (
        await client.get(
            "/api/v1/assets",
            params={"owner": owner_name, "category": "fd"},
        )
    ).json()
    alex_fd = next(row for row in alex_fd_rows if row["id"] == fd_id)
    assert alex_fd["current_value_paise"] == fd_alex_value
    assert alex_fd["invested_paise"] == fd_alex_invested
    assert alex_fd["deposit_summary"]["current_value_paise"] == fd_alex_value
    assert alex_fd["deposit_summary"]["maturity_value_paise"] == round(
        expected_fd["maturity_value_paise"] * 60 / 100
    )

    view = await client.post(
        "/api/v1/views",
        json={"name": "Only Asha", "members": [owner_name]},
        headers=csrf(client),
    )
    assert view.status_code == 200, view.text
    view_id = view.json()["id"]
    view_networth = (await client.get("/api/v1/networth", params={"view_id": view_id})).json()
    assert view_networth["assets_paise"] == alex_networth["assets_paise"]
    assert view_networth["invested_paise"] == alex_networth["invested_paise"]

    # Month-end snapshot records accrued values.
    snapshot = await client.post(
        "/api/v1/history/snapshots",
        json={"month": current_month_ist()},
        headers=csrf(client),
    )
    assert snapshot.status_code == 200, snapshot.text
    assert snapshot.json()["assets_paise"] == total_current
    assert snapshot.json()["invested_paise"] == total_invested

    # Archive excludes from net worth, detail/list still show accrued value; restore returns.
    archived = await client.patch(
        f"/api/v1/assets/{fd_id}", json={"status": "archived"}, headers=csrf(client)
    )
    assert archived.status_code == 200, archived.text
    assert archived.json()["current_value_paise"] == fd_current
    after_archive = (await client.get("/api/v1/networth")).json()
    assert after_archive["assets_paise"] == total_current - fd_current
    archived_detail = (await client.get(f"/api/v1/assets/{fd_id}")).json()
    assert archived_detail["current_value_paise"] == fd_current
    restored = await client.patch(
        f"/api/v1/assets/{fd_id}", json={"status": "active"}, headers=csrf(client)
    )
    assert restored.status_code == 200, restored.text
    assert (await client.get("/api/v1/networth")).json()["assets_paise"] == total_current

    # Sold term deposit keeps value 0, stays excluded, and rejects revaluation fields.
    sold = await client.post(
        f"/api/v1/assets/{rd_id}/disposals",
        json={
            "proceeds_paise": rd_current,
            "on": business_today().isoformat(),
        },
        headers=csrf(client),
    )
    assert sold.status_code == 200, sold.text
    assert sold.json()["cost_basis_paise"] == rd_invested
    sold_detail = (await client.get(f"/api/v1/assets/{rd_id}")).json()
    assert sold_detail["status"] == "sold"
    assert sold_detail["current_value_paise"] == 0
    assert sold_detail["valuation_on"] is None
    assert sold_detail["xirr_pct"] is None
    assert sold_detail["deposit_summary"]["status"] == "sold"
    assert sold_detail["deposit_summary"]["current_value_paise"] == 0
    assert (await client.get("/api/v1/networth")).json()["assets_paise"] == (
        total_current - rd_current
    )
    for payload in (
        {"details": {"annual_rate_pct": 8}},
        {"current_value_paise": 1},
        {"valuation_on": business_today().isoformat()},
        {"details": None},
    ):
        rejected = await client.patch(
            f"/api/v1/assets/{rd_id}", json=payload, headers=csrf(client)
        )
        assert rejected.status_code == 400, (payload, rejected.text)
        assert "sold assets cannot be revalued" in rejected.json()["detail"]
    metadata = await client.patch(
        f"/api/v1/assets/{rd_id}",
        json={"name": "HDFC RD (closed)", "notes": "Matured and closed"},
        headers=csrf(client),
    )
    assert metadata.status_code == 200, metadata.text
    assert metadata.json()["current_value_paise"] == 0
    assert metadata.json()["status"] == "sold"


async def test_deposit_update_merge_clear_switch_and_archived(client, session):
    await register(client)
    today = business_today()
    created = await create_asset(client, fd_payload())
    assert created.status_code == 200, created.text
    asset_id = created.json()["id"]

    # Partial details PATCH merges and recomputes accrued/maturity values.
    updated = await client.patch(
        f"/api/v1/assets/{asset_id}",
        json={"details": {"annual_rate_pct": 8, "compounding_frequency": "monthly"}},
        headers=csrf(client),
    )
    assert updated.status_code == 200, updated.text
    body = updated.json()
    assert body["details"]["annual_rate_pct"] == "8"
    assert body["details"]["compounding_frequency"] == "monthly"
    assert body["details"]["principal_paise"] == 10_000_000
    expected = expected_summary(
        {
            **fd_payload()["details"],
            "annual_rate_pct": "8",
            "compounding_frequency": "monthly",
        },
        "fd",
    )
    assert body["deposit_summary"] == expected
    assert body["current_value_paise"] == expected["current_value_paise"]

    # Partial clearing leaves required terms incomplete -> 400.
    partial_clear = await client.patch(
        f"/api/v1/assets/{asset_id}",
        json={"details": {"principal_paise": None}},
        headers=csrf(client),
    )
    assert partial_clear.status_code == 400
    assert "principal_paise is required" in partial_clear.json()["detail"]

    # Divergent current value rejected, matching/zero accepted; future valuation rejected.
    divergent = await client.patch(
        f"/api/v1/assets/{asset_id}",
        json={"current_value_paise": 1},
        headers=csrf(client),
    )
    assert divergent.status_code == 400
    assert "calculated from the deposit terms" in divergent.json()["detail"]
    matching = await client.patch(
        f"/api/v1/assets/{asset_id}",
        json={"current_value_paise": expected["current_value_paise"]},
        headers=csrf(client),
    )
    assert matching.status_code == 200, matching.text
    future = await client.patch(
        f"/api/v1/assets/{asset_id}",
        json={"valuation_on": (today + timedelta(days=2)).isoformat()},
        headers=csrf(client),
    )
    assert future.status_code == 400
    assert "cannot be in the future" in future.json()["detail"]

    # Archived edits recompute accrued values too.
    archived = await client.patch(
        f"/api/v1/assets/{asset_id}", json={"status": "archived"}, headers=csrf(client)
    )
    assert archived.status_code == 200, archived.text
    archived_update = await client.patch(
        f"/api/v1/assets/{asset_id}",
        json={"details": {"principal_paise": 20_000_000}},
        headers=csrf(client),
    )
    assert archived_update.status_code == 200, archived_update.text
    archived_expected = expected_summary(
        {
            **fd_payload()["details"],
            "annual_rate_pct": "8",
            "compounding_frequency": "monthly",
            "principal_paise": 20_000_000,
        },
        "fd",
    )
    assert archived_update.json()["status"] == "archived"
    assert archived_update.json()["current_value_paise"] == archived_expected[
        "current_value_paise"
    ]
    await client.patch(
        f"/api/v1/assets/{asset_id}", json={"status": "active"}, headers=csrf(client)
    )

    # Switch category away retains terms but manual value; switching back recomputes and rejects
    # a divergent manual value.
    moved = await client.patch(
        f"/api/v1/assets/{asset_id}",
        json={"category": "other", "current_value_paise": 1},
        headers=csrf(client),
    )
    assert moved.status_code == 200, moved.text
    assert moved.json()["category"] == "other"
    assert moved.json()["current_value_paise"] == 1
    assert moved.json()["deposit_summary"] is None
    assert moved.json()["details"]["principal_paise"] == 20_000_000

    returned = await client.patch(
        f"/api/v1/assets/{asset_id}",
        json={"category": "fd"},
        headers=csrf(client),
    )
    assert returned.status_code == 200, returned.text
    assert returned.json()["deposit_summary"]["current_value_paise"] == archived_expected[
        "current_value_paise"
    ]
    divergent_return = await client.patch(
        f"/api/v1/assets/{asset_id}",
        json={"category": "other"},
        headers=csrf(client),
    )
    assert divergent_return.status_code == 200
    rejected_return = await client.patch(
        f"/api/v1/assets/{asset_id}",
        json={"category": "fd", "current_value_paise": 1},
        headers=csrf(client),
    )
    assert rejected_return.status_code == 400
    assert "calculated from the deposit terms" in rejected_return.json()["detail"]
    # Return to fd cleanly for the remaining checks.
    await client.patch(
        f"/api/v1/assets/{asset_id}", json={"category": "fd"}, headers=csrf(client)
    )

    # Converting FD -> RD with RD terms auto-drops the FD-only principal key.
    converted = await client.patch(
        f"/api/v1/assets/{asset_id}",
        json={
            "category": "rd",
            "details": {
                "monthly_installment_paise": 500_000,
                "annual_rate_pct": 7,
                "start_on": add_months(today, -2).isoformat(),
                "tenure_months": 12,
            },
        },
        headers=csrf(client),
    )
    assert converted.status_code == 200, converted.text
    assert converted.json()["category"] == "rd"
    assert "principal_paise" not in converted.json()["details"]
    assert converted.json()["deposit_summary"]["kind"] == "rd"
    assert converted.json()["deposit_summary"]["installments_paid"] == 3

    # Explicitly clearing every deposit term key returns to manual value mode.
    manual = await client.patch(
        f"/api/v1/assets/{asset_id}",
        json={
            "details": {
                "principal_paise": None,
                "monthly_installment_paise": None,
                "annual_rate_pct": None,
                "start_on": None,
                "tenure_months": None,
                "maturity_on": None,
                "compounding_frequency": None,
                "payout_frequency": None,
            },
            "current_value_paise": 5_500_000,
            "invested_paise": 5_000_000,
        },
        headers=csrf(client),
    )
    assert manual.status_code == 200, manual.text
    manual_body = manual.json()
    assert manual_body["deposit_summary"] is None
    assert manual_body["current_value_paise"] == 5_500_000
    assert manual_body["invested_paise"] == 5_000_000
    for key in (
        "principal_paise",
        "monthly_installment_paise",
        "annual_rate_pct",
        "start_on",
        "tenure_months",
        "maturity_on",
        "compounding_frequency",
        "payout_frequency",
    ):
        assert key not in manual_body["details"]
    valued = await client.post(
        f"/api/v1/assets/{asset_id}/valuations",
        json={"value_paise": 5_600_000},
        headers=csrf(client),
    )
    assert valued.status_code == 200, valued.text

    # Malformed stored deposit terms on category switch from another category are rejected.
    other = await create_asset(
        client,
        {
            "category": "other",
            "name": "Malformed other",
            "invested_paise": 100,
            "current_value_paise": 100,
            "details": {"principal_paise": "bad", "annual_rate_pct": 7},
        },
    )
    assert other.status_code == 200, other.text
    other_id = other.json()["id"]
    bad_switch = await client.patch(
        f"/api/v1/assets/{other_id}", json={"category": "fd"}, headers=csrf(client)
    )
    assert bad_switch.status_code == 400
    assert "details.principal_paise" in bad_switch.json()["detail"]
    unchanged = (await client.get(f"/api/v1/assets/{other_id}")).json()
    assert unchanged["category"] == "other"
    assert unchanged["details"] == {"principal_paise": "bad", "annual_rate_pct": 7}


async def test_deposit_json_csv_export_import_and_mcp(client, session):
    signup = await register(client)
    owner_name = signup["user"]["name"]
    fd = await create_asset(
        client, fd_payload(owner_allocations={owner_name: 100})
    )
    assert fd.status_code == 200, fd.text
    fd_id = fd.json()["id"]
    expected_fd = fd.json()["deposit_summary"]
    rd = await create_asset(
        client, rd_payload(owner_allocations={owner_name: 100})
    )
    assert rd.status_code == 200, rd.text
    expected_rd = rd.json()["deposit_summary"]
    legacy = await create_asset(
        client,
        {
            "category": "fd",
            "name": "Manual FD backup",
            "acquired_on": (business_today() - timedelta(days=90)).isoformat(),
            "invested_paise": 1_500_000,
            "current_value_paise": 1_750_000,
            "owner_allocations": {owner_name: 100},
            "details": {"branch": "legacy"},
        },
    )
    assert legacy.status_code == 200, legacy.text

    # MCP serializer carries computed values and deposit summary.
    asset_row = await session.get(Asset, fd_id)
    assert asset_row is not None
    mcp_payload = mcp_server._asset_dict(asset_row)
    assert mcp_payload["current_value_paise"] == expected_fd["current_value_paise"]
    assert mcp_payload["invested_paise"] == expected_fd["invested_paise"]
    assert mcp_payload["deposit_summary"]["maturity_value_paise"] == expected_fd[
        "maturity_value_paise"
    ]

    # JSON export uses effective values; import recomputes active terms and preserves legacy.
    backup_response = await client.get("/api/v1/export")
    assert backup_response.status_code == 200, backup_response.text
    backup = backup_response.json()
    exported_fd = next(a for a in backup["assets"] if a["name"] == "SBI FD")
    assert exported_fd["current_value_paise"] == expected_fd["current_value_paise"]
    assert exported_fd["invested_paise"] == expected_fd["invested_paise"]
    assert exported_fd["details"]["annual_rate_pct"] == "7.25"

    # Even a day-old/divergent active backup value is recomputed authoritatively on import.
    stale_backup = copy.deepcopy(backup)
    for asset in stale_backup["assets"]:
        if asset["name"] == "SBI FD":
            asset["current_value_paise"] = 1
            asset["invested_paise"] = 1
    restored = await client.post(
        "/api/v1/import?mode=replace&confirm=replace",
        json=stale_backup,
        headers=csrf(client),
    )
    assert restored.status_code == 200, restored.text
    restored_fd = next(
        a
        for a in (await client.get("/api/v1/assets?status=all")).json()
        if a["name"] == "SBI FD"
    )
    restored_rd = next(
        a
        for a in (await client.get("/api/v1/assets?status=all")).json()
        if a["name"] == "HDFC RD"
    )
    assert restored_fd["current_value_paise"] == expected_fd["current_value_paise"]
    assert restored_fd["invested_paise"] == expected_fd["invested_paise"]
    assert restored_fd["deposit_summary"]["maturity_value_paise"] == expected_fd[
        "maturity_value_paise"
    ]
    assert restored_rd["current_value_paise"] == expected_rd["current_value_paise"]
    restored_legacy = next(
        a
        for a in (await client.get("/api/v1/assets?status=all")).json()
        if a["name"] == "Manual FD backup"
    )
    assert restored_legacy["current_value_paise"] == 1_750_000
    assert restored_legacy["deposit_summary"] is None
    assert restored_legacy["details"] == {"branch": "legacy"}

    # Invalid deposit details in JSON import are rejected cleanly.
    bad_backup = copy.deepcopy(backup)
    for asset in bad_backup["assets"]:
        if asset["name"] == "SBI FD":
            asset["details"]["annual_rate_pct"] = 500
    rejected = await client.post(
        "/api/v1/import?mode=replace&confirm=replace",
        json=bad_backup,
        headers=csrf(client),
    )
    assert rejected.status_code == 400
    assert "annual_rate_pct" in rejected.json()["detail"]

    # Sold deposit requires current value 0 on JSON import.
    rd_current_id = next(
        a["id"]
        for a in (await client.get("/api/v1/assets?status=all")).json()
        if a["name"] == "HDFC RD"
    )
    disposed = await client.post(
        f"/api/v1/assets/{rd_current_id}/disposals",
        json={"proceeds_paise": expected_rd["current_value_paise"]},
        headers=csrf(client),
    )
    assert disposed.status_code == 200, disposed.text
    sold_backup = (await client.get("/api/v1/export")).json()
    sold_entry = next(a for a in sold_backup["assets"] if a["name"] == "HDFC RD")
    assert sold_entry["status"] == "sold"
    assert sold_entry["current_value_paise"] == 0
    bad_sold = copy.deepcopy(sold_backup)
    next(a for a in bad_sold["assets"] if a["name"] == "HDFC RD")[
        "current_value_paise"
    ] = 1
    bad_sold_import = await client.post(
        "/api/v1/import?mode=replace&confirm=replace",
        json=bad_sold,
        headers=csrf(client),
    )
    assert bad_sold_import.status_code == 400
    assert "must be 0 for a sold asset" in bad_sold_import.json()["detail"]
    good_sold_import = await client.post(
        "/api/v1/import?mode=replace&confirm=replace",
        json=sold_backup,
        headers=csrf(client),
    )
    assert good_sold_import.status_code == 200, good_sold_import.text
    sold_restored = next(
        a
        for a in (await client.get("/api/v1/assets?status=all")).json()
        if a["name"] == "HDFC RD"
    )
    assert sold_restored["status"] == "sold"
    assert sold_restored["current_value_paise"] == 0
    assert sold_restored["deposit_summary"]["status"] == "sold"

    # CSV template carries generic details column; export includes effective values/details.
    template = await client.get("/api/v1/import/assets/template.csv")
    assert template.status_code == 200
    assert template.text.strip() == ",".join(f'"{h}"' for h in CSV_IMPORT_HEADERS["assets"])

    csv_export = await client.get("/api/v1/export/assets.csv")
    assert csv_export.status_code == 200, csv_export.text
    parsed = list(csv.DictReader(io.StringIO(csv_export.text)))
    csv_fd = next(row for row in parsed if row["name"] == "SBI FD")
    assert csv_fd["category"] == "fd"
    assert int(csv_fd["current_value_paise"]) == expected_fd["current_value_paise"]
    assert int(csv_fd["invested_paise"]) == expected_fd["invested_paise"]
    assert json.loads(csv_fd["details"])["principal_paise"] == 10_000_000

    # CSV import creates a deposit through the asset service (strict validation + row errors).
    headers = CSV_IMPORT_HEADERS["assets"]
    good_details = json.dumps(
        {
            "principal_paise": 3_000_000,
            "annual_rate_pct": "6.5",
            "start_on": (business_today() - timedelta(days=60)).isoformat(),
            "tenure_months": 12,
        }
    )
    good_row = {
        "category": "fd",
        "name": "CSV FD",
        "owner_allocations": json.dumps({owner_name: 100}),
        "acquired_on": (business_today() - timedelta(days=60)).isoformat(),
        "invested_paise": "0",
        "current_value_paise": "0",
        "details": good_details,
    }
    preview = await post_csv(client, csv_bytes(headers, [good_row]), dry_run=True)
    assert preview.status_code == 200, preview.text
    assert preview.json()["valid"] is True
    commit = await post_csv(client, csv_bytes(headers, [good_row]), dry_run=False)
    assert commit.status_code == 200, commit.text
    csv_created = next(
        a
        for a in (await client.get("/api/v1/assets")).json()
        if a["name"] == "CSV FD"
    )
    csv_expected = expected_summary(
        {
            "principal_paise": 3_000_000,
            "annual_rate_pct": "6.5",
            "start_on": (business_today() - timedelta(days=60)).isoformat(),
            "tenure_months": 12,
        },
        "fd",
    )
    assert csv_created["current_value_paise"] == csv_expected["current_value_paise"]
    assert csv_created["details"]["principal_paise"] == 3_000_000

    bad_rows = [
        {
            "category": "fd",
            "name": "Bad CSV details",
            "details": json.dumps({"principal_paise": 0}),
        },
        {
            "category": "rd",
            "name": "Bad CSV mismatch",
            "details": json.dumps(
                {
                    "monthly_installment_paise": 100_000,
                    "annual_rate_pct": 7,
                    "start_on": (business_today() - timedelta(days=10)).isoformat(),
                    "tenure_months": 12,
                }
            ),
            "current_value_paise": "1",
        },
    ]
    bad_preview = await post_csv(client, csv_bytes(headers, bad_rows), dry_run=True)
    assert bad_preview.status_code == 200, bad_preview.text
    errors_by_row = {error["row"]: error for error in bad_preview.json()["errors"]}
    assert errors_by_row[2]["column"] == "details"
    assert "principal_paise" in errors_by_row[2]["message"]
    assert errors_by_row[3]["column"] == "current_value_paise"
    assert "calculated from the deposit terms" in errors_by_row[3]["message"]
    failed_commit = await post_csv(client, csv_bytes(headers, bad_rows), dry_run=False)
    assert failed_commit.status_code == 400
    assert not any(
        a["name"] in {"Bad CSV details", "Bad CSV mismatch"}
        for a in (await client.get("/api/v1/assets?status=all")).json()
    )

    # MCP create_asset schema accepts fd/rd categories through the shared AssetCreate.
    assert "fd" in {category.value for category in AssetCategory}
    assert "rd" in {category.value for category in AssetCategory}


def _expected_deposit_xirr(details: dict, category: str, as_of: date) -> str:
    flows = deposit_cash_flows(details, category, as_of=as_of)
    assert flows
    rate = xirr(flows)
    assert rate is not None
    return format_percent(Decimal(str(rate * 100)))


async def test_deposit_review_clear_to_manual_freezes_effective_values(client, session):
    await register(client)
    today = business_today()
    created = await create_asset(client, rd_payload())
    assert created.status_code == 200, created.text
    body = created.json()
    rd_id = body["id"]
    expected = expected_summary(body["details"], "rd")
    # Make persisted columns stale to prove clearing freezes today's accrued values.
    stored = await session.get(Asset, rd_id)
    assert stored is not None
    stored.current_value_paise = 1
    stored.invested_paise = 1
    await session.commit()

    clear_keys = {
        "principal_paise": None,
        "monthly_installment_paise": None,
        "annual_rate_pct": None,
        "start_on": None,
        "tenure_months": None,
        "maturity_on": None,
        "compounding_frequency": None,
        "payout_frequency": None,
    }
    manual = await client.patch(
        f"/api/v1/assets/{rd_id}",
        json={"details": clear_keys},
        headers=csrf(client),
    )
    assert manual.status_code == 200, manual.text
    manual_body = manual.json()
    assert manual_body["deposit_summary"] is None
    assert manual_body["current_value_paise"] == expected["current_value_paise"]
    assert manual_body["invested_paise"] == expected["invested_paise"]
    assert manual_body["valuation_on"] == today.isoformat()
    for key in clear_keys:
        assert key not in manual_body["details"]
    await session.refresh(stored)
    assert stored.current_value_paise == expected["current_value_paise"]
    assert stored.invested_paise == expected["invested_paise"]

    # Explicit manual replacements still win independently (current supplied, invested frozen).
    fd = await create_asset(client, fd_payload())
    assert fd.status_code == 200, fd.text
    fd_id = fd.json()["id"]
    fd_expected = expected_summary(fd.json()["details"], "fd")
    fd_manual = await client.patch(
        f"/api/v1/assets/{fd_id}",
        json={"details": clear_keys, "current_value_paise": 7_500_000},
        headers=csrf(client),
    )
    assert fd_manual.status_code == 200, fd_manual.text
    fd_body = fd_manual.json()
    assert fd_body["current_value_paise"] == 7_500_000
    assert fd_body["invested_paise"] == fd_expected["invested_paise"]
    assert fd_body["valuation_on"] == today.isoformat()


async def test_deposit_xirr_portfolio_and_archived(client, session):
    await register(client)
    today = business_today()
    fd = (await create_asset(client, fd_payload())).json()
    rd = (await create_asset(client, rd_payload())).json()
    expected_fd = _expected_deposit_xirr(fd["details"], "fd", today)
    expected_rd = _expected_deposit_xirr(rd["details"], "rd", today)

    fd_detail = (await client.get(f"/api/v1/assets/{fd['id']}")).json()
    rd_detail = (await client.get(f"/api/v1/assets/{rd['id']}")).json()
    assert fd_detail["xirr_pct"] == expected_fd
    assert rd_detail["xirr_pct"] == expected_rd

    # Portfolio XIRR combines dated FD principal/RD installment cash flows.
    combined: dict[date, int] = {}
    for asset in (fd, rd):
        flows = deposit_cash_flows(asset["details"], asset["category"], as_of=today)
        assert flows
        for day, amount in flows:
            combined[day] = combined.get(day, 0) + amount
    combined_rate = xirr(sorted(combined.items()))
    assert combined_rate is not None
    expected_portfolio = format_percent(Decimal(str(combined_rate * 100)))
    networth = (await client.get("/api/v1/networth")).json()
    assert networth["portfolio_xirr_pct"] == expected_portfolio
    assert networth["xirr_asset_count"] == 2
    assert networth["asset_count"] == 2

    # Archived FD/RD detail, list and XIRR use live deposit flows, not stale stored columns.
    stored_fd = await session.get(Asset, fd["id"])
    stored_rd = await session.get(Asset, rd["id"])
    assert stored_fd is not None and stored_rd is not None
    archived_fd = await client.patch(
        f"/api/v1/assets/{fd['id']}", json={"status": "archived"}, headers=csrf(client)
    )
    assert archived_fd.status_code == 200, archived_fd.text
    archived_rd = await client.patch(
        f"/api/v1/assets/{rd['id']}", json={"status": "archived"}, headers=csrf(client)
    )
    assert archived_rd.status_code == 200, archived_rd.text
    await session.refresh(stored_fd)
    await session.refresh(stored_rd)
    stored_fd.current_value_paise = 1
    stored_fd.invested_paise = 1
    stored_rd.current_value_paise = 1
    stored_rd.invested_paise = 1
    await session.commit()

    archived_detail_fd = (await client.get(f"/api/v1/assets/{fd['id']}")).json()
    archived_detail_rd = (await client.get(f"/api/v1/assets/{rd['id']}")).json()
    assert archived_detail_fd["xirr_pct"] == expected_fd
    assert archived_detail_rd["xirr_pct"] == expected_rd
    assert archived_detail_fd["current_value_paise"] > 1
    archived_rows = (
        await client.get("/api/v1/assets", params={"status": "archived"})
    ).json()
    by_id = {row["id"]: row for row in archived_rows}
    assert by_id[fd["id"]]["xirr_pct"] == expected_fd
    assert by_id[rd["id"]]["xirr_pct"] == expected_rd
    assert by_id[fd["id"]]["current_value_paise"] == archived_detail_fd["current_value_paise"]
    assert by_id[rd["id"]]["current_value_paise"] == archived_detail_rd["current_value_paise"]

    # Restore/dispose: sold deposits report no XIRR and stay at value 0.
    await client.patch(
        f"/api/v1/assets/{rd['id']}", json={"status": "active"}, headers=csrf(client)
    )
    disposed = await client.post(
        f"/api/v1/assets/{rd['id']}/disposals",
        json={"proceeds_paise": archived_detail_rd["current_value_paise"]},
        headers=csrf(client),
    )
    assert disposed.status_code == 200, disposed.text
    sold_rd = (await client.get(f"/api/v1/assets/{rd['id']}")).json()
    assert sold_rd["status"] == "sold"
    assert sold_rd["xirr_pct"] is None


async def test_deposit_rd_disposal_uses_disposal_date_cost_basis(client):
    await register(client)
    today = business_today()
    created = await create_asset(client, rd_payload())
    assert created.status_code == 200, created.text
    rd_id = created.json()["id"]
    disposal_on = add_months(today, -2)
    details = rd_payload()["details"]
    expected_on_date = compute_deposit_summary(details, "rd", as_of=disposal_on)
    expected_today = expected_summary(details, "rd")
    assert expected_on_date is not None
    assert expected_on_date["invested_paise"] < expected_today["invested_paise"]

    disposed = await client.post(
        f"/api/v1/assets/{rd_id}/disposals",
        json={
            "on": disposal_on.isoformat(),
            "proceeds_paise": expected_on_date["current_value_paise"],
        },
        headers=csrf(client),
    )
    assert disposed.status_code == 200, disposed.text
    assert disposed.json()["cost_basis_paise"] == expected_on_date["invested_paise"]
    sold = (await client.get(f"/api/v1/assets/{rd_id}")).json()
    assert sold["invested_paise"] == expected_on_date["invested_paise"]
    assert sold["current_value_paise"] == 0
    assert sold["xirr_pct"] is None


async def test_deposit_far_future_dates_sold_category_lock_and_mcp_order(client):
    await register(client)
    today = business_today()
    future_details = {
        "principal_paise": 1_000_000,
        "annual_rate_pct": 7,
        "start_on": "9999-12-31",
        "tenure_months": 1,
    }
    create_bad = await create_asset(
        client, fd_payload(name="Overflow FD", details=future_details)
    )
    assert create_bad.status_code == 400, create_bad.text
    assert "outside the supported calendar range" in create_bad.json()["detail"]

    valid = await create_asset(client, fd_payload())
    assert valid.status_code == 200, valid.text
    fd_id = valid.json()["id"]
    patch_bad = await client.patch(
        f"/api/v1/assets/{fd_id}",
        json={"details": {"start_on": "9999-12-31", "tenure_months": 1}},
        headers=csrf(client),
    )
    assert patch_bad.status_code == 400, patch_bad.text
    assert "outside the supported calendar range" in patch_bad.json()["detail"]
    unchanged = (await client.get(f"/api/v1/assets/{fd_id}")).json()
    assert unchanged["details"]["principal_paise"] == 10_000_000

    # Low years 0001–0099 are accepted by both backend and frontend parsers.
    low_year = await create_asset(
        client,
        fd_payload(
            name="Low year FD",
            details={
                "principal_paise": 100,
                "annual_rate_pct": 0,
                "start_on": "0099-01-01",
                "tenure_months": 1,
                "compounding_frequency": "simple",
            },
        ),
    )
    assert low_year.status_code == 200, low_year.text
    assert low_year.json()["details"]["maturity_on"] == "0099-02-01"

    # JSON import validates far-future start cleanly (400, not 500).
    backup = (await client.get("/api/v1/export")).json()
    bad_backup = copy.deepcopy(backup)
    target = next(a for a in bad_backup["assets"] if a["name"] == "SBI FD")
    target["details"]["start_on"] = "9999-12-31"
    target["details"]["tenure_months"] = 1
    target["details"].pop("maturity_on", None)
    rejected_import = await client.post(
        "/api/v1/import?mode=replace&confirm=replace",
        json=bad_backup,
        headers=csrf(client),
    )
    assert rejected_import.status_code == 400, rejected_import.text
    assert "outside the supported calendar range" in rejected_import.json()["detail"]

    # CSV import reports row/column errors without a 500 or partial write.
    headers = CSV_IMPORT_HEADERS["assets"]
    csv_row = {
        "category": "fd",
        "name": "CSV Overflow FD",
        "details": json.dumps(future_details),
    }
    preview = await post_csv(client, csv_bytes(headers, [csv_row]), dry_run=True)
    assert preview.status_code == 200, preview.text
    assert preview.json()["valid"] is False
    assert preview.json()["errors"][0]["column"] == "details"
    assert "outside the supported calendar range" in preview.json()["errors"][0]["message"]
    commit = await post_csv(client, csv_bytes(headers, [csv_row]), dry_run=False)
    assert commit.status_code == 400
    assert not any(
        a["name"] == "CSV Overflow FD"
        for a in (await client.get("/api/v1/assets?status=all")).json()
    )

    # Sold term deposits cannot change category (which would bypass the revaluation lock).
    disposed = await client.post(
        f"/api/v1/assets/{fd_id}/disposals",
        json={"proceeds_paise": 10_000_000},
        headers=csrf(client),
    )
    assert disposed.status_code == 200, disposed.text
    for payload in (
        {"category": "other"},
        {"category": "other", "details": {"note": "move"}},
        {"category": "rd"},
    ):
        locked = await client.patch(
            f"/api/v1/assets/{fd_id}", json=payload, headers=csrf(client)
        )
        assert locked.status_code == 400, (payload, locked.text)
        assert "sold term deposits cannot change category" in locked.json()["detail"]
    sold = (await client.get(f"/api/v1/assets/{fd_id}")).json()
    assert sold["category"] == "fd"
    assert sold["status"] == "sold"
    assert sold["current_value_paise"] == 0
    assert sold["details"]["principal_paise"] == 10_000_000
    metadata = await client.patch(
        f"/api/v1/assets/{fd_id}",
        json={"name": "SBI FD (closed)", "notes": "Matured"},
        headers=csrf(client),
    )
    assert metadata.status_code == 200, metadata.text
    assert metadata.json()["name"] == "SBI FD (closed)"
    assert metadata.json()["status"] == "sold"

    # MCP list ordering uses effective values, not stale stored current_value columns.
    high_effective = Asset(
        id=101,
        household_id=1,
        category="fd",
        name="High FD",
        owner_allocations={},
        invested_paise=1,
        current_value_paise=1,
        monthly_investment_paise=0,
        status="active",
        valuation_on=None,
        notes=None,
        details={
            "principal_paise": 10_000_000,
            "annual_rate_pct": "7",
            "start_on": (today - timedelta(days=120)).isoformat(),
            "tenure_months": 12,
        },
    )
    low_effective = Asset(
        id=102,
        household_id=1,
        category="fd",
        name="Low FD",
        owner_allocations={},
        invested_paise=999_000_000_000,
        current_value_paise=999_000_000_000,
        monthly_investment_paise=0,
        status="active",
        valuation_on=None,
        notes=None,
        details={
            "principal_paise": 1_000_000,
            "annual_rate_pct": "7",
            "start_on": (today - timedelta(days=120)).isoformat(),
            "tenure_months": 12,
        },
    )
    ordered = mcp_server._present_assets([low_effective, high_effective])
    assert [row["id"] for row in ordered] == [101, 102]
    assert ordered[0]["current_value_paise"] > 10_000_000
