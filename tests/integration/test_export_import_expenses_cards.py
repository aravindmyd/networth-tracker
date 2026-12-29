"""JSON/full-backup and CSV export/import coverage for credit cards and expenses."""

from __future__ import annotations

import copy
import csv
import hashlib
import io
import json
import zipfile

from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from wealthtracker.auth.passwords import hash_password
from wealthtracker.models import (
    ActivityEvent,
    CreditCard,
    CreditCardBill,
    CreditCardBillSplit,
    Household,
    User,
)
from wealthtracker.services.csv_import import CSV_IMPORT_MODULES
from wealthtracker.services.export_import import _CSV_HEADERS, CSV_EXPORT_MODULES

PASSWORD = "ImportExport#2026"
CARD_SECRET = "StatementSecret#4242"
EMAIL = "import-export-cards@example.com"


async def _register(client: AsyncClient, *, email: str = EMAIL, name: str = "Asha") -> dict:
    response = await client.post(
        "/api/v1/auth/register",
        json={
            "household_name": "Import Export Household",
            "name": name,
            "email": email,
            "password": PASSWORD,
        },
    )
    assert response.status_code == 200, response.text
    return response.json()


def _csrf(client: AsyncClient) -> dict[str, str]:
    token = client.cookies.get("wt_csrf")
    assert token
    return {"X-CSRF-Token": token}


async def _post(client: AsyncClient, path: str, payload: dict) -> dict:
    response = await client.post(path, json=payload, headers=_csrf(client))
    assert response.status_code == 200, (path, response.text)
    return response.json()


async def _seed_records(client: AsyncClient, *, with_secret: bool = True) -> dict:
    signup = await _register(client)
    headers = _csrf(client)
    bank = await _post(
        client,
        "/api/v1/assets",
        {
            "category": "bank",
            "name": "Main Bank",
            "invested_paise": 500_000,
            "current_value_paise": 500_000,
            "owner_allocations": {"Asha": 100},
        },
    )
    opening = await client.post(
        f"/api/v1/assets/{bank['id']}/cash-transactions",
        json={"kind": "opening", "amount_paise": 500_000, "on": "2026-01-01"},
        headers=headers,
    )
    assert opening.status_code == 200, opening.text
    gold = await _post(
        client,
        "/api/v1/assets",
        {
            "category": "gold",
            "name": "Gold Coin",
            "invested_paise": 100_000,
            "current_value_paise": 100_000,
            "owner_allocations": {"Asha": 100},
            "details": {},
        },
    )
    card_payload = {
        "name": "Everyday Card",
        "issuer": "Example Bank",
        "last4": "4242",
        "owner": "Asha",
        "credit_limit_paise": 5_000_000,
        "statement_day": 5,
        "due_day": 20,
        "annual_fee_paise": 99_900,
        "fee_waiver_spend_paise": 10_000_000,
        "fee_renewal_month": 3,
        "notes": "Primary rewards card",
    }
    if with_secret:
        card_payload["statement_password"] = CARD_SECRET
    card = await _post(client, "/api/v1/credit-cards", card_payload)
    bill_response = await client.put(
        f"/api/v1/credit-cards/{card['id']}/bills/2026-12",
        json={
            "statement_date": "2026-12-05",
            "statement_amount_paise": 100_000,
            "note": "December statement",
            "splits": [
                {"member_label": "Ravi", "amount_paise": 30_000, "reimbursed": True, "note": "Flight"},
                {"member_label": "Others", "amount_paise": 15_000, "reimbursed": False},
            ],
        },
        headers=headers,
    )
    assert bill_response.status_code == 200, bill_response.text
    bill_dec = bill_response.json()
    paid_response = await client.post(
        f"/api/v1/credit-card-bills/{bill_dec['id']}/pay",
        json={
            "paid_amount_paise": 100_000,
            "paid_on": "2027-01-02",
            "paid_via_app": "Bank app",
            "paid_from_asset_id": bank["id"],
        },
        headers=headers,
    )
    assert paid_response.status_code == 200, paid_response.text
    partial_response = await client.put(
        f"/api/v1/credit-cards/{card['id']}/bills/2026-11",
        json={
            "statement_amount_paise": 40_000,
            "paid_amount_paise": 10_000,
            "paid_on": "2026-12-01",
            "note": "November partial",
        },
        headers=headers,
    )
    assert partial_response.status_code == 200, partial_response.text
    categories = (await client.get("/api/v1/expense-categories")).json()
    category = next(row for row in categories if row["name"] == "Groceries")
    expense = await _post(
        client,
        "/api/v1/expenses",
        {
            "on": "2026-12-10",
            "label": "Groceries run",
            "amount_paise": 50_000,
            "category_id": category["id"],
            "owner": "Asha",
            "payment_method": "credit_card",
            "asset_id": bank["id"],
            "credit_card_id": card["id"],
            "note": "Weekly shop",
            "source": "web",
            "external_ref": "exp-1",
        },
    )
    return {
        "signup": signup,
        "headers": headers,
        "bank": bank,
        "gold": gold,
        "card": card,
        "bill_dec": paid_response.json(),
        "bill_nov": partial_response.json(),
        "category": category,
        "expense": expense,
    }


async def _export(client: AsyncClient) -> dict:
    response = await client.get("/api/v1/export")
    assert response.status_code == 200, response.text
    return response.json()


def _normalized(payload: dict) -> dict:
    data = copy.deepcopy(payload)
    data.pop("exported_at", None)
    data.pop("activity", None)
    return data


def _legacy_payload(payload: dict) -> dict:
    data = copy.deepcopy(payload)
    data.pop("credit_cards", None)
    data.pop("credit_card_bills", None)
    for expense in data.get("expenses", []):
        expense.pop("credit_card_index", None)
    return data


def _full_backup_entries(content: bytes) -> dict[str, bytes]:
    with zipfile.ZipFile(io.BytesIO(content)) as archive:
        return {info.filename: archive.read(info) for info in archive.infolist()}


def _legacy_full_backup_zip(entries: dict[str, bytes]) -> bytes:
    rewritten = {name: data for name, data in entries.items()}
    legacy = _legacy_payload(json.loads(rewritten["backup.json"]))
    rewritten["backup.json"] = json.dumps(legacy).encode("utf-8")
    manifest = json.loads(rewritten["manifest.json"])
    for entry in manifest["entries"]:
        data = rewritten[entry["path"]]
        entry["size_bytes"] = len(data)
        entry["sha256"] = hashlib.sha256(data).hexdigest()
    backup_bytes = rewritten["backup.json"]
    manifest["backup"]["size_bytes"] = len(backup_bytes)
    manifest["backup"]["sha256"] = hashlib.sha256(backup_bytes).hexdigest()
    rewritten["manifest.json"] = json.dumps(manifest).encode("utf-8")
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", compression=zipfile.ZIP_STORED) as archive:
        for name, data in rewritten.items():
            archive.writestr(name, data)
    return buffer.getvalue()


async def test_export_json_and_csv_include_cards_bills_expenses_without_secrets(
    client: AsyncClient,
) -> None:
    seed = await _seed_records(client)
    await _post(
        client,
        "/api/v1/expenses",
        {
            "on": "2026-12-11",
            "label": "=SUM(A1:A2)",
            "amount_paise": 1_000,
            "category_id": seed["category"]["id"],
            "payment_method": "upi",
            "external_ref": "formula-1",
        },
    )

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

    backup = await _export(client)
    assert set(backup) >= {"credit_cards", "credit_card_bills", "expenses"}
    card = next(row for row in backup["credit_cards"] if row["name"] == "Everyday Card")
    assert card == {
        "name": "Everyday Card",
        "issuer": "Example Bank",
        "last4": "4242",
        "owner": "Asha",
        "credit_limit_paise": 5_000_000,
        "statement_day": 5,
        "due_day": 20,
        "annual_fee_paise": 99_900,
        "fee_waiver_spend_paise": 10_000_000,
        "fee_renewal_month": 3,
        "notes": "Primary rewards card",
        "status": "active",
        "closed_on": None,
    }
    assert "statement_password" not in json.dumps(backup)
    assert "statement_password_enc" not in json.dumps(backup)
    assert CARD_SECRET not in json.dumps(backup)

    bills = {bill["billing_month"]: bill for bill in backup["credit_card_bills"]}
    dec_bill = bills["2026-12"]
    assert dec_bill["credit_card_index"] == 0
    assert dec_bill["statement_date"] == "2026-12-05"
    assert dec_bill["due_date"] == "2026-12-20"
    assert dec_bill["statement_amount_paise"] == 100_000
    assert dec_bill["paid_amount_paise"] == 100_000
    assert dec_bill["paid_on"] == "2027-01-02"
    assert dec_bill["paid_via_app"] == "Bank app"
    assert dec_bill["paid_from_asset_index"] == 0
    assert dec_bill["status"] == "paid"
    assert dec_bill["note"] == "December statement"
    assert dec_bill["splits"] == [
        {"member_label": "Ravi", "amount_paise": 30_000, "reimbursed": True, "note": "Flight"},
        {"member_label": "Others", "amount_paise": 15_000, "reimbursed": False, "note": None},
    ]
    nov_bill = bills["2026-11"]
    assert nov_bill["status"] == "partial"
    assert nov_bill["paid_amount_paise"] == 10_000
    assert nov_bill["splits"] == []

    expense = next(row for row in backup["expenses"] if row["external_ref"] == "exp-1")
    assert expense["credit_card_index"] == 0
    assert expense["credit_card_name"] == "Everyday Card"
    assert expense["credit_card_issuer"] == "Example Bank"
    assert expense["credit_card_last4"] == "4242"
    assert expense["asset_index"] == 0
    assert expense["category"] == "Groceries"
    assert expense["owner"] == "Asha"

    expenses_csv = await client.get("/api/v1/export/expenses.csv")
    assert expenses_csv.status_code == 200, expenses_csv.text
    assert expenses_csv.text.splitlines()[0] == ",".join(_CSV_HEADERS["expenses"])
    assert "Groceries" in expenses_csv.text
    assert "Main Bank" in expenses_csv.text
    assert "Everyday Card" in expenses_csv.text
    assert "exp-1" in expenses_csv.text
    assert "'=SUM(A1:A2)" in expenses_csv.text
    assert CARD_SECRET not in expenses_csv.text

    cards_csv = await client.get("/api/v1/export/credit_cards.csv")
    assert cards_csv.status_code == 200, cards_csv.text
    assert cards_csv.text.splitlines()[0] == ",".join(_CSV_HEADERS["credit_cards"])
    assert "Everyday Card" in cards_csv.text
    assert "Example Bank" in cards_csv.text
    assert "4242" in cards_csv.text
    assert "statement_password" not in cards_csv.text
    assert CARD_SECRET not in cards_csv.text

    bills_csv = await client.get("/api/v1/export/credit_card_bills.csv")
    assert bills_csv.status_code == 200, bills_csv.text
    assert bills_csv.text.splitlines()[0] == ",".join(_CSV_HEADERS["credit_card_bills"])
    assert "Everyday Card" in bills_csv.text
    assert "Main Bank" in bills_csv.text
    assert "December statement" in bills_csv.text
    assert "Ravi" in bills_csv.text
    bill_rows = {
        row["billing_month"]: row
        for row in csv.DictReader(io.StringIO(bills_csv.text))
    }
    dec_row = bill_rows["2026-12"]
    assert dec_row["credit_card_name"] == "Everyday Card"
    assert dec_row["paid_from_asset_name"] == "Main Bank"
    assert dec_row["own_pocket_paise"] == "55000"
    assert json.loads(dec_row["splits"]) == [
        {"member_label": "Ravi", "amount_paise": 30_000, "reimbursed": True, "note": "Flight"},
        {"member_label": "Others", "amount_paise": 15_000, "reimbursed": False, "note": None},
    ]
    assert CARD_SECRET not in bills_csv.text


async def test_credit_cards_bills_expenses_json_replace_and_merge_round_trip(
    client: AsyncClient,
) -> None:
    await _seed_records(client)
    headers = _csrf(client)
    original = await _export(client)

    replaced = await client.post(
        "/api/v1/import?mode=replace&confirm=replace", json=original, headers=headers
    )
    assert replaced.status_code == 200, replaced.text
    result = replaced.json()
    assert result["imported"]["credit_cards"] == 1
    assert result["imported"]["credit_card_bills"] == 2
    assert result["imported"]["credit_card_bill_splits"] == 2
    assert result["imported"]["expenses"] == 1
    assert result["imported"]["expense_categories"] == len(original["expense_categories"])
    assert result["household_updated"] is True
    replace_message = result["message"]
    assert replace_message.startswith("Replace import complete: ")
    assert "1 credit cards" in replace_message
    assert "2 credit card bills" in replace_message
    assert "2 bill splits" in replace_message
    assert "1 expenses" in replace_message
    assert "1 owners" in replace_message
    assert "0 goals" in replace_message

    after_replace = await _export(client)
    assert _normalized(after_replace) == _normalized(original)

    cards = (await client.get("/api/v1/credit-cards")).json()
    assert len(cards) == 1
    restored_card = cards[0]
    assert restored_card["name"] == "Everyday Card"
    assert restored_card["owner"] == "Asha"
    assert restored_card["has_statement_password"] is False

    restored_assets = (await client.get("/api/v1/assets?status=all")).json()
    restored_bank = next(asset for asset in restored_assets if asset["name"] == "Main Bank")
    bills = (await client.get("/api/v1/credit-card-bills")).json()
    dec_bill = next(bill for bill in bills if bill["billing_month"] == "2026-12")
    assert dec_bill["status"] == "paid"
    assert dec_bill["paid_from_asset_id"] == restored_bank["id"]
    assert dec_bill["own_pocket_paise"] == 55_000
    assert [(s["member_label"], s["amount_paise"], s["reimbursed"], s["note"]) for s in dec_bill["splits"]] == [
        ("Ravi", 30_000, True, "Flight"),
        ("Others", 15_000, False, None),
    ]
    expenses = (await client.get("/api/v1/expenses")).json()["items"]
    assert len(expenses) == 1
    assert expenses[0]["credit_card_id"] == restored_card["id"]
    assert expenses[0]["asset_id"] == restored_bank["id"]
    categories = (await client.get("/api/v1/expense-categories")).json()
    groceries = next(row for row in categories if row["name"] == "Groceries")
    assert expenses[0]["category_id"] == groceries["id"]

    # Merge appends cards/bills, reuses categories/owners, and dedupes expenses by external_ref.
    merged = await client.post("/api/v1/import?mode=merge", json=original, headers=headers)
    assert merged.status_code == 200, merged.text
    merge_result = merged.json()
    assert merge_result["imported"]["credit_cards"] == 1
    assert merge_result["imported"]["credit_card_bills"] == 2
    assert merge_result["imported"]["credit_card_bill_splits"] == 2
    assert "expenses" not in merge_result["imported"]
    merge_message = merge_result["message"]
    assert merge_message.startswith("Merge import complete: ")
    assert "1 credit cards" in merge_message
    assert "2 credit card bills" in merge_message
    assert "2 bill splits" in merge_message
    assert "0 expenses" in merge_message
    assert merge_result["skipped"]["expenses"] == 1
    assert merge_result["skipped"]["expense_categories"] == len(original["expense_categories"])
    assert merge_result["skipped"]["owners"] == 1
    assert len((await client.get("/api/v1/credit-cards")).json()) == 2
    assert len((await client.get("/api/v1/credit-card-bills")).json()) == 4
    assert len((await client.get("/api/v1/expenses")).json()["items"]) == 1

    # A new merged expense using credit_card_index points at the newly imported card.
    merge_with_expense = copy.deepcopy(original)
    merge_with_expense["expenses"].append(
        {
            "on": "2026-12-12",
            "label": "Second card purchase",
            "amount_paise": 2_500,
            "category": "Groceries",
            "owner": "Asha",
            "payment_method": "credit_card",
            "asset_index": 0,
            "credit_card_index": 0,
            "credit_card_name": "Everyday Card",
            "credit_card_issuer": "Example Bank",
            "credit_card_last4": "4242",
            "note": None,
            "source": "web",
            "external_ref": "exp-2",
        }
    )
    merged_again = await client.post(
        "/api/v1/import?mode=merge", json=merge_with_expense, headers=headers
    )
    assert merged_again.status_code == 200, merged_again.text
    assert merged_again.json()["imported"]["expenses"] == 1
    assert merged_again.json()["skipped"]["expenses"] == 1
    cards_after = (await client.get("/api/v1/credit-cards")).json()
    newest_card = max(cards_after, key=lambda row: row["id"])
    all_expenses = (await client.get("/api/v1/expenses")).json()["items"]
    second = next(row for row in all_expenses if row["external_ref"] == "exp-2")
    assert len(cards_after) == 3
    assert second["credit_card_id"] == newest_card["id"]


async def test_credit_card_import_validation_legacy_backups_and_atomicity(
    client: AsyncClient, session: AsyncSession
) -> None:
    await _seed_records(client)
    headers = _csrf(client)
    backup = await _export(client)
    before = await _export(client)

    async def post_replace(payload: dict):
        return await client.post(
            "/api/v1/import?mode=replace&confirm=replace", json=payload, headers=headers
        )

    bad_index = copy.deepcopy(backup)
    bad_index["credit_card_bills"][0]["credit_card_index"] = 9
    response = await post_replace(bad_index)
    assert response.status_code == 400
    assert "credit_card_index" in response.json()["detail"]

    duplicate_bill = copy.deepcopy(backup)
    duplicate_bill["credit_card_bills"].append(
        copy.deepcopy(duplicate_bill["credit_card_bills"][0])
    )
    response = await post_replace(duplicate_bill)
    assert response.status_code == 400
    assert "duplicate credit card bill" in response.json()["detail"]

    oversplit = copy.deepcopy(backup)
    dec_bill = next(
        bill for bill in oversplit["credit_card_bills"] if bill["billing_month"] == "2026-12"
    )
    dec_bill["splits"][0]["amount_paise"] = 100_000
    response = await post_replace(oversplit)
    assert response.status_code == 400
    assert "split amounts cannot exceed statement amount" in response.json()["detail"]

    bad_last4 = copy.deepcopy(backup)
    bad_last4["credit_cards"][0]["last4"] = "12a4"
    response = await post_replace(bad_last4)
    assert response.status_code == 400
    assert "last4" in response.json()["detail"]

    bad_due_day = copy.deepcopy(backup)
    bad_due_day["credit_cards"][0]["due_day"] = 32
    response = await post_replace(bad_due_day)
    assert response.status_code == 400
    assert "due_day" in response.json()["detail"]

    bad_card_status = copy.deepcopy(backup)
    bad_card_status["credit_cards"][0]["status"] = "paused"
    response = await post_replace(bad_card_status)
    assert response.status_code == 400
    assert "status" in response.json()["detail"]

    oversized_fee = copy.deepcopy(backup)
    oversized_fee["credit_cards"][0]["annual_fee_paise"] = 2**63
    response = await post_replace(oversized_fee)
    assert response.status_code == 400
    assert "annual_fee_paise" in response.json()["detail"]
    assert "too large" in response.json()["detail"]

    bad_bill_status = copy.deepcopy(backup)
    bad_bill_status["credit_card_bills"][0]["status"] = "unknown"
    response = await post_replace(bad_bill_status)
    assert response.status_code == 400
    assert "status" in response.json()["detail"]

    bad_bill_month = copy.deepcopy(backup)
    bad_bill_month["credit_card_bills"][0]["billing_month"] = "2026-13"
    response = await post_replace(bad_bill_month)
    assert response.status_code == 400
    assert "YYYY-MM" in response.json()["detail"]

    negative_bill = copy.deepcopy(backup)
    negative_bill["credit_card_bills"][0]["statement_amount_paise"] = -1
    response = await post_replace(negative_bill)
    assert response.status_code == 400
    assert "cannot be negative" in response.json()["detail"]

    bad_paid_from = copy.deepcopy(backup)
    bad_paid_from["credit_card_bills"][0]["paid_from_asset_index"] = 1
    response = await post_replace(bad_paid_from)
    assert response.status_code == 400
    assert "bank or cash" in response.json()["detail"]

    negative_budget = copy.deepcopy(backup)
    negative_budget["expense_categories"][0]["monthly_budget_paise"] = -1
    response = await post_replace(negative_budget)
    assert response.status_code == 400
    assert "monthly_budget_paise" in response.json()["detail"]
    assert "cannot be negative" in response.json()["detail"]

    oversized_budget = copy.deepcopy(backup)
    oversized_budget["expense_categories"][0]["monthly_budget_paise"] = 2**63
    response = await post_replace(oversized_budget)
    assert response.status_code == 400
    assert "monthly_budget_paise" in response.json()["detail"]
    assert "too large" in response.json()["detail"]

    bad_expense_index = copy.deepcopy(backup)
    bad_expense_index["expenses"][0]["credit_card_index"] = 2
    response = await post_replace(bad_expense_index)
    assert response.status_code == 400
    assert "credit_card_index" in response.json()["detail"]

    secret_field = copy.deepcopy(backup)
    secret_field["credit_cards"][0]["statement_password_enc"] = "encrypted-secret"
    response = await post_replace(secret_field)
    assert response.status_code == 422

    # None of the failed replace attempts mutated the household.
    assert _normalized(await _export(client)) == _normalized(before)

    # After the backup, create an unreferenced card and bills/splits on both cards. Legacy
    # replace must delete all old bills/splits and the unreferenced card, retaining only the
    # existing card actually referenced by the legacy backup's expense.
    current_cards = (await client.get("/api/v1/credit-cards")).json()
    referenced_card_id = next(row["id"] for row in current_cards if row["name"] == "Everyday Card")
    stale_card = await _post(
        client, "/api/v1/credit-cards", {"name": "Post Backup Card", "due_day": 9}
    )
    stale_bill = await client.put(
        f"/api/v1/credit-cards/{stale_card['id']}/bills/2026-12",
        json={
            "statement_amount_paise": 20_000,
            "splits": [{"member_label": "Stale Split", "amount_paise": 5_000}],
        },
        headers=headers,
    )
    assert stale_bill.status_code == 200, stale_bill.text
    referenced_extra_bill = await client.put(
        f"/api/v1/credit-cards/{referenced_card_id}/bills/2027-01",
        json={
            "statement_amount_paise": 30_000,
            "splits": [{"member_label": "Old Split", "amount_paise": 7_000}],
        },
        headers=headers,
    )
    assert referenced_extra_bill.status_code == 200, referenced_extra_bill.text

    # Older backups omit credit_cards/credit_card_bills and the expense card index.
    legacy = _legacy_payload(backup)
    legacy_result = await post_replace(legacy)
    assert legacy_result.status_code == 200, legacy_result.text
    assert "credit_cards" not in legacy_result.json()["imported"]
    cards = (await client.get("/api/v1/credit-cards")).json()
    assert [row["name"] for row in cards] == ["Everyday Card"]
    assert cards[0]["id"] == referenced_card_id
    assert (await client.get("/api/v1/credit-card-bills")).json() == []
    assert list((await session.execute(select(CreditCardBill))).scalars().all()) == []
    assert list((await session.execute(select(CreditCardBillSplit))).scalars().all()) == []
    assert list((await session.execute(select(CreditCard))).scalars().all())[0].id == referenced_card_id
    legacy_expenses = (await client.get("/api/v1/expenses")).json()["items"]
    assert len(legacy_expenses) == 1
    assert legacy_expenses[0]["credit_card_id"] == referenced_card_id


async def test_legacy_replace_without_card_references_deletes_all_cards_and_bills(
    client: AsyncClient, session: AsyncSession
) -> None:
    await _seed_records(client)
    headers = _csrf(client)
    backup = _legacy_payload(await _export(client))
    backup["expenses"] = [
        {
            **expense,
            "credit_card_index": None,
            "credit_card_name": None,
            "credit_card_issuer": None,
            "credit_card_last4": None,
        }
        for expense in backup["expenses"]
    ]
    replaced = await client.post(
        "/api/v1/import?mode=replace&confirm=replace", json=backup, headers=headers
    )
    assert replaced.status_code == 200, replaced.text
    assert (await client.get("/api/v1/credit-cards")).json() == []
    assert (await client.get("/api/v1/credit-card-bills")).json() == []
    assert list((await session.execute(select(CreditCard))).scalars().all()) == []
    assert list((await session.execute(select(CreditCardBill))).scalars().all()) == []
    assert list((await session.execute(select(CreditCardBillSplit))).scalars().all()) == []


async def test_credit_cards_expenses_exports_and_imports_are_household_scoped(
    client: AsyncClient, session: AsyncSession
) -> None:
    await _seed_records(client)
    original = await _export(client)
    original_headers = _csrf(client)

    other_household = Household(name="Other Household")
    session.add(other_household)
    await session.flush()
    session.add(
        User(
            household_id=other_household.id,
            email="other-cards@example.com",
            name="Other",
            password_hash=hash_password(PASSWORD),
            role="owner",
        )
    )
    await session.commit()

    await client.post("/api/v1/auth/logout", headers=original_headers)
    login = await client.post(
        "/api/v1/auth/login",
        json={"email": "other-cards@example.com", "password": PASSWORD},
    )
    assert login.status_code == 200, login.text
    other_headers = _csrf(client)
    other_card = await _post(
        client, "/api/v1/credit-cards", {"name": "Other Only Card", "due_day": 9}
    )
    assert other_card["id"] > 0
    other_card_put = await client.put(
        f"/api/v1/credit-cards/{other_card['id']}/bills/2026-12",
        json={"statement_amount_paise": 5555},
        headers=other_headers,
    )
    assert other_card_put.status_code == 200, other_card_put.text
    other_expense = await _post(
        client,
        "/api/v1/expenses",
        {
            "on": "2026-12-05",
            "label": "Other Only Expense",
            "amount_paise": 1234,
            "payment_method": "upi",
            "external_ref": "other-exp",
        },
    )
    assert other_expense["id"] > 0
    other_export = await _export(client)
    assert {card["name"] for card in other_export["credit_cards"]} == {"Other Only Card"}
    assert {row["label"] for row in other_export["expenses"]} == {"Other Only Expense"}
    other_expenses_csv = (await client.get("/api/v1/export/expenses.csv")).text
    assert "Other Only Expense" in other_expenses_csv
    assert "Everyday Card" not in other_expenses_csv
    assert "Groceries run" not in other_expenses_csv
    other_cards_csv = (await client.get("/api/v1/export/credit_cards.csv")).text
    assert "Other Only Card" in other_cards_csv
    assert "Everyday Card" not in other_cards_csv
    assert CARD_SECRET not in json.dumps(original)
    assert CARD_SECRET not in json.dumps(other_export)

    imported = await client.post(
        "/api/v1/import?mode=replace&confirm=replace",
        json=original,
        headers=other_headers,
    )
    assert imported.status_code == 200, imported.text
    after_import = await _export(client)
    assert {card["name"] for card in after_import["credit_cards"]} == {"Everyday Card"}
    assert len(after_import["credit_card_bills"]) == 2
    assert {row["label"] for row in after_import["expenses"]} == {"Groceries run"}
    bills = (await client.get("/api/v1/credit-card-bills")).json()
    assert {bill["billing_month"] for bill in bills} == {"2026-11", "2026-12"}
    cards_csv = (await client.get("/api/v1/export/credit_cards.csv")).text
    assert "Everyday Card" in cards_csv
    assert "Other Only Card" not in cards_csv

    await client.post("/api/v1/auth/logout", headers=other_headers)
    login = await client.post(
        "/api/v1/auth/login", json={"email": EMAIL, "password": PASSWORD}
    )
    assert login.status_code == 200, login.text
    assert _normalized(await _export(client)) == _normalized(original)


async def test_csv_exports_guard_formula_injection_for_cards_and_bills(
    client: AsyncClient,
) -> None:
    await _register(client)
    headers = _csrf(client)
    card = await client.post(
        "/api/v1/credit-cards",
        json={
            "name": "=SUM(A1:A2)",
            "issuer": "+Bank",
            "last4": "1234",
            "due_day": 10,
            "notes": "-Card note",
        },
        headers=headers,
    )
    assert card.status_code == 200, card.text
    bill = await client.put(
        f"/api/v1/credit-cards/{card.json()['id']}/bills/2026-12",
        json={
            "statement_amount_paise": 5_000,
            "paid_amount_paise": 1_000,
            "paid_on": "2026-12-15",
            "paid_via_app": "@App",
            "note": "-Bill note",
        },
        headers=headers,
    )
    assert bill.status_code == 200, bill.text

    cards_csv = (await client.get("/api/v1/export/credit_cards.csv")).text
    card_row = list(csv.DictReader(io.StringIO(cards_csv)))[0]
    assert card_row["name"] == "'=SUM(A1:A2)"
    assert card_row["issuer"] == "'+Bank"
    assert card_row["notes"] == "'-Card note"

    bills_csv = (await client.get("/api/v1/export/credit_card_bills.csv")).text
    bill_row = list(csv.DictReader(io.StringIO(bills_csv)))[0]
    assert bill_row["credit_card_name"] == "'=SUM(A1:A2)"
    assert bill_row["paid_via_app"] == "'@App"
    assert bill_row["note"] == "'-Bill note"


async def test_full_backup_legacy_restore_removes_stale_cards_and_all_bills(
    client: AsyncClient, session: AsyncSession, tmp_path, monkeypatch
) -> None:
    monkeypatch.setenv("WT_UPLOADS_DIR", str(tmp_path / "uploads"))
    await _seed_records(client)
    headers = _csrf(client)
    current_cards = (await client.get("/api/v1/credit-cards")).json()
    referenced_card_id = next(row["id"] for row in current_cards if row["name"] == "Everyday Card")

    response = await client.get("/api/v1/backup/full")
    assert response.status_code == 200, response.text
    legacy_zip = _legacy_full_backup_zip(_full_backup_entries(response.content))

    stale_card = await _post(
        client, "/api/v1/credit-cards", {"name": "Post Backup Card", "due_day": 9}
    )
    stale_bill = await client.put(
        f"/api/v1/credit-cards/{stale_card['id']}/bills/2026-12",
        json={
            "statement_amount_paise": 20_000,
            "splits": [{"member_label": "Stale Split", "amount_paise": 5_000}],
        },
        headers=headers,
    )
    assert stale_bill.status_code == 200, stale_bill.text
    extra_bill = await client.put(
        f"/api/v1/credit-cards/{referenced_card_id}/bills/2027-01",
        json={
            "statement_amount_paise": 30_000,
            "splits": [{"member_label": "Old Split", "amount_paise": 7_000}],
        },
        headers=headers,
    )
    assert extra_bill.status_code == 200, extra_bill.text

    restored = await client.post(
        "/api/v1/restore/full",
        files={"file": ("legacy.zip", legacy_zip, "application/zip")},
        data={"confirmation": "REPLACE", "password": PASSWORD},
        headers=headers,
    )
    assert restored.status_code == 200, restored.text
    result = restored.json()
    assert "credit_cards" not in result["imported"]
    assert "credit_card_bills" not in result["imported"]
    assert result["imported"]["expenses"] == 1
    legacy_message = result["message"]
    assert legacy_message.startswith("Full backup restored: ")
    assert "0 credit cards, 0 credit card bills, 0 bill splits" in legacy_message
    assert "1 expenses" in legacy_message

    cards = (await client.get("/api/v1/credit-cards")).json()
    assert [row["name"] for row in cards] == ["Everyday Card"]
    assert cards[0]["id"] == referenced_card_id
    assert (await client.get("/api/v1/credit-card-bills")).json() == []
    assert list((await session.execute(select(CreditCardBill))).scalars().all()) == []
    assert list((await session.execute(select(CreditCardBillSplit))).scalars().all()) == []
    assert [row.id for row in (await session.execute(select(CreditCard))).scalars().all()] == [
        referenced_card_id
    ]
    expenses = (await client.get("/api/v1/expenses")).json()["items"]
    assert len(expenses) == 1
    assert expenses[0]["label"] == "Groceries run"
    assert expenses[0]["credit_card_id"] == referenced_card_id


async def test_full_backup_round_trips_cards_bills_and_expenses(
    client: AsyncClient, session: AsyncSession, tmp_path, monkeypatch
) -> None:
    monkeypatch.setenv("WT_UPLOADS_DIR", str(tmp_path / "uploads"))
    await _seed_records(client)
    headers = _csrf(client)

    response = await client.get("/api/v1/backup/full")
    assert response.status_code == 200, response.text
    with zipfile.ZipFile(io.BytesIO(response.content)) as archive:
        entries = {info.filename: archive.read(info) for info in archive.infolist()}
    assert "backup.json" in entries
    backup_json = entries["backup.json"]
    assert CARD_SECRET.encode() not in backup_json
    assert b"statement_password_enc" not in backup_json
    backup = json.loads(backup_json)
    assert len(backup["credit_cards"]) == 1
    assert len(backup["credit_card_bills"]) == 2
    assert len(backup["expenses"]) == 1

    # Mutate: add a new marker card and a new expense; the restore must replace both.
    marker_card = await _post(
        client, "/api/v1/credit-cards", {"name": "Marker Card", "due_day": 7}
    )
    assert marker_card["id"] > 0
    await _post(
        client,
        "/api/v1/expenses",
        {
            "on": "2026-12-20",
            "label": "Marker Expense",
            "amount_paise": 777,
            "payment_method": "upi",
            "external_ref": "marker-exp",
        },
    )

    restored = await client.post(
        "/api/v1/restore/full",
        files={"file": ("backup.zip", response.content, "application/zip")},
        data={"confirmation": "REPLACE", "password": PASSWORD},
        headers=headers,
    )
    assert restored.status_code == 200, restored.text
    result = restored.json()
    assert result["imported"]["credit_cards"] == 1
    assert result["imported"]["credit_card_bills"] == 2
    assert result["imported"]["credit_card_bill_splits"] == 2
    assert result["imported"]["expenses"] == 1
    backup_message = result["message"]
    assert backup_message.startswith("Full backup restored: ")
    assert "1 credit cards" in backup_message
    assert "2 credit card bills" in backup_message
    assert "2 bill splits" in backup_message
    assert "1 expenses" in backup_message
    assert "1 owners" in backup_message
    assert "0 goals" in backup_message
    assert "0 images" in backup_message
    assert "0 documents" in backup_message
    completed_audit = (
        await session.execute(
            select(ActivityEvent)
            .where(ActivityEvent.action == "household.full_restore_completed")
            .order_by(ActivityEvent.id.desc())
            .limit(1)
        )
    ).scalar_one()
    assert completed_audit.after_json is not None
    audit_imported = completed_audit.after_json["imported"]
    assert audit_imported["credit_cards"] == 1
    assert audit_imported["credit_card_bills"] == 2
    assert audit_imported["credit_card_bill_splits"] == 2
    assert "1 credit cards, 2 credit card bills, 2 bill splits" in completed_audit.summary

    cards = (await client.get("/api/v1/credit-cards")).json()
    assert [card["name"] for card in cards] == ["Everyday Card"]
    restored_card = cards[0]
    assert restored_card["has_statement_password"] is False
    restored_bank = next(
        asset
        for asset in (await client.get("/api/v1/assets?status=all")).json()
        if asset["name"] == "Main Bank"
    )
    bills = (await client.get("/api/v1/credit-card-bills")).json()
    dec_bill = next(bill for bill in bills if bill["billing_month"] == "2026-12")
    assert dec_bill["paid_from_asset_id"] == restored_bank["id"]
    assert len(dec_bill["splits"]) == 2
    assert dec_bill["splits"][0]["reimbursed"] is True
    expenses = (await client.get("/api/v1/expenses")).json()["items"]
    assert [row["label"] for row in expenses] == ["Groceries run"]
    assert expenses[0]["credit_card_id"] == restored_card["id"]
    assert expenses[0]["asset_id"] == restored_bank["id"]

async def test_expense_category_budget_json_and_full_backup_round_trip(
    client: AsyncClient, tmp_path, monkeypatch
) -> None:
    monkeypatch.setenv("WT_UPLOADS_DIR", str(tmp_path / "uploads"))
    await _seed_records(client)
    headers = _csrf(client)

    budgeted = await _post(
        client,
        "/api/v1/expense-categories",
        {
            "name": "Budgeted Category",
            "bucket": "needs",
            "monthly_budget_paise": 250_000,
        },
    )
    cleared = await _post(
        client,
        "/api/v1/expense-categories",
        {
            "name": "Cleared Category",
            "bucket": "wants",
            "monthly_budget_paise": 100_000,
        },
    )
    clear_response = await client.patch(
        f"/api/v1/expense-categories/{cleared['id']}",
        json={"monthly_budget_paise": None},
        headers=headers,
    )
    assert clear_response.status_code == 200, clear_response.text
    assert clear_response.json()["monthly_budget_paise"] is None

    payload = await _export(client)
    exported = {row["name"]: row for row in payload["expense_categories"]}
    assert exported["Budgeted Category"]["monthly_budget_paise"] == 250_000
    assert exported["Cleared Category"]["monthly_budget_paise"] is None

    # Mutate the live row, then verify JSON replace restores the preserved/cleared snapshot.
    mutated = await client.patch(
        f"/api/v1/expense-categories/{budgeted['id']}",
        json={"monthly_budget_paise": 900_000},
        headers=headers,
    )
    assert mutated.status_code == 200, mutated.text
    replaced = await client.post(
        "/api/v1/import?mode=replace&confirm=replace", json=payload, headers=headers
    )
    assert replaced.status_code == 200, replaced.text
    after_json = {
        row["name"]: row for row in (await client.get("/api/v1/expense-categories")).json()
    }
    assert after_json["Budgeted Category"]["monthly_budget_paise"] == 250_000
    assert after_json["Cleared Category"]["monthly_budget_paise"] is None

    full_response = await client.get("/api/v1/backup/full")
    assert full_response.status_code == 200, full_response.text
    entries = _full_backup_entries(full_response.content)
    backup_json = json.loads(entries["backup.json"])
    backup_categories = {
        row["name"]: row for row in backup_json["expense_categories"]
    }
    assert backup_categories["Budgeted Category"]["monthly_budget_paise"] == 250_000
    assert backup_categories["Cleared Category"]["monthly_budget_paise"] is None

    # Mutate both rows after the full backup, then restore and assert budgets come back.
    for name, value in (("Budgeted Category", 777_000), ("Cleared Category", 50_000)):
        row = after_json[name]
        response = await client.patch(
            f"/api/v1/expense-categories/{row['id']}",
            json={"monthly_budget_paise": value},
            headers=headers,
        )
        assert response.status_code == 200, response.text

    restored = await client.post(
        "/api/v1/restore/full",
        files={"file": ("backup.zip", full_response.content, "application/zip")},
        data={"confirmation": "REPLACE", "password": PASSWORD},
        headers=headers,
    )
    assert restored.status_code == 200, restored.text
    after_full = {
        row["name"]: row for row in (await client.get("/api/v1/expense-categories")).json()
    }
    assert after_full["Budgeted Category"]["monthly_budget_paise"] == 250_000
    assert after_full["Cleared Category"]["monthly_budget_paise"] is None
