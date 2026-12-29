"""Expense CSV import and expense backup round-trip coverage."""

from __future__ import annotations

import csv
import hashlib
import io
import json

from httpx import AsyncClient

from wealthtracker.services.csv_import import CSV_IMPORT_HEADERS

PASSWORD = "ExpenseImport#2026"


async def _register(client: AsyncClient) -> dict[str, str]:
    response = await client.post(
        "/api/v1/auth/register",
        json={
            "household_name": "Expense Import",
            "name": "Asha",
            "email": "expense-import@example.com",
            "password": PASSWORD,
        },
    )
    assert response.status_code == 200, response.text
    csrf = client.cookies.get("wt_csrf")
    assert csrf
    return {"X-CSRF-Token": csrf}


def _csv(rows: list[dict[str, str]]) -> bytes:
    headers = CSV_IMPORT_HEADERS["expenses"]
    output = io.StringIO(newline="")
    writer = csv.writer(output, lineterminator="\n")
    writer.writerow(headers)
    for row in rows:
        writer.writerow([row.get(header, "") for header in headers])
    return output.getvalue().encode()


async def _import(client: AsyncClient, headers: dict[str, str], body: bytes, dry_run: bool):
    return await client.post(
        f"/api/v1/import/expenses.csv?dry_run={'true' if dry_run else 'false'}",
        content=body,
        headers={**headers, "Content-Type": "text/csv; charset=utf-8"},
    )


async def test_expenses_csv_preview_commit_and_repeat_dedupe(client: AsyncClient) -> None:
    headers = await _register(client)
    categories = (await client.get("/api/v1/expense-categories")).json()
    category = next(c for c in categories if c["name"] == "Groceries")
    assert category["bucket"] == "needs"
    body = _csv(
        [
            {
                "on": "2026-12-01",
                "label": "Market",
                "amount_paise": "125000",
                "category": "Groceries",
                "external_ref": "receipt-1",
            },
            {"on": "2026-12-02", "label": "Produce", "amount_paise": "50000", "category": "Groceries"},
        ]
    )
    preview = await _import(client, headers, body, True)
    assert preview.status_code == 200, preview.text
    assert preview.json()["valid"] is True
    assert preview.json()["counts"] == {"expenses": 2}
    assert (await client.get("/api/v1/expenses")).json()["items"] == []

    commit = await _import(client, headers, body, False)
    assert commit.status_code == 200, commit.text
    assert len((await client.get("/api/v1/expenses")).json()["items"]) == 2

    repeated = await _import(client, headers, body, False)
    assert repeated.status_code == 200, repeated.text
    assert len((await client.get("/api/v1/expenses")).json()["items"]) == 2


async def test_generated_expense_ref_skips_explicit_namespace_collision(client: AsyncClient) -> None:
    headers = await _register(client)
    canonical = json.dumps(
        ["2026-12-01", "Market", 100, "", "", "upi", ""], ensure_ascii=False
    )
    generated = f"csv:{hashlib.sha256(canonical.encode('utf-8')).hexdigest()}"
    body = _csv([
        {"on": "2026-12-01", "label": "Market", "amount_paise": "100"},
        {"on": "2026-12-02", "label": "Imported row", "amount_paise": "200", "external_ref": generated},
    ])
    preview = await _import(client, headers, body, True)
    assert preview.status_code == 200, preview.text
    assert preview.json()["valid"] is True
    commit = await _import(client, headers, body, False)
    assert commit.status_code == 200, commit.text
    expenses = (await client.get("/api/v1/expenses")).json()["items"]
    assert len(expenses) == 2
    assert len({row["external_ref"] for row in expenses}) == 2


async def test_expenses_export_replace_restores_category_and_asset_link(client: AsyncClient) -> None:
    headers = await _register(client)
    categories = (await client.get("/api/v1/expense-categories")).json()
    category = next(c for c in categories if c["name"] == "Transport")
    assert category["bucket"] == "needs"
    asset = await client.post(
        "/api/v1/assets",
        json={
            "category": "cash",
            "name": "Wallet",
            "invested_paise": 1000,
            "current_value_paise": 1000,
        },
        headers=headers,
    )
    assert asset.status_code == 200, asset.text
    card = await client.post(
        "/api/v1/credit-cards",
        json={"name": "Daily Card", "due_day": 12},
        headers=headers,
    )
    assert card.status_code == 200, card.text
    duplicate_name_card = await client.post(
        "/api/v1/credit-cards",
        json={"name": "Daily Card", "issuer": "Other issuer", "last4": "9999", "due_day": 14},
        headers=headers,
    )
    assert duplicate_name_card.status_code == 200, duplicate_name_card.text
    expense = await client.post(
        "/api/v1/expenses",
        json={
            "on": "2026-12-02", "label": "Bus pass", "amount_paise": 5000,
            "category_id": category["id"], "asset_id": asset.json()["id"],
            "credit_card_id": card.json()["id"], "payment_method": "credit_card",
            "source": "web", "external_ref": "bus-1",
        },
        headers=headers,
    )
    assert expense.status_code == 200, expense.text
    backup = (await client.get("/api/v1/export")).json()
    backup_categories = {row["name"]: row for row in backup["expense_categories"]}
    assert backup_categories["Transport"]["bucket"] == "needs"
    assert backup_categories["Investments"]["bucket"] == "investment"
    assert backup["expenses"][0]["asset_index"] == 0
    assert backup["expenses"][0]["credit_card_index"] == 0
    assert backup["expenses"][0]["credit_card_name"] == "Daily Card"
    assert backup["expenses"][0]["credit_card_issuer"] is None
    assert backup["expenses"][0]["credit_card_last4"] is None
    assert len(backup["credit_cards"]) == 2

    replaced = await client.post(
        "/api/v1/import?mode=replace&confirm=replace", json=backup, headers=headers
    )
    assert replaced.status_code == 200, replaced.text
    restored = (await client.get("/api/v1/export")).json()
    restored_categories = {row["name"]: row for row in restored["expense_categories"]}
    assert restored_categories["Transport"]["bucket"] == "needs"
    assert restored["expenses"][0]["category"] == "Transport"
    assert restored["expenses"][0]["asset_index"] == 0
    assert restored["expenses"][0]["credit_card_index"] == 0
    assert restored["expenses"][0]["credit_card_name"] == "Daily Card"
    assert restored["expenses"][0]["credit_card_issuer"] is None
    assert restored["expenses"][0]["credit_card_last4"] is None
    assert restored["expenses"][0]["external_ref"] == "bus-1"
    restored_cards = (await client.get("/api/v1/credit-cards")).json()
    first_restored_card = next(row for row in restored_cards if row["due_day"] == 12)
    restored_expense = (await client.get("/api/v1/expenses")).json()["items"][0]
    assert restored_expense["credit_card_id"] == first_restored_card["id"]


async def test_expenses_backup_links_exact_card_index_with_same_name_cards(
    client: AsyncClient,
) -> None:
    headers = await _register(client)
    first = await client.post(
        "/api/v1/credit-cards", json={"name": "Shared Name", "due_day": 12}, headers=headers
    )
    second = await client.post(
        "/api/v1/credit-cards", json={"name": "Shared Name", "due_day": 14}, headers=headers
    )
    assert first.status_code == second.status_code == 200
    expense = await client.post(
        "/api/v1/expenses",
        json={
            "on": "2026-12-02",
            "label": "Card purchase",
            "amount_paise": 1000,
            "payment_method": "credit_card",
            "credit_card_id": second.json()["id"],
        },
        headers=headers,
    )
    assert expense.status_code == 200, expense.text
    backup = (await client.get("/api/v1/export")).json()
    assert backup["expenses"][0]["credit_card_index"] == 1
    restore = await client.post(
        "/api/v1/import?mode=replace&confirm=replace", json=backup, headers=headers
    )
    assert restore.status_code == 200, restore.text
    restored_cards = (await client.get("/api/v1/credit-cards")).json()
    second_restored_card = next(row for row in restored_cards if row["due_day"] == 14)
    current = (await client.get("/api/v1/expenses")).json()["items"]
    assert current[0]["credit_card_id"] == second_restored_card["id"]


async def test_legacy_expense_backup_rejects_ambiguous_same_name_card_reference(
    client: AsyncClient,
) -> None:
    headers = await _register(client)
    first = await client.post(
        "/api/v1/credit-cards", json={"name": "Shared Name", "due_day": 12}, headers=headers
    )
    second = await client.post(
        "/api/v1/credit-cards", json={"name": "Shared Name", "due_day": 14}, headers=headers
    )
    assert first.status_code == second.status_code == 200
    expense = await client.post(
        "/api/v1/expenses",
        json={
            "on": "2026-12-02",
            "label": "Card purchase",
            "amount_paise": 1000,
            "payment_method": "credit_card",
            "credit_card_id": first.json()["id"],
        },
        headers=headers,
    )
    assert expense.status_code == 200, expense.text
    backup = (await client.get("/api/v1/export")).json()
    backup.pop("credit_cards")
    backup.pop("credit_card_bills")
    backup["expenses"][0].pop("credit_card_index")
    restore = await client.post(
        "/api/v1/import?mode=replace&confirm=replace", json=backup, headers=headers
    )
    assert restore.status_code == 400
    assert "ambiguous credit card" in restore.json()["detail"]
    current = (await client.get("/api/v1/expenses")).json()["items"]
    assert current[0]["credit_card_id"] == first.json()["id"]

async def test_expenses_csv_import_links_asset_and_card(client: AsyncClient) -> None:
    headers = await _register(client)
    asset = await client.post(
        "/api/v1/assets",
        json={"category": "bank", "name": "Wallet Bank", "invested_paise": 1000,
              "current_value_paise": 1000},
        headers=headers,
    )
    assert asset.status_code == 200, asset.text
    card = await client.post(
        "/api/v1/credit-cards", json={"name": "Daily Card", "due_day": 12}, headers=headers
    )
    assert card.status_code == 200, card.text
    body = _csv(
        [
            {
                "on": "2026-12-03",
                "label": "Card lunch",
                "amount_paise": "45000",
                "category": "Outside Food",
                "payment_method": "credit_card",
                "asset_name": "Wallet Bank",
                "credit_card_name": "Daily Card",
                "external_ref": "card-lunch-1",
            }
        ]
    )
    preview = await _import(client, headers, body, True)
    assert preview.status_code == 200, preview.text
    assert preview.json()["valid"] is True
    commit = await _import(client, headers, body, False)
    assert commit.status_code == 200, commit.text
    expenses = (await client.get("/api/v1/expenses")).json()["items"]
    assert len(expenses) == 1
    assert expenses[0]["asset_id"] == asset.json()["id"]
    assert expenses[0]["credit_card_id"] == card.json()["id"]
    assert expenses[0]["payment_method"] == "credit_card"
    # A linked row still dedupes on re-import.
    repeated = await _import(client, headers, body, False)
    assert repeated.status_code == 200, repeated.text
    assert len((await client.get("/api/v1/expenses")).json()["items"]) == 1

    bad_body = _csv(
        [
            {
                "on": "2026-12-04",
                "label": "Bad asset link",
                "amount_paise": "1000",
                "asset_name": "Missing Asset",
            },
            {
                "on": "2026-12-05",
                "label": "Bad card link",
                "amount_paise": "1000",
                "credit_card_name": "Missing Card",
            },
        ]
    )
    bad_preview = await _import(client, headers, bad_body, True)
    assert bad_preview.status_code == 200, bad_preview.text
    result = bad_preview.json()
    assert result["valid"] is False
    error_columns = {issue["column"] for issue in result["errors"]}
    assert {"asset_name", "credit_card_name"} <= error_columns
