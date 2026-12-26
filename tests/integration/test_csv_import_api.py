"""API tests for CSV templates and dry-run/commit CSV import."""

from __future__ import annotations

import csv
import io
from datetime import timedelta

import httpx
import pytest
from httpx import ASGITransport
from sqlalchemy import func, select

from wealthtracker.auth.passwords import hash_password
from wealthtracker.domain.dates import add_months, business_today
from wealthtracker.main import app
from wealthtracker.models import (
    ActivityEvent,
    Asset,
    AssetValuation,
    Household,
    InsurancePolicy,
    LoanPayment,
    Owner,
    PremiumPayment,
    User,
)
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


async def api_post(client, path: str, payload: dict):
    response = await client.post(path, json=payload, headers=csrf(client))
    assert response.status_code == 200, response.text
    return response.json()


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


async def test_history_csv_templates_headers_and_auth(client):
    await register(client)
    expected = {
        "owners": ["name", "active"],
        "valuations": ["asset_name", "on", "value_paise", "source", "note"],
        "loan_payments": [
            "loan_name",
            "on",
            "amount_paise",
            "principal_paise",
            "interest_paise",
            "fees_paise",
            "mode",
            "note",
            "is_prepayment",
        ],
        "premiums": ["policy_name", "on", "amount_paise", "period_covered", "note"],
    }
    for module, headers in expected.items():
        assert CSV_IMPORT_HEADERS[module] == headers
        response = await client.get(f"/api/v1/import/{module}/template.csv")
        assert response.status_code == 200, response.text
        assert f'filename="wealth-tracker-{module}-template.csv"' in response.headers[
            "content-disposition"
        ]
        assert response.text == ",".join(f'"{header}"' for header in headers) + "\n"
        assert list(csv.reader(io.StringIO(response.text))) == [headers]

    async with httpx.AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as anonymous:
        for module in expected:
            assert (
                await anonymous.get(f"/api/v1/import/{module}/template.csv")
            ).status_code == 401
            assert (
                await anonymous.post(
                    f"/api/v1/import/{module}.csv",
                    content=(",".join(f'"{col}"' for col in CSV_IMPORT_HEADERS[module]) + "\n").encode(),
                    headers={"Content-Type": "text/csv"},
                )
            ).status_code == 401


async def test_owners_csv_preview_commit_duplicates_and_validation(client, session):
    await register(client)
    headers = CSV_IMPORT_HEADERS["owners"]
    content = csv_bytes(
        headers,
        [
            {"name": "Sam", "active": "false"},
            {"name": "Jordan", "active": ""},
        ],
    )
    preview = await post_csv(client, "owners", content, dry_run=True)
    assert preview.status_code == 200, preview.text
    body = preview.json()
    assert body["valid"] is True
    assert body["counts"] == {"owners": 2}
    assert body["warnings"] == [] and body["errors"] == []
    assert [owner["name"] for owner in (await client.get("/api/v1/owners")).json()] == ["Alex"]
    assert (
        await session.scalar(
            select(func.count())
            .select_from(ActivityEvent)
            .where(ActivityEvent.action == "import.completed")
        )
    ) == 0

    commit = await post_csv(client, "owners", content, dry_run=False)
    assert commit.status_code == 200, commit.text
    assert commit.json()["counts"] == {"owners": 2}
    owners = {row["name"]: row["active"] for row in (await client.get("/api/v1/owners")).json()}
    assert owners == {"Alex": True, "Sam": False, "Jordan": True}
    events = (
        (await session.execute(select(ActivityEvent).where(ActivityEvent.action == "import.completed")))
        .scalars()
        .all()
    )
    assert len(events) == 1
    assert events[0].after_json["module"] == "owners"
    assert events[0].after_json["imported"] == {"owners": 2}
    assert (
        await session.scalar(
            select(func.count()).select_from(ActivityEvent).where(ActivityEvent.action == "owner.created")
        )
    ) == 0

    # Existing names are rejected case-insensitively; the same file cannot be re-imported.
    duplicate = await post_csv(client, "owners", content, dry_run=True)
    assert duplicate.status_code == 200, duplicate.text
    body = duplicate.json()
    assert body["valid"] is False
    assert body["counts"] == {}
    assert {(issue["row"], issue["column"]) for issue in body["errors"]} == {
        (2, "name"),
        (3, "name"),
    }
    assert all("already exists" in issue["message"] for issue in body["errors"])
    failed = await post_csv(client, "owners", content, dry_run=False)
    assert failed.status_code == 400
    assert "row 2" in failed.json()["detail"]

    # Duplicate names within one file roll back atomically.
    in_file_duplicate = csv_bytes(
        headers, [{"name": "Casey"}, {"name": "casey"}]
    )
    preview = await post_csv(client, "owners", in_file_duplicate, dry_run=True)
    body = preview.json()
    assert body["valid"] is False
    assert body["counts"] == {"owners": 1}
    assert (3, "name") in {(issue["row"], issue["column"]) for issue in body["errors"]}
    failed = await post_csv(client, "owners", in_file_duplicate, dry_run=False)
    assert failed.status_code == 400
    assert "Casey" not in [row["name"] for row in (await client.get("/api/v1/owners")).json()]

    invalid = csv_bytes(
        headers,
        [
            {"name": "", "active": "maybe"},
            {"name": "x" * 81, "active": "TRUE"},
            {"name": "Valid", "active": "true"},
        ],
    )
    preview = await post_csv(client, "owners", invalid, dry_run=True)
    body = preview.json()
    assert body["valid"] is False
    assert body["counts"] == {"owners": 1}
    locations = {(issue["row"], issue["column"]): issue["message"] for issue in body["errors"]}
    assert locations[(2, "name")] == "is required"
    assert locations[(2, "active")] == "must be true or false"
    assert "at most 80" in locations[(3, "name")]
    assert locations[(3, "active")] == "must be true or false"
    assert (await post_csv(client, "owners", invalid, dry_run=False)).status_code == 400
    assert "Valid" not in [row["name"] for row in (await client.get("/api/v1/owners")).json()]

    missing = await post_csv(client, "owners", "active\nfalse\n", dry_run=True)
    assert missing.status_code == 400
    assert "Missing required CSV column" in missing.json()["detail"]
    unknown = await post_csv(client, "owners", "name,extra\nSam,x\n", dry_run=True)
    assert unknown.status_code == 400
    assert "Unexpected CSV column" in unknown.json()["detail"]


async def test_valuations_csv_preview_commit_validation_and_atomic(client, session):
    await register(client)
    home = await api_post(
        client,
        "/api/v1/assets",
        {
            "category": "real_estate",
            "name": "Home",
            "invested_paise": 100000,
            "current_value_paise": 200000,
            "acquired_on": "2020-04-01",
            "valuation_on": "2025-12-31",
            "owner_allocations": {"Alex": 100},
        },
    )
    wallet = await api_post(
        client,
        "/api/v1/assets",
        {
            "category": "cash",
            "name": "Wallet",
            "invested_paise": 1000,
            "current_value_paise": 1000,
        },
    )
    duplicate = await api_post(
        client,
        "/api/v1/assets",
        {"category": "cash", "name": "Duplicate", "invested_paise": 10, "current_value_paise": 10},
    )
    business = await api_post(
        client,
        "/api/v1/assets",
        {"category": "business", "name": "Shop", "owner_allocations": {"Alex": 100}},
    )
    investments = await api_post(
        client,
        "/api/v1/assets",
        {
            "category": "stocks",
            "name": "Index",
            "invested_paise": 1000,
            "current_value_paise": 1200,
            "acquired_on": "2024-01-10",
            "owner_allocations": {"Alex": 100},
        },
    )
    del duplicate, business, investments
    # Duplicate asset names are intentionally allowed by the asset API; reference resolution
    # must reject the ambiguity instead of picking one.
    await api_post(
        client,
        "/api/v1/assets",
        {"category": "cash", "name": "Duplicate", "invested_paise": 20, "current_value_paise": 20},
    )
    foreign = Household(name="Foreign Household")
    session.add(foreign)
    await session.flush()
    session.add(
        Asset(
            household_id=foreign.id,
            category="cash",
            name="Foreign Asset",
            owner_allocations={},
            invested_paise=10,
            current_value_paise=10,
        )
    )
    await session.commit()

    headers = CSV_IMPORT_HEADERS["valuations"]
    content = csv_bytes(
        headers,
        [
            {
                "asset_name": "Home",
                "on": "2026-01-15",
                "value_paise": "300000",
                "source": "manual",
                "note": "First valuation",
            },
            {
                "asset_name": "home",
                "on": "2026-02-15",
                "value_paise": "350000",
                "source": "import",
                "note": "",
            },
            {
                "asset_name": "Wallet",
                "on": "",
                "value_paise": "50000",
                "source": "",
                "note": "",
            },
        ],
        bom=True,
        crlf=True,
    )
    preview = await post_csv(client, "valuations", content, dry_run=True)
    assert preview.status_code == 200, preview.text
    body = preview.json()
    assert body["valid"] is True
    assert body["counts"] == {"valuations": 3}
    assert body["warnings"] == [] and body["errors"] == []
    assert (await client.get(f"/api/v1/assets/{home['id']}")).json()["current_value_paise"] == 200000
    assert (await client.get(f"/api/v1/assets/{home['id']}/valuations")).json() == []
    assert (await client.get(f"/api/v1/assets/{wallet['id']}/valuations")).json() == []
    assert await session.scalar(select(func.count()).select_from(AssetValuation)) == 0
    assert (
        await session.scalar(
            select(func.count())
            .select_from(ActivityEvent)
            .where(ActivityEvent.action == "import.completed")
        )
    ) == 0

    commit = await post_csv(client, "valuations", content, dry_run=False)
    assert commit.status_code == 200, commit.text
    assert commit.json()["counts"] == {"valuations": 3}
    home_after = (await client.get(f"/api/v1/assets/{home['id']}")).json()
    assert home_after["current_value_paise"] == 350000
    assert home_after["valuation_on"] == "2026-02-15"
    valuations = (await client.get(f"/api/v1/assets/{home['id']}/valuations")).json()
    assert [(row["on"], row["value_paise"], row["source"]) for row in valuations] == [
        ("2026-02-15", 350000, "import"),
        ("2026-01-15", 300000, "manual"),
    ]
    wallet_after = (await client.get(f"/api/v1/assets/{wallet['id']}")).json()
    assert wallet_after["current_value_paise"] == 50000
    assert wallet_after["valuation_on"] is not None
    wallet_vals = (await client.get(f"/api/v1/assets/{wallet['id']}/valuations")).json()
    assert len(wallet_vals) == 1 and wallet_vals[0]["source"] == "manual"
    events = (
        (await session.execute(select(ActivityEvent).where(ActivityEvent.action == "import.completed")))
        .scalars()
        .all()
    )
    assert len(events) == 1
    assert events[0].after_json["imported"] == {"valuations": 3}
    assert (
        await session.scalar(
            select(func.count()).select_from(ActivityEvent).where(ActivityEvent.action == "asset.valued")
        )
    ) == 0

    mixed = csv_bytes(
        headers,
        [
            {"asset_name": "Wallet", "on": "2026-03-01", "value_paise": "60000"},
            {"asset_name": "Ghost", "on": "2026-03-01", "value_paise": "100"},
            {"asset_name": "Shop", "value_paise": "100"},
            {"asset_name": "Index", "value_paise": "100"},
            {"asset_name": "Duplicate", "value_paise": "100"},
            {"asset_name": "Foreign Asset", "value_paise": "100"},
            {"asset_name": "Home", "value_paise": "-1"},
            {"asset_name": "Home", "value_paise": "12.5"},
            {"asset_name": "Home", "on": "2026-13-01", "value_paise": "100"},
            {"asset_name": "Home", "value_paise": "9223372036854775808"},
            {"asset_name": "Home", "value_paise": "100", "source": "s" * 21},
            {"asset_name": "Home", "value_paise": "100", "note": "n" * 501},
            {"asset_name": "Home", "value_paise": "١٢٣"},
        ],
    )
    preview = await post_csv(client, "valuations", mixed, dry_run=True)
    assert preview.status_code == 200, preview.text
    body = preview.json()
    assert body["valid"] is False
    assert body["counts"] == {"valuations": 1}
    assert body["total_rows"] == 13
    locations = {(issue["row"], issue["column"]): issue["message"] for issue in body["errors"]}
    assert "not found" in locations[(3, "asset_name")]
    assert "not allowed" in locations[(4, "asset_name")] or "business" in locations[(4, "asset_name")]
    assert "investment ledger" in locations[(5, "asset_name")]
    assert "ambiguous" in locations[(6, "asset_name")]
    assert "not found" in locations[(7, "asset_name")]
    assert locations[(8, "value_paise")] == "cannot be negative"
    assert locations[(9, "value_paise")] == "must be an integer"
    assert locations[(10, "on")] == "must be an ISO date (YYYY-MM-DD)"
    assert "at most" in locations[(11, "value_paise")]
    assert "at most 20" in locations[(12, "source")]
    assert "at most 500" in locations[(13, "note")]
    assert locations[(14, "value_paise")] == "must be an integer"
    failed = await post_csv(client, "valuations", mixed, dry_run=False)
    assert failed.status_code == 400
    assert "row 8" in failed.json()["detail"]
    assert (await client.get(f"/api/v1/assets/{wallet['id']}")).json()["current_value_paise"] == 50000
    assert len((await client.get(f"/api/v1/assets/{wallet['id']}/valuations")).json()) == 1
    assert (
        await session.scalar(
            select(func.count())
            .select_from(ActivityEvent)
            .where(ActivityEvent.action == "import.completed")
        )
    ) == 1

    # A semantically invalid row rolls back a valid row in the same commit transaction.
    semantic_failure = csv_bytes(
        headers,
        [
            {"asset_name": "Wallet", "on": "2026-03-01", "value_paise": "61000"},
            {"asset_name": "Shop", "value_paise": "100"},
        ],
    )
    preview = await post_csv(client, "valuations", semantic_failure, dry_run=True)
    assert preview.status_code == 200, preview.text
    body = preview.json()
    assert body["valid"] is False
    assert body["counts"] == {"valuations": 1}
    assert (3, "asset_name") in {(issue["row"], issue["column"]) for issue in body["errors"]}
    failed = await post_csv(client, "valuations", semantic_failure, dry_run=False)
    assert failed.status_code == 400
    assert "row 3" in failed.json()["detail"]
    assert (await client.get(f"/api/v1/assets/{wallet['id']}")).json()["current_value_paise"] == 50000
    assert len((await client.get(f"/api/v1/assets/{wallet['id']}/valuations")).json()) == 1
    assert (
        await session.scalar(
            select(func.count())
            .select_from(ActivityEvent)
            .where(ActivityEvent.action == "import.completed")
        )
    ) == 1

    # Missing required columns and short rows are rejected with clear diagnostics.
    missing = await post_csv(client, "valuations", "asset_name,on\nHome,2026-01-01\n", dry_run=True)
    assert missing.status_code == 400 and "Missing required" in missing.json()["detail"]
    short = await post_csv(
        client, "valuations", "asset_name,on,value_paise\nHome,2026-01-01\n", dry_run=True
    )
    assert short.status_code == 200
    body = short.json()
    assert body["valid"] is False
    assert body["errors"][0]["row"] == 2 and body["errors"][0]["column"] is None
    assert "row has 2 columns; expected 3" in body["errors"][0]["message"]


async def test_loan_payments_csv_preview_commit_prepayments_and_atomic(client, session):
    await register(client)
    car = await api_post(
        client,
        "/api/v1/loans",
        {
            "name": "Car Loan",
            "type": "personal",
            "lender": "Bank A",
            "owner": "Alex",
            "principal_paise": 1200000,
            "annual_rate_pct": "10",
            "tenure_months": 12,
            "first_due_on": "2026-01-05",
            "opening_paid_instalments": 0,
        },
    )
    schedule = (await client.get(f"/api/v1/loans/{car['id']}/schedule")).json()
    gold = await api_post(
        client,
        "/api/v1/loans",
        {
            "name": "Gold Loan",
            "type": "gold",
            "principal_paise": 5000000,
            "annual_rate_pct": "9.5",
            "start_on": "2026-01-01",
            "maturity_on": "2026-12-01",
        },
    )
    duplicate_one = await api_post(
        client,
        "/api/v1/loans",
        {"name": "Shared Loan", "principal_paise": 100000, "tenure_months": 0},
    )
    await api_post(
        client,
        "/api/v1/loans",
        {"name": "Shared Loan", "principal_paise": 100000, "tenure_months": 0},
    )
    closed = await api_post(
        client,
        "/api/v1/loans",
        {
            "name": "Old Loan",
            "principal_paise": 100000,
            "annual_rate_pct": "0",
            "tenure_months": 1,
            "first_due_on": "2026-01-05",
            "opening_paid_instalments": 0,
        },
    )
    closed_response = await client.post(
        f"/api/v1/loans/{closed['id']}/close",
        json={"on": "2026-01-05", "closure_type": "normal"},
        headers=csrf(client),
    )
    assert closed_response.status_code == 200, closed_response.text
    del duplicate_one
    car_before = (await client.get(f"/api/v1/loans/{car['id']}")).json()

    headers = CSV_IMPORT_HEADERS["loan_payments"]
    content = csv_bytes(
        headers,
        [
            {
                "loan_name": "Car Loan",
                "on": "2026-01-05",
                "amount_paise": str(schedule[0]["emi_paise"]),
                "fees_paise": "100",
                "mode": "UPI",
                "note": "First EMI",
            },
            {
                "loan_name": "car loan",
                "on": "2026-02-05",
                "amount_paise": str(schedule[1]["emi_paise"]),
                "principal_paise": str(schedule[1]["principal_paise"]),
                "interest_paise": str(schedule[1]["interest_paise"]),
                "mode": "NEFT",
                "is_prepayment": "false",
            },
            {
                "loan_name": "Gold Loan",
                "on": "2026-01-10",
                "amount_paise": "100000",
                "note": "Part payment",
            },
        ],
    )
    preview = await post_csv(client, "loan_payments", content, dry_run=True)
    assert preview.status_code == 200, preview.text
    body = preview.json()
    assert body["valid"] is True
    assert body["counts"] == {"loan_payments": 3}
    assert body["warnings"] == [] and body["errors"] == []
    assert (await client.get(f"/api/v1/loans/{car['id']}/payments")).json() == []
    assert (await client.get(f"/api/v1/loans/{gold['id']}/payments")).json() == []
    car_preview = (await client.get(f"/api/v1/loans/{car['id']}")).json()
    assert car_preview["outstanding_principal_paise"] == car_before["outstanding_principal_paise"]
    assert car_preview["remaining_total_paise"] == car_before["remaining_total_paise"]
    assert await session.scalar(select(func.count()).select_from(LoanPayment)) == 0

    commit = await post_csv(client, "loan_payments", content, dry_run=False)
    assert commit.status_code == 200, commit.text
    assert commit.json()["counts"] == {"loan_payments": 3}
    car_payments = (await client.get(f"/api/v1/loans/{car['id']}/payments")).json()
    assert len(car_payments) == 2
    by_date = {row["on"]: row for row in car_payments}
    assert by_date["2026-01-05"]["amount_paise"] == schedule[0]["emi_paise"]
    assert by_date["2026-01-05"]["principal_paise"] == schedule[0]["principal_paise"]
    assert by_date["2026-01-05"]["interest_paise"] == schedule[0]["interest_paise"]
    assert by_date["2026-01-05"]["fees_paise"] == 100
    assert by_date["2026-01-05"]["mode"] == "UPI"
    assert by_date["2026-02-05"]["principal_paise"] == schedule[1]["principal_paise"]
    assert by_date["2026-02-05"]["interest_paise"] == schedule[1]["interest_paise"]
    assert by_date["2026-02-05"]["is_prepayment"] is False
    assert by_date["2026-01-05"]["split_explicit"] is False
    assert by_date["2026-02-05"]["split_explicit"] is True
    car_after = (await client.get(f"/api/v1/loans/{car['id']}")).json()
    assert car_after["outstanding_principal_paise"] == (
        car_before["outstanding_principal_paise"]
        - schedule[0]["principal_paise"]
        - schedule[1]["principal_paise"]
    )
    assert car_after["remaining_total_paise"] == (
        car_before["remaining_total_paise"]
        - schedule[0]["emi_paise"]
        - schedule[1]["emi_paise"]
    )
    gold_payments = (await client.get(f"/api/v1/loans/{gold['id']}/payments")).json()
    assert len(gold_payments) == 1
    assert gold_payments[0]["amount_paise"] == 100000
    assert gold_payments[0]["principal_paise"] + gold_payments[0]["interest_paise"] == 100000
    assert gold_payments[0]["fees_paise"] == 0
    events = (
        (await session.execute(select(ActivityEvent).where(ActivityEvent.action == "import.completed")))
        .scalars()
        .all()
    )
    assert len(events) == 1
    assert events[0].after_json["imported"] == {"loan_payments": 3}
    for hidden in ("loan.payment", "loan.prepayment"):
        assert (
            await session.scalar(
                select(func.count())
                .select_from(ActivityEvent)
                .where(ActivityEvent.action == hidden)
            )
        ) == 0

    mixed = csv_bytes(
        headers,
        [
            {"loan_name": "Car Loan", "on": "2026-03-05", "amount_paise": str(schedule[2]["emi_paise"])},
            {"loan_name": "Ghost Loan", "amount_paise": "100"},
            {"loan_name": "Shared Loan", "amount_paise": "100"},
            {"loan_name": "Old Loan", "amount_paise": "100"},
            {"loan_name": "Car Loan", "amount_paise": "-1"},
            {"loan_name": "Car Loan", "amount_paise": "0"},
            {"loan_name": "Car Loan", "amount_paise": "100", "principal_paise": "50"},
            {
                "loan_name": "Car Loan",
                "amount_paise": "100",
                "principal_paise": "90",
                "interest_paise": "20",
            },
            {"loan_name": "Gold Loan", "on": "2999-01-01", "amount_paise": "100"},
            {"loan_name": "Car Loan", "amount_paise": "100", "is_prepayment": "yes"},
            {"loan_name": "Car Loan", "amount_paise": "100", "mode": "m" * 41},
            {
                "loan_name": "Car Loan",
                "amount_paise": "100",
                "fees_paise": "1",
                "is_prepayment": "true",
            },
            {
                "loan_name": "Car Loan",
                "amount_paise": "100",
                "principal_paise": "99",
                "interest_paise": "0",
                "is_prepayment": "true",
            },
            {
                "loan_name": "Car Loan",
                "amount_paise": "100",
                "is_prepayment": "true",
                "mode": "bogus",
            },
            {"loan_name": "Car Loan", "amount_paise": "١٠٠"},
        ],
    )
    preview = await post_csv(client, "loan_payments", mixed, dry_run=True)
    assert preview.status_code == 200, preview.text
    body = preview.json()
    assert body["valid"] is False
    assert body["counts"] == {"loan_payments": 1}
    assert body["total_rows"] == 15
    locations = {(issue["row"], issue["column"]): issue["message"] for issue in body["errors"]}
    assert "not found" in locations[(3, "loan_name")]
    assert "ambiguous" in locations[(4, "loan_name")]
    assert "loan is closed" in locations[(5, "loan_name")]
    assert locations[(6, "amount_paise")] == "cannot be negative"
    assert locations[(7, "amount_paise")] == "must be positive"
    assert "provided together" in locations[(8, "interest_paise")]
    assert "cannot exceed" in locations[(9, "principal_paise")]
    assert "future" in locations[(10, "on")]
    assert locations[(11, "is_prepayment")] == "must be true or false"
    assert "at most 40" in locations[(12, "mode")]
    assert "do not support fees" in locations[(13, "fees_paise")]
    assert "must equal amount_paise" in locations[(14, "principal_paise")]
    assert "reduce_tenure or reduce_emi" in locations[(15, "mode")]
    assert locations[(16, "amount_paise")] == "must be an integer"
    failed = await post_csv(client, "loan_payments", mixed, dry_run=False)
    assert failed.status_code == 400
    assert "row 6" in failed.json()["detail"]
    assert len((await client.get(f"/api/v1/loans/{car['id']}/payments")).json()) == 2
    car_still = (await client.get(f"/api/v1/loans/{car['id']}")).json()
    assert car_still["outstanding_principal_paise"] == car_after["outstanding_principal_paise"]
    assert (
        await session.scalar(
            select(func.count())
            .select_from(ActivityEvent)
            .where(ActivityEvent.action == "import.completed")
        )
    ) == 1

    # A semantically invalid payment rolls back the valid payment applied before it.
    semantic_failure = csv_bytes(
        headers,
        [
            {"loan_name": "Car Loan", "on": "2026-03-05", "amount_paise": str(schedule[2]["emi_paise"])},
            {"loan_name": "Old Loan", "amount_paise": "100"},
        ],
    )
    preview = await post_csv(client, "loan_payments", semantic_failure, dry_run=True)
    assert preview.status_code == 200, preview.text
    body = preview.json()
    assert body["valid"] is False
    assert body["counts"] == {"loan_payments": 1}
    assert (3, "loan_name") in {(issue["row"], issue["column"]) for issue in body["errors"]}
    failed = await post_csv(client, "loan_payments", semantic_failure, dry_run=False)
    assert failed.status_code == 400
    assert "row 3" in failed.json()["detail"]
    assert len((await client.get(f"/api/v1/loans/{car['id']}/payments")).json()) == 2
    car_still = (await client.get(f"/api/v1/loans/{car['id']}")).json()
    assert car_still["outstanding_principal_paise"] == car_after["outstanding_principal_paise"]
    assert car_still["remaining_total_paise"] == car_after["remaining_total_paise"]
    assert (
        await session.scalar(
            select(func.count())
            .select_from(ActivityEvent)
            .where(ActivityEvent.action == "import.completed")
        )
    ) == 1

    # Prepayment rows recast regular-loan schedules; gold prepayments remain interest-first.
    prepayment_headers = headers
    prepay_csv = csv_bytes(
        prepayment_headers,
        [
            {
                "loan_name": "Car Loan",
                "on": "2026-03-05",
                "amount_paise": "100000",
                "principal_paise": "100000",
                "interest_paise": "0",
                "mode": "reduce_tenure",
                "note": "Bonus prepayment",
                "is_prepayment": "true",
            },
            {
                "loan_name": "Gold Loan",
                "on": "2026-01-11",
                "amount_paise": "50000",
                "is_prepayment": "true",
            },
        ],
    )
    preview = await post_csv(client, "loan_payments", prepay_csv, dry_run=True)
    assert preview.status_code == 200, preview.text
    assert preview.json()["valid"] is True
    assert preview.json()["counts"] == {"loan_payments": 2}
    assert len((await client.get(f"/api/v1/loans/{car['id']}/payments")).json()) == 2
    commit = await post_csv(client, "loan_payments", prepay_csv, dry_run=False)
    assert commit.status_code == 200, commit.text
    car_payments = (await client.get(f"/api/v1/loans/{car['id']}/payments")).json()
    assert len(car_payments) == 3
    prepayment = next(row for row in car_payments if row["is_prepayment"])
    assert prepayment["principal_paise"] == 100000 and prepayment["interest_paise"] == 0
    assert prepayment["mode"] == "reduce_tenure"
    gold_payments = (await client.get(f"/api/v1/loans/{gold['id']}/payments")).json()
    assert len(gold_payments) == 2
    assert any(row["is_prepayment"] for row in gold_payments)
    prepayment_events = (
        (await session.execute(select(ActivityEvent).where(ActivityEvent.action == "import.completed")))
        .scalars()
        .all()
    )
    assert len(prepayment_events) == 2
    assert (
        await session.scalar(
            select(func.count()).select_from(ActivityEvent).where(ActivityEvent.action == "loan.prepayment")
        )
    ) == 0

    # Re-importing a payment CSV appends another payment for the next scheduled instalment.
    single = csv_bytes(
        headers,
        [{"loan_name": "Car Loan", "on": "2026-04-05", "amount_paise": "100"}],
    )
    first = await post_csv(client, "loan_payments", single, dry_run=False)
    second = await post_csv(client, "loan_payments", single, dry_run=False)
    assert first.status_code == 200 and second.status_code == 200
    assert len((await client.get(f"/api/v1/loans/{car['id']}/payments")).json()) == 5


async def test_premiums_csv_preview_commit_validation_and_atomic(client, session):
    await register(client)
    policy = await api_post(
        client,
        "/api/v1/insurance-policies",
        {
            "name": "Term Life",
            "category": "life",
            "owner": "Alex",
            "insurer": "Life Insurer",
            "policy_no": "LP-1",
            "premium_paise": 2500000,
            "frequency": "annual",
            "next_due_on": "2027-01-10",
        },
    )
    no_due = await api_post(
        client,
        "/api/v1/insurance-policies",
        {"name": "No Due", "category": "health", "premium_paise": 1000},
    )
    await api_post(
        client,
        "/api/v1/insurance-policies",
        {"name": "Duplicate Policy", "category": "life", "premium_paise": 1000},
    )
    await api_post(
        client,
        "/api/v1/insurance-policies",
        {"name": "Duplicate Policy", "category": "life", "premium_paise": 1000},
    )

    headers = CSV_IMPORT_HEADERS["premiums"]
    content = csv_bytes(
        headers,
        [
            {
                "policy_name": "Term Life",
                "on": "2026-01-10",
                "amount_paise": "2500000",
                "period_covered": "2026",
                "note": "Annual premium",
            },
            {
                "policy_name": "term life",
                "on": "2026-06-10",
                "amount_paise": "100000",
                "period_covered": "H1",
            },
            {
                "policy_name": "No Due",
                "on": "2025-12-01",
                "amount_paise": "50000",
                "period_covered": "",
                "note": "",
            },
        ],
    )
    policy_before = (await client.get(f"/api/v1/insurance-policies/{policy['id']}")).json()
    preview = await post_csv(client, "premiums", content, dry_run=True)
    assert preview.status_code == 200, preview.text
    body = preview.json()
    assert body["valid"] is True
    assert body["counts"] == {"premium_payments": 3}
    assert body["warnings"] == [] and body["errors"] == []
    assert (await client.get(f"/api/v1/insurance-policies/{policy['id']}/premiums")).json() == []
    assert (await client.get(f"/api/v1/insurance-policies/{policy['id']}")).json()[
        "next_due_on"
    ] == policy_before["next_due_on"]
    assert await session.scalar(select(func.count()).select_from(PremiumPayment)) == 0

    commit = await post_csv(client, "premiums", content, dry_run=False)
    assert commit.status_code == 200, commit.text
    assert commit.json()["counts"] == {"premium_payments": 3}
    premiums = (await client.get(f"/api/v1/insurance-policies/{policy['id']}/premiums")).json()
    assert len(premiums) == 2
    by_period = {row["period_covered"]: row for row in premiums}
    assert by_period["2026"]["amount_paise"] == 2500000
    assert by_period["2026"]["note"] == "Annual premium"
    assert by_period["H1"]["amount_paise"] == 100000
    after_policy = (await client.get(f"/api/v1/insurance-policies/{policy['id']}")).json()
    assert after_policy["next_due_on"] == policy_before["next_due_on"] == "2027-01-10"
    no_due_premiums = (
        await client.get(f"/api/v1/insurance-policies/{no_due['id']}/premiums")
    ).json()
    assert len(no_due_premiums) == 1
    assert (await client.get(f"/api/v1/insurance-policies/{no_due['id']}")).json()[
        "next_due_on"
    ] is None
    events = (
        (await session.execute(select(ActivityEvent).where(ActivityEvent.action == "import.completed")))
        .scalars()
        .all()
    )
    assert len(events) == 1
    assert events[0].after_json["imported"] == {"premium_payments": 3}
    assert (
        await session.scalar(
            select(func.count()).select_from(ActivityEvent).where(ActivityEvent.action == "premium.paid")
        )
    ) == 0

    mixed = csv_bytes(
        headers,
        [
            {"policy_name": "No Due", "on": "2026-07-01", "amount_paise": "1000"},
            {"policy_name": "Ghost Policy", "amount_paise": "100"},
            {"policy_name": "Duplicate Policy", "amount_paise": "100"},
            {"policy_name": "Term Life", "amount_paise": "-1"},
            {"policy_name": "Term Life", "amount_paise": "0"},
            {"policy_name": "Term Life", "on": "2026-15-01", "amount_paise": "100"},
            {"policy_name": "Term Life", "amount_paise": "100", "period_covered": "p" * 121},
            {"policy_name": "Term Life", "amount_paise": "100", "note": "n" * 501},
            {"policy_name": "Term Life", "amount_paise": "٥٠"},
        ],
    )
    preview = await post_csv(client, "premiums", mixed, dry_run=True)
    assert preview.status_code == 200, preview.text
    body = preview.json()
    assert body["valid"] is False
    assert body["counts"] == {"premium_payments": 1}
    assert body["total_rows"] == 9
    locations = {(issue["row"], issue["column"]): issue["message"] for issue in body["errors"]}
    assert "not found" in locations[(3, "policy_name")]
    assert "ambiguous" in locations[(4, "policy_name")]
    assert locations[(5, "amount_paise")] == "cannot be negative"
    assert locations[(6, "amount_paise")] == "must be positive"
    assert locations[(7, "on")] == "must be an ISO date (YYYY-MM-DD)"
    assert "at most 120" in locations[(8, "period_covered")]
    assert "at most 500" in locations[(9, "note")]
    assert locations[(10, "amount_paise")] == "must be an integer"
    failed = await post_csv(client, "premiums", mixed, dry_run=False)
    assert failed.status_code == 400
    assert "row 5" in failed.json()["detail"]
    assert len((await client.get(f"/api/v1/insurance-policies/{no_due['id']}/premiums")).json()) == 1
    assert (
        await session.scalar(
            select(func.count())
            .select_from(ActivityEvent)
            .where(ActivityEvent.action == "import.completed")
        )
    ) == 1

    semantic_failure = csv_bytes(
        headers,
        [
            {"policy_name": "No Due", "amount_paise": "2000"},
            {"policy_name": "Duplicate Policy", "amount_paise": "100"},
        ],
    )
    preview = await post_csv(client, "premiums", semantic_failure, dry_run=True)
    assert preview.status_code == 200, preview.text
    body = preview.json()
    assert body["valid"] is False
    assert body["counts"] == {"premium_payments": 1}
    assert (3, "policy_name") in {(issue["row"], issue["column"]) for issue in body["errors"]}
    failed = await post_csv(client, "premiums", semantic_failure, dry_run=False)
    assert failed.status_code == 400
    assert "row 3" in failed.json()["detail"]
    assert len((await client.get(f"/api/v1/insurance-policies/{no_due['id']}/premiums")).json()) == 1
    assert (await client.get(f"/api/v1/insurance-policies/{no_due['id']}")).json()[
        "next_due_on"
    ] is None
    assert (
        await session.scalar(
            select(func.count())
            .select_from(ActivityEvent)
            .where(ActivityEvent.action == "import.completed")
        )
    ) == 1

    # Re-importing appends premium rows.
    again = await post_csv(
        client,
        "premiums",
        csv_bytes(headers, [{"policy_name": "No Due", "amount_paise": "2000"}]),
        dry_run=False,
    )
    assert again.status_code == 200
    assert len((await client.get(f"/api/v1/insurance-policies/{no_due['id']}/premiums")).json()) == 2


async def test_history_csv_tenant_isolation_and_csrf(client, session):
    await register(client)
    headers = csrf(client)
    asset = await api_post(
        client,
        "/api/v1/assets",
        {"category": "cash", "name": "Household A Cash", "invested_paise": 100, "current_value_paise": 100},
    )
    loan = await api_post(
        client,
        "/api/v1/loans",
        {
            "name": "Household A Loan",
            "principal_paise": 100000,
            "annual_rate_pct": "0",
            "tenure_months": 12,
            "first_due_on": "2026-01-05",
            "opening_paid_instalments": 0,
        },
    )
    policy = await api_post(
        client,
        "/api/v1/insurance-policies",
        {"name": "Household A Policy", "category": "life", "premium_paise": 100},
    )
    asset_a, loan_a, policy_a = asset, loan, policy

    # Missing/wrong CSRF and hostile Origin are rejected for every new module.
    for module in ("owners", "valuations", "loan_payments", "premiums"):
        template_body = ",".join(f'"{col}"' for col in CSV_IMPORT_HEADERS[module])
        missing_csrf = await client.post(
            f"/api/v1/import/{module}.csv?dry_run=true",
            content=template_body.encode(),
            headers={"Content-Type": "text/csv"},
        )
        assert missing_csrf.status_code == 403, (module, missing_csrf.text)
        wrong_csrf = await client.post(
            f"/api/v1/import/{module}.csv?dry_run=true",
            content=template_body.encode(),
            headers={"Content-Type": "text/csv", "X-CSRF-Token": "wrong"},
        )
        assert wrong_csrf.status_code == 403, (module, wrong_csrf.text)
        evil_origin = await client.post(
            f"/api/v1/import/{module}.csv?dry_run=true",
            content=template_body.encode(),
            headers={**headers, "Content-Type": "text/csv", "Origin": "https://evil.example"},
        )
        assert evil_origin.status_code == 403, (module, evil_origin.text)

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

    # The other household cannot resolve household A's asset/loan/policy names.
    for module, row, column in (
        ("valuations", {"asset_name": "Household A Cash", "value_paise": "200"}, "asset_name"),
        ("loan_payments", {"loan_name": "Household A Loan", "amount_paise": "100"}, "loan_name"),
        ("premiums", {"policy_name": "Household A Policy", "amount_paise": "100"}, "policy_name"),
    ):
        preview = await post_csv(
            client,
            module,
            csv_bytes(CSV_IMPORT_HEADERS[module], [row]),
            dry_run=True,
        )
        assert preview.status_code == 200, preview.text
        body = preview.json()
        assert body["valid"] is False
        assert (2, column) in {(issue["row"], issue["column"]) for issue in body["errors"]}
        assert "not found" in body["errors"][0]["message"]
        commit = await post_csv(
            client,
            module,
            csv_bytes(CSV_IMPORT_HEADERS[module], [row]),
            dry_run=False,
        )
        assert commit.status_code == 400
    assert await session.scalar(select(func.count()).select_from(AssetValuation)) == 0
    assert await session.scalar(select(func.count()).select_from(LoanPayment)) == 0
    assert await session.scalar(select(func.count()).select_from(PremiumPayment)) == 0

    today = business_today()
    other_asset = await api_post(
        client,
        "/api/v1/assets",
        {
            "category": "cash",
            "name": "Household A Cash",
            "invested_paise": 100,
            "current_value_paise": 500,
            "valuation_on": (today - timedelta(days=10)).isoformat(),
        },
    )
    other_loan = await api_post(
        client,
        "/api/v1/loans",
        {
            "name": "Household A Loan",
            "principal_paise": 100000,
            "annual_rate_pct": "0",
            "tenure_months": 12,
            "first_due_on": (today - timedelta(days=30)).isoformat(),
            "opening_paid_instalments": 0,
        },
    )
    other_policy = await api_post(
        client,
        "/api/v1/insurance-policies",
        {
            "name": "Household A Policy",
            "category": "life",
            "premium_paise": 100,
            "frequency": "annual",
            "next_due_on": add_months(today, 6).isoformat(),
        },
    )
    # Same parent names now exist in both households: imports must resolve only the
    # current household's records and never touch the other tenant's rows.
    for module, row in (
        (
            "valuations",
            {
                "asset_name": "Household A Cash",
                "on": today.isoformat(),
                "value_paise": "777",
            },
        ),
        (
            "loan_payments",
            {
                "loan_name": "Household A Loan",
                "on": (today - timedelta(days=10)).isoformat(),
                "amount_paise": "100",
            },
        ),
        (
            "premiums",
            {
                "policy_name": "Household A Policy",
                "on": (today - timedelta(days=60)).isoformat(),
                "amount_paise": "100",
            },
        ),
    ):
        commit = await post_csv(
            client,
            module,
            csv_bytes(CSV_IMPORT_HEADERS[module], [row]),
            dry_run=False,
        )
        assert commit.status_code == 200, (module, commit.text)
    assert (await client.get(f"/api/v1/assets/{other_asset['id']}")).json()[
        "current_value_paise"
    ] == 777
    assert len(
        (await client.get(f"/api/v1/assets/{other_asset['id']}/valuations")).json()
    ) == 1
    assert len(
        (await client.get(f"/api/v1/loans/{other_loan['id']}/payments")).json()
    ) == 1
    assert len(
        (
            await client.get(
                f"/api/v1/insurance-policies/{other_policy['id']}/premiums"
            )
        ).json()
    ) == 1

    # Owner names are scoped per household: the same name can be created in another tenant.
    owner_csv = csv_bytes(CSV_IMPORT_HEADERS["owners"], [{"name": "Alex"}])
    preview = await post_csv(client, "owners", owner_csv, dry_run=True)
    assert preview.status_code == 200 and preview.json()["valid"] is True
    commit = await post_csv(client, "owners", owner_csv, dry_run=False)
    assert commit.status_code == 200, commit.text
    names = [row["name"] for row in (await client.get("/api/v1/owners")).json()]
    assert names == ["Other", "Alex"]

    # Original household data was untouched.
    assert (await client.post("/api/v1/auth/logout", headers=csrf(client))).status_code == 200
    assert (
        await client.post(
            "/api/v1/auth/login", json={"email": "alex@example.com", "password": PASSWORD}
        )
    ).status_code == 200
    assert [row["name"] for row in (await client.get("/api/v1/owners")).json()] == ["Alex"]
    assert (await client.get("/api/v1/assets?status=all")).json()[0]["name"] == "Household A Cash"
    assert (await client.get(f"/api/v1/assets/{asset_a['id']}")).json()[
        "current_value_paise"
    ] == 100
    assert (await client.get(f"/api/v1/assets/{asset_a['id']}/valuations")).json() == []
    assert (await client.get(f"/api/v1/loans/{loan_a['id']}/payments")).json() == []
    assert (
        await client.get(f"/api/v1/insurance-policies/{policy_a['id']}/premiums")
    ).json() == []


async def test_history_csv_minimal_headers_malformed_and_row_limit(client, session, monkeypatch):
    await register(client)
    await api_post(
        client,
        "/api/v1/assets",
        {"category": "cash", "name": "Cash", "invested_paise": 100, "current_value_paise": 100},
    )
    await api_post(
        client,
        "/api/v1/loans",
        {"name": "Loan", "principal_paise": 100000, "annual_rate_pct": "0", "tenure_months": 0},
    )
    await api_post(
        client,
        "/api/v1/insurance-policies",
        {"name": "Policy", "category": "life", "premium_paise": 100},
    )

    # Optional columns may be omitted from uploaded headers for every new module.
    for module, content in (
        ("owners", "name\nNew Member\n"),
        ("valuations", "asset_name,value_paise\nCash,123\n"),
        ("loan_payments", "loan_name,amount_paise\nLoan,100\n"),
        ("premiums", "policy_name,amount_paise\nPolicy,100\n"),
    ):
        preview = await post_csv(client, module, content, dry_run=True)
        assert preview.status_code == 200, (module, preview.text)
        body = preview.json()
        assert body["valid"] is True, (module, body)
        assert sum(body["counts"].values()) == 1
        assert body["total_rows"] == 1
    assert [owner["name"] for owner in (await client.get("/api/v1/owners")).json()] == ["Alex"]
    assert await session.scalar(select(func.count()).select_from(AssetValuation)) == 0
    assert await session.scalar(select(func.count()).select_from(LoanPayment)) == 0
    assert await session.scalar(select(func.count()).select_from(PremiumPayment)) == 0

    malformed = await post_csv(
        client,
        "premiums",
        'policy_name,amount_paise\nPolicy,"100\n',
        dry_run=True,
    )
    assert malformed.status_code == 400
    assert "malformed csv" in malformed.json()["detail"].lower()

    too_many_fields = b"name,active\n" + b",".join([b"x"] * 65) + b"\n"
    field_error = await post_csv(client, "owners", too_many_fields, dry_run=True)
    assert field_error.status_code == 400
    assert "too many columns" in field_error.json()["detail"]

    monkeypatch.setattr(csv_import, "MAX_CSV_IMPORT_ROWS", 1)
    row_error = await post_csv(
        client,
        "owners",
        "name\nFirst\nSecond\n",
        dry_run=True,
    )
    assert row_error.status_code == 400
    assert "too many rows (max 1)" in row_error.json()["detail"]
    assert [owner["name"] for owner in (await client.get("/api/v1/owners")).json()] == ["Alex"]


async def test_valuations_csv_order_existing_newer_ties_and_inactive_assets(client, session):
    await register(client)
    today = business_today()
    headers = CSV_IMPORT_HEADERS["valuations"]

    descending = await api_post(
        client,
        "/api/v1/assets",
        {
            "category": "cash",
            "name": "Descending",
            "invested_paise": 100,
            "current_value_paise": 100,
            "valuation_on": (today - timedelta(days=100)).isoformat(),
        },
    )
    csv_rows = [
        {
            "asset_name": "Descending",
            "on": (today - timedelta(days=10)).isoformat(),
            "value_paise": "300000",
        },
        {
            "asset_name": "Descending",
            "on": (today - timedelta(days=20)).isoformat(),
            "value_paise": "250000",
        },
        {
            "asset_name": "Descending",
            "on": (today - timedelta(days=30)).isoformat(),
            "value_paise": "200000",
        },
    ]
    commit = await post_csv(client, "valuations", csv_bytes(headers, csv_rows), dry_run=False)
    assert commit.status_code == 200, commit.text
    assert commit.json()["counts"] == {"valuations": 3}
    desc_after = (await client.get(f"/api/v1/assets/{descending['id']}")).json()
    assert desc_after["current_value_paise"] == 300000
    assert desc_after["valuation_on"] == (today - timedelta(days=10)).isoformat()
    history = (await client.get(f"/api/v1/assets/{descending['id']}/valuations")).json()
    assert [(row["on"], row["value_paise"]) for row in history] == [
        ((today - timedelta(days=10)).isoformat(), 300000),
        ((today - timedelta(days=20)).isoformat(), 250000),
        ((today - timedelta(days=30)).isoformat(), 200000),
    ]

    existing_newer = await api_post(
        client,
        "/api/v1/assets",
        {
            "category": "cash",
            "name": "Existing Newer",
            "invested_paise": 100,
            "current_value_paise": 500000,
            "valuation_on": (today - timedelta(days=5)).isoformat(),
        },
    )
    older_csv = csv_bytes(
        headers,
        [
            {
                "asset_name": "Existing Newer",
                "on": (today - timedelta(days=20)).isoformat(),
                "value_paise": "100000",
            }
        ],
    )
    commit = await post_csv(client, "valuations", older_csv, dry_run=False)
    assert commit.status_code == 200, commit.text
    newer_after = (await client.get(f"/api/v1/assets/{existing_newer['id']}")).json()
    assert newer_after["current_value_paise"] == 500000
    assert newer_after["valuation_on"] == (today - timedelta(days=5)).isoformat()
    assert len(
        (await client.get(f"/api/v1/assets/{existing_newer['id']}/valuations")).json()
    ) == 1

    tie = await api_post(
        client,
        "/api/v1/assets",
        {
            "category": "cash",
            "name": "Same Date Tie",
            "invested_paise": 100,
            "current_value_paise": 100,
            "valuation_on": (today - timedelta(days=3)).isoformat(),
        },
    )
    tie_csv = csv_bytes(
        headers,
        [
            {
                "asset_name": "Same Date Tie",
                "on": (today - timedelta(days=3)).isoformat(),
                "value_paise": "150",
            },
            {
                "asset_name": "Same Date Tie",
                "on": (today - timedelta(days=3)).isoformat(),
                "value_paise": "170",
            },
        ],
    )
    commit = await post_csv(client, "valuations", tie_csv, dry_run=False)
    assert commit.status_code == 200, commit.text
    tie_after = (await client.get(f"/api/v1/assets/{tie['id']}")).json()
    assert tie_after["current_value_paise"] == 170
    assert tie_after["valuation_on"] == (today - timedelta(days=3)).isoformat()
    assert len((await client.get(f"/api/v1/assets/{tie['id']}/valuations")).json()) == 2

    archived = await api_post(
        client,
        "/api/v1/assets",
        {
            "category": "cash",
            "name": "Archived Asset",
            "invested_paise": 100,
            "current_value_paise": 100,
            "valuation_on": (today - timedelta(days=20)).isoformat(),
        },
    )
    archived_patch = await client.patch(
        f"/api/v1/assets/{archived['id']}",
        json={"status": "archived"},
        headers=csrf(client),
    )
    assert archived_patch.status_code == 200, archived_patch.text
    sold = await api_post(
        client,
        "/api/v1/assets",
        {
            "category": "cash",
            "name": "Sold Asset",
            "invested_paise": 100,
            "current_value_paise": 100,
            "valuation_on": (today - timedelta(days=20)).isoformat(),
        },
    )
    disposed = await client.post(
        f"/api/v1/assets/{sold['id']}/disposals",
        json={"proceeds_paise": 150, "on": today.isoformat()},
        headers=csrf(client),
    )
    assert disposed.status_code == 200, disposed.text
    inactive_baseline = {
        inactive["id"]: (await client.get(f"/api/v1/assets/{inactive['id']}")).json()
        for inactive in (archived, sold)
    }

    for inactive in (archived, sold):
        api_attempt = await client.post(
            f"/api/v1/assets/{inactive['id']}/valuations",
            json={"value_paise": 999, "on": today.isoformat()},
            headers=csrf(client),
        )
        assert api_attempt.status_code == 404, api_attempt.text
        assert "not active" in api_attempt.json()["detail"]
    inactive_csv = csv_bytes(
        headers,
        [
            {"asset_name": "Archived Asset", "value_paise": "999"},
            {"asset_name": "Sold Asset", "value_paise": "999"},
        ],
    )
    preview = await post_csv(client, "valuations", inactive_csv, dry_run=True)
    assert preview.status_code == 200, preview.text
    body = preview.json()
    assert body["valid"] is False
    assert body["counts"] == {}
    assert body["errors"][0]["column"] == "asset_name"
    assert "not active" in body["errors"][0]["message"]
    assert {(issue["row"], issue["column"]) for issue in body["errors"]} == {
        (2, "asset_name"),
        (3, "asset_name"),
    }
    failed = await post_csv(client, "valuations", inactive_csv, dry_run=False)
    assert failed.status_code == 400
    for inactive in (archived, sold):
        after = (await client.get(f"/api/v1/assets/{inactive['id']}")).json()
        assert after["current_value_paise"] == inactive_baseline[inactive["id"]][
            "current_value_paise"
        ]
        assert after["valuation_on"] == inactive_baseline[inactive["id"]]["valuation_on"]
        assert (
            await client.get(f"/api/v1/assets/{inactive['id']}/valuations")
        ).json() == []


async def test_loan_payments_csv_date_guards_prepayment_rollback_and_reduce_emi(
    client, session
):
    await register(client)
    today = business_today()
    headers = CSV_IMPORT_HEADERS["loan_payments"]

    guard_loan = await api_post(
        client,
        "/api/v1/loans",
        {
            "name": "Guard Loan",
            "type": "personal",
            "owner": "Alex",
            "principal_paise": 1200000,
            "annual_rate_pct": "10",
            "tenure_months": 12,
            "first_due_on": (today - timedelta(days=90)).isoformat(),
            "opening_paid_instalments": 0,
        },
    )
    order_loan = await api_post(
        client,
        "/api/v1/loans",
        {
            "name": "Order Loan",
            "type": "personal",
            "owner": "Alex",
            "principal_paise": 1200000,
            "annual_rate_pct": "10",
            "tenure_months": 12,
            "first_due_on": (today - timedelta(days=90)).isoformat(),
            "opening_paid_instalments": 0,
        },
    )
    before_detail = (await client.get(f"/api/v1/loans/{guard_loan['id']}")).json()
    before_schedule = (await client.get(f"/api/v1/loans/{guard_loan['id']}/schedule")).json()

    reduce_emi_csv = csv_bytes(
        headers,
        [
            {
                "loan_name": "Guard Loan",
                "on": (today - timedelta(days=5)).isoformat(),
                "amount_paise": "100000",
                "principal_paise": "100000",
                "interest_paise": "0",
                "mode": "reduce_emi",
                "note": "Reduce EMI",
                "is_prepayment": "true",
            }
        ],
    )
    preview = await post_csv(client, "loan_payments", reduce_emi_csv, dry_run=True)
    assert preview.status_code == 200, preview.text
    body = preview.json()
    assert body["valid"] is True
    assert body["counts"] == {"loan_payments": 1}
    # Preview rollback must restore schedule, EMI, tenure and outstanding balances.
    assert (await client.get(f"/api/v1/loans/{guard_loan['id']}")).json() == before_detail
    assert (
        await client.get(f"/api/v1/loans/{guard_loan['id']}/schedule")
    ).json() == before_schedule
    assert (await client.get(f"/api/v1/loans/{guard_loan['id']}/payments")).json() == []
    assert await session.scalar(select(func.count()).select_from(LoanPayment)) == 0
    assert (
        await session.scalar(
            select(func.count())
            .select_from(ActivityEvent)
            .where(ActivityEvent.action == "loan.prepayment")
        )
    ) == 0

    commit = await post_csv(client, "loan_payments", reduce_emi_csv, dry_run=False)
    assert commit.status_code == 200, commit.text
    assert commit.json()["counts"] == {"loan_payments": 1}
    after_reduce = (await client.get(f"/api/v1/loans/{guard_loan['id']}")).json()
    assert after_reduce["emi_paise"] < before_detail["emi_paise"]
    assert after_reduce["outstanding_principal_paise"] == (
        before_detail["outstanding_principal_paise"] - 100000
    )
    after_schedule = (
        await client.get(f"/api/v1/loans/{guard_loan['id']}/schedule")
    ).json()
    assert len(after_schedule) >= 12
    assert after_reduce["tenure_months"] == len(after_schedule)
    payments = (await client.get(f"/api/v1/loans/{guard_loan['id']}/payments")).json()
    assert len(payments) == 1
    assert payments[0]["is_prepayment"] is True
    assert payments[0]["mode"] == "reduce_emi"

    future = (today + timedelta(days=30)).isoformat()
    future_regular = csv_bytes(
        headers,
        [{"loan_name": "Guard Loan", "on": future, "amount_paise": "1000"}],
    )
    preview = await post_csv(client, "loan_payments", future_regular, dry_run=True)
    assert preview.status_code == 200, preview.text
    body = preview.json()
    assert body["valid"] is False
    assert body["errors"][0]["column"] == "on"
    assert "future" in body["errors"][0]["message"]
    assert (await post_csv(client, "loan_payments", future_regular, dry_run=False)).status_code == 400

    future_prepayment = csv_bytes(
        headers,
        [
            {
                "loan_name": "Guard Loan",
                "on": future,
                "amount_paise": "1000",
                "principal_paise": "1000",
                "interest_paise": "0",
                "is_prepayment": "true",
            }
        ],
    )
    preview = await post_csv(client, "loan_payments", future_prepayment, dry_run=True)
    assert preview.status_code == 200, preview.text
    body = preview.json()
    assert body["valid"] is False
    assert body["errors"][0]["column"] == "on"
    assert "future" in body["errors"][0]["message"]

    # Non-decreasing dates per loan within the CSV file; the first valid row is rolled back.
    order_before = (await client.get(f"/api/v1/loans/{order_loan['id']}")).json()
    out_of_order = csv_bytes(
        headers,
        [
            {
                "loan_name": "Order Loan",
                "on": (today - timedelta(days=10)).isoformat(),
                "amount_paise": "1000",
            },
            {
                "loan_name": "Order Loan",
                "on": (today - timedelta(days=20)).isoformat(),
                "amount_paise": "1000",
            },
        ],
    )
    preview = await post_csv(client, "loan_payments", out_of_order, dry_run=True)
    assert preview.status_code == 200, preview.text
    body = preview.json()
    assert body["valid"] is False
    assert body["counts"] == {"loan_payments": 1}
    assert (3, "on") in {(issue["row"], issue["column"]) for issue in body["errors"]}
    assert "previous row's date" in next(
        issue["message"] for issue in body["errors"] if issue["row"] == 3
    )
    assert (await post_csv(client, "loan_payments", out_of_order, dry_run=False)).status_code == 400
    assert (await client.get(f"/api/v1/loans/{order_loan['id']}/payments")).json() == []
    assert (await client.get(f"/api/v1/loans/{order_loan['id']}")).json() == order_before

    # Out-of-order against already-recorded history is rejected for regular payments and
    # prepayments (date cannot precede the latest recorded payment).
    earlier_regular = csv_bytes(
        headers,
        [
            {
                "loan_name": "Guard Loan",
                "on": (today - timedelta(days=10)).isoformat(),
                "amount_paise": "1000",
            }
        ],
    )
    preview = await post_csv(client, "loan_payments", earlier_regular, dry_run=True)
    assert preview.status_code == 200
    body = preview.json()
    assert body["valid"] is False
    assert body["errors"][0]["column"] == "on"
    assert "before the last payment date" in body["errors"][0]["message"]

    earlier_prepay = csv_bytes(
        headers,
        [
            {
                "loan_name": "Guard Loan",
                "on": (today - timedelta(days=10)).isoformat(),
                "amount_paise": "1000",
                "principal_paise": "1000",
                "interest_paise": "0",
                "is_prepayment": "true",
            }
        ],
    )
    preview = await post_csv(client, "loan_payments", earlier_prepay, dry_run=True)
    assert preview.status_code == 200
    body = preview.json()
    assert body["valid"] is False
    assert body["errors"][0]["column"] == "on"
    assert "before the last payment date" in body["errors"][0]["message"]

    over_outstanding = after_reduce["outstanding_principal_paise"] + 1
    over_csv = csv_bytes(
        headers,
        [
            {
                "loan_name": "Guard Loan",
                "on": today.isoformat(),
                "amount_paise": str(over_outstanding),
                "principal_paise": str(over_outstanding),
                "interest_paise": "0",
                "is_prepayment": "true",
            }
        ],
    )
    preview = await post_csv(client, "loan_payments", over_csv, dry_run=True)
    assert preview.status_code == 200, preview.text
    body = preview.json()
    assert body["valid"] is False
    assert body["errors"][0]["column"] == "amount_paise"
    assert "exceed outstanding" in body["errors"][0]["message"]
    failed = await post_csv(client, "loan_payments", over_csv, dry_run=False)
    assert failed.status_code == 400
    assert (await client.get(f"/api/v1/loans/{guard_loan['id']}/payments")).json() == payments
    assert (await client.get(f"/api/v1/loans/{guard_loan['id']}")).json() == after_reduce

    assert csv_import._payment_error_column("no remaining instalments to recast") == "mode"
    assert csv_import._payment_error_column("loan is closed") == "loan_name"
    assert csv_import._payment_error_column("payment cannot exceed total outstanding of x") == "amount_paise"
    assert csv_import._payment_error_column("prepayment cannot exceed outstanding principal") == "amount_paise"


async def test_premiums_csv_date_guards_status_order_and_advance_rules(client, session):
    await register(client)
    today = business_today()
    headers = CSV_IMPORT_HEADERS["premiums"]

    backfill = await api_post(
        client,
        "/api/v1/insurance-policies",
        {
            "name": "Backfill Policy",
            "category": "life",
            "premium_paise": 1000,
            "frequency": "annual",
            "next_due_on": add_months(today, 6).isoformat(),
        },
    )
    monthly = await api_post(
        client,
        "/api/v1/insurance-policies",
        {
            "name": "Monthly Policy",
            "category": "health",
            "premium_paise": 1000,
            "frequency": "monthly",
            "next_due_on": today.isoformat(),
        },
    )
    quarterly = await api_post(
        client,
        "/api/v1/insurance-policies",
        {
            "name": "Quarterly Policy",
            "category": "vehicle",
            "premium_paise": 1000,
            "frequency": "quarterly",
            "next_due_on": today.isoformat(),
        },
    )
    closed = await api_post(
        client,
        "/api/v1/insurance-policies",
        {
            "name": "Closed Policy",
            "category": "life",
            "premium_paise": 1000,
            "frequency": "annual",
            "next_due_on": today.isoformat(),
        },
    )
    updated = await client.patch(
        f"/api/v1/insurance-policies/{closed['id']}",
        json={"status": "cancelled"},
        headers=csrf(client),
    )
    assert updated.status_code == 200, updated.text
    assert updated.json()["status"] == "cancelled"

    future = (today + timedelta(days=30)).isoformat()
    future_csv = csv_bytes(
        headers,
        [{"policy_name": "Backfill Policy", "on": future, "amount_paise": "1000"}],
    )
    preview = await post_csv(client, "premiums", future_csv, dry_run=True)
    assert preview.status_code == 200, preview.text
    body = preview.json()
    assert body["valid"] is False
    assert body["errors"][0]["column"] == "on"
    assert "future" in body["errors"][0]["message"]
    assert (await post_csv(client, "premiums", future_csv, dry_run=False)).status_code == 400
    future_api = await client.post(
        f"/api/v1/insurance-policies/{backfill['id']}/premiums",
        json={"amount_paise": 1000, "on": future},
        headers=csrf(client),
    )
    assert future_api.status_code == 400, future_api.text
    assert "future" in future_api.json()["detail"]
    assert (
        await client.get(f"/api/v1/insurance-policies/{backfill['id']}")
    ).json()["next_due_on"] == add_months(today, 6).isoformat()

    closed_api = await client.post(
        f"/api/v1/insurance-policies/{closed['id']}/premiums",
        json={"amount_paise": 1000, "on": today.isoformat()},
        headers=csrf(client),
    )
    assert closed_api.status_code == 400, closed_api.text
    assert "not active" in closed_api.json()["detail"]
    closed_csv = csv_bytes(
        headers,
        [{"policy_name": "Closed Policy", "on": today.isoformat(), "amount_paise": "1000"}],
    )
    preview = await post_csv(client, "premiums", closed_csv, dry_run=True)
    assert preview.status_code == 200, preview.text
    body = preview.json()
    assert body["valid"] is False
    assert body["errors"][0]["column"] == "policy_name"
    assert "not active" in body["errors"][0]["message"]
    assert (await post_csv(client, "premiums", closed_csv, dry_run=False)).status_code == 400
    assert (
        await client.get(f"/api/v1/insurance-policies/{closed['id']}/premiums")
    ).json() == []

    out_of_order = csv_bytes(
        headers,
        [
            {
                "policy_name": "Monthly Policy",
                "on": (today - timedelta(days=10)).isoformat(),
                "amount_paise": "1000",
            },
            {
                "policy_name": "Monthly Policy",
                "on": (today - timedelta(days=20)).isoformat(),
                "amount_paise": "1000",
            },
        ],
    )
    preview = await post_csv(client, "premiums", out_of_order, dry_run=True)
    assert preview.status_code == 200, preview.text
    body = preview.json()
    assert body["valid"] is False
    assert body["counts"] == {"premium_payments": 1}
    assert (3, "on") in {(issue["row"], issue["column"]) for issue in body["errors"]}
    assert "previous row's date" in next(
        issue["message"] for issue in body["errors"] if issue["row"] == 3
    )
    assert (await post_csv(client, "premiums", out_of_order, dry_run=False)).status_code == 400
    assert (
        await client.get(f"/api/v1/insurance-policies/{monthly['id']}/premiums")
    ).json() == []
    assert (
        await client.get(f"/api/v1/insurance-policies/{monthly['id']}")
    ).json()["next_due_on"] == today.isoformat()

    # Historical/backfilled rows append history but do not advance a future next_due_on.
    historical = csv_bytes(
        headers,
        [
            {
                "policy_name": "Backfill Policy",
                "on": (today - timedelta(days=120)).isoformat(),
                "amount_paise": "1000",
            },
            {
                "policy_name": "Backfill Policy",
                "on": (today - timedelta(days=30)).isoformat(),
                "amount_paise": "1000",
            },
        ],
    )
    commit = await post_csv(client, "premiums", historical, dry_run=False)
    assert commit.status_code == 200, commit.text
    assert commit.json()["counts"] == {"premium_payments": 2}
    assert len(
        (
            await client.get(f"/api/v1/insurance-policies/{backfill['id']}/premiums")
        ).json()
    ) == 2
    assert (
        await client.get(f"/api/v1/insurance-policies/{backfill['id']}")
    ).json()["next_due_on"] == add_months(today, 6).isoformat()

    # Normal current payments on/after next_due_on advance monthly/quarterly schedules.
    monthly_commit = await post_csv(
        client,
        "premiums",
        csv_bytes(
            headers,
            [
                {
                    "policy_name": "Monthly Policy",
                    "on": today.isoformat(),
                    "amount_paise": "1000",
                }
            ],
        ),
        dry_run=False,
    )
    assert monthly_commit.status_code == 200, monthly_commit.text
    assert (
        await client.get(f"/api/v1/insurance-policies/{monthly['id']}")
    ).json()["next_due_on"] == add_months(today, 1).isoformat()

    quarterly_commit = await post_csv(
        client,
        "premiums",
        csv_bytes(
            headers,
            [
                {
                    "policy_name": "Quarterly Policy",
                    "on": today.isoformat(),
                    "amount_paise": "1000",
                }
            ],
        ),
        dry_run=False,
    )
    assert quarterly_commit.status_code == 200, quarterly_commit.text
    assert (
        await client.get(f"/api/v1/insurance-policies/{quarterly['id']}")
    ).json()["next_due_on"] == add_months(today, 3).isoformat()
