"""CSV export/import coverage for goals and remaining ledger/history modules."""

from __future__ import annotations

import csv
import io
import json

from httpx import AsyncClient
from sqlalchemy import select

from wealthtracker.auth.passwords import hash_password
from wealthtracker.models import (
    ActivityEvent,
    BusinessTransaction,
    GoalLink,
    Household,
    InvestmentTransaction,
    Owner,
    User,
)
from wealthtracker.services.csv_import import (
    CSV_IMPORT_HEADERS,
    CSV_IMPORT_MODULES,
    _goal_error_column,
)
from wealthtracker.services.export_import import _CSV_HEADERS, CSV_EXPORT_MODULES

PASSWORD = "RemainingCsv#2026"


async def _register(
    client: AsyncClient, *, email: str = "remaining-csv@example.com", name: str = "Asha"
) -> dict[str, str]:
    response = await client.post(
        "/api/v1/auth/register",
        json={
            "household_name": "Remaining CSV",
            "name": name,
            "email": email,
            "password": PASSWORD,
        },
    )
    assert response.status_code == 200, response.text
    csrf = client.cookies.get("wt_csrf")
    assert csrf
    return {"X-CSRF-Token": csrf}


def _csv(module: str, rows: list[dict[str, str]]) -> bytes:
    headers = CSV_IMPORT_HEADERS[module]
    output = io.StringIO(newline="")
    writer = csv.writer(output, lineterminator="\n")
    writer.writerow(headers)
    for row in rows:
        writer.writerow([row.get(header, "") for header in headers])
    return output.getvalue().encode("utf-8")


async def _import(
    client: AsyncClient,
    headers: dict[str, str],
    module: str,
    body: bytes,
    *,
    dry_run: bool,
):
    return await client.post(
        f"/api/v1/import/{module}.csv?dry_run={'true' if dry_run else 'false'}",
        content=body,
        headers={**headers, "Content-Type": "text/csv; charset=utf-8"},
    )


async def _post(
    client: AsyncClient, headers: dict[str, str], path: str, payload: dict
) -> dict:
    response = await client.post(path, json=payload, headers=headers)
    assert response.status_code == 200, (path, response.text)
    return response.json()


async def _create_other_household(
    session, email: str, owner_name: str = "Ravi"
) -> None:
    other = Household(name="Other Household")
    session.add(other)
    await session.flush()
    session.add(
        User(
            household_id=other.id,
            email=email,
            name=owner_name,
            password_hash=hash_password(PASSWORD),
            role="owner",
        )
    )
    await session.commit()


async def _completion_count(session) -> int:
    return len(
        (
            await session.execute(
                select(ActivityEvent).where(ActivityEvent.action == "import.completed")
            )
        )
        .scalars()
        .all()
    )


async def test_module_lists_and_templates_cover_all_modules(client: AsyncClient) -> None:
    await _register(client)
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
    assert CSV_IMPORT_MODULES == (
        "assets",
        "valuations",
        "loans",
        "loan_payments",
        "insurance",
        "premiums",
        "income",
        "owners",
        "expenses",
        "credit_cards",
        "credit_card_bills",
        "goals",
        "business_transactions",
        "investment_transactions",
        "snapshots",
        "custom_views",
    )
    assert CSV_IMPORT_HEADERS["goals"] == [
        "name",
        "target_amount_paise",
        "target_date",
        "owner",
        "status",
        "notes",
        "sort_order",
        "links",
    ]
    assert CSV_IMPORT_HEADERS["business_transactions"] == [
        "asset_name",
        "kind",
        "owner",
        "on",
        "amount_paise",
        "reinvested_paise",
        "note",
    ]
    assert CSV_IMPORT_HEADERS["investment_transactions"] == [
        "asset_name",
        "kind",
        "on",
        "amount_paise",
        "units",
        "nav_paise",
        "note",
    ]
    assert CSV_IMPORT_HEADERS["snapshots"] == [
        "month",
        "source",
        "assets_paise",
        "liabilities_paise",
        "net_worth_paise",
        "invested_paise",
        "note",
        "locked",
    ]
    assert CSV_IMPORT_HEADERS["custom_views"] == ["name", "members"]
    assert _CSV_HEADERS["goals"] == [
        "id",
        "name",
        "target_amount_paise",
        "target_date",
        "owner",
        "status",
        "notes",
        "sort_order",
        "links",
    ]
    for module in CSV_IMPORT_MODULES:
        response = await client.get(f"/api/v1/import/{module}/template.csv")
        assert response.status_code == 200, (module, response.text)
        assert response.text == (
            ",".join(f'"{header}"' for header in CSV_IMPORT_HEADERS[module]) + "\n"
        )
    for module in CSV_EXPORT_MODULES:
        response = await client.get(f"/api/v1/export/{module}.csv")
        assert response.status_code == 200, (module, response.text)
        lines = response.text.splitlines()
        assert lines[0] == ",".join(_CSV_HEADERS[module])


async def test_goals_csv_export_preview_commit_upsert_and_atomicity(
    client: AsyncClient, session
) -> None:
    headers = await _register(client)
    bank = await _post(
        client,
        headers,
        "/api/v1/assets",
        {
            "category": "bank",
            "name": "Main Bank",
            "invested_paise": 100_000,
            "current_value_paise": 100_000,
            "owner_allocations": {"Asha": 100},
        },
    )
    house = await _post(
        client,
        headers,
        "/api/v1/assets",
        {
            "category": "real_estate",
            "name": "Family Flat",
            "invested_paise": 500_000,
            "current_value_paise": 800_000,
            "owner_allocations": {"Asha": 100},
        },
    )
    existing = await _post(
        client,
        headers,
        "/api/v1/goals",
        {
            "name": "Home reserve",
            "target_amount_paise": 600_000,
            "owner": "Asha",
            "links": [
                {"link_type": "asset", "asset_id": house["id"], "allocation_pct": 100}
            ],
        },
    )

    # Export includes portable link references.
    exported = await client.get("/api/v1/export/goals.csv")
    assert exported.status_code == 200, exported.text
    export_rows = list(csv.DictReader(io.StringIO(exported.text)))
    assert len(export_rows) == 1
    assert export_rows[0]["name"] == "Home reserve"
    exported_links = json.loads(export_rows[0]["links"])
    assert exported_links == [
        {
            "link_type": "asset",
            "asset_id": house["id"],
            "asset_name": "Family Flat",
            "category": None,
            "allocation_pct": 100,
        }
    ]

    # link_type may be omitted and inferred from asset_* / category targets.
    new_links = [
        {"asset_name": "family flat", "allocation_pct": 40},
        {"category": "bank", "allocation_pct": 100},
    ]
    body = _csv(
        "goals",
        [
            {
                "name": "Retirement",
                "target_amount_paise": "1000000",
                "target_date": "2030-12-31",
                "owner": "Asha",
                "status": "paused",
                "notes": "Long term",
                "sort_order": "2",
                "links": json.dumps(new_links),
            },
            {
                "name": "home reserve",  # case-insensitive update, links fully replaced
                "target_amount_paise": "700000",
                "owner": "Asha",
                "status": "active",
                "sort_order": "1",
                "links": json.dumps(
                    [
                        {
                            "link_type": "asset",
                            "asset_id": house["id"],
                            "asset_name": "Family Flat",
                            "allocation_pct": 100,
                        }
                    ]
                ),
            },
            {
                "name": "Bank goal",
                "target_amount_paise": "50000",
                "links": json.dumps(
                    [
                        {"link_type": "category", "category": "bank", "allocation_pct": 100},
                        {"link_type": "asset", "asset_id": bank["id"], "allocation_pct": 10},
                    ]
                ),
            },
        ],
    )
    preview = await _import(client, headers, "goals", body, dry_run=True)
    assert preview.status_code == 200, preview.text
    payload = preview.json()
    assert payload["valid"] is True, payload
    assert payload["counts"] == {"goals": 3}
    assert len(payload["warnings"]) == 1
    assert "existing goal" in payload["warnings"][0]["message"]
    preview_goals = (await client.get("/api/v1/goals")).json()["items"]
    assert len(preview_goals) == 1
    assert preview_goals[0]["name"] == "Home reserve"
    assert preview_goals[0]["target_amount_paise"] == 600_000
    assert await _completion_count(session) == 0

    commit = await _import(client, headers, "goals", body, dry_run=False)
    assert commit.status_code == 200, commit.text
    assert commit.json()["counts"] == {"goals": 3}
    items = (await client.get("/api/v1/goals")).json()["items"]
    goals = {goal["name"]: goal for goal in items}
    assert set(goals) == {"home reserve", "Retirement", "Bank goal"}
    updated = next(goal for goal in items if goal["id"] == existing["id"])
    assert updated["name"] == "home reserve"
    assert updated["target_amount_paise"] == 700_000
    assert goals["Retirement"]["status"] == "paused"
    assert goals["Retirement"]["target_date"] == "2030-12-31"
    assert goals["Retirement"]["sort_order"] == 2
    assert goals["Retirement"]["current_paise"] == 320_000 + 100_000
    # Direct asset link overrides the category link on the same goal (no double-counting).
    assert goals["Bank goal"]["current_paise"] == 10_000
    retirement_links = goals["Retirement"]["links"]
    assert {(link["link_type"], link["category"], link["allocation_pct"]) for link in retirement_links} == {
        ("asset", None, 40),
        ("category", "bank", 100),
    }
    stored_links = (
        await session.execute(select(GoalLink).where(GoalLink.goal_id == existing["id"]))
    ).scalars().all()
    assert len(stored_links) == 1
    assert stored_links[0].allocation_pct == 100
    assert await _completion_count(session) == 1

    # Preview/commit row errors are atomic and report columns.
    bad_body = _csv(
        "goals",
        [
            {"name": "Valid new goal", "target_amount_paise": "100000"},
            {"name": "Bad target", "target_amount_paise": "0"},
            {"name": "Bad status", "target_amount_paise": "10", "status": "open"},
            {"name": "Unknown owner", "target_amount_paise": "10", "owner": "Nobody"},
            {"name": "Bad date", "target_amount_paise": "10", "target_date": "2026-13-01"},
            {
                "name": "Bad links",
                "target_amount_paise": "10",
                "links": json.dumps(
                    [{"link_type": "asset", "asset_name": "Missing", "allocation_pct": 100}]
                ),
            },
            {
                "name": "Portable name wins",
                "target_amount_paise": "10",
                "links": json.dumps(
                    [
                        {
                            "link_type": "asset",
                            "asset_id": 999999,
                            "asset_name": "Main Bank",
                            "allocation_pct": 10,
                        }
                    ]
                ),
            },
            {
                "name": "Duplicate link",
                "target_amount_paise": "10",
                "links": json.dumps(
                    [
                        {"link_type": "asset", "asset_name": "Main Bank", "allocation_pct": 10},
                        {"link_type": "asset", "asset_name": "main bank", "allocation_pct": 20},
                    ]
                ),
            },
            {
                "name": "Overlap",
                "target_amount_paise": "10",
                "links": json.dumps(
                    [
                        {"link_type": "asset", "asset_name": "Family Flat", "allocation_pct": 1}
                    ]
                ),
            },
            {"name": "Duplicate row", "target_amount_paise": "10"},
            {"name": "duplicate ROW", "target_amount_paise": "10"},
        ],
    )
    bad_preview = await _import(client, headers, "goals", bad_body, dry_run=True)
    assert bad_preview.status_code == 200, bad_preview.text
    bad_payload = bad_preview.json()
    assert bad_payload["valid"] is False
    errors_by_row: dict[int, list[dict]] = {}
    for issue in bad_payload["errors"]:
        errors_by_row.setdefault(issue["row"], []).append(issue)
    # Row 2 (valid new goal) has no error; row 3 target; row 4 status; row 5 owner;
    # row 6 target_date; row 7 links; row 8 links; row 9 links; row 10 links (overlap);
    # row 12 duplicate in-file goal.
    assert 2 not in errors_by_row
    assert {e["column"] for e in errors_by_row[3]} == {"target_amount_paise"}
    assert {e["column"] for e in errors_by_row[4]} == {"status"}
    assert {e["column"] for e in errors_by_row[5]} == {"owner"}
    assert {e["column"] for e in errors_by_row[6]} == {"target_date"}
    assert {e["column"] for e in errors_by_row[7]} == {"links"}
    assert 8 not in errors_by_row  # asset_name is authoritative; stale asset_id is ignored
    assert {e["column"] for e in errors_by_row[9]} == {"links"}
    assert {e["column"] for e in errors_by_row[10]} == {"links"}
    assert {e["column"] for e in errors_by_row[12]} == {"name"}

    commit_bad = await _import(client, headers, "goals", bad_body, dry_run=False)
    assert commit_bad.status_code == 400
    after_bad = {goal["name"] for goal in (await client.get("/api/v1/goals")).json()["items"]}
    assert "Valid new goal" not in after_bad
    assert await _completion_count(session) == 1


async def test_goals_csv_cross_household_and_link_validation(
    client: AsyncClient, session
) -> None:
    headers = await _register(client)
    await _create_other_household(session, "other-remaining-csv@example.com")
    await client.post("/api/v1/auth/logout", headers=headers)
    other_login = await client.post(
        "/api/v1/auth/login",
        json={"email": "other-remaining-csv@example.com", "password": PASSWORD},
    )
    assert other_login.status_code == 200, other_login.text
    other_headers = {"X-CSRF-Token": client.cookies.get("wt_csrf") or ""}
    await _post(client, other_headers, "/api/v1/owners", {"name": "Local Owner"})
    foreign_asset = await _post(
        client,
        other_headers,
        "/api/v1/assets",
        {
            "category": "bank",
            "name": "Foreign Bank",
            "invested_paise": 100,
            "current_value_paise": 100,
        },
    )
    await client.post("/api/v1/auth/logout", headers=other_headers)
    login = await client.post(
        "/api/v1/auth/login",
        json={"email": "remaining-csv@example.com", "password": PASSWORD},
    )
    assert login.status_code == 200, login.text
    headers = {"X-CSRF-Token": client.cookies.get("wt_csrf") or ""}
    asset = await _post(
        client,
        headers,
        "/api/v1/assets",
        {
            "category": "bank",
            "name": "Local Bank",
            "invested_paise": 100,
            "current_value_paise": 100,
        },
    )
    assert foreign_asset["id"] != asset["id"]
    body = _csv(
        "goals",
        [
            {
                "name": "Foreign link",
                "target_amount_paise": "100",
                "links": json.dumps(
                    [{"link_type": "asset", "asset_id": foreign_asset["id"], "allocation_pct": 100}]
                ),
            },
            {
                "name": "Foreign name",
                "target_amount_paise": "100",
                "links": json.dumps(
                    [{"link_type": "asset", "asset_name": "Foreign Bank", "allocation_pct": 100}]
                ),
            },
            {
                "name": "Bad allocation",
                "target_amount_paise": "100",
                "links": json.dumps(
                    [{"link_type": "asset", "asset_name": "Local Bank", "allocation_pct": 101}]
                ),
            },
            {
                "name": "Bad json",
                "target_amount_paise": "100",
                "links": "{}",
            },
            {
                "name": "Bad category",
                "target_amount_paise": "100",
                "links": json.dumps(
                    [{"link_type": "category", "category": "crypto", "allocation_pct": 100}]
                ),
            },
        ],
    )
    preview = await _import(client, headers, "goals", body, dry_run=True)
    assert preview.status_code == 200, preview.text
    result = preview.json()
    assert result["valid"] is False
    assert result["counts"] == {}
    by_row: dict[int, set[str | None]] = {}
    for issue in result["errors"]:
        by_row.setdefault(issue["row"], set()).add(issue["column"])
    for row in range(2, 7):
        assert by_row[row] == {"links"}
    assert (await client.get("/api/v1/goals")).json()["items"] == []
    assert await _completion_count(session) == 0


def test_goal_error_column_mapping_prefers_link_errors() -> None:
    overlap = (
        "Asset 7 would be allocated 101% across active goals "
        "(also linked to: Owner note date status target)"
    )
    assert _goal_error_column(overlap) == "links"
    assert _goal_error_column("asset links require asset_id and no category") == "links"
    assert _goal_error_column("category links require category and no asset_id") == "links"
    assert _goal_error_column("owner not found") == "owner"
    assert _goal_error_column("Invalid status 'open'") == "status"
    assert _goal_error_column("target_amount_paise must be greater than zero") == (
        "target_amount_paise"
    )
    assert _goal_error_column("target_date is invalid") == "target_date"
    assert _goal_error_column("notes must be at most 500 characters") == "notes"
    assert _goal_error_column("Goal name is required") == "name"


async def test_goal_csv_huge_asset_id_is_row_error(client: AsyncClient) -> None:
    headers = await _register(client)
    body = _csv(
        "goals",
        [
            {
                "name": "Huge link",
                "target_amount_paise": "100",
                "links": json.dumps(
                    [
                        {
                            "link_type": "asset",
                            "asset_id": 2**63,
                            "allocation_pct": 100,
                        }
                    ]
                ),
            }
        ],
    )
    preview = await _import(client, headers, "goals", body, dry_run=True)
    assert preview.status_code == 200, preview.text
    payload = preview.json()
    assert payload["valid"] is False
    assert payload["counts"] == {}
    assert len(payload["errors"]) == 1
    assert payload["errors"][0]["row"] == 2
    assert payload["errors"][0]["column"] == "links"
    assert "too large" in payload["errors"][0]["message"]
    assert (await client.get("/api/v1/goals")).json()["items"] == []

    commit = await _import(client, headers, "goals", body, dry_run=False)
    assert commit.status_code == 400
    detail = commit.json()["detail"]
    assert "row 2" in detail and "links" in detail and "too large" in detail


async def test_goal_overlap_with_keyword_goal_name_reports_links(
    client: AsyncClient,
) -> None:
    headers = await _register(client)
    asset = await _post(
        client,
        headers,
        "/api/v1/assets",
        {
            "category": "bank",
            "name": "Main Bank",
            "invested_paise": 100_000,
            "current_value_paise": 100_000,
        },
    )
    await _post(
        client,
        headers,
        "/api/v1/goals",
        {
            "name": "Owner note date status target",
            "target_amount_paise": 100_000,
            "links": [
                {"link_type": "asset", "asset_id": asset["id"], "allocation_pct": 100}
            ],
        },
    )
    body = _csv(
        "goals",
        [
            {
                "name": "Second goal",
                "target_amount_paise": "100",
                "links": json.dumps(
                    [{"link_type": "asset", "asset_id": asset["id"], "allocation_pct": 1}]
                ),
            }
        ],
    )
    preview = await _import(client, headers, "goals", body, dry_run=True)
    assert preview.status_code == 200, preview.text
    payload = preview.json()
    assert payload["valid"] is False
    assert payload["errors"][0]["row"] == 2
    assert payload["errors"][0]["column"] == "links"
    assert "allocated" in payload["errors"][0]["message"]


async def test_business_transactions_csv_import_rules(client: AsyncClient, session) -> None:
    headers = await _register(client)
    await _post(client, headers, "/api/v1/owners", {"name": "Priya"})
    business = await _post(
        client,
        headers,
        "/api/v1/assets",
        {
            "category": "business",
            "name": "Demo Shop",
            "invested_paise": 100_000,
            "owner_allocations": {"Asha": 100},
        },
    )
    duplicate_business = await _post(
        client,
        headers,
        "/api/v1/assets",
        {
            "category": "business",
            "name": "Corner Cafe",
            "invested_paise": 50_000,
            "owner_allocations": {"Asha": 100},
        },
    )
    duplicate_business2 = await _post(
        client,
        headers,
        "/api/v1/assets",
        {
            "category": "business",
            "name": "Corner Cafe",
            "invested_paise": 0,
        },
    )
    house = await _post(
        client,
        headers,
        "/api/v1/assets",
        {"category": "other", "name": "House", "current_value_paise": 100},
    )
    body = _csv(
        "business_transactions",
        [
            {
                "asset_name": "Demo Shop",
                "kind": "investment",
                "owner": "priya",
                "on": "2026-12-01",
                "amount_paise": "50000",
                "reinvested_paise": "0",
                "note": "Capital in",
            },
            {
                "asset_name": "Demo Shop",
                "kind": "profit",
                "owner": "Priya",
                "on": "2026-12-02",
                "amount_paise": "20000",
                "reinvested_paise": "15000",
                "note": "Q4 profit",
            },
            {
                "asset_name": "Demo Shop",
                "kind": "capital_withdrawal",
                "owner": "Asha",
                "on": "2026-12-03",
                "amount_paise": "25000",
                "note": "Draw",
            },
        ],
    )
    preview = await _import(client, headers, "business_transactions", body, dry_run=True)
    assert preview.status_code == 200, preview.text
    assert preview.json()["valid"] is True, preview.json()
    assert preview.json()["counts"] == {"business_transactions": 3}
    assert (
        await session.scalar(
            select(BusinessTransaction).where(BusinessTransaction.asset_id == business["id"])
        )
    ) is not None  # opening entry exists
    opening_count = len(
        (
            await session.execute(
                select(BusinessTransaction).where(BusinessTransaction.asset_id == business["id"])
            )
        )
        .scalars()
        .all()
    )
    assert opening_count == 1
    assert await _completion_count(session) == 0

    commit = await _import(client, headers, "business_transactions", body, dry_run=False)
    assert commit.status_code == 200, commit.text
    detail = (await client.get(f"/api/v1/assets/{business['id']}")).json()
    # Opening 100k (Asha) + Asha withdrawal 25k = 75k; Priya 50k + 15k reinvested = 65k.
    assert detail["current_value_paise"] == 140_000
    assert detail["invested_paise"] == 150_000
    all_txns = (
        await session.execute(
            select(BusinessTransaction).where(BusinessTransaction.asset_id == business["id"])
        )
    ).scalars().all()
    assert len(all_txns) == 4
    priya_txn = next(t for t in all_txns if t.kind == "investment" and t.owner == "Priya")
    assert priya_txn.reinvested_paise == 0
    assert await _completion_count(session) == 1

    bad_body = _csv(
        "business_transactions",
        [
            {"asset_name": "Corner Cafe", "kind": "investment", "amount_paise": "100"},
            {"asset_name": "House", "kind": "investment", "amount_paise": "100"},
            {"asset_name": "Demo Shop", "kind": "bogus", "amount_paise": "100"},
            {
                "asset_name": "Demo Shop",
                "kind": "investment",
                "amount_paise": "0",
            },
            {
                "asset_name": "Demo Shop",
                "kind": "profit",
                "amount_paise": "100",
                "reinvested_paise": "200",
            },
            {
                "asset_name": "Demo Shop",
                "kind": "investment",
                "amount_paise": "100",
                "reinvested_paise": "1",
            },
            {
                "asset_name": "Demo Shop",
                "kind": "capital_withdrawal",
                "owner": "Asha",
                "amount_paise": "999999999",
            },
            {
                "asset_name": "Demo Shop",
                "kind": "investment",
                "amount_paise": "100",
                "owner": "Nobody",
            },
            {
                "asset_name": "Demo Shop",
                "kind": "investment",
                "amount_paise": "100",
                "on": "2099-01-01",
            },
        ],
    )
    bad_preview = await _import(client, headers, "business_transactions", bad_body, dry_run=True)
    assert bad_preview.status_code == 200, bad_preview.text
    result = bad_preview.json()
    assert result["valid"] is False
    by_row: dict[int, set[str | None]] = {}
    for issue in result["errors"]:
        by_row.setdefault(issue["row"], set()).add(issue["column"])
    assert by_row[2] == {"asset_name"}  # ambiguous duplicate business name
    assert by_row[3] == {"asset_name"}  # non-business asset
    assert by_row[4] == {"kind"}
    assert by_row[5] == {"amount_paise"}
    assert by_row[6] == {"reinvested_paise"}
    assert by_row[7] == {"reinvested_paise"}
    assert by_row[8] == {"amount_paise"}
    assert by_row[9] == {"owner"}
    assert by_row[10] == {"on"}

    # Atomic commit: valid row 2 not committed when other rows fail.
    before = len(
        (
            await session.execute(
                select(BusinessTransaction).where(
                    BusinessTransaction.asset_id == duplicate_business["id"]
                )
            )
        )
        .scalars()
        .all()
    )
    bad_commit = await _import(client, headers, "business_transactions", bad_body, dry_run=False)
    assert bad_commit.status_code == 400
    after = len(
        (
            await session.execute(
                select(BusinessTransaction).where(
                    BusinessTransaction.asset_id == duplicate_business["id"]
                )
            )
        )
        .scalars()
        .all()
    )
    assert after == before
    assert await _completion_count(session) == 1
    assert house["id"] > 0 and duplicate_business2["id"] > 0


async def test_business_transactions_cross_household_isolation(
    client: AsyncClient, session
) -> None:
    headers = await _register(client)
    await _post(
        client,
        headers,
        "/api/v1/assets",
        {"category": "business", "name": "Local Biz", "invested_paise": 1000},
    )
    await _create_other_household(session, "other-biz@example.com")
    await client.post("/api/v1/auth/logout", headers=headers)
    other_login = await client.post(
        "/api/v1/auth/login",
        json={"email": "other-biz@example.com", "password": PASSWORD},
    )
    assert other_login.status_code == 200, other_login.text
    other_headers = {"X-CSRF-Token": client.cookies.get("wt_csrf") or ""}
    foreign = await _post(
        client,
        other_headers,
        "/api/v1/assets",
        {"category": "business", "name": "Foreign Biz", "invested_paise": 5000},
    )
    body = _csv(
        "business_transactions",
        [{"asset_name": "Local Biz", "kind": "investment", "amount_paise": "100"}],
    )
    preview = await _import(client, other_headers, "business_transactions", body, dry_run=True)
    assert preview.status_code == 200, preview.text
    assert preview.json()["valid"] is False
    assert preview.json()["errors"][0]["column"] == "asset_name"
    own_body = _csv(
        "business_transactions",
        [{"asset_name": "Foreign Biz", "kind": "investment", "amount_paise": "100"}],
    )
    assert (
        await _import(client, other_headers, "business_transactions", own_body, dry_run=False)
    ).status_code == 200
    assert foreign["id"] > 0


async def test_investment_transactions_csv_import_rules(
    client: AsyncClient, session
) -> None:
    headers = await _register(client)
    stocks = await _post(
        client,
        headers,
        "/api/v1/assets",
        {
            "category": "stocks",
            "name": "Index Fund",
            "invested_paise": 100_000,
            "current_value_paise": 100_000,
            "acquired_on": "2026-01-10",
        },
    )
    nps = await _post(
        client,
        headers,
        "/api/v1/assets",
        {
            "category": "nps",
            "name": "NPS Tier 1",
            "invested_paise": 50_000,
            "current_value_paise": 50_000,
            "acquired_on": "2026-01-10",
        },
    )
    await _post(
        client,
        headers,
        "/api/v1/assets",
        {"category": "bank", "name": "Bank", "current_value_paise": 100},
    )
    await _post(
        client,
        headers,
        "/api/v1/assets",
        {
            "category": "stocks",
            "name": "Duplicate Stock",
            "invested_paise": 0,
            "current_value_paise": 0,
        },
    )
    await _post(
        client,
        headers,
        "/api/v1/assets",
        {
            "category": "stocks",
            "name": "duplicate stock",
            "invested_paise": 0,
            "current_value_paise": 0,
        },
    )

    body = _csv(
        "investment_transactions",
        [
            {
                "asset_name": "Index Fund",
                "kind": "investment",
                "on": "2026-02-01",
                "amount_paise": "20000",
                "note": "SIP",
            },
            {
                "asset_name": "Index Fund",
                "kind": "value_update",
                "on": "2026-03-01",
                "amount_paise": "125000",
                "units": "10",
                "nav_paise": "12500",
                "note": "NAV update",
            },
            {
                "asset_name": "Index Fund",
                "kind": "redemption",
                "on": "2026-04-01",
                "amount_paise": "5000",
                "note": "Partial exit",
            },
            {
                "asset_name": "NPS Tier 1",
                "kind": "value_update",
                "on": "2026-02-01",
                "amount_paise": "60000",
                "note": "Manual value",
            },
        ],
    )
    preview = await _import(client, headers, "investment_transactions", body, dry_run=True)
    assert preview.status_code == 200, preview.text
    assert preview.json()["valid"] is True, preview.json()
    assert preview.json()["counts"] == {"investment_transactions": 4}
    # Preview did not persist: only the opening investment entry exists.
    stocks_txns = (
        await session.execute(
            select(InvestmentTransaction).where(
                InvestmentTransaction.asset_id == stocks["id"]
            )
        )
    ).scalars().all()
    assert len(stocks_txns) == 1
    assert await _completion_count(session) == 0

    commit = await _import(client, headers, "investment_transactions", body, dry_run=False)
    assert commit.status_code == 200, commit.text
    summary = (await client.get(f"/api/v1/assets/{stocks['id']}/investment")).json()
    assert summary["invested_paise"] == 115_200
    assert summary["current_value_paise"] == 120_000
    assert summary["units"] == "10"
    assert summary["nav_paise"] == "12500"
    assert [txn["kind"] for txn in summary["transactions"]].count("investment") == 2
    nps_summary = (await client.get(f"/api/v1/assets/{nps['id']}/investment")).json()
    assert nps_summary["current_value_paise"] == 60_000
    assert nps_summary["units"] is None

    bad_body = _csv(
        "investment_transactions",
        [
            {"asset_name": "Duplicate Stock", "kind": "investment", "amount_paise": "100"},
            {"asset_name": "Bank", "kind": "investment", "amount_paise": "100"},
            {"asset_name": "Index Fund", "kind": "bogus", "amount_paise": "100"},
            {"asset_name": "Index Fund", "kind": "investment", "amount_paise": "0"},
            {
                "asset_name": "Index Fund",
                "kind": "redemption",
                "amount_paise": "999999999",
            },
            {
                "asset_name": "Index Fund",
                "kind": "value_update",
                "amount_paise": "100",
                "units": "1",
            },
            {
                "asset_name": "Index Fund",
                "kind": "value_update",
                "amount_paise": "101",
                "units": "2",
                "nav_paise": "50",
            },
            {
                "asset_name": "Index Fund",
                "kind": "investment",
                "amount_paise": "100",
                "units": "2",
                "nav_paise": "50",
            },
            {
                "asset_name": "NPS Tier 1",
                "kind": "value_update",
                "amount_paise": "100",
                "units": "2",
                "nav_paise": "50",
            },
            {
                "asset_name": "Index Fund",
                "kind": "value_update",
                "amount_paise": "130000",
            },
            {
                "asset_name": "Index Fund",
                "kind": "investment",
                "amount_paise": "100",
                "on": "2099-01-01",
            },
        ],
    )
    bad_preview = await _import(client, headers, "investment_transactions", bad_body, dry_run=True)
    assert bad_preview.status_code == 200, bad_preview.text
    result = bad_preview.json()
    assert result["valid"] is False
    by_row: dict[int, set[str | None]] = {}
    for issue in result["errors"]:
        by_row.setdefault(issue["row"], set()).add(issue["column"])
    assert by_row[2] == {"asset_name"}
    assert by_row[3] == {"asset_name"}
    assert by_row[4] == {"kind"}
    assert by_row[5] == {"amount_paise"}
    assert by_row[6] == {"amount_paise"}
    assert by_row[7] == {"nav_paise"}
    assert by_row[8] == {"amount_paise"}
    assert by_row[9] == {"units"}
    assert by_row[10] == {"units"}  # manual value update blocked on units-tracked asset
    assert by_row[11] == {"on"}
    # Atomic failure
    bad_commit = await _import(client, headers, "investment_transactions", bad_body, dry_run=False)
    assert bad_commit.status_code == 400
    assert await _completion_count(session) == 1


async def test_snapshots_csv_import_locked_and_duplicates(
    client: AsyncClient, session
) -> None:
    headers = await _register(client)
    # Seed one locked existing snapshot and one unlocked existing snapshot for same household.
    body = _csv(
        "snapshots",
        [
            {
                "month": "2026-01",
                "source": "manual",
                "assets_paise": "1000",
                "liabilities_paise": "100",
                "net_worth_paise": "",
                "invested_paise": "800",
                "note": "Jan",
                "locked": "false",
            },
            {
                "month": "2026-02",
                "source": "imported",
                "assets_paise": "2000",
                "liabilities_paise": "200",
                "net_worth_paise": "1800",
                "invested_paise": "1500",
                "note": "Feb",
                "locked": "true",
            },
            {
                "month": "2025-12",
                "assets_paise": "10",
                "liabilities_paise": "20",
                "net_worth_paise": "-10",
                "note": "Negative net worth",
            },
        ],
    )
    preview = await _import(client, headers, "snapshots", body, dry_run=True)
    assert preview.status_code == 200, preview.text
    assert preview.json()["valid"] is True, preview.json()
    assert preview.json()["counts"] == {"snapshots": 3}
    assert (await client.get("/api/v1/history")).json() == []

    commit = await _import(client, headers, "snapshots", body, dry_run=False)
    assert commit.status_code == 200, commit.text
    rows = (await client.get("/api/v1/history")).json()
    assert [row["month"] for row in rows] == ["2025-12", "2026-01", "2026-02"]
    jan = next(row for row in rows if row["month"] == "2026-01")
    assert jan["net_worth_paise"] == 900
    assert jan["source"] == "manual"
    assert jan["locked"] is False
    feb = next(row for row in rows if row["month"] == "2026-02")
    assert feb["locked"] is True and feb["source"] == "imported"
    assert rows[0]["net_worth_paise"] == -10
    assert await _completion_count(session) == 1

    update_body = _csv(
        "snapshots",
        [
            {
                "month": "2026-01",
                "source": "imported",
                "assets_paise": "3000",
                "liabilities_paise": "300",
                "net_worth_paise": "2700",
                "invested_paise": "2500",
                "note": "Jan updated",
                "locked": "true",
            },
            {
                "month": "2026-02",
                "source": "manual",
                "assets_paise": "9999",
                "liabilities_paise": "0",
                "net_worth_paise": "9999",
                "note": "Should be skipped",
                "locked": "false",
            },
        ],
    )
    update_preview = await _import(client, headers, "snapshots", update_body, dry_run=True)
    assert update_preview.status_code == 200, update_preview.text
    upayload = update_preview.json()
    assert upayload["valid"] is True, upayload
    assert upayload["counts"] == {"snapshots": 1}
    assert len(upayload["warnings"]) == 2
    assert any("locked" in w["message"] for w in upayload["warnings"])
    assert any("updated" in w["message"] for w in upayload["warnings"])
    commit_update = await _import(client, headers, "snapshots", update_body, dry_run=False)
    assert commit_update.status_code == 200, commit_update.text
    rows = {row["month"]: row for row in (await client.get("/api/v1/history")).json()}
    assert rows["2026-01"]["assets_paise"] == 3000
    assert rows["2026-01"]["note"] == "Jan updated"
    assert rows["2026-01"]["locked"] is True
    assert rows["2026-02"]["note"] == "Feb"  # locked existing preserved
    assert rows["2026-02"]["source"] == "imported"
    assert await _completion_count(session) == 2

    bad_body = _csv(
        "snapshots",
        [
            {"month": "2026-03", "assets_paise": "100", "liabilities_paise": "0", "net_worth_paise": "99"},
            {"month": "2026-04", "assets_paise": "-1", "liabilities_paise": "0"},
            {"month": "2026-04", "assets_paise": "100", "liabilities_paise": "0"},
            {"month": "2026-05", "assets_paise": "100", "liabilities_paise": "0", "locked": "maybe"},
            {"month": "2026-06", "assets_paise": "100", "liabilities_paise": "0"},
            {"month": "2026-06", "assets_paise": "200", "liabilities_paise": "0"},
        ],
    )
    bad_preview = await _import(client, headers, "snapshots", bad_body, dry_run=True)
    assert bad_preview.status_code == 200, bad_preview.text
    result = bad_preview.json()
    assert result["valid"] is False
    by_row: dict[int, set[str | None]] = {}
    for issue in result["errors"]:
        by_row.setdefault(issue["row"], set()).add(issue["column"])
    assert by_row[2] == {"net_worth_paise"}
    assert by_row[3] == {"assets_paise"}
    assert by_row[5] == {"locked"}
    assert 4 not in by_row
    assert by_row[7] == {"month"}
    bad_commit = await _import(client, headers, "snapshots", bad_body, dry_run=False)
    assert bad_commit.status_code == 400
    assert "2026-03" not in {
        row["month"] for row in (await client.get("/api/v1/history")).json()
    }
    assert await _completion_count(session) == 2


async def test_custom_views_csv_import_rules(client: AsyncClient, session) -> None:
    headers = await _register(client)
    await _post(client, headers, "/api/v1/owners", {"name": "Priya"})
    existing = await _post(
        client,
        headers,
        "/api/v1/views",
        {"name": "Existing View", "members": ["Asha"]},
    )
    body = _csv(
        "custom_views",
        [
            {"name": "Couple", "members": json.dumps(["asha", "Priya", "Asha", ""])},
            {"name": "Solo", "members": json.dumps(["Priya"])},
            {"name": "existing view", "members": json.dumps(["Asha"])},
        ],
    )
    preview = await _import(client, headers, "custom_views", body, dry_run=True)
    assert preview.status_code == 200, preview.text
    assert preview.json()["valid"] is True, preview.json()
    assert preview.json()["counts"] == {"custom_views": 2}
    assert len(preview.json()["warnings"]) == 1
    assert len((await client.get("/api/v1/views")).json()) == 1
    assert await _completion_count(session) == 0

    commit = await _import(client, headers, "custom_views", body, dry_run=False)
    assert commit.status_code == 200, commit.text
    views = {view["name"]: view for view in (await client.get("/api/v1/views")).json()}
    assert set(views) == {"Existing View", "Couple", "Solo"}
    assert views["Existing View"]["id"] == existing["id"]
    assert views["Couple"]["members"] == ["Asha", "Priya"]
    assert views["Solo"]["members"] == ["Priya"]
    assert await _completion_count(session) == 1

    bad_body = _csv(
        "custom_views",
        [
            {"name": "Bad Owner", "members": json.dumps(["Asha", "Nobody"])},
            {"name": "Empty", "members": json.dumps([])},
            {"name": "Bad JSON", "members": "Asha,Priya"},
            {"name": "Bad Type", "members": json.dumps(["Asha", 5])},
            {"name": "Dup", "members": json.dumps(["Asha"])},
            {"name": "dup", "members": json.dumps(["Priya"])},
            {"name": "", "members": json.dumps(["Asha"])},
            {"name": "Too Long " + "x" * 80, "members": json.dumps(["Asha"])},
        ],
    )
    bad_preview = await _import(client, headers, "custom_views", bad_body, dry_run=True)
    assert bad_preview.status_code == 200, bad_preview.text
    result = bad_preview.json()
    assert result["valid"] is False
    by_row: dict[int, set[str | None]] = {}
    for issue in result["errors"]:
        by_row.setdefault(issue["row"], set()).add(issue["column"])
    assert by_row[2] == {"members"}
    assert by_row[3] == {"members"}
    assert by_row[4] == {"members"}
    assert by_row[5] == {"members"}
    assert by_row[7] == {"name"}
    assert by_row[8] == {"name"}
    assert by_row[9] == {"name"}
    bad_commit = await _import(client, headers, "custom_views", bad_body, dry_run=False)
    assert bad_commit.status_code == 400
    assert "Bad Owner" not in {view["name"] for view in (await client.get("/api/v1/views")).json()}
    assert await _completion_count(session) == 1


async def test_custom_views_ambiguous_member_reports_members_column(
    client: AsyncClient, session
) -> None:
    headers = await _register(client)
    existing_owner = (await session.execute(select(Owner))).scalars().first()
    assert existing_owner is not None
    session.add(
        Owner(
            household_id=existing_owner.household_id,
            name=existing_owner.name.lower(),
            active=True,
        )
    )
    await session.commit()
    body = _csv(
        "custom_views",
        [
            {
                "name": "Ambiguous member",
                "members": json.dumps([existing_owner.name.lower()]),
            }
        ],
    )
    preview = await _import(client, headers, "custom_views", body, dry_run=True)
    assert preview.status_code == 200, preview.text
    payload = preview.json()
    assert payload["valid"] is False
    assert payload["errors"][0]["row"] == 2
    assert payload["errors"][0]["column"] == "members"
    assert "ambiguous" in payload["errors"][0]["message"]


async def test_custom_views_cross_household_owner_rejected(
    client: AsyncClient, session
) -> None:
    headers = await _register(client)
    await _post(client, headers, "/api/v1/owners", {"name": "Priya"})
    await _create_other_household(session, "other-views@example.com")
    await client.post("/api/v1/auth/logout", headers=headers)
    other_login = await client.post(
        "/api/v1/auth/login",
        json={"email": "other-views@example.com", "password": PASSWORD},
    )
    assert other_login.status_code == 200, other_login.text
    other_headers = {"X-CSRF-Token": client.cookies.get("wt_csrf") or ""}
    body = _csv(
        "custom_views",
        [{"name": "Leak", "members": json.dumps(["Priya"])}],
    )
    preview = await _import(client, other_headers, "custom_views", body, dry_run=True)
    assert preview.status_code == 200, preview.text
    assert preview.json()["valid"] is False
    assert preview.json()["errors"][0]["column"] == "members"
    assert (await client.get("/api/v1/views")).json() == []
