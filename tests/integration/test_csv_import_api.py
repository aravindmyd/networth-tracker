"""API tests for CSV templates and dry-run/commit CSV import."""

from __future__ import annotations

import csv
import io

import httpx
import pytest
from httpx import ASGITransport
from sqlalchemy import func, select

from wealthtracker.auth.passwords import hash_password
from wealthtracker.main import app
from wealthtracker.models import ActivityEvent, Household, InsurancePolicy, Owner, User
from wealthtracker.security import ImportBodyLimitMiddleware
from wealthtracker.services import csv_import
from wealthtracker.services.csv_import import (
    CSV_IMPORT_HEADERS,
    CSV_IMPORT_MODULES,
)
from wealthtracker.services.errors import DomainError
from wealthtracker.services.income import validate_month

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


def csv_bytes(headers: list[str], rows: list[dict[str, str]], *, bom: bool = False, crlf: bool = False) -> bytes:
    buffer = io.StringIO(newline="")
    writer = csv.writer(buffer, lineterminator="\r\n" if crlf else "\n")
    writer.writerow(headers)
    for row in rows:
        writer.writerow([row.get(header, "") for header in headers])
    text = buffer.getvalue()
    if bom:
        text = "\ufeff" + text
    return text.encode("utf-8")


async def post_csv(
    client,
    module: str,
    content: str | bytes,
    *,
    dry_run: bool | None = None,
    headers: dict[str, str] | None = None,
    content_type: str = "text/csv; charset=utf-8",
):
    url = f"/api/v1/import/{module}.csv"
    if dry_run is not None:
        url += f"?dry_run={'true' if dry_run else 'false'}"
    request_headers = dict(csrf(client) if headers is None else headers)
    request_headers["Content-Type"] = content_type
    body = content.encode("utf-8") if isinstance(content, str) else content
    return await client.post(url, content=body, headers=request_headers)


async def add_owner(client, name: str):
    response = await client.post("/api/v1/owners", json={"name": name}, headers=csrf(client))
    assert response.status_code == 200, response.text


async def test_csv_templates_auth_and_wrong_content_type(client):
    await register(client)
    for module in CSV_IMPORT_MODULES:
        headers = CSV_IMPORT_HEADERS[module]
        response = await client.get(f"/api/v1/import/{module}/template.csv")
        assert response.status_code == 200, response.text
        assert response.headers["content-type"].startswith("text/csv")
        assert f'filename="wealth-tracker-{module}-template.csv"' in response.headers[
            "content-disposition"
        ]
        lines = response.text.splitlines()
        assert len(lines) == 1  # headers only: no example row that could be imported by accident
        assert lines[0] == ",".join(f'"{header}"' for header in headers)
        parsed = list(csv.reader(io.StringIO(response.text)))
        assert parsed == [headers]

    openapi = (await client.get("/openapi.json")).json()
    csv_body = openapi["paths"]["/api/v1/import/{module}.csv"]["post"]["requestBody"]["content"]
    assert "text/csv" in csv_body

    unknown = await client.get("/api/v1/import/not-a-module/template.csv")
    assert unknown.status_code == 404
    unknown_post = await post_csv(client, "not-a-module", "name\nX\n")
    assert unknown_post.status_code == 404

    wrong_extension = await client.post(
        "/api/v1/import/assets.txt",
        content=b"category,name\ncash,Wallet\n",
        headers={**csrf(client), "Content-Type": "text/csv"},
    )
    assert wrong_extension.status_code in {404, 405}

    wrong_type = await post_csv(
        client,
        "assets",
        "category,name\ncash,Wallet\n",
        dry_run=True,
        content_type="application/json",
    )
    assert wrong_type.status_code == 415
    assert "text/csv" in wrong_type.json()["detail"]

    async with httpx.AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as anonymous:
        assert (await anonymous.get("/api/v1/import/assets/template.csv")).status_code == 401
        assert (
            await anonymous.post(
                "/api/v1/import/assets.csv",
                content=b"category,name\ncash,Wallet\n",
                headers={"Content-Type": "text/csv"},
            )
        ).status_code == 401


async def test_assets_csv_preview_commit_bom_quotes_and_audit(client, session):
    await register(client)
    await add_owner(client, "Sam")
    headers = CSV_IMPORT_HEADERS["assets"]
    content = csv_bytes(
        headers,
        [
            {
                "category": "real_estate",
                "name": 'Flat, "Lakeview"',
                "owner_allocations": '{"alex": 100}',
                "acquired_on": "2020-04-01",
                "invested_paise": "300000000",
                "current_value_paise": "500000000",
                "monthly_investment_paise": "0",
                "valuation_on": "2026-01-01",
                "notes": "Line one\nLine two, with comma",
                "details": '{"area_sqft": 1200}',
            }
        ],
        bom=True,
        crlf=True,
    )

    # dry_run defaults to true; preview must not write rows or emit completion audit.
    preview = await post_csv(client, "assets", content)
    assert preview.status_code == 200, preview.text
    body = preview.json()
    assert body["dry_run"] is True
    assert body["valid"] is True
    assert body["total_rows"] == 1
    assert body["valid_rows"] == 1
    assert body["invalid_rows"] == 0
    assert body["counts"] == {"assets": 1}
    assert body["warnings"] == [] and body["errors"] == []
    assert (await client.get("/api/v1/assets?status=all")).json() == []
    completion_count = await session.scalar(
        select(func.count()).select_from(ActivityEvent).where(ActivityEvent.action == "import.completed")
    )
    assert completion_count == 0

    commit = await post_csv(client, "assets", content, dry_run=False)
    assert commit.status_code == 200, commit.text
    result = commit.json()
    assert result["dry_run"] is False
    assert result["valid"] is True
    assert result["counts"] == {"assets": 1}
    assert result["message"].startswith("Imported 1 row(s) from CSV")

    assets = (await client.get("/api/v1/assets?status=all")).json()
    assert len(assets) == 1
    assert assets[0]["name"] == 'Flat, "Lakeview"'
    assert assets[0]["owner_allocations"] == {"Alex": 100}  # canonical owner name
    assert assets[0]["notes"] == "Line one\nLine two, with comma"
    assert assets[0]["details"] == {"area_sqft": 1200}

    events = (
        (await session.execute(select(ActivityEvent).where(ActivityEvent.action == "import.completed")))
        .scalars()
        .all()
    )
    assert len(events) == 1
    assert events[0].summary.startswith("Imported assets CSV")
    assert events[0].actor == "Alex"
    assert events[0].after_json["format"] == "csv"
    assert events[0].after_json["module"] == "assets"
    assert events[0].after_json["imported"] == {"assets": 1}
    per_row_events = await session.scalar(
        select(func.count()).select_from(ActivityEvent).where(ActivityEvent.action == "asset.created")
    )
    assert per_row_events == 0


async def test_assets_csv_validation_errors_have_rows_and_columns(client, session):
    await register(client)
    headers = CSV_IMPORT_HEADERS["assets"]
    rows = [
        {
            "category": "cash",
            "name": "Petty cash",
            "invested_paise": "1000",
            "current_value_paise": "1000",
        },
        {
            "category": "bogus",
            "name": "Bad values",
            "invested_paise": "12.5",
            "acquired_on": "2026/01/01",
            "owner_allocations": "not-json",
        },
        {
            "category": "stocks",
            "name": "Future stocks",
            "invested_paise": "100",
            "current_value_paise": "100",
            "acquired_on": "2999-01-01",
        },
        {
            "category": "other",
            "name": "Ghost owner",
            "owner_allocations": '{"Ghost": 100}',
        },
    ]
    content = csv_bytes(headers, rows)

    preview = await post_csv(client, "assets", content, dry_run=True)
    assert preview.status_code == 200, preview.text
    body = preview.json()
    assert body["valid"] is False
    assert body["total_rows"] == 4
    assert body["valid_rows"] == 1
    assert body["invalid_rows"] == 3
    assert body["counts"] == {"assets": 1}
    by_location = {(issue["row"], issue["column"]): issue["message"] for issue in body["errors"]}
    assert (3, "category") in by_location
    assert (3, "invested_paise") in by_location
    assert (3, "acquired_on") in by_location
    assert (3, "owner_allocations") in by_location
    assert (4, "acquired_on") in by_location
    assert "future" in by_location[(4, "acquired_on")]
    assert (5, "owner_allocations") in by_location
    assert "owner not found" in by_location[(5, "owner_allocations")]
    assert (await client.get("/api/v1/assets?status=all")).json() == []

    commit = await post_csv(client, "assets", content, dry_run=False)
    assert commit.status_code == 400
    detail = commit.json()["detail"]
    assert "row 3" in detail and "category" in detail
    assert (await client.get("/api/v1/assets?status=all")).json() == []
    completion_count = await session.scalar(
        select(func.count()).select_from(ActivityEvent).where(ActivityEvent.action == "import.completed")
    )
    assert completion_count == 0


async def test_csv_import_atomic_rollback_on_semantic_error(client, session):
    await register(client)
    headers = CSV_IMPORT_HEADERS["assets"]
    content = csv_bytes(
        headers,
        [
            {"category": "cash", "name": "Should Roll Back", "invested_paise": "500"},
            {
                "category": "stocks",
                "name": "Future Stocks",
                "invested_paise": "100",
                "current_value_paise": "100",
                "acquired_on": "2999-01-01",
            },
        ],
    )
    preview = await post_csv(client, "assets", content, dry_run=True)
    assert preview.status_code == 200
    assert preview.json()["valid"] is False
    assert preview.json()["counts"] == {"assets": 1}

    commit = await post_csv(client, "assets", content, dry_run=False)
    assert commit.status_code == 400
    assert "row 3" in commit.json()["detail"]
    assert (await client.get("/api/v1/assets?status=all")).json() == []
    completion_count = await session.scalar(
        select(func.count()).select_from(ActivityEvent).where(ActivityEvent.action == "import.completed")
    )
    assert completion_count == 0


async def test_loans_insurance_and_income_csv_import(client, session):
    await register(client)
    await add_owner(client, "Sam")

    loan_headers = CSV_IMPORT_HEADERS["loans"]
    loans_csv = csv_bytes(
        loan_headers,
        [
            {
                "type": "personal",
                "name": "Personal Loan CSV",
                "lender": "Bank A",
                "owner": "sam",
                "principal_paise": "1000000",
                "annual_rate_pct": "10.5",
                "tenure_months": "12",
                "first_due_on": "2026-01-05",
                "opening_paid_instalments": "0",
            },
            {
                "type": "gold",
                "name": "Gold Loan CSV",
                "lender": "Gold Lender",
                "principal_paise": "5000000",
                "annual_rate_pct": "9.5",
                "start_on": "2026-09-01",
                "maturity_on": "2027-08-01",
                "collateral": '{"loan_id": "GL-1", "gross_weight_g": 25.5}',
            },
        ],
    )
    preview = await post_csv(client, "loans", loans_csv, dry_run=True)
    assert preview.status_code == 200, preview.text
    assert preview.json()["valid"] is True
    assert preview.json()["counts"] == {"loans": 2}
    assert (await client.get("/api/v1/loans?status=all")).json() == []
    commit = await post_csv(client, "loans", loans_csv, dry_run=False)
    assert commit.status_code == 200, commit.text
    loans = (await client.get("/api/v1/loans?status=all")).json()
    assert len(loans) == 2
    personal = next(loan for loan in loans if loan["type"] == "personal")
    assert personal["owner"] == "Sam"
    assert personal["emi_paise"] > 0
    schedule = (await client.get(f"/api/v1/loans/{personal['id']}/schedule")).json()
    assert len(schedule) == 12
    gold = next(loan for loan in loans if loan["type"] == "gold")
    assert gold["tenure_months"] == 0
    assert gold["collateral"] == {"loan_id": "GL-1", "gross_weight_g": 25.5}

    # Re-importing appends new records (no unique name constraint), as documented.
    again = await post_csv(client, "loans", loans_csv, dry_run=False)
    assert again.status_code == 200
    assert len((await client.get("/api/v1/loans?status=all")).json()) == 4

    policy_headers = CSV_IMPORT_HEADERS["insurance"]
    policies_csv = csv_bytes(
        policy_headers,
        [
            {
                "category": "life",
                "name": "Term Life CSV",
                "owner": "Sam",
                "insurer": "Life Insurer",
                "policy_no": "LP-1",
                "covered": "Sam",
                "sum_insured_paise": "50000000",
                "premium_paise": "2500000",
                "frequency": "annual",
                "due_rule": '{"day": 10}',
                "next_due_on": "2027-01-10",
            }
        ],
    )
    preview = await post_csv(client, "insurance", policies_csv, dry_run=True)
    assert preview.status_code == 200, preview.text
    assert preview.json()["valid"] is True
    assert (await client.get("/api/v1/insurance-policies?status=all")).json() == []
    assert (
        await session.scalar(select(func.count()).select_from(InsurancePolicy))
    ) == 0
    commit = await post_csv(client, "insurance", policies_csv, dry_run=False)
    assert commit.status_code == 200, commit.text
    policies = (await client.get("/api/v1/insurance-policies?status=all")).json()
    assert len(policies) == 1
    assert policies[0]["name"] == "Term Life CSV"
    assert policies[0]["owner"] == "Sam"
    assert policies[0]["status"] == "active"
    backup = (await client.get("/api/v1/export")).json()
    assert backup["insurance_policies"][0]["due_rule"] == {"day": 10}

    # Income upserts by (month, owner) and preview warns about updates.
    existing = await client.put(
        "/api/v1/income/2026-12",
        json={"take_home_paise": 100000, "owner": "Alex"},
        headers=csrf(client),
    )
    assert existing.status_code == 200
    income_headers = CSV_IMPORT_HEADERS["income"]
    income_csv = csv_bytes(
        income_headers,
        [
            {"month": "2026-12", "owner": "Alex", "take_home_paise": "200000"},
            {"month": "2026-11", "owner": "sam", "take_home_paise": "300000"},
        ],
    )
    preview = await post_csv(client, "income", income_csv, dry_run=True)
    assert preview.status_code == 200, preview.text
    body = preview.json()
    assert body["valid"] is True
    assert body["counts"] == {"income_records": 2}
    assert len(body["warnings"]) == 1
    assert body["warnings"][0]["row"] == 2
    assert body["warnings"][0]["column"] == "month"
    assert "will be updated" in body["warnings"][0]["message"]
    current_income = (await client.get("/api/v1/income")).json()
    assert len(current_income) == 1 and current_income[0]["take_home_paise"] == 100000
    commit = await post_csv(client, "income", income_csv, dry_run=False)
    assert commit.status_code == 200, commit.text
    income = (await client.get("/api/v1/income")).json()
    by_key = {(row["month"], row["owner"]): row["take_home_paise"] for row in income}
    assert by_key == {("2026-12", "Alex"): 200000, ("2026-11", "Sam"): 300000}
    events = (
        (await session.execute(select(ActivityEvent).where(ActivityEvent.action == "import.completed")))
        .scalars()
        .all()
    )
    assert len(events) == 4
    assert sorted(event.after_json["module"] for event in events) == [
        "income",
        "insurance",
        "loans",
        "loans",
    ]
    for hidden_action in ("loan.created", "policy.created"):
        count = await session.scalar(
            select(func.count())
            .select_from(ActivityEvent)
            .where(ActivityEvent.action == hidden_action)
        )
        assert count == 0
    income_updates = await session.scalar(
        select(func.count())
        .select_from(ActivityEvent)
        .where(ActivityEvent.action == "income.updated")
    )
    assert income_updates == 1  # only the earlier PUT; CSV income rows emit no per-row audit


async def test_loan_and_insurance_row_validation(client):
    await register(client)
    loans_csv = csv_bytes(
        CSV_IMPORT_HEADERS["loans"],
        [
            {
                "type": "bogus",
                "name": "",
                "principal_paise": "-5",
                "annual_rate_pct": "abc",
                "tenure_months": "-1",
                "first_due_on": "2026-13-01",
                "owner": "Nobody",
            }
        ],
    )
    preview = await post_csv(client, "loans", loans_csv, dry_run=True)
    assert preview.status_code == 200
    body = preview.json()
    assert body["valid"] is False
    cols = {issue["column"] for issue in body["errors"] if issue["row"] == 2}
    assert {"type", "name", "principal_paise", "annual_rate_pct", "tenure_months", "first_due_on"} <= cols

    policies_csv = csv_bytes(
        CSV_IMPORT_HEADERS["insurance"],
        [
            {
                "category": "bogus",
                "name": "Bad Policy",
                "sum_insured_paise": "-10",
                "premium_paise": "abc",
                "frequency": "weekly",
                "due_rule": "[]",
            },
            {
                "category": "health",
                "name": "Unknown Owner Policy",
                "owner": "Nobody",
                "premium_paise": "100",
                "frequency": "annual",
            },
        ],
    )
    preview = await post_csv(client, "insurance", policies_csv, dry_run=True)
    assert preview.status_code == 200
    body = preview.json()
    assert body["valid"] is False
    cols = {issue["column"] for issue in body["errors"] if issue["row"] == 2}
    assert {"category", "sum_insured_paise", "premium_paise", "frequency", "due_rule"} <= cols
    # Owner is resolved during semantic validation (parse succeeded for that row).
    assert (3, "owner") in {(issue["row"], issue["column"]) for issue in body["errors"]}
    assert (await client.get("/api/v1/loans?status=all")).json() == []
    assert (await client.get("/api/v1/insurance-policies?status=all")).json() == []

    income_csv = csv_bytes(
        CSV_IMPORT_HEADERS["income"],
        [
            {"month": "2026-13", "owner": "Alex", "take_home_paise": "-1"},
            {"month": "2026-10", "owner": "Nobody", "take_home_paise": "100"},
            {"month": "2026-12", "owner": "Alex", "take_home_paise": "100"},
            {"month": "2026-12", "owner": "alex", "take_home_paise": "200"},
        ],
    )
    preview = await post_csv(client, "income", income_csv, dry_run=True)
    assert preview.status_code == 200
    body = preview.json()
    assert body["valid"] is False
    assert body["invalid_rows"] == 3
    locations = {(issue["row"], issue["column"]): issue["message"] for issue in body["errors"]}
    assert (2, "month") in locations
    assert (2, "take_home_paise") in locations
    assert (3, "owner") in locations
    assert (5, "month") in locations and "duplicate income" in locations[(5, "month")]
    assert (await client.get("/api/v1/income")).json() == []


async def test_csv_import_security_csrf_and_tenant_isolation(client, session):
    await register(client)
    headers = csrf(client)
    csv_text = "category,name\ncash,Wallet\n"

    async with httpx.AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as fresh:
        fresh.cookies.set("wt_session", client.cookies.get("wt_session") or "")
        no_csrf = await fresh.post(
            "/api/v1/import/assets.csv?dry_run=true",
            content=csv_text.encode(),
            headers={"Content-Type": "text/csv"},
        )
        assert no_csrf.status_code == 403
        wrong_csrf = await fresh.post(
            "/api/v1/import/assets.csv?dry_run=true",
            content=csv_text.encode(),
            headers={"Content-Type": "text/csv", "X-CSRF-Token": "wrong"},
        )
        assert wrong_csrf.status_code == 403
    evil_origin = await client.post(
        "/api/v1/import/assets.csv?dry_run=true",
        content=csv_text.encode(),
        headers={**headers, "Content-Type": "text/csv", "Origin": "https://evil.example"},
    )
    assert evil_origin.status_code == 403
    assert "Origin not allowed" in evil_origin.json()["detail"]

    first_commit = await post_csv(client, "assets", csv_text, dry_run=False)
    assert first_commit.status_code == 200, first_commit.text

    other_household = Household(name="Other household")
    session.add(other_household)
    await session.flush()
    session.add(Owner(household_id=other_household.id, name="Other", active=True))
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

    assert (await client.post("/api/v1/auth/logout", headers=headers)).status_code == 200
    login = await client.post(
        "/api/v1/auth/login", json={"email": "other@example.com", "password": PASSWORD}
    )
    assert login.status_code == 200, login.text

    other_headers = csrf(client)
    # The first household's owner is not visible in this tenant.
    scoped = await client.post(
        "/api/v1/import/assets.csv?dry_run=true",
        content=csv_bytes(
            CSV_IMPORT_HEADERS["assets"],
            [{"category": "other", "name": "Scoped", "owner_allocations": '{"Alex": 100}'}],
        ),
        headers={**other_headers, "Content-Type": "text/csv"},
    )
    assert scoped.status_code == 200
    assert scoped.json()["valid"] is False
    assert (scoped.json()["errors"][0]["column"]) == "owner_allocations"

    # Optional columns may be omitted; required category+name still work.
    other_commit = await post_csv(client, "assets", csv_text, dry_run=False, headers=other_headers)
    assert other_commit.status_code == 200, other_commit.text
    other_assets = (await client.get("/api/v1/assets?status=all")).json()
    assert [asset["name"] for asset in other_assets] == ["Wallet"]

    # Original household's data was untouched.
    assert (await client.post("/api/v1/auth/logout", headers=other_headers)).status_code == 200
    assert (
        await client.post(
            "/api/v1/auth/login", json={"email": "alex@example.com", "password": PASSWORD}
        )
    ).status_code == 200
    original_assets = (await client.get("/api/v1/assets?status=all")).json()
    assert [asset["name"] for asset in original_assets] == ["Wallet"]


async def test_csv_file_errors_and_row_shape_edge_cases(client, monkeypatch):
    await register(client)

    async def expect_error(content: bytes | str, status: int, text: str, *, module: str = "assets"):
        response = await post_csv(client, module, content, dry_run=True)
        assert response.status_code == status, response.text
        assert text.lower() in response.json()["detail"].lower()

    await expect_error(b"", 400, "empty")
    await expect_error(b"   \n\n", 400, "empty")
    await expect_error(b"category,name\n", 400, "no data rows")
    await expect_error(b"category,name\n\x00\x01\n", 400, "binary")
    await expect_error(b"\xff\xfe\x00", 400, "binary")
    await expect_error(b"category,name\n\xff\xfe\n", 400, "utf-8")
    await expect_error(b'category,name\n"unterminated,x\n', 400, "malformed csv")
    await expect_error(b"category,name,name\ncash,Wallet,Other\n", 400, "duplicate")
    await expect_error(b"category,name,extra\ncash,Wallet,x\n", 400, "unexpected")
    await expect_error(b"name\nWallet\n", 400, "missing required")
    await expect_error(b"category,name,\ncash,Wallet,x\n", 400, "empty column")

    # Short and trailing rows are row-level errors; blank lines (including leading ones) are
    # ignored and do not count toward row numbers.
    leading_blank = await post_csv(
        client, "assets", "\n\ncategory,name\ncash,Wallet\n", dry_run=True
    )
    assert leading_blank.status_code == 200, leading_blank.text
    assert leading_blank.json()["valid"] is True
    assert leading_blank.json()["counts"] == {"assets": 1}

    content = (
        "category,name,notes\n"
        "cash,Petty\n"
        "\n"
        "cash,Wallet,note,extra\n"
        'other,Gold,"quoted, note"\n'
    )
    preview = await post_csv(client, "assets", content, dry_run=True)
    assert preview.status_code == 200, preview.text
    body = preview.json()
    assert body["valid"] is False
    assert body["total_rows"] == 3
    assert body["valid_rows"] == 1
    assert body["invalid_rows"] == 2
    assert body["counts"] == {"assets": 1}
    locations = {(issue["row"], issue["column"]) for issue in body["errors"]}
    assert (2, None) in locations
    assert (3, None) in locations
    assert any("row has 2 columns; expected 3" in issue["message"] for issue in body["errors"])
    assert any("row has 4 columns; expected 3" in issue["message"] for issue in body["errors"])

    # Too many fields in one record are rejected before materializing a huge row.
    many_fields = b"category,name\n" + b",".join([b"x"] * 65) + b"\n"
    await expect_error(many_fields, 400, "too many columns")

    # Error text echoing an unbounded header/column name is truncated.
    huge_header = b"category,name," + b"x" * 5000 + b"\ncash,Wallet,1\n"
    huge_header_response = await post_csv(client, "assets", huge_header, dry_run=True)
    assert huge_header_response.status_code == 400
    assert len(huge_header_response.json()["detail"]) < 400
    huge_category = csv_bytes(
        CSV_IMPORT_HEADERS["assets"],
        [{"category": "z" * 5000, "name": "Bad category"}],
    )
    huge_category_response = await post_csv(client, "assets", huge_category, dry_run=True)
    assert huge_category_response.status_code == 200
    assert len(huge_category_response.json()["errors"][0]["message"]) < 400

    # Row budget is enforced before writes/validation.
    monkeypatch.setattr(csv_import, "MAX_CSV_IMPORT_ROWS", 2)
    too_many = "category,name\ncash,A\ncash,B\ncash,C\n"
    await expect_error(too_many, 400, "too many rows (max 2)")
    with pytest.raises(DomainError):
        await csv_import.template_csv("not-a-module")


async def test_import_body_limit_middleware_covers_csv_paths():
    async def inner(scope, receive, send):
        while True:
            message = await receive()
            if not message.get("more_body"):
                break
        await send({"type": "http.response.start", "status": 200, "headers": []})
        await send({"type": "http.response.body", "body": b"ok"})

    def scope(path: str, content_length: int | None):
        headers = (
            []
            if content_length is None
            else [
                (b"content-type", b"text/csv"),
                (b"content-length", str(content_length).encode()),
            ]
        )
        return {"type": "http", "method": "POST", "path": path, "headers": headers}

    async def run(scope_value, chunks):
        messages = iter(
            [
                {
                    "type": "http.request",
                    "body": chunk,
                    "more_body": index < len(chunks) - 1,
                }
                for index, chunk in enumerate(chunks)
            ]
        )
        sent = []

        async def receive():
            return next(messages)

        async def send(message):
            sent.append(message)

        await ImportBodyLimitMiddleware(inner, max_bytes=10)(scope_value, receive, send)
        return sent

    path = "/api/v1/import/assets.csv"
    declared = await run(scope(path, 11), [b"x" * 11])
    assert declared[0]["status"] == 413
    chunked = await run(scope(path, None), [b"123456", b"78901"])
    assert chunked[0]["status"] == 413
    allowed = await run(scope(path, 10), [b"1234567890"])
    assert allowed[0]["status"] == 200

    # Non-import POSTs are untouched.
    other = await run(scope("/api/v1/assets", 11), [b"x" * 11])
    assert other[0]["status"] == 200


async def test_csv_numeric_json_bounds_and_parsing_regressions(client, monkeypatch):
    await register(client)
    asset_headers = CSV_IMPORT_HEADERS["assets"]
    huge = "9" * 5000
    assets_csv = csv_bytes(
        asset_headers,
        [
            {"category": "cash", "name": "Huge int", "invested_paise": huge},
            {
                "category": "cash",
                "name": "Over int64",
                "invested_paise": "9223372036854775808",
            },
            {"category": "cash", "name": "Deep JSON", "details": "[" * 10_000 + "]" * 10_000},
            {"category": "cash", "name": "Infinite JSON", "details": '{"x": 1e400}'},
            {
                "category": "cash",
                "name": "Bool share",
                "owner_allocations": '{"Alex": true}',
            },
            {
                "category": "cash",
                "name": "Float share",
                "owner_allocations": '{"Alex": 100.0}',
            },
            {
                "category": "cash",
                "name": "String share",
                "owner_allocations": '{"Alex": "100"}',
            },
            {"category": "cash", "name": "Unicode int", "invested_paise": "١٢٣"},
        ],
    )
    preview = await post_csv(client, "assets", assets_csv, dry_run=True)
    assert preview.status_code == 200, preview.text
    body = preview.json()
    assert body["valid"] is False
    assert body["total_rows"] == 8
    assert body["counts"] == {}
    assert (await client.get("/api/v1/assets?status=all")).json() == []
    locations = {(issue["row"], issue["column"]): issue["message"] for issue in body["errors"]}
    assert "too large" in locations[(2, "invested_paise")]
    assert "at most" in locations[(3, "invested_paise")]
    assert "too deep" in locations[(4, "details")]
    assert "finite" in locations[(5, "details")]
    for row_number in (6, 7, 8):
        assert "integer percentage" in locations[(row_number, "owner_allocations")]
    assert "must be an integer" in locations[(9, "invested_paise")]
    assert all(len(issue["message"]) < 400 for issue in body["errors"])

    income_csv = csv_bytes(
        CSV_IMPORT_HEADERS["income"],
        [{"month": "٢٠٢٦-12", "owner": "Alex", "take_home_paise": "١٢٣"}],
    )
    preview = await post_csv(client, "income", income_csv, dry_run=True)
    assert preview.status_code == 200, preview.text
    income_errors = {(issue["row"], issue["column"]) for issue in preview.json()["errors"]}
    assert (2, "month") in income_errors
    assert (2, "take_home_paise") in income_errors
    assert (await client.get("/api/v1/income")).json() == []
    with pytest.raises(DomainError):
        validate_month("٢٠٢٦-12")

    too_long_csv = csv_bytes(
        CSV_IMPORT_HEADERS["loans"],
        [{"name": "Too Long", "principal_paise": "1000", "tenure_months": "1201"}],
    )
    preview = await post_csv(client, "loans", too_long_csv, dry_run=True)
    assert preview.status_code == 200, preview.text
    assert preview.json()["valid"] is False
    tenure_errors = [
        issue for issue in preview.json()["errors"] if issue["column"] == "tenure_months"
    ]
    assert tenure_errors and "at most" in tenure_errors[0]["message"]

    monkeypatch.setattr(csv_import, "MAX_CSV_SCHEDULE_LINES", 12)
    loans_csv = csv_bytes(
        CSV_IMPORT_HEADERS["loans"],
        [
            {
                "name": "Loan 1",
                "principal_paise": "120000",
                "annual_rate_pct": "0",
                "tenure_months": "12",
                "first_due_on": "2026-01-05",
                "opening_paid_instalments": "0",
            },
            {
                "name": "Loan 2",
                "principal_paise": "120000",
                "annual_rate_pct": "0",
                "tenure_months": "12",
                "first_due_on": "2026-01-05",
                "opening_paid_instalments": "0",
            },
        ],
    )
    preview = await post_csv(client, "loans", loans_csv, dry_run=True)
    assert preview.status_code == 200, preview.text
    body = preview.json()
    assert body["valid"] is False
    assert body["counts"] == {"loans": 1}
    assert (3, "tenure_months") in {
        (issue["row"], issue["column"]) for issue in body["errors"]
    }
    assert (await client.get("/api/v1/loans?status=all")).json() == []
    commit = await post_csv(client, "loans", loans_csv, dry_run=False)
    assert commit.status_code == 400
    assert (await client.get("/api/v1/loans?status=all")).json() == []


async def test_income_csv_unassigned_upsert_and_in_file_duplicates(client, session):
    await register(client)
    seed = await client.put(
        "/api/v1/income/2026-10",
        json={"take_home_paise": 100},
        headers=csrf(client),
    )
    assert seed.status_code == 200, seed.text
    headers = CSV_IMPORT_HEADERS["income"]

    duplicate_csv = csv_bytes(
        headers,
        [
            {"month": "2026-10", "owner": "", "take_home_paise": "200"},
            {"month": "2026-10", "owner": "", "take_home_paise": "300"},
        ],
    )
    preview = await post_csv(client, "income", duplicate_csv, dry_run=True)
    assert preview.status_code == 200, preview.text
    body = preview.json()
    assert body["valid"] is False
    assert body["counts"] == {"income_records": 1}
    assert (3, "month") in {(issue["row"], issue["column"]) for issue in body["errors"]}
    income = (await client.get("/api/v1/income")).json()
    assert len(income) == 1
    assert income[0]["owner"] is None and income[0]["take_home_paise"] == 100

    failed_commit = await post_csv(client, "income", duplicate_csv, dry_run=False)
    assert failed_commit.status_code == 400
    assert "row 3" in failed_commit.json()["detail"]
    assert (await client.get("/api/v1/income")).json()[0]["take_home_paise"] == 100

    single_csv = csv_bytes(
        headers,
        [{"month": "2026-10", "owner": "", "take_home_paise": "200"}],
    )
    preview = await post_csv(client, "income", single_csv, dry_run=True)
    assert preview.status_code == 200, preview.text
    body = preview.json()
    assert body["valid"] is True
    assert body["counts"] == {"income_records": 1}
    assert len(body["warnings"]) == 1
    assert body["warnings"][0]["row"] == 2
    assert (await client.get("/api/v1/income")).json()[0]["take_home_paise"] == 100

    commit = await post_csv(client, "income", single_csv, dry_run=False)
    assert commit.status_code == 200, commit.text
    income = (await client.get("/api/v1/income")).json()
    assert len(income) == 1
    assert income[0] == {"month": "2026-10", "owner": None, "take_home_paise": 200}
    income_updates = await session.scalar(
        select(func.count())
        .select_from(ActivityEvent)
        .where(ActivityEvent.action == "income.updated")
    )
    assert income_updates == 1  # only the initial PUT; CSV upsert suppresses per-row audit


async def test_csv_row_limit_boundary_and_end_to_end_body_limit(client):
    await register(client)
    header = b"category,name\n"
    headers, rows = csv_import._read_csv(header + b"cash,X\n" * 5000, "assets")
    assert headers == CSV_IMPORT_HEADERS["assets"][:2]
    assert len(rows) == 5000
    with pytest.raises(DomainError, match="too many rows"):
        csv_import._read_csv(header + b"cash,X\n" * 5001, "assets")

    boundary = await post_csv(client, "assets", header + b"cash,\n" * 5000, dry_run=True)
    assert boundary.status_code == 200, boundary.text
    assert boundary.json()["total_rows"] == 5000
    assert boundary.json()["invalid_rows"] == 5000

    rejected = await post_csv(client, "assets", header + b"cash,X\n" * 5001, dry_run=True)
    assert rejected.status_code == 400
    assert "too many rows" in rejected.json()["detail"]

    async def chunks():
        chunk = b"x" * (1024 * 1024)
        for _ in range(11):
            yield chunk

    response = await client.post(
        "/api/v1/import/assets.csv?dry_run=true",
        content=chunks(),
        headers={**csrf(client), "Content-Type": "text/csv"},
    )
    assert response.status_code == 413
    assert response.json()["detail"] == "Request body too large"


async def test_csv_field_limit_scanner_matches_csv_quoting(client):
    await register(client)
    bypass = b"category,name\n" + b'a"' + b",x" * 65 + b"\n"
    with pytest.raises(DomainError, match="too many columns"):
        csv_import._read_csv(bypass, "assets")
    rejected = await post_csv(client, "assets", bypass, dry_run=True)
    assert rejected.status_code == 400
    assert "too many columns" in rejected.json()["detail"]

    quoted_commas = b",".join([b"x"] * 71)  # 70 commas inside one quoted field
    valid = b'category,name,notes\ncash,5" pipe,"' + quoted_commas + b'"\n'
    headers, rows = csv_import._read_csv(valid, "assets")
    assert headers == ["category", "name", "notes"]
    assert len(rows) == 1
    cells = rows[0][1]
    assert isinstance(cells, list)
    assert cells == ["cash", '5" pipe', quoted_commas.decode()]

    preview = await post_csv(client, "assets", valid, dry_run=True)
    assert preview.status_code == 200, preview.text
    assert preview.json()["valid"] is True
    assert preview.json()["counts"] == {"assets": 1}
    commit = await post_csv(client, "assets", valid, dry_run=False)
    assert commit.status_code == 200, commit.text
    assets = (await client.get("/api/v1/assets?status=all")).json()
    assert assets[0]["name"] == '5" pipe'
    assert assets[0]["notes"] == quoted_commas.decode()

    escaped = b'category,name,notes\ncash,Wallet,"line ""quoted""\nnext, line"\n'
    headers, rows = csv_import._read_csv(escaped, "assets")
    assert headers == ["category", "name", "notes"]
    assert rows == [(2, ["cash", "Wallet", 'line "quoted"\nnext, line'])]


async def test_loan_schedule_budget_accounts_for_gold_and_opening_paid(client, monkeypatch):
    await register(client)
    monkeypatch.setattr(csv_import, "MAX_CSV_SCHEDULE_LINES", 3)
    content = csv_bytes(
        CSV_IMPORT_HEADERS["loans"],
        [
            {
                "type": "gold",
                "name": "Gold Loan",
                "principal_paise": "5000000",
                "annual_rate_pct": "9.5",
                "tenure_months": "1200",
                "start_on": "2026-09-01",
                "maturity_on": "2027-08-01",
            },
            {
                "type": "personal",
                "name": "Personal Loan",
                "principal_paise": "120000",
                "annual_rate_pct": "0",
                "tenure_months": "12",
                "opening_paid_instalments": "9",
                "first_due_on": "2027-01-05",
            },
        ],
    )
    preview = await post_csv(client, "loans", content, dry_run=True)
    assert preview.status_code == 200, preview.text
    assert preview.json()["valid"] is True
    assert preview.json()["counts"] == {"loans": 2}

    commit = await post_csv(client, "loans", content, dry_run=False)
    assert commit.status_code == 200, commit.text
    loans = (await client.get("/api/v1/loans?status=all")).json()
    assert len(loans) == 2
    gold = next(loan for loan in loans if loan["type"] == "gold")
    assert gold["tenure_months"] == 0
    assert (await client.get(f"/api/v1/loans/{gold['id']}/schedule")).json() == []
    personal = next(loan for loan in loans if loan["type"] == "personal")
    schedule = (await client.get(f"/api/v1/loans/{personal['id']}/schedule")).json()
    assert len(schedule) == 3
