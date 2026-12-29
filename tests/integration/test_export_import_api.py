"""API tests for JSON backup/restore and CSV module exports."""

from __future__ import annotations

import copy
import json

import httpx
import pytest
from httpx import ASGITransport
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from wealthtracker.auth.passwords import hash_password
from wealthtracker.main import app
from wealthtracker.models import Household, MonthlySnapshot, User
from wealthtracker.services.export_import import _CSV_HEADERS, CSV_EXPORT_MODULES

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


async def seed_household(client):
    signup = await register(client)
    headers = csrf(client)
    owner_name = signup["user"]["name"]
    added = await client.post("/api/v1/owners", json={"name": "Sam"}, headers=headers)
    assert added.status_code == 200, added.text

    view = await client.post(
        "/api/v1/views",
        json={"name": "Family", "members": [owner_name, "Sam"]},
        headers=headers,
    )
    assert view.status_code == 200, view.text

    override = await client.put(
        "/api/v1/metal-rates/override",
        json={
            "gold24k_per_gram": "7200.00",
            "gold22k_per_gram": "6600.00",
            "gold18k_per_gram": "5400.00",
            "silver999_per_gram": "95.00",
        },
        headers=headers,
    )
    assert override.status_code == 200, override.text

    async def post(path: str, payload: dict):
        response = await client.post(path, json=payload, headers=headers)
        assert response.status_code == 200, (path, response.text)
        return response.json()

    home = await post(
        "/api/v1/assets",
        {
            "category": "real_estate",
            "name": "Home",
            "invested_paise": 300_000_000,
            "current_value_paise": 500_000_000,
            "acquired_on": "2019-04-01",
            "valuation_on": "2026-01-15",
            "owner_allocations": {owner_name: 100},
            "details": {"area_sqft": 1200},
        },
    )
    await post(
        f"/api/v1/assets/{home['id']}/valuations",
        {"value_paise": 520_000_000, "on": "2026-06-30", "note": "Broker estimate"},
    )
    sold_plot = await post(
        "/api/v1/assets",
        {
            "category": "real_estate",
            "name": "Old Plot",
            "invested_paise": 50_000_000,
            "current_value_paise": 50_000_000,
            "acquired_on": "2018-01-01",
            "owner_allocations": {"Sam": 100},
        },
    )
    disposal = await post(
        f"/api/v1/assets/{sold_plot['id']}/disposals",
        {"proceeds_paise": 70_000_000, "on": "2026-05-01", "expenses_paise": 100_000},
    )
    assert disposal["cost_basis_paise"] == 50_000_000

    gold = await post(
        "/api/v1/assets",
        {
            "category": "gold",
            "name": "Gold Coins",
            "invested_paise": 50_000_000,
            "acquired_on": "2022-06-01",
            "owner_allocations": {"Sam": 100},
            "details": {"grams": 100, "purity": "916"},
        },
    )
    await post(
        f"/api/v1/assets/{gold['id']}/metal-purchases",
        {"grams": "5", "amount_paise": 2_500_000, "on": "2026-03-01", "note": "Monthly buy"},
    )

    business = await post(
        "/api/v1/assets",
        {
            "category": "business",
            "name": "Shop",
            "acquired_on": "2023-04-01",
            "owner_allocations": {owner_name: 60, "Sam": 40},
        },
    )
    await post(
        f"/api/v1/assets/{business['id']}/business-transactions",
        {
            "kind": "investment",
            "owner": owner_name,
            "amount_paise": 60_000_000,
            "on": "2023-04-01",
        },
    )
    await post(
        f"/api/v1/assets/{business['id']}/business-transactions",
        {
            "kind": "profit",
            "owner": "Sam",
            "amount_paise": 10_000_000,
            "reinvested_paise": 4_000_000,
            "on": "2026-03-31",
        },
    )

    stocks = await post(
        "/api/v1/assets",
        {
            "category": "stocks",
            "name": "Index Stocks",
            "invested_paise": 10_000_000,
            "current_value_paise": 12_000_000,
            "acquired_on": "2024-01-10",
            "owner_allocations": {owner_name: 100},
        },
    )
    await post(
        f"/api/v1/assets/{stocks['id']}/investment-transactions",
        {
            "kind": "value_update",
            "amount_paise": 13_000_000,
            "on": "2026-06-30",
            "note": "Half-year statement",
        },
    )

    loan = await post(
        "/api/v1/loans",
        {
            "name": "Personal Loan 1",
            "type": "personal",
            "lender": "Bank A",
            "owner": owner_name,
            "principal_paise": 100_000_00,
            "annual_rate_pct": "10.5",
            "tenure_months": 12,
            "first_due_on": "2026-01-05",
            "opening_paid_instalments": 0,
        },
    )
    schedule = (await client.get(f"/api/v1/loans/{loan['id']}/schedule")).json()
    await post(
        f"/api/v1/loans/{loan['id']}/payments",
        {"amount_paise": schedule[0]["emi_paise"], "on": "2026-01-05", "mode": "UPI"},
    )

    policy = await post(
        "/api/v1/insurance-policies",
        {
            "name": "Term Life Policy",
            "category": "life",
            "owner": owner_name,
            "insurer": "Life Insurer",
            "policy_no": "LP-1001",
            "covered": owner_name,
            "premium_paise": 2_500_000,
            "frequency": "annual",
            "next_due_on": "2027-01-29",
        },
    )
    await post(f"/api/v1/insurance-policies/{policy['id']}/premiums", {"amount_paise": 2_500_000})

    income = await client.put(
        "/api/v1/income/2026-12",
        json={"take_home_paise": 15_000_000, "owner": owner_name},
        headers=headers,
    )
    assert income.status_code == 200, income.text
    snapshot = await post(
        "/api/v1/history/snapshots", {"month": "2026-12", "note": "Year-end review"}
    )
    assert snapshot["source"] == "manual"
    return {
        "owner": owner_name,
        "household_id": signup["user"]["household_id"],
        "home": home,
        "gold": gold,
        "loan": loan,
        "policy": policy,
    }


async def seed_goal(client):
    assets = (await client.get("/api/v1/assets?status=all")).json()
    home = next(asset for asset in assets if asset["name"] == "Home")
    response = await client.post(
        "/api/v1/goals",
        json={
            "name": "Home reserve",
            "target_amount_paise": 600_000_000,
            "owner": "Alex",
            "links": [{"link_type": "asset", "asset_id": home["id"], "allocation_pct": 50}],
        },
        headers=csrf(client),
    )
    assert response.status_code == 200, response.text
    return response.json()


async def export_backup(client) -> dict:
    response = await client.get("/api/v1/export")
    assert response.status_code == 200, response.text
    assert "attachment;" in response.headers["content-disposition"]
    assert ".json" in response.headers["content-disposition"]
    return response.json()


def normalized_backup(payload: dict) -> dict:
    data = copy.deepcopy(payload)
    data.pop("exported_at", None)
    data.pop("activity", None)
    return data


async def test_export_json_and_csv(client, session):
    seed = await seed_household(client)
    await seed_goal(client)
    backup = await export_backup(client)

    assert backup["format"] == "wealthtracker.export"
    assert backup["version"] == 1
    assert backup["household"]["name"] == "Demo Household"
    assert {owner["name"] for owner in backup["owners"]} == {"Alex", "Sam"}
    assert backup["custom_views"][0]["members"] == ["Alex", "Sam"]
    assert len(backup["assets"]) == 5
    names = {asset["name"]: asset for asset in backup["assets"]}
    assert names["Home"]["valuations"][0]["value_paise"] == 520_000_000
    assert names["Old Plot"]["status"] == "sold"
    assert names["Old Plot"]["disposals"][0]["proceeds_paise"] == 70_000_000
    assert names["Old Plot"]["disposals"][0]["cost_basis_paise"] == 50_000_000
    assert len(names["Gold Coins"]["details"]["metal_purchases"]) == 2
    assert len(names["Shop"]["business_transactions"]) == 2
    assert [
        txn["kind"] for txn in names["Index Stocks"]["investment_transactions"]
    ] == ["investment", "value_update", "value_update"]
    assert backup["loans"][0]["name"] == "Personal Loan 1"
    assert len(backup["loans"][0]["schedule"]) == 12
    assert len(backup["loans"][0]["payments"]) == 1
    assert backup["insurance_policies"][0]["premiums"][0]["amount_paise"] == 2_500_000
    assert backup["income"][0]["take_home_paise"] == 15_000_000
    assert backup["snapshots"][0]["month"] == "2026-12"
    assert backup["goals"][0]["name"] == "Home reserve"
    assert backup["goals"][0]["links"] == [
        {"link_type": "asset", "asset_index": 0, "category": None, "allocation_pct": 50}
    ]
    assert backup["credit_cards"] == []
    assert backup["credit_card_bills"] == []
    assert "metal_rate" not in backup
    assert backup["activity"]
    assert set(backup) == {
        "format",
        "version",
        "exported_at",
        "household",
        "owners",
        "custom_views",
        "assets",
        "loans",
        "insurance_policies",
        "income",
        "snapshots",
        "goals",
        "expense_categories",
        "expenses",
        "credit_cards",
        "credit_card_bills",
        "activity",
    }
    assert set(backup["household"]) == {
        "name",
        "timezone",
        "financial_year_start_month",
    }
    assert all(set(owner) == {"name", "active"} for owner in backup["owners"])
    serialized = str(backup).lower()
    assert "alex@example.com" not in serialized
    for secret_word in ("password_hash", "wt_session", "wt_csrf", "agent_tokens"):
        assert secret_word not in serialized

    assert CSV_EXPORT_MODULES == (
        "assets",
        "valuations",
        "loans",
        "loan_payments",
        "insurance",
        "premiums",
        "income",
        "expenses",
        "credit_cards",
        "credit_card_bills",
        "business_transactions",
        "investment_transactions",
        "snapshots",
        "owners",
        "custom_views",
        "goals",
    )
    for module in CSV_EXPORT_MODULES:
        csv_response = await client.get(f"/api/v1/export/{module}.csv")
        assert csv_response.status_code == 200, (module, csv_response.text)
        assert "text/csv" in csv_response.headers["content-type"]
        assert f'filename="wealth-tracker-{module}.csv"' in csv_response.headers[
            "content-disposition"
        ]
        lines = csv_response.text.splitlines()
        assert lines[0] == ",".join(_CSV_HEADERS[module])
    assets_csv = (await client.get("/api/v1/export/assets.csv")).text
    assert "Home" in assets_csv and "Old Plot" in assets_csv
    assert "invested_paise" in assets_csv.splitlines()[0]
    loans_csv = (await client.get("/api/v1/export/loans.csv")).text
    assert "Personal Loan 1" in loans_csv and "Bank A" in loans_csv
    payments_csv = (await client.get("/api/v1/export/loan_payments.csv")).text
    assert "UPI" in payments_csv and "Personal Loan 1" in payments_csv
    insurance_csv = (await client.get("/api/v1/export/insurance.csv")).text
    assert "Term Life Policy" in insurance_csv and "Life Insurer" in insurance_csv
    premiums_csv = (await client.get("/api/v1/export/premiums.csv")).text
    assert "Term Life Policy" in premiums_csv
    snapshots_csv = (await client.get("/api/v1/export/snapshots.csv")).text
    assert "Year-end review" in snapshots_csv
    unknown = await client.get("/api/v1/export/not-a-module.csv")
    assert unknown.status_code == 404

    # Negative snapshot net worth stays a numeric CSV cell; text formulas are neutralized,
    # including when preceded by whitespace.
    session.add(
        MonthlySnapshot(
            household_id=seed["household_id"],
            month="2026-01",
            source="manual",
            assets_paise=100,
            liabilities_paise=500_100,
            net_worth_paise=-500_000,
            invested_paise=100,
            note="Negative month",
        )
    )
    await session.commit()
    snapshots_csv = (await client.get("/api/v1/export/snapshots.csv")).text
    assert "-500000" in snapshots_csv and "'-500000" not in snapshots_csv

    headers = csrf(client)
    created = await client.post(
        "/api/v1/assets",
        json={"category": "other", "name": " =SUM(A1:A2)", "current_value_paise": 1000},
        headers=headers,
    )
    assert created.status_code == 200, created.text
    csv_text = (await client.get("/api/v1/export/assets.csv")).text
    assert "' =SUM(A1:A2)" in csv_text


async def test_replace_import_round_trip_and_merge(client):
    await seed_household(client)
    await seed_goal(client)
    original = await export_backup(client)
    headers = csrf(client)

    # Replace requires explicit confirmation.
    missing_confirm = await client.post(
        "/api/v1/import?mode=replace", json=original, headers=headers
    )
    assert missing_confirm.status_code == 400
    assert "confirm=replace" in missing_confirm.json()["detail"]

    # CSRF is enforced on import.
    async with httpx.AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as fresh:
        fresh.cookies.set("wt_session", client.cookies.get("wt_session") or "")
        no_csrf = await fresh.post("/api/v1/import", json=original)
        assert no_csrf.status_code == 403

    replaced = await client.post(
        "/api/v1/import?mode=replace&confirm=replace", json=original, headers=headers
    )
    assert replaced.status_code == 200, replaced.text
    result = replaced.json()
    assert result["mode"] == "replace"
    assert result["household_updated"] is True
    assert result["imported"]["assets"] == 5
    assert result["imported"]["owners"] == 2
    assert result["imported"]["loans"] == 1
    assert result["imported"]["loan_payments"] == 1
    assert result["imported"]["insurance_policies"] == 1
    assert result["imported"]["premium_payments"] == 1
    assert result["imported"]["income_records"] == 1
    assert result["imported"]["snapshots"] == 1
    assert result["imported"]["goals"] == 1
    assert result["imported"]["goal_links"] == 1
    assert "metal_rates" not in result["imported"]
    assert result["imported"]["activity_events"] == len(original["activity"])
    assert result["message"].startswith("Replace import complete: ")
    assert "5 assets" in result["message"]
    assert "0 credit cards, 0 credit card bills, 0 bill splits" in result["message"]
    assert "1 goals, 1 goal links" in result["message"]
    assert "2 owners" in result["message"]

    after_replace = await export_backup(client)
    assert normalized_backup(after_replace) == normalized_backup(original)
    activity = (await client.get("/api/v1/activity?limit=100")).json()
    assert any(item["action"] == "import.completed" for item in activity)

    # Merge is additive for assets/loans/policies, reuses owners, skips existing views, adds
    # new views, upserts income, and updates unlocked snapshot rows in place.
    before_merge = await export_backup(client)
    merge_payload = copy.deepcopy(original)
    merge_payload["custom_views"].append({"name": "New View", "members": ["Alex"]})
    merge_payload["income"][0]["take_home_paise"] += 500_000
    merge_payload["snapshots"][0]["note"] = "Updated by merge"
    merged = await client.post(
        "/api/v1/import?mode=merge", json=merge_payload, headers=headers
    )
    assert merged.status_code == 200, merged.text
    merge_result = merged.json()
    assert merge_result["mode"] == "merge"
    assert merge_result["household_updated"] is False
    assert merge_result["imported"]["assets"] == 5
    assert merge_result["imported"]["custom_views"] == 1
    assert merge_result["imported"]["income_records"] == 1
    assert merge_result["imported"]["snapshots"] == 1
    assert merge_result["skipped"]["custom_views"] == 1
    assert merge_result["skipped"]["owners"] == 2
    assert merge_result["message"].startswith("Merge import complete: ")
    assert "5 assets" in merge_result["message"]
    assert "0 credit cards, 0 credit card bills, 0 bill splits" in merge_result["message"]
    assert "1 custom views" in merge_result["message"]
    assert "1 goals, 1 goal links" in merge_result["message"]

    owners = (await client.get("/api/v1/owners")).json()
    assert len(owners) == len(before_merge["owners"])  # no duplicate owners
    views = (await client.get("/api/v1/views")).json()
    assert len(views) == len(before_merge["custom_views"]) + 1
    assert {view["name"] for view in views} == {"Family", "New View"}
    assets = (await client.get("/api/v1/assets?status=all")).json()
    assert len(assets) == len(before_merge["assets"]) * 2
    loans = (await client.get("/api/v1/loans?status=all")).json()
    assert len(loans) == len(before_merge["loans"]) * 2
    policies = (await client.get("/api/v1/insurance-policies?status=all")).json()
    assert len(policies) == len(before_merge["insurance_policies"]) * 2
    income = (await client.get("/api/v1/income")).json()
    assert len(income) == len(before_merge["income"])
    assert income[0]["take_home_paise"] == original["income"][0]["take_home_paise"] + 500_000
    snapshots = (await client.get("/api/v1/history")).json()
    assert len(snapshots) == len(before_merge["snapshots"])
    assert snapshots[0]["note"] == "Updated by merge"


async def test_import_validation_is_atomic(client):
    await seed_household(client)
    headers = csrf(client)
    backup = await export_backup(client)
    assets_before = (await client.get("/api/v1/assets?status=all")).json()

    bad_format = copy.deepcopy(backup)
    bad_format["format"] = "other.export"
    response = await client.post("/api/v1/import", json=bad_format, headers=headers)
    assert response.status_code == 400
    assert "unsupported export format" in response.json()["detail"]

    bad_version = copy.deepcopy(backup)
    bad_version["version"] = 99
    response = await client.post("/api/v1/import", json=bad_version, headers=headers)
    assert response.status_code == 400
    assert "unsupported export version" in response.json()["detail"]

    bad_nested = copy.deepcopy(backup)
    home = next(asset for asset in bad_nested["assets"] if asset["name"] == "Home")
    home["business_transactions"] = [
        {"kind": "investment", "on": "2026-01-01", "amount_paise": 100}
    ]
    response = await client.post("/api/v1/import", json=bad_nested, headers=headers)
    assert response.status_code == 400
    assert "business_transactions" in response.json()["detail"]

    missing_format = copy.deepcopy(backup)
    del missing_format["format"]
    response = await client.post("/api/v1/import", json=missing_format, headers=headers)
    assert response.status_code == 422
    missing_version = copy.deepcopy(backup)
    del missing_version["version"]
    response = await client.post("/api/v1/import", json=missing_version, headers=headers)
    assert response.status_code == 422

    negative_asset = copy.deepcopy(backup)
    negative_asset["assets"][0]["invested_paise"] = -1
    response = await client.post("/api/v1/import", json=negative_asset, headers=headers)
    assert response.status_code == 400
    assert "cannot be negative" in response.json()["detail"]

    bad_timezone = copy.deepcopy(backup)
    bad_timezone["household"]["timezone"] = "Not/A_Real_Zone"
    response = await client.post(
        "/api/v1/import?mode=replace&confirm=replace", json=bad_timezone, headers=headers
    )
    assert response.status_code == 400
    assert "timezone" in response.json()["detail"]

    valuation_on_stock = copy.deepcopy(backup)
    stock = next(
        asset for asset in valuation_on_stock["assets"] if asset["category"] == "stocks"
    )
    stock["valuations"] = [
        {"on": "2026-01-01", "value_paise": 100, "source": "manual", "note": None}
    ]
    response = await client.post("/api/v1/import", json=valuation_on_stock, headers=headers)
    assert response.status_code == 400
    assert "valuations" in response.json()["detail"]

    duplicate_snapshot = copy.deepcopy(backup)
    duplicate_snapshot["snapshots"].append(copy.deepcopy(duplicate_snapshot["snapshots"][0]))
    response = await client.post(
        "/api/v1/import?mode=replace&confirm=replace", json=duplicate_snapshot, headers=headers
    )
    assert response.status_code == 400
    assert "duplicate snapshot month" in response.json()["detail"]

    duplicate_owner = copy.deepcopy(backup)
    duplicate_owner["owners"].append(copy.deepcopy(duplicate_owner["owners"][0]))
    response = await client.post(
        "/api/v1/import?mode=replace&confirm=replace", json=duplicate_owner, headers=headers
    )
    assert response.status_code == 400
    assert "duplicate owner name" in response.json()["detail"]

    too_many_allocations = copy.deepcopy(backup)
    too_many_allocations["assets"][0]["owner_allocations"] = {
        f"Owner {index}": 0 for index in range(101)
    }
    response = await client.post("/api/v1/import", json=too_many_allocations, headers=headers)
    assert response.status_code == 400
    assert "owner_allocations" in response.json()["detail"]

    too_many_owners = copy.deepcopy(backup)
    too_many_owners["custom_views"] = [
        {
            "name": f"View {view_index}",
            "members": [f"Person {view_index}-{i}" for i in range(100)],
        }
        for view_index in range(11)
    ]
    response = await client.post("/api/v1/import", json=too_many_owners, headers=headers)
    assert response.status_code == 400
    assert "referenced family members" in response.json()["detail"]

    nan_allocations = copy.deepcopy(backup)
    nan_allocations["assets"][0]["owner_allocations"] = {"Alex": float("nan")}
    response = await client.post(
        "/api/v1/import",
        content=json.dumps(nan_allocations),
        headers={**headers, "Content-Type": "application/json"},
    )
    assert response.status_code == 400
    assert "finite" in response.json()["detail"]

    # Replace validation failures must not have deleted or modified existing data.
    assets_after = (await client.get("/api/v1/assets?status=all")).json()
    assert len(assets_after) == len(assets_before)
    assert {asset["name"] for asset in assets_after} == {asset["name"] for asset in assets_before}


async def test_merge_skips_locked_snapshots_and_autocreates_owners(client, session):
    await seed_household(client)
    headers = csrf(client)
    backup = await export_backup(client)

    snapshot = await session.scalar(select(MonthlySnapshot))
    assert snapshot is not None
    snapshot.locked = True
    await session.commit()

    modified = copy.deepcopy(backup)
    modified["snapshots"][0]["assets_paise"] = 123
    modified["snapshots"][0]["note"] = "Should not overwrite a locked snapshot"
    # Reference an owner not in the owners table; import should create it.
    modified["assets"][0]["owner_allocations"]["New Member"] = 0
    modified["custom_views"][0]["members"].append("New Member")
    response = await client.post("/api/v1/import?mode=merge", json=modified, headers=headers)
    assert response.status_code == 200, response.text
    result = response.json()
    assert result["skipped"]["snapshots_locked"] == 1
    assert result["skipped"]["custom_views"] == 1
    assert result["imported"]["owners"] == 1

    snapshots = (await client.get("/api/v1/history")).json()
    current = next(item for item in snapshots if item["month"] == backup["snapshots"][0]["month"])
    assert current["locked"] is True
    assert current["note"] == backup["snapshots"][0]["note"]
    owners = (await client.get("/api/v1/owners")).json()
    assert "New Member" in {owner["name"] for owner in owners}


async def test_export_import_are_household_scoped(client, session):
    await seed_household(client)
    original = await export_backup(client)
    original_headers = csrf(client)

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

    await client.post("/api/v1/auth/logout", headers=original_headers)
    login = await client.post(
        "/api/v1/auth/login", json={"email": "other@example.com", "password": PASSWORD}
    )
    assert login.status_code == 200

    other_backup = await export_backup(client)
    assert other_backup["household"]["name"] == "Other household"
    assert other_backup["assets"] == []
    assert other_backup["loans"] == []

    other_headers = csrf(client)
    imported = await client.post(
        "/api/v1/import?mode=replace&confirm=replace",
        json=original,
        headers=other_headers,
    )
    assert imported.status_code == 200, imported.text
    other_assets = (await client.get("/api/v1/assets?status=all")).json()
    assert len(other_assets) == len(original["assets"])
    latest_rate = (await client.get("/api/v1/metal-rates/latest")).json()
    assert latest_rate["gold22k_per_gram"] == 6600.0

    # Original household data was untouched.
    await client.post("/api/v1/auth/logout", headers=other_headers)
    login = await client.post(
        "/api/v1/auth/login", json={"email": "alex@example.com", "password": PASSWORD}
    )
    assert login.status_code == 200
    original_after = await client.get("/api/v1/assets?status=all")
    assert len(original_after.json()) == len(original["assets"])


def test_import_schema_requires_metadata_and_forbids_extra_fields():
    from pydantic import ValidationError

    from wealthtracker.schemas import ExportPayload

    household = {
        "name": "Demo",
        "timezone": "Asia/Kolkata",
        "financial_year_start_month": 4,
    }
    with pytest.raises(ValidationError):
        ExportPayload(household=household)  # missing format/version
    with pytest.raises(ValidationError):
        ExportPayload(
            format="wealthtracker.export",
            version=1,
            household=household,
            unexpected_field=True,
        )


async def test_export_handles_legacy_negative_values_and_import_rejects_them(client):
    await seed_household(client)
    headers = csrf(client)
    created = await client.post(
        "/api/v1/assets",
        json={
            "category": "other",
            "name": "Legacy Negative",
            "invested_paise": -100,
            "current_value_paise": -50,
        },
        headers=headers,
    )
    assert created.status_code == 200, created.text

    export = await client.get("/api/v1/export")
    assert export.status_code == 200, export.text
    backup = export.json()
    legacy = next(asset for asset in backup["assets"] if asset["name"] == "Legacy Negative")
    assert legacy["invested_paise"] == -100
    assert legacy["current_value_paise"] == -50

    before = (await client.get("/api/v1/assets?status=all")).json()
    response = await client.post("/api/v1/import", json=backup, headers=headers)
    assert response.status_code == 400
    assert "cannot be negative" in response.json()["detail"]
    after = (await client.get("/api/v1/assets?status=all")).json()
    assert len(after) == len(before)


async def test_gold_loan_round_trip(client):
    await register(client)
    headers = csrf(client)
    created = await client.post(
        "/api/v1/loans",
        json={
            "name": "Gold Loan 1",
            "type": "gold",
            "lender": "Gold Lender",
            "owner": "Alex",
            "principal_paise": 5_000_000,
            "annual_rate_pct": "9.5",
            "start_on": "2026-09-01",
            "maturity_on": "2027-08-01",
            "collateral": {"loan_id": "GL-1", "gross_weight_g": 25.5},
        },
        headers=headers,
    )
    assert created.status_code == 200, created.text
    loan_id = created.json()["id"]
    payment = await client.post(
        f"/api/v1/loans/{loan_id}/payments",
        json={"amount_paise": 1_000_000, "on": "2026-10-01", "note": "Part payment"},
        headers=headers,
    )
    assert payment.status_code == 200, payment.text
    original_loan = (await client.get(f"/api/v1/loans/{loan_id}")).json()
    original_payments = (await client.get(f"/api/v1/loans/{loan_id}/payments")).json()
    backup = await export_backup(client)

    replaced = await client.post(
        "/api/v1/import?mode=replace&confirm=replace", json=backup, headers=headers
    )
    assert replaced.status_code == 200, replaced.text
    loans = (await client.get("/api/v1/loans?status=all")).json()
    assert len(loans) == 1
    restored = loans[0]
    for key in (
        "type",
        "name",
        "lender",
        "owner",
        "principal_paise",
        "tenure_months",
        "emi_paise",
        "start_on",
        "maturity_on",
        "outstanding_principal_paise",
        "remaining_total_paise",
        "collateral",
    ):
        assert restored[key] == original_loan[key], key
    assert restored["type"] == "gold" and restored["tenure_months"] == 0
    assert restored["remaining_total_paise"] == original_loan["remaining_total_paise"]
    restored_payments = (await client.get(f"/api/v1/loans/{restored['id']}/payments")).json()
    assert len(restored_payments) == 1
    for key in (
        "on",
        "amount_paise",
        "principal_paise",
        "interest_paise",
        "fees_paise",
        "mode",
        "note",
        "is_prepayment",
    ):
        assert restored_payments[0][key] == original_payments[0][key], key
    assert (await client.get(f"/api/v1/loans/{restored['id']}/schedule")).json() == []


async def test_import_export_require_authentication():
    async with httpx.AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as anonymous:
        assert (await anonymous.get("/api/v1/export")).status_code == 401
        assert (await anonymous.get("/api/v1/export/assets.csv")).status_code == 401
        response = await anonymous.post(
            "/api/v1/import",
            json={
                "format": "wealthtracker.export",
                "version": 1,
                "household": {"name": "X"},
            },
        )
        assert response.status_code == 401


async def test_import_body_limit_middleware():
    from wealthtracker.security import ImportBodyLimitMiddleware

    async def inner(scope, receive, send):
        while True:
            message = await receive()
            if not message.get("more_body"):
                break
        await send({"type": "http.response.start", "status": 200, "headers": []})
        await send({"type": "http.response.body", "body": b"ok"})

    def scope(content_length: int | None):
        headers = [] if content_length is None else [
            (b"content-type", b"application/json"),
            (b"content-length", str(content_length).encode()),
        ]
        return {
            "type": "http",
            "method": "POST",
            "path": "/api/v1/import",
            "headers": headers,
        }

    async def run(scope_value, chunks):
        messages = iter(
            [{"type": "http.request", "body": chunk, "more_body": index < len(chunks) - 1}
             for index, chunk in enumerate(chunks)]
        )
        sent = []

        async def receive():
            return next(messages)

        async def send(message):
            sent.append(message)

        middleware = ImportBodyLimitMiddleware(inner, max_bytes=10)
        await middleware(scope_value, receive, send)
        return sent

    declared = await run(scope(11), [b"x" * 11])
    assert declared[0]["status"] == 413
    chunked = await run(scope(None), [b"123456", b"78901"])
    assert chunked[0]["status"] == 413
    allowed = await run(scope(10), [b"1234567890"])
    assert allowed[0]["status"] == 200

async def test_chunked_oversized_import_body_returns_413():
    async def chunks():
        for _ in range(11):
            yield b"x" * (1024 * 1024)

    async with httpx.AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as anonymous:
        response = await anonymous.post(
            "/api/v1/import",
            content=chunks(),
            headers={"Content-Type": "application/json"},
        )
    assert response.status_code == 413
    assert response.json()["detail"] == "Request body too large"


async def test_json_import_commit_failure_returns_generic_unconfirmed_error(
    client, monkeypatch
):
    await seed_household(client)
    headers = csrf(client)
    backup = await export_backup(client)
    before = await export_backup(client)

    original_commit = AsyncSession.commit
    state = {"failed": False}

    async def failing_commit(self):
        if not state["failed"]:
            state["failed"] = True
            raise RuntimeError("simulated JSON import commit failure")
        return await original_commit(self)

    monkeypatch.setattr(AsyncSession, "commit", failing_commit)
    try:
        response = await client.post(
            "/api/v1/import?mode=replace&confirm=replace", json=backup, headers=headers
        )
    finally:
        monkeypatch.setattr(AsyncSession, "commit", original_commit)
    assert state["failed"]
    assert response.status_code == 400, response.text
    detail = response.json()["detail"]
    assert detail == "Import completion could not be confirmed; verify data before retrying"
    for forbidden in ("full backup", "newly copied", "reconciliation", "files"):
        assert forbidden not in detail.lower()

    # The failed transaction was rolled back; existing household data is unchanged.
    after = await export_backup(client)
    assert normalized_backup(after) == normalized_backup(before)
