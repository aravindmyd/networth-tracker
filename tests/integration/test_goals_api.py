"""Integration tests for financial goals: CRUD, progress math, scope, and overlap guard."""

from __future__ import annotations

from datetime import date

import pytest
from httpx import AsyncClient
from sqlalchemy import select

from wealthtracker.models import ActivityEvent, Asset, Goal, GoalLink, Household
from wealthtracker.services import goals as goals_service
from wealthtracker.services.errors import NotFoundError

PASSWORD = "GoalPlanner#2026"
TODAY = date(2026, 12, 28)


def _pin_today(monkeypatch) -> None:
    monkeypatch.setattr(goals_service, "today_in", lambda _timezone: TODAY)


async def test_goal_dates_use_household_timezone(client: AsyncClient, session, monkeypatch) -> None:
    await _register(client)
    household = (await session.execute(select(Household))).scalars().one()
    household.timezone = "America/Los_Angeles"
    await session.commit()
    seen: list[str | None] = []
    monkeypatch.setattr(
        goals_service,
        "today_in",
        lambda timezone_name: (seen.append(timezone_name), TODAY)[1],
    )

    response = await client.get("/api/v1/goals")
    assert response.status_code == 200, response.text
    assert seen == ["America/Los_Angeles"]


async def _register(client: AsyncClient) -> dict[str, str]:
    response = await client.post(
        "/api/v1/auth/register",
        json={
            "household_name": "Goals household",
            "name": "Asha",
            "email": "goals@example.com",
            "password": PASSWORD,
        },
    )
    assert response.status_code == 200, response.text
    token = client.cookies.get("wt_csrf")
    assert token
    return {"X-CSRF-Token": token}


async def _owner(client: AsyncClient, headers: dict[str, str], name: str) -> None:
    response = await client.post("/api/v1/owners", json={"name": name}, headers=headers)
    assert response.status_code == 200, response.text


async def _asset(client: AsyncClient, headers: dict[str, str], **payload) -> int:
    body = {"current_value_paise": 0, "invested_paise": 0, **payload}
    response = await client.post("/api/v1/assets", json=body, headers=headers)
    assert response.status_code == 200, response.text
    return response.json()["id"]


async def _goal(client: AsyncClient, headers: dict[str, str], expected: int = 200, **payload):
    response = await client.post("/api/v1/goals", json=payload, headers=headers)
    assert response.status_code == expected, response.text
    return response.json()


async def _seed(client: AsyncClient, headers: dict[str, str]) -> dict[str, int]:
    """Assets and goals shared by most tests; returns ids keyed by short names."""
    await _owner(client, headers, "Priya")
    ids = {
        "A": await _asset(
            client,
            headers,
            category="stocks",
            name="Index fund",
            current_value_paise=1_000_000,
            owner_allocations={"Asha": 100},
        ),
        "B": await _asset(
            client,
            headers,
            category="stocks",
            name="Joint stocks",
            current_value_paise=500_000,
            owner_allocations={"Asha": 50, "Priya": 50},
        ),
        "C": await _asset(
            client,
            headers,
            category="real_estate",
            name="Flat",
            current_value_paise=5_000_000,
        ),
        "D": await _asset(
            client,
            headers,
            category="mutual_funds",
            name="Debt fund",
            current_value_paise=600_000,
            owner_allocations={"Asha": 100},
        ),
    }
    ids["G1"] = (
        await _goal(
            client,
            headers,
            name="Emergency fund",
            target_amount_paise=1_200_000,
            owner="Asha",
            links=[{"link_type": "asset", "asset_id": ids["D"]}],
        )
    )["id"]
    ids["G2"] = (
        await _goal(
            client,
            headers,
            name="Home down payment",
            target_amount_paise=4_000_000,
            target_date="2027-06-15",
            links=[{"link_type": "asset", "asset_id": ids["C"]}],
        )
    )["id"]
    ids["G3"] = (
        await _goal(
            client,
            headers,
            name="Car",
            target_amount_paise=1_000_000,
            target_date="2027-06-15",
        )
    )["id"]
    ids["G4"] = (
        await _goal(
            client,
            headers,
            name="Old target",
            target_amount_paise=500_000,
            target_date="2026-11-30",
        )
    )["id"]
    ids["G6"] = (
        await _goal(
            client,
            headers,
            name="Stocks core",
            target_amount_paise=900_000,
            links=[
                {"link_type": "category", "category": "stocks", "allocation_pct": 100},
                {"link_type": "asset", "asset_id": ids["A"], "allocation_pct": 40},
            ],
        )
    )["id"]
    ids["G7"] = (
        await _goal(
            client,
            headers,
            name="Stocks reserve",
            target_amount_paise=800_000,
            links=[{"link_type": "category", "category": "stocks", "allocation_pct": 60}],
        )
    )["id"]
    ids["G8"] = (
        await _goal(
            client,
            headers,
            name="Priya goal",
            target_amount_paise=600_000,
            owner="Priya",
            links=[{"link_type": "asset", "asset_id": ids["B"]}],
        )
    )["id"]
    return ids


async def test_goal_progress_summary_scope_and_overlap(client, session, monkeypatch):
    _pin_today(monkeypatch)
    headers = await _register(client)
    ids = await _seed(client, headers)

    listed = (await client.get("/api/v1/goals")).json()
    by_id = {item["id"]: item for item in listed["items"]}

    emergency = by_id[ids["G1"]]
    assert emergency["current_paise"] == 600_000
    assert emergency["remaining_paise"] == 600_000
    assert emergency["progress_pct"] == 50.0
    assert emergency["target_date"] is None
    assert emergency["months_left"] is None
    assert emergency["required_monthly_paise"] is None
    assert emergency["past_due"] is False

    home = by_id[ids["G2"]]
    assert home["current_paise"] == 5_000_000
    assert home["remaining_paise"] == 0
    assert home["progress_pct"] == 125.0
    assert home["months_left"] == 6
    assert home["required_monthly_paise"] == 0

    car = by_id[ids["G3"]]
    assert car["remaining_paise"] == 1_000_000
    assert car["months_left"] == 6
    assert car["required_monthly_paise"] == 166_667

    old = by_id[ids["G4"]]
    assert old["months_left"] == 0
    assert old["past_due"] is True
    assert old["required_monthly_paise"] is None

    # Direct asset link wins over an overlapping category link (counted once at 40%).
    core = by_id[ids["G6"]]
    assert core["current_paise"] == 900_000
    assert core["progress_pct"] == 100.0
    stocks_reserve = by_id[ids["G7"]]
    assert stocks_reserve["current_paise"] == 900_000

    # Category overlap: B is claimed 160% across active goals, A exactly 100%.
    assert listed["overlapping_asset_ids"] == [ids["B"]]

    detail = (await client.get(f"/api/v1/goals/{ids['G6']}")).json()
    breakdown = {row["link_type"] + ":" + str(row["allocation_pct"]): row for row in detail["breakdown"]}
    assert breakdown["asset:40"]["asset_name"] == "Index fund"
    assert breakdown["asset:40"]["asset_count"] == 1
    assert breakdown["asset:40"]["contributed_paise"] == 400_000
    assert breakdown["category:100"]["asset_count"] == 1
    assert breakdown["category:100"]["contributed_paise"] == 500_000

    summary = (await client.get("/api/v1/goals/summary")).json()
    assert summary == {
        "active_goal_count": 7,
        "total_target_paise": 9_000_000,
        # D 600k + C 5m + A 1m + B 500k (capped; never double-counted across goals).
        "total_current_paise": 7_100_000,
        "total_remaining_paise": 2_200_000,
        "total_required_monthly_paise": 166_667,
        "funded_pct": 78.9,
    }

    asha = (await client.get("/api/v1/goals", params={"owner": "Asha"})).json()
    assert [item["id"] for item in asha["items"]] == [ids["G1"]]
    assert asha["items"][0]["current_paise"] == 600_000
    asha_summary = (await client.get("/api/v1/goals/summary", params={"owner": "Asha"})).json()
    assert asha_summary["active_goal_count"] == 1
    assert asha_summary["funded_pct"] == 50.0

    priya = (await client.get("/api/v1/goals", params={"owner": "Priya"})).json()
    assert [item["id"] for item in priya["items"]] == [ids["G8"]]
    assert priya["items"][0]["current_paise"] == 250_000
    assert priya["items"][0]["progress_pct"] == 41.7

    view = await client.post(
        "/api/v1/views", json={"name": "Couple", "members": ["Asha", "Priya"]}, headers=headers
    )
    assert view.status_code == 200, view.text
    couple = (await client.get("/api/v1/goals", params={"view_id": view.json()["id"]})).json()
    assert sorted(item["id"] for item in couple["items"]) == sorted([ids["G1"], ids["G8"]])
    couple_summary = (
        await client.get("/api/v1/goals/summary", params={"view_id": view.json()["id"]})
    ).json()
    assert couple_summary["total_current_paise"] == 1_100_000
    assert couple_summary["funded_pct"] == 61.1

    both = await client.get("/api/v1/goals", params={"owner": "Asha", "view_id": view.json()["id"]})
    assert both.status_code == 400

    activity = (
        await session.execute(
            select(ActivityEvent.action).where(
                ActivityEvent.household_id == 1,
                ActivityEvent.entity_type == "goal",
            )
        )
    ).scalars().all()
    assert "goal.created" in activity


async def test_goal_overlap_guard_and_status_filter(client, monkeypatch):
    _pin_today(monkeypatch)
    headers = await _register(client)
    ids = await _seed(client, headers)

    conflict = await client.post(
        "/api/v1/goals",
        json={
            "name": "Second emergency",
            "target_amount_paise": 100_000,
            "links": [{"link_type": "asset", "asset_id": ids["D"], "allocation_pct": 50}],
        },
        headers=headers,
    )
    assert conflict.status_code == 409, conflict.text
    assert "150%" in conflict.text
    assert "Emergency fund" in conflict.text

    paused = await _goal(
        client,
        headers,
        name="Paused duplicate",
        target_amount_paise=100_000,
        status="paused",
        links=[{"link_type": "asset", "asset_id": ids["D"], "allocation_pct": 50}],
    )
    assert paused["status"] == "paused"
    assert paused["current_paise"] == 300_000

    paused_only = (await client.get("/api/v1/goals", params={"status": "paused"})).json()
    assert [item["id"] for item in paused_only["items"]] == [paused["id"]]
    summary = (await client.get("/api/v1/goals/summary")).json()
    assert summary["active_goal_count"] == 7

    # Activating the paused goal would push D past 100% and must be rejected.
    activate = await client.patch(
        f"/api/v1/goals/{paused['id']}", json={"status": "active"}, headers=headers
    )
    assert activate.status_code == 409, activate.text

    # Linking C again on another goal exceeds 100% (G2 already holds C at 100%).
    over = await client.patch(
        f"/api/v1/goals/{ids['G3']}",
        json={"links": [{"link_type": "asset", "asset_id": ids["C"], "allocation_pct": 50}]},
        headers=headers,
    )
    assert over.status_code == 409, over.text

    replaced = await client.patch(
        f"/api/v1/goals/{ids['G3']}",
        json={"links": [{"link_type": "asset", "asset_id": ids["A"], "allocation_pct": 10}]},
        headers=headers,
    )
    assert replaced.status_code == 200, replaced.text
    assert replaced.json()["links"][0]["asset_id"] == ids["A"]
    assert replaced.json()["breakdown"][0]["contributed_paise"] == 100_000


async def test_goal_validation_and_crud(client, session, monkeypatch):
    _pin_today(monkeypatch)
    headers = await _register(client)
    ids = await _seed(client, headers)

    await _goal(
        client,
        headers,
        expected=422,
        name="Zero",
        target_amount_paise=0,
    )
    await _goal(
        client,
        headers,
        expected=422,
        name="Bad status",
        target_amount_paise=10,
        status="done",
    )
    await _goal(
        client,
        headers,
        expected=422,
        name="Bad pct",
        target_amount_paise=10,
        links=[{"link_type": "asset", "asset_id": ids["A"], "allocation_pct": 101}],
    )
    await _goal(
        client,
        headers,
        expected=400,
        name="Mixed link",
        target_amount_paise=10,
        links=[{"link_type": "asset", "asset_id": ids["A"], "category": "stocks"}],
    )
    await _goal(
        client,
        headers,
        expected=400,
        name="Duplicate asset",
        target_amount_paise=10,
        links=[
            {"link_type": "asset", "asset_id": ids["A"], "allocation_pct": 10},
            {"link_type": "asset", "asset_id": ids["A"], "allocation_pct": 10},
        ],
    )
    await _goal(
        client,
        headers,
        expected=404,
        name="Ghost asset",
        target_amount_paise=10,
        links=[{"link_type": "asset", "asset_id": 999_999}],
    )
    await _goal(
        client,
        headers,
        expected=400,
        name="Ghost owner",
        target_amount_paise=10,
        owner="Nobody",
    )
    await _goal(client, headers, expected=400, name="   ", target_amount_paise=10)

    missing = await client.get("/api/v1/goals/999999")
    assert missing.status_code == 404

    renamed = await client.patch(
        f"/api/v1/goals/{ids['G3']}",
        json={"name": "Car fund", "target_date": None, "notes": "  Used car  ", "sort_order": 3},
        headers=headers,
    )
    assert renamed.status_code == 200, renamed.text
    body = renamed.json()
    assert body["name"] == "Car fund"
    assert body["target_date"] is None
    assert body["months_left"] is None
    assert body["notes"] == "Used car"
    assert body["sort_order"] == 3

    zero_patch = await client.patch(
        f"/api/v1/goals/{ids['G3']}", json={"target_amount_paise": 0}, headers=headers
    )
    assert zero_patch.status_code == 422

    removed = await client.delete(f"/api/v1/goals/{ids['G6']}", headers=headers)
    assert removed.status_code == 200, removed.text
    assert (await client.get(f"/api/v1/goals/{ids['G6']}")).status_code == 404
    leftover = (
        await session.execute(select(GoalLink).where(GoalLink.goal_id == ids["G6"]))
    ).scalars().all()
    assert leftover == []

    actions = (
        await session.execute(
            select(ActivityEvent.action).where(
                ActivityEvent.household_id == 1,
                ActivityEvent.entity_type == "goal",
            )
        )
    ).scalars().all()
    assert {"goal.created", "goal.updated", "goal.removed"} <= set(actions)


async def test_sold_asset_excluded_from_progress(client, session, monkeypatch):
    _pin_today(monkeypatch)
    headers = await _register(client)
    ids = await _seed(client, headers)

    asset = await session.get(Asset, ids["B"])
    assert asset is not None
    asset.status = "sold"
    await session.commit()

    priya = (await client.get(f"/api/v1/goals/{ids['G8']}")).json()
    assert priya["current_paise"] == 0
    assert priya["breakdown"][0]["asset_count"] == 0
    assert priya["breakdown"][0]["asset_name"] == "Joint stocks"

    listed = (await client.get("/api/v1/goals")).json()
    assert listed["overlapping_asset_ids"] == []
    core = next(item for item in listed["items"] if item["id"] == ids["G6"])
    assert core["current_paise"] == 400_000


async def test_goals_are_household_scoped(client, session, monkeypatch):
    _pin_today(monkeypatch)
    headers = await _register(client)
    ids = await _seed(client, headers)

    other = Household(name="Neighbours")
    session.add(other)
    await session.commit()

    assert (await session.get(Goal, ids["G1"])).household_id == 1
    listed = await goals_service.list_goals(session, other.id)
    assert listed == {"items": [], "overlapping_asset_ids": []}
    summary = await goals_service.goals_summary(session, other.id)
    assert summary["active_goal_count"] == 0
    assert summary["funded_pct"] is None

    with pytest.raises(NotFoundError):
        await goals_service.get_goal(session, other.id, ids["G1"])
    with pytest.raises(NotFoundError):
        await goals_service.delete_goal(session, other.id, ids["G1"])
    still_there = await client.get(f"/api/v1/goals/{ids['G1']}")
    assert still_there.status_code == 200

    links = (
        await session.execute(select(GoalLink).where(GoalLink.household_id == other.id))
    ).scalars().all()
    assert links == []
    events = (
        await session.execute(
            select(ActivityEvent).where(
                ActivityEvent.household_id == other.id, ActivityEvent.entity_type == "goal"
            )
        )
    ).scalars().all()
    assert events == []
