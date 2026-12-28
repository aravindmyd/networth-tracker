"""CSV import of credit cards and statement bills, and the card-bill liabilities toggle (#307)."""

from __future__ import annotations

import csv
import io

from httpx import AsyncClient

from wealthtracker.services.csv_import import CSV_IMPORT_HEADERS

PASSWORD = "StrongVault#2026"


async def _register(client: AsyncClient) -> dict[str, str]:
    resp = await client.post(
        "/api/v1/auth/register",
        json={
            "household_name": "Card Import",
            "name": "Asha",
            "email": "asha@example.com",
            "password": PASSWORD,
        },
    )
    assert resp.status_code == 200, resp.text
    token = client.cookies.get("wt_csrf")
    assert token
    return {"X-CSRF-Token": token}


def _csv(module: str, rows: list[dict[str, str]]) -> bytes:
    headers = CSV_IMPORT_HEADERS[module]
    buffer = io.StringIO(newline="")
    writer = csv.writer(buffer, lineterminator="\n")
    writer.writerow(headers)
    for row in rows:
        writer.writerow([row.get(header, "") for header in headers])
    return buffer.getvalue().encode("utf-8")


async def _import(
    client: AsyncClient,
    headers: dict[str, str],
    module: str,
    body: bytes,
    *,
    dry_run: bool,
    mapping: dict[str, str] | None = None,
):
    params = {"dry_run": "true" if dry_run else "false"}
    if mapping is not None:
        import json

        params["mapping_json"] = json.dumps(mapping)
    return await client.post(
        f"/api/v1/import/{module}.csv",
        params=params,
        content=body,
        headers={**headers, "Content-Type": "text/csv; charset=utf-8"},
    )


async def test_credit_cards_csv_preview_then_commit(client: AsyncClient) -> None:
    headers = await _register(client)
    body = _csv(
        "credit_cards",
        [
            {
                "name": "Everyday Card",
                "issuer": "Example Bank",
                "last4": "1234",
                "credit_limit_paise": "5000000",
                "statement_day": "5",
                "due_day": "20",
                "annual_fee_paise": "0",
                "notes": "Generic test card",
            },
            {"name": "Travel Card", "due_day": "10", "status": "closed"},
        ],
    )

    preview = await _import(client, headers, "credit_cards", body, dry_run=True)
    assert preview.status_code == 200, preview.text
    assert preview.json()["valid"] is True
    assert preview.json()["counts"] == {"credit_cards": 2}
    assert (await client.get("/api/v1/credit-cards")).json() == []

    commit = await _import(client, headers, "credit_cards", body, dry_run=False)
    assert commit.status_code == 200, commit.text
    assert commit.json()["dry_run"] is False

    cards = {card["name"]: card for card in (await client.get("/api/v1/credit-cards")).json()}
    assert set(cards) == {"Everyday Card", "Travel Card"}
    assert cards["Everyday Card"]["last4"] == "1234"
    assert cards["Everyday Card"]["credit_limit_paise"] == 5_000_000
    assert cards["Everyday Card"]["has_statement_password"] is False
    assert cards["Travel Card"]["status"] == "closed"


async def test_credit_card_csv_column_mapping(client: AsyncClient) -> None:
    headers = await _register(client)
    body = b'"Card label","Limit","Due"\n"Mapped Card","9000000","25"\n'
    mapping = {"name": "Card label", "credit_limit_paise": "Limit", "due_day": "Due"}
    preview = await _import(client, headers, "credit_cards", body, dry_run=True, mapping=mapping)
    assert preview.status_code == 200, preview.text
    assert preview.json()["valid"] is True
    commit = await _import(client, headers, "credit_cards", body, dry_run=False, mapping=mapping)
    assert commit.status_code == 200, commit.text
    cards = (await client.get("/api/v1/credit-cards")).json()
    assert [(card["name"], card["credit_limit_paise"], card["due_day"]) for card in cards] == [
        ("Mapped Card", 9_000_000, 25)
    ]


async def test_credit_cards_csv_row_errors_block_commit(client: AsyncClient) -> None:
    headers = await _register(client)
    await client.post(
        "/api/v1/credit-cards",
        json={"name": "Existing Card", "due_day": 9},
        headers=headers,
    )
    body = _csv(
        "credit_cards",
        [
            {"name": "", "due_day": "15"},
            {"name": "Bad Day", "due_day": "40"},
            {"name": "Bad Last4", "due_day": "9", "last4": "12a4"},
            {"name": "Paused", "due_day": "9", "status": "paused"},
            {"name": "Ghost Owner", "due_day": "9", "owner": "Nobody"},
            {"name": "Dup In File", "due_day": "9"},
            {"name": "dup in file", "due_day": "9"},
            {"name": "existing card", "due_day": "9"},
        ],
    )

    preview = await _import(client, headers, "credit_cards", body, dry_run=True)
    assert preview.status_code == 200, preview.text
    result = preview.json()
    assert result["valid"] is False
    assert result["invalid_rows"] == 7
    errors = {(issue["row"], issue["column"]) for issue in result["errors"]}
    assert {
        (2, "name"),
        (3, "due_day"),
        (4, "last4"),
        (5, "status"),
        (6, "owner"),
        (8, "name"),
        (9, "name"),
    } <= errors

    commit = await _import(client, headers, "credit_cards", body, dry_run=False)
    assert commit.status_code == 400, commit.text
    cards = (await client.get("/api/v1/credit-cards")).json()
    assert [card["name"] for card in cards] == ["Existing Card"]


async def test_credit_card_bills_csv_defaults_due_date_and_status(client: AsyncClient) -> None:
    headers = await _register(client)
    await client.post(
        "/api/v1/credit-cards",
        json={"name": "Everyday Card", "due_day": 20, "statement_day": 5},
        headers=headers,
    )
    await client.post(
        "/api/v1/credit-cards",
        json={"name": "Travel Card", "due_day": 3, "statement_day": 25},
        headers=headers,
    )
    body = _csv(
        "credit_card_bills",
        [
            {
                "card_name": "Everyday Card",
                "billing_month": "2026-11",
                "statement_amount_paise": "120000",
                "paid_amount_paise": "120000",
                "paid_on": "2026-11-18",
                "paid_via_app": "Bank app",
            },
            {
                "card_name": "Travel Card",
                "billing_month": "2026-11",
                "statement_amount_paise": "45000",
            },
            {
                "card_name": "Everyday Card",
                "billing_month": "2026-12",
                "statement_amount_paise": "80000",
                "paid_amount_paise": "20000",
            },
        ],
    )

    preview = await _import(client, headers, "credit_card_bills", body, dry_run=True)
    assert preview.status_code == 200, preview.text
    assert preview.json()["valid"] is True
    assert (await client.get("/api/v1/credit-card-bills")).json() == []

    commit = await _import(client, headers, "credit_card_bills", body, dry_run=False)
    assert commit.status_code == 200, commit.text

    bills = (await client.get("/api/v1/credit-card-bills")).json()
    assert len(bills) == 3
    travel = next(bill for bill in bills if bill["due_date"] == "2026-12-03")
    assert travel["billing_month"] == "2026-11"
    assert travel["status"] == "unpaid"
    assert travel["statement_amount_paise"] == 45_000
    paid = next(bill for bill in bills if bill["paid_via_app"] == "Bank app")
    assert paid["status"] == "paid"
    assert paid["splits"] == []
    partial = next(bill for bill in bills if bill["billing_month"] == "2026-12")
    assert partial["status"] == "partial"
    assert partial["paid_amount_paise"] == 20_000


async def test_credit_card_bills_csv_row_errors(client: AsyncClient) -> None:
    headers = await _register(client)
    card = await client.post(
        "/api/v1/credit-cards", json={"name": "Everyday Card", "due_day": 20}, headers=headers
    )
    assert card.status_code == 200, card.text
    seeded = await client.put(
        f"/api/v1/credit-cards/{card.json()['id']}/bills/2026-10",
        json={"statement_amount_paise": 1000},
        headers=headers,
    )
    assert seeded.status_code == 200, seeded.text

    body = _csv(
        "credit_card_bills",
        [
            {"card_name": "Missing Card", "billing_month": "2026-11", "statement_amount_paise": "1"},
            {"card_name": "Everyday Card", "billing_month": "2026-10", "statement_amount_paise": "1"},
            {"card_name": "Everyday Card", "billing_month": "2026-13", "statement_amount_paise": "1"},
            {"card_name": "Everyday Card", "billing_month": "2026-11", "statement_amount_paise": "-5"},
        ],
    )
    preview = await _import(client, headers, "credit_card_bills", body, dry_run=True)
    assert preview.status_code == 200, preview.text
    result = preview.json()
    assert result["valid"] is False
    errors = {(issue["row"], issue["column"]) for issue in result["errors"]}
    assert {(2, "card_name"), (3, "billing_month"), (4, "billing_month"), (5, "statement_amount_paise")} <= errors

    commit = await _import(client, headers, "credit_card_bills", body, dry_run=False)
    assert commit.status_code == 400, commit.text
    bills = (await client.get("/api/v1/credit-card-bills")).json()
    assert [bill["billing_month"] for bill in bills] == ["2026-10"]


async def test_card_bills_liabilities_toggle_defaults_off_and_applies_to_networth(
    client: AsyncClient,
) -> None:
    headers = await _register(client)
    await client.post(
        "/api/v1/assets",
        json={
            "category": "bank",
            "name": "Savings",
            "invested_paise": 1_000_000,
            "current_value_paise": 1_000_000,
        },
        headers=headers,
    )
    await client.post("/api/v1/owners", json={"name": "Riya"}, headers=headers)
    everyday = await client.post(
        "/api/v1/credit-cards", json={"name": "Everyday Card", "due_day": 20}, headers=headers
    )
    riya = await client.post(
        "/api/v1/credit-cards",
        json={"name": "Riya Card", "due_day": 9, "owner": "Riya"},
        headers=headers,
    )
    assert everyday.status_code == 200 and riya.status_code == 200
    await client.put(
        f"/api/v1/credit-cards/{everyday.json()['id']}/bills/2026-11",
        json={"statement_amount_paise": 120_000, "paid_amount_paise": 20_000},
        headers=headers,
    )
    await client.put(
        f"/api/v1/credit-cards/{everyday.json()['id']}/bills/2026-10",
        json={"statement_amount_paise": 50_000, "paid_amount_paise": 50_000},
        headers=headers,
    )
    await client.put(
        f"/api/v1/credit-cards/{riya.json()['id']}/bills/2026-11",
        json={"statement_amount_paise": 30_000},
        headers=headers,
    )

    household = (await client.get("/api/v1/household")).json()
    assert household["include_card_bills_in_liabilities"] is False
    default_networth = (await client.get("/api/v1/networth")).json()
    assert default_networth["liabilities_paise"] == 0
    assert default_networth["card_bills_unpaid_paise"] == 0

    enable = await client.patch(
        "/api/v1/household",
        json={"include_card_bills_in_liabilities": True},
        headers=headers,
    )
    assert enable.status_code == 200, enable.text
    assert enable.json()["include_card_bills_in_liabilities"] is True

    enabled = (await client.get("/api/v1/networth")).json()
    assert enabled["card_bills_unpaid_paise"] == 130_000
    assert enabled["liabilities_paise"] == 130_000
    assert enabled["net_worth_paise"] == enabled["assets_paise"] - 130_000

    filtered = (await client.get("/api/v1/networth", params={"owner": "Riya"})).json()
    assert filtered["card_bills_unpaid_paise"] == 30_000
    assert filtered["liabilities_paise"] == 30_000

    disabled = await client.patch(
        "/api/v1/household",
        json={"include_card_bills_in_liabilities": False},
        headers=headers,
    )
    assert disabled.status_code == 200, disabled.text
    off_again = (await client.get("/api/v1/networth")).json()
    assert off_again["liabilities_paise"] == 0
    assert off_again["card_bills_unpaid_paise"] == 0
