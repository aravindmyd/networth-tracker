"""Filtered asset XIRR endpoint: groups, search, status policy, owner/view scope."""

from __future__ import annotations

from datetime import timedelta
from decimal import Decimal

import httpx
from httpx import ASGITransport
from sqlalchemy import event

from wealthtracker.db import get_engine
from wealthtracker.domain.dates import business_today
from wealthtracker.domain.formatting import format_percent
from wealthtracker.domain.returns import xirr
from wealthtracker.main import app
from wealthtracker.models import Asset, Household

PASSWORD = "WealthLedger#2026"


async def register(client, email="filtered-xirr@example.com"):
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


async def create_asset(client, headers, payload):
    response = await client.post("/api/v1/assets", json=payload, headers=headers)
    assert response.status_code == 200, response.text
    return response.json()


async def override_rates(client, headers):
    response = await client.put(
        "/api/v1/metal-rates/override",
        headers=headers,
        json={
            "gold24k_per_gram": "10000.00",
            "gold22k_per_gram": "6000.00",
            "gold18k_per_gram": "4910.00",
            "silver999_per_gram": "80.00",
            "platinum999_per_gram": "2700.00",
        },
    )
    assert response.status_code == 200, response.text


async def get_xirr(client, **params):
    response = await client.get("/api/v1/assets/xirr", params=params)
    assert response.status_code == 200, response.text
    return response.json()


def expected_xirr(flows) -> str:
    rate = xirr(flows)
    assert rate is not None
    return format_percent(Decimal(str(rate * 100)))


async def test_filtered_xirr_groups_overrides_search_and_reuses_cash_flow_logic(client):
    signup = await register(client, "groups@example.com")
    assert signup["user"]["name"] == "Aravindh"
    headers = csrf(client)
    await add_owner(client, headers, "Meera")
    await override_rates(client, headers)
    today = business_today()
    long_ago = today - timedelta(days=1825)
    one_year_ago = today - timedelta(days=365)
    long_iso = long_ago.isoformat()

    await create_asset(
        client,
        headers,
        {
            "category": "real_estate",
            "name": "Home",
            "invested_paise": 100_000_000,
            "current_value_paise": 200_000_000,
            "acquired_on": long_iso,
            "owner_allocations": {"Aravindh": 100},
        },
    )
    stocks = await create_asset(
        client,
        headers,
        {
            "category": "stocks",
            "name": "Index stocks",
            "invested_paise": 10_000_000,
            "current_value_paise": 12_000_000,
            "acquired_on": long_iso,
            "owner_allocations": {"Aravindh": 100},
        },
    )
    await create_asset(
        client,
        headers,
        {
            "category": "mutual_funds",
            "name": "Balanced fund",
            "invested_paise": 5_000_000,
            "current_value_paise": 5_500_000,
            "acquired_on": long_iso,
            "owner_allocations": {"Aravindh": 50, "Meera": 50},
        },
    )
    await create_asset(
        client,
        headers,
        {
            "category": "fd",
            "name": "Bank FD",
            "invested_paise": 2_000_000,
            "current_value_paise": 2_200_000,
            "acquired_on": long_iso,
            "owner_allocations": {"Aravindh": 100},
        },
    )
    await create_asset(
        client,
        headers,
        {
            "category": "gold",
            "name": "Gold coin",
            "invested_paise": 4_000_000,
            "acquired_on": long_iso,
            "owner_allocations": {"Aravindh": 100},
            "details": {"grams": 10, "purity": "916"},
        },
    )
    await create_asset(
        client,
        headers,
        {
            "category": "silver",
            "name": "Silver bar",
            "invested_paise": 500_000,
            "acquired_on": long_iso,
            "owner_allocations": {"Aravindh": 100},
            "details": {"grams": 100, "purity": "999"},
        },
    )
    await create_asset(
        client,
        headers,
        {
            "category": "jewellery",
            "name": "Gold chain",
            "invested_paise": 5_000_000,
            "acquired_on": long_iso,
            "owner_allocations": {"Meera": 100},
            "details": {"metal_type": "gold", "quality": "22K", "weight_gms": 10},
        },
    )
    # Valid class overrides move an asset across groups; search still sees category + class.
    await create_asset(
        client,
        headers,
        {
            "category": "jewellery",
            "name": "Override coin",
            "invested_paise": 2_000_000,
            "acquired_on": long_iso,
            "owner_allocations": {"Aravindh": 100},
            "details": {
                "metal_type": "gold",
                "quality": "22K",
                "weight_gms": 5,
                "asset_class": "gold",
            },
        },
    )
    await create_asset(
        client,
        headers,
        {
            "category": "gold",
            "name": "Override jewellery",
            "invested_paise": 2_000_000,
            "acquired_on": long_iso,
            "owner_allocations": {"Aravindh": 100},
            "details": {"grams": 5, "purity": "916", "asset_class": "jewellery"},
        },
    )
    # Invalid override is ignored and falls back to the category default.
    await create_asset(
        client,
        headers,
        {
            "category": "stocks",
            "name": "Bogus override stocks",
            "invested_paise": 1_000_000,
            "current_value_paise": 1_200_000,
            "acquired_on": long_iso,
            "owner_allocations": {"Aravindh": 100},
            "details": {"asset_class": "bogus"},
        },
    )
    await create_asset(
        client,
        headers,
        {
            "category": "cash",
            "name": "Cash box",
            "invested_paise": 500_000,
            "current_value_paise": 800_000,
            "acquired_on": long_iso,
            "owner_allocations": {"Aravindh": 100},
        },
    )
    await create_asset(
        client,
        headers,
        {
            "category": "bank",
            "name": "Savings account",
            "invested_paise": 1_000_000,
            "current_value_paise": 1_000_000,
            "owner_allocations": {"Meera": 100},
        },
    )
    business = await create_asset(
        client,
        headers,
        {
            "category": "business",
            "name": "Shop",
            "invested_paise": 10_000_000,
            "acquired_on": long_iso,
            "owner_allocations": {"Aravindh": 100},
        },
    )
    profit = await client.post(
        f"/api/v1/assets/{business['id']}/business-transactions",
        headers=headers,
        json={
            "kind": "profit",
            "amount_paise": 2_000_000,
            "reinvested_paise": 1_000_000,
            "on": one_year_ago.isoformat(),
            "owner": "Aravindh",
        },
    )
    assert profit.status_code == 200, profit.text

    # Default active/all-group view matches the household portfolio XIRR exactly.
    networth = (await client.get("/api/v1/networth")).json()
    default = await get_xirr(client)
    assert default["status"] == "active"
    assert default["group"] == "all"
    assert default["xirr_applicable"] is True
    assert default["xirr_pct"] == networth["portfolio_xirr_pct"]
    assert default["xirr_asset_count"] == networth["xirr_asset_count"] == 12
    assert default["asset_count"] == networth["asset_count"] == 13

    # Every group returns only its own assets and a combined-flows XIRR.
    real_estate = await get_xirr(client, group="real_estate")
    assert real_estate["asset_count"] == 1
    assert real_estate["xirr_asset_count"] == 1
    assert real_estate["xirr_pct"] == expected_xirr([(long_ago, -100_000_000), (today, 200_000_000)])

    equity = await get_xirr(client, group="equity")
    assert equity["asset_count"] == 3  # stocks + mutual fund + bogus-override stocks
    assert equity["xirr_asset_count"] == 3
    # Combined dated cash flows, not an average of the per-asset XIRR strings.
    assert equity["xirr_pct"] == expected_xirr(
        [
            (long_ago, -10_000_000),
            (long_ago, -5_000_000),
            (long_ago, -1_000_000),
            (today, 12_000_000 + 5_500_000 + 1_200_000),
        ]
    )
    assert equity["xirr_pct"] != stocks["xirr_pct"]

    debt = await get_xirr(client, group="debt")
    assert debt["asset_count"] == 1
    assert debt["xirr_asset_count"] == 1
    assert debt["xirr_pct"] == expected_xirr([(long_ago, -2_000_000), (today, 2_200_000)])

    coins = await get_xirr(client, group="coins")
    assert coins["asset_count"] == 3  # gold coin + silver bar + override coin
    assert coins["xirr_asset_count"] == 3
    # Gold/silver use metal purchase lots; the override coin uses dated asset flows.
    assert coins["xirr_pct"] == expected_xirr(
        [
            (long_ago, -4_000_000),
            (long_ago, -500_000),
            (long_ago, -2_000_000),
            (today, 6_000_000 + 800_000 + 3_000_000),
        ]
    )

    jewellery = await get_xirr(client, group="jewellery")
    assert jewellery["asset_count"] == 2  # jewellery chain + gold override jewellery
    assert jewellery["xirr_asset_count"] == 2
    assert jewellery["xirr_pct"] == expected_xirr(
        [
            (long_ago, -5_000_000),
            (long_ago, -2_000_000),
            (today, 6_000_000 + 3_000_000),
        ]
    )

    other = await get_xirr(client, group="other")
    assert other["asset_count"] == 2  # cash + bank (bank has no purchase date)
    assert other["xirr_asset_count"] == 1
    assert other["xirr_pct"] == expected_xirr([(long_ago, -500_000), (today, 800_000)])

    business_group = await get_xirr(client, group="business")
    assert business_group["asset_count"] == 1
    assert business_group["xirr_asset_count"] == 1
    assert business_group["xirr_pct"] == expected_xirr(
        [
            (long_ago, -10_000_000),
            (one_year_ago, 1_000_000),
            (today, 11_000_000),
        ]
    )

    # Search mirrors the Assets page: name, category label, class label, owner names,
    # status label; trimmed and case-insensitive.
    assert (await get_xirr(client, search="  HOME  "))["asset_count"] == 1
    assert (await get_xirr(client, search="real estate"))["asset_count"] == 1
    assert (await get_xirr(client, search="silver / gold coins"))["asset_count"] == 3
    # "jewellery" matches the jewellery category label of Override coin too.
    assert (await get_xirr(client, search="jewellery"))["asset_count"] == 3
    assert (await get_xirr(client, search="meera"))["asset_count"] == 3
    meera_search = await get_xirr(client, search="meera")
    assert meera_search["xirr_asset_count"] == 2
    assert (await get_xirr(client, search="active"))["asset_count"] == 13
    assert (await get_xirr(client, group="coins", search="bar"))["asset_count"] == 1
    assert (await get_xirr(client, group="coins", search="bar"))["xirr_asset_count"] == 1
    assert (await get_xirr(client, group="jewellery", search="chain"))["asset_count"] == 1
    assert (await get_xirr(client, group="all", search="nope"))["asset_count"] == 0
    assert (await get_xirr(client, search="nope"))["xirr_pct"] is None
    # Whitespace-only search is the same as no search.
    assert (await get_xirr(client, search="   ")) == default


async def test_filtered_xirr_status_policy_and_no_flow_sets(client):
    await register(client, "status@example.com")
    headers = csrf(client)
    await add_owner(client, headers, "Meera")
    today = business_today()
    long_ago = today - timedelta(days=1825)
    await create_asset(
        client,
        headers,
        {
            "category": "real_estate",
            "name": "Active Home",
            "invested_paise": 10_000_000,
            "current_value_paise": 12_000_000,
            "acquired_on": long_ago.isoformat(),
            "owner_allocations": {"Aravindh": 100},
        },
    )
    await create_asset(
        client,
        headers,
        {
            "category": "cash",
            "name": "Active Cash",
            "invested_paise": 1_000_000,
            "current_value_paise": 1_100_000,
            "acquired_on": long_ago.isoformat(),
            "owner_allocations": {"Aravindh": 100},
        },
    )
    sold = await create_asset(
        client,
        headers,
        {
            "category": "other",
            "name": "Sold Land",
            "invested_paise": 2_000_000,
            "current_value_paise": 2_500_000,
            "acquired_on": long_ago.isoformat(),
            "owner_allocations": {"Aravindh": 100},
        },
    )
    disposed = await client.post(
        f"/api/v1/assets/{sold['id']}/disposals",
        headers=headers,
        json={"proceeds_paise": 3_000_000, "on": (today - timedelta(days=10)).isoformat()},
    )
    assert disposed.status_code == 200, disposed.text
    archived = await create_asset(
        client,
        headers,
        {
            "category": "cash",
            "name": "Archived Cash",
            "invested_paise": 500_000,
            "current_value_paise": 600_000,
            "acquired_on": long_ago.isoformat(),
            "owner_allocations": {"Meera": 100},
        },
    )
    archived_response = await client.patch(
        f"/api/v1/assets/{archived['id']}", headers=headers, json={"status": "archived"}
    )
    assert archived_response.status_code == 200, archived_response.text

    active = await get_xirr(client, status="active")
    assert active["xirr_applicable"] is True
    assert active["asset_count"] == 2
    assert active["xirr_asset_count"] == 2
    assert active["xirr_pct"] is not None

    sold_view = await get_xirr(client, status="sold")
    assert sold_view["xirr_pct"] is None
    assert sold_view["xirr_asset_count"] == 0
    assert sold_view["asset_count"] == 1
    assert sold_view["xirr_applicable"] is False

    archived_view = await get_xirr(client, status="archived")
    assert archived_view["xirr_pct"] is None
    assert archived_view["xirr_asset_count"] == 0
    assert archived_view["asset_count"] == 1
    assert archived_view["xirr_applicable"] is False

    all_view = await get_xirr(client, status="all")
    assert all_view["xirr_pct"] is None
    assert all_view["xirr_asset_count"] == 0
    assert all_view["asset_count"] == 4
    assert all_view["xirr_applicable"] is False

    all_other = await get_xirr(client, status="all", group="other")
    assert all_other["asset_count"] == 3
    assert all_other["xirr_pct"] is None
    assert all_other["xirr_applicable"] is False

    sold_search = await get_xirr(client, status="sold", search="sold")
    assert sold_search["asset_count"] == 1
    assert sold_search["xirr_pct"] is None
    assert (await get_xirr(client, status="active", search="sold"))["asset_count"] == 0
    assert (await get_xirr(client, status="all", search="Archived Cash"))["asset_count"] == 1

    # Owner scope applies together with non-active statuses too.
    assert (await get_xirr(client, status="sold", owner="Aravindh"))["asset_count"] == 1
    assert (await get_xirr(client, status="sold", owner="Meera"))["asset_count"] == 0
    assert (await get_xirr(client, status="archived", owner="Meera"))["asset_count"] == 1
    assert (await get_xirr(client, status="archived", owner="Aravindh"))["asset_count"] == 0
    assert (await get_xirr(client, status="all", owner="Aravindh"))["asset_count"] == 3
    assert (await get_xirr(client, status="all", owner="Meera"))["asset_count"] == 1
    assert (
        await get_xirr(client, status="all", owner="Aravindh", group="other")
    )["asset_count"] == 2

    empty = await get_xirr(client, status="active", group="jewellery")
    assert empty["asset_count"] == 0
    assert empty["xirr_asset_count"] == 0
    assert empty["xirr_pct"] is None
    assert empty["xirr_applicable"] is True


async def test_filtered_xirr_no_eligible_flows_returns_null_not_zero(client):
    await register(client, "noflow@example.com")
    headers = csrf(client)
    yesterday = (business_today() - timedelta(days=1)).isoformat()
    await create_asset(
        client,
        headers,
        {
            "category": "bank",
            "name": "No-date savings",
            "invested_paise": 1_000_000,
            "current_value_paise": 1_100_000,
        },
    )
    await create_asset(
        client,
        headers,
        {
            "category": "stocks",
            "name": "One-day stocks",
            "invested_paise": 1_000_000,
            "current_value_paise": 1_100_000,
            "acquired_on": yesterday,
        },
    )
    result = await get_xirr(client)
    assert result["asset_count"] == 2
    assert result["xirr_asset_count"] == 1  # one-day flows exist but are too short
    assert result["xirr_pct"] is None
    assert result["xirr_applicable"] is True
    bank_only = await get_xirr(client, search="No-date")
    assert bank_only["asset_count"] == 1
    assert bank_only["xirr_asset_count"] == 0
    assert bank_only["xirr_pct"] is None


async def test_filtered_xirr_owner_and_view_scoping_match_asset_visibility(client):
    register_response = await register(client, "ownerview@example.com")
    assert register_response["user"]["name"] == "Aravindh"
    headers = csrf(client)
    await add_owner(client, headers, "Meera")
    system_owner = await client.post(
        "/api/v1/owners", json={"name": "Joint"}, headers=headers
    )
    assert system_owner.status_code == 200, system_owner.text
    today = business_today()
    long_ago = today - timedelta(days=1825)
    one_year_ago = today - timedelta(days=365)
    long_iso = long_ago.isoformat()

    await create_asset(
        client,
        headers,
        {
            "category": "real_estate",
            "name": "Shared Flat",
            "invested_paise": 10_000_000,
            "current_value_paise": 15_000_000,
            "acquired_on": long_iso,
            "owner_allocations": {"Aravindh": 60, "Meera": 40},
        },
    )
    await create_asset(
        client,
        headers,
        {
            "category": "stocks",
            "name": "Meera Stocks",
            "invested_paise": 2_000_000,
            "current_value_paise": 3_000_000,
            "acquired_on": long_iso,
            "owner_allocations": {"Meera": 100},
        },
    )
    business = await create_asset(
        client,
        headers,
        {
            "category": "business",
            "name": "Family Business",
            "acquired_on": long_iso,
            "owner_allocations": {"Aravindh": 60, "Meera": 40},
        },
    )
    for payload in (
        {"kind": "investment", "amount_paise": 5_000_000, "on": long_iso, "owner": "Aravindh"},
        {"kind": "investment", "amount_paise": 2_000_000, "on": long_iso, "owner": "Meera"},
        {
            "kind": "profit",
            "amount_paise": 1_000_000,
            "reinvested_paise": 500_000,
            "on": one_year_ago.isoformat(),
            "owner": "Aravindh",
        },
    ):
        response = await client.post(
            f"/api/v1/assets/{business['id']}/business-transactions",
            headers=headers,
            json=payload,
        )
        assert response.status_code == 200, response.text
    await create_asset(
        client,
        headers,
        {
            "category": "cash",
            "name": "Meera Cash",
            "invested_paise": 1_000_000,
            "current_value_paise": 1_100_000,
            "acquired_on": long_iso,
            "owner_allocations": {"Meera": 100},
        },
    )
    await create_asset(
        client,
        headers,
        {
            "category": "cash",
            "name": "Unassigned Cash",
            "invested_paise": 400_000,
            "current_value_paise": 500_000,
            "acquired_on": long_iso,
            "owner_allocations": {},
        },
    )

    household = await get_xirr(client)
    assert household["asset_count"] == 5
    assert household["xirr_asset_count"] == 5

    # Member lists and XIRR counts agree; unassigned assets are excluded for members.
    aravindh_list = (await client.get("/api/v1/assets", params={"owner": "Aravindh"})).json()
    aravindh = await get_xirr(client, owner="Aravindh")
    assert aravindh["asset_count"] == len(aravindh_list) == 2
    assert aravindh["xirr_asset_count"] == 2
    assert aravindh["xirr_pct"] == expected_xirr(
        [
            (long_ago, -6_000_000),  # 60% of Shared Flat
            (long_ago, -5_000_000),  # Aravindh's business capital
            (one_year_ago, 500_000),  # profit taken out by Aravindh
            (today, 9_000_000 + 5_500_000),
        ]
    )

    meera_list = (await client.get("/api/v1/assets", params={"owner": "Meera"})).json()
    meera = await get_xirr(client, owner="Meera")
    assert meera["asset_count"] == len(meera_list) == 4
    assert meera["xirr_asset_count"] == 4
    assert meera["xirr_pct"] == expected_xirr(
        [
            (long_ago, -4_000_000),  # 40% of Shared Flat
            (long_ago, -2_000_000),  # Meera Stocks
            (long_ago, -2_000_000),  # Meera's business capital
            (long_ago, -1_000_000),  # Meera Cash
            (today, 6_000_000 + 3_000_000 + 2_000_000 + 1_100_000),
        ]
    )
    # Case-insensitive member lookup matches the list behavior.
    assert (await get_xirr(client, owner="meera")) == meera
    assert (await get_xirr(client, owner="Nobody"))["asset_count"] == 0
    assert (await get_xirr(client, owner="Nobody"))["xirr_pct"] is None

    # Group and search apply together with owner scope.
    owner_re = await get_xirr(client, owner="Meera", group="real_estate")
    assert owner_re["asset_count"] == 1
    assert owner_re["xirr_pct"] == expected_xirr([(long_ago, -10_000_000), (today, 15_000_000)])
    assert (await get_xirr(client, owner="Aravindh", group="equity"))["asset_count"] == 0
    assert (await get_xirr(client, owner="Meera", group="equity"))["asset_count"] == 1
    # Scoped business visibility and its XIRR reuse the same ledger load (one query).
    statements: list[str] = []

    def capture_statement(conn, cursor, statement, parameters, context, executemany):
        if "business_transactions" in statement:
            statements.append(statement)

    sync_engine = get_engine().sync_engine
    event.listen(sync_engine, "before_cursor_execute", capture_statement)
    try:
        owner_business = await get_xirr(client, owner="Meera", group="business")
    finally:
        event.remove(sync_engine, "before_cursor_execute", capture_statement)
    assert len(statements) == 1, statements
    assert owner_business["asset_count"] == 1
    assert owner_business["xirr_pct"] == expected_xirr(
        [(long_ago, -2_000_000), (today, 2_000_000)]
    )
    assert (await get_xirr(client, owner="Meera", search="flat"))["asset_count"] == 1
    assert (await get_xirr(client, owner="Meera", search="meera"))["asset_count"] == 4
    # Search matches the full owner-allocation names on visible rows, like the Assets page.
    assert (await get_xirr(client, owner="Aravindh", search="meera"))["asset_count"] == 2
    assert (await get_xirr(client, owner="Meera", search="active"))["asset_count"] == 4
    assert (await get_xirr(client, owner="Meera", search="nope"))["asset_count"] == 0

    # Custom views use the same combined member scope as owner filters.
    view_response = await client.post(
        "/api/v1/views", json={"name": "Meera only", "members": ["Meera"]}, headers=headers
    )
    assert view_response.status_code == 200, view_response.text
    view_id = view_response.json()["id"]
    view_list = (await client.get("/api/v1/assets", params={"view_id": view_id})).json()
    view_summary = await get_xirr(client, view_id=view_id)
    assert view_summary["asset_count"] == len(view_list) == 4
    assert view_summary["xirr_pct"] == meera["xirr_pct"]
    assert view_summary["xirr_asset_count"] == meera["xirr_asset_count"]

    joint_view = await client.post(
        "/api/v1/views",
        json={"name": "Everyone", "members": ["Aravindh", "Meera"]},
        headers=headers,
    )
    assert joint_view.status_code == 200, joint_view.text
    joint_id = joint_view.json()["id"]
    joint_summary = await get_xirr(client, view_id=joint_id)
    assert joint_summary["asset_count"] == 4  # still excludes unassigned cash
    assert joint_summary["xirr_asset_count"] == 4

    # Owner and view together are rejected like the other list/net-worth endpoints.
    conflict = await client.get(
        "/api/v1/assets/xirr", params={"owner": "Meera", "view_id": view_id}
    )
    assert conflict.status_code == 400
    assert "not both" in conflict.json()["detail"]


async def test_filtered_xirr_validation_auth_and_household_isolation(client, session):
    await register(client, "isolation@example.com")
    headers = csrf(client)
    today = business_today()
    await create_asset(
        client,
        headers,
        {
            "category": "other",
            "name": "Our asset",
            "invested_paise": 1_000_000,
            "current_value_paise": 1_200_000,
            "acquired_on": (today - timedelta(days=400)).isoformat(),
        },
    )
    other = Household(name="Other household")
    session.add(other)
    await session.flush()
    other_asset = Asset(
        household_id=other.id,
        category="real_estate",
        name="Their secret home",
        owner_allocations={"Stranger": 100},
        invested_paise=5_000_000,
        current_value_paise=9_000_000,
        acquired_on=today - timedelta(days=400),
    )
    session.add(other_asset)
    await session.commit()

    own = await get_xirr(client)
    assert own["asset_count"] == 1
    assert own["xirr_asset_count"] == 1
    isolated = await get_xirr(client, search="secret")
    assert isolated["asset_count"] == 0
    assert isolated["xirr_pct"] is None
    isolated_group = await get_xirr(client, group="real_estate")
    assert isolated_group["asset_count"] == 0
    assert isolated_group["xirr_pct"] is None

    for params in (
        {"group": "gold"},
        {"group": "bogus"},
        {"status": "deleted"},
    ):
        bad = await client.get("/api/v1/assets/xirr", params=params)
        assert bad.status_code == 422, (params, bad.text)

    logout = await client.post("/api/v1/auth/logout", headers=headers)
    assert logout.status_code == 200, logout.text
    unauthenticated = await client.get("/api/v1/assets/xirr")
    assert unauthenticated.status_code == 401


async def test_filtered_xirr_whitespace_owner_and_unicode_owner_search(client):
    await register(client, "unicode@example.com")
    headers = csrf(client)
    await add_owner(client, headers, "Élodie")
    today = business_today()
    long_ago = today - timedelta(days=1825)
    await create_asset(
        client,
        headers,
        {
            "category": "other",
            "name": "Bond",
            "invested_paise": 1_000_000,
            "current_value_paise": 1_200_000,
            "acquired_on": long_ago.isoformat(),
            "owner_allocations": {"Élodie": 100},
        },
    )
    await create_asset(
        client,
        headers,
        {
            "category": "cash",
            "name": "Wallet",
            "invested_paise": 200_000,
            "current_value_paise": 250_000,
            "acquired_on": long_ago.isoformat(),
            "owner_allocations": {"Aravindh": 100},
        },
    )

    household_list = (await client.get("/api/v1/assets", params={"owner": "   "})).json()
    household = await get_xirr(client)
    assert len(household_list) == 2
    assert household == await get_xirr(client, owner="   ")
    assert household == await get_xirr(client, search="   ")
    assert household["asset_count"] == 2

    padded_list = (
        await client.get("/api/v1/assets", params={"owner": "  Élodie  "})
    ).json()
    padded = await get_xirr(client, owner="  Élodie  ")
    assert len(padded_list) == 1
    assert padded["asset_count"] == 1
    assert padded["xirr_asset_count"] == 1
    assert padded["xirr_pct"] == expected_xirr(
        [(long_ago, -1_000_000), (today, 1_200_000)]
    )

    for search in ("élodie", "ÉLODIE", "  Élodie  "):
        found = await get_xirr(client, search=search)
        assert found["asset_count"] == 1, search
        assert found["xirr_asset_count"] == 1, search
        assert found["xirr_pct"] == padded["xirr_pct"], search


async def test_filtered_xirr_bearer_token_read_scope_and_write_only_forbidden(client):
    await register(client, "bearer-xirr@example.com")
    headers = csrf(client)
    today = business_today()
    long_ago = today - timedelta(days=1825)
    await create_asset(
        client,
        headers,
        {
            "category": "other",
            "name": "Bearer Bond",
            "invested_paise": 1_000_000,
            "current_value_paise": 1_200_000,
            "acquired_on": long_ago.isoformat(),
            "owner_allocations": {"Aravindh": 100},
        },
    )

    async def token(payload):
        response = await client.post("/api/v1/agent-tokens", json=payload, headers=headers)
        assert response.status_code == 200, response.text
        return response.json()["token"]

    read_token = await token({"name": "XIRR Reader", "scopes": ["wealth:read"]})
    write_token = await token({"name": "XIRR Writer", "scopes": ["wealth:write"]})
    transport = ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as bearer:
        read_ok = await bearer.get(
            "/api/v1/assets/xirr",
            params={"status": "active", "group": "other"},
            headers={"Authorization": f"Bearer {read_token}"},
        )
        assert read_ok.status_code == 200, read_ok.text
        body = read_ok.json()
        assert body["asset_count"] == 1
        assert body["xirr_asset_count"] == 1
        assert body["xirr_pct"] == expected_xirr(
            [(long_ago, -1_000_000), (today, 1_200_000)]
        )

        denied = await bearer.get(
            "/api/v1/assets/xirr",
            headers={"Authorization": f"Bearer {write_token}"},
        )
        assert denied.status_code == 403
        assert "insufficient_scope" in denied.headers["www-authenticate"]
        assert "wealth:read" in denied.headers["www-authenticate"]
