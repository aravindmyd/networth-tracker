"""Integration tests for Expenses, Expense Categories, and Money Flow REST API."""

from __future__ import annotations

from datetime import date

from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from wealthtracker.auth.passwords import hash_password
from wealthtracker.models import ActivityEvent, Expense, Household, User

PASSWORD = "StrongVault#2026"


async def _register_with_csrf(
    client: AsyncClient,
    *,
    household_name: str = "Expenses Test",
    name: str = "Asha",
    email: str = "expenses@example.com",
) -> dict[str, str]:
    resp = await client.post(
        "/api/v1/auth/register",
        json={
            "household_name": household_name,
            "name": name,
            "email": email,
            "password": PASSWORD,
        },
    )
    assert resp.status_code == 200, resp.text
    token = client.cookies.get("wt_csrf")
    assert token
    return {"X-CSRF-Token": token}


async def _login_with_csrf(client: AsyncClient, email: str, password: str) -> dict[str, str]:
    resp = await client.post(
        "/api/v1/auth/login",
        json={"email": email, "password": password},
    )
    assert resp.status_code == 200, resp.text
    token = client.cookies.get("wt_csrf")
    assert token
    return {"X-CSRF-Token": token}


async def _category_by_name(client: AsyncClient, name: str) -> dict:
    listed = await client.get("/api/v1/expense-categories")
    assert listed.status_code == 200, listed.text
    return next(c for c in listed.json() if c["name"] == name)


async def test_expense_categories_crud_and_validation(
    client: AsyncClient, session: AsyncSession
) -> None:
    headers = await _register_with_csrf(client)

    # Create categories with explicit sort_order values (avoid seeded default names)
    groceries = await client.post(
        "/api/v1/expense-categories",
        json={
            "name": "Custom Groceries",
            "bucket": "needs",
            "color": "#22c55e",
            "monthly_budget_paise": 1_500_000,
            "sort_order": 2,
        },
        headers=headers,
    )
    assert groceries.status_code == 200, groceries.text
    groceries_id = groceries.json()["id"]
    assert groceries.json()["name"] == "Custom Groceries"
    assert groceries.json()["bucket"] == "needs"
    assert groceries.json()["color"] == "#22c55e"
    assert groceries.json()["monthly_budget_paise"] == 1_500_000

    dining = await client.post(
        "/api/v1/expense-categories",
        json={"name": "Dining", "bucket": "wants", "sort_order": 1},
        headers=headers,
    )
    assert dining.status_code == 200, dining.text

    # List respects sort_order, with created categories before higher-sorted defaults
    listed = await client.get("/api/v1/expense-categories")
    assert listed.status_code == 200, listed.text
    assert [c["name"] for c in listed.json()][:2] == ["Dining", "Custom Groceries"]

    # Case-insensitive duplicate rejected with 409
    dup = await client.post(
        "/api/v1/expense-categories",
        json={"name": "custom groceries", "bucket": "needs"},
        headers=headers,
    )
    assert dup.status_code == 409

    # Validation errors
    bad_bucket = await client.post(
        "/api/v1/expense-categories",
        json={"name": "Misc", "bucket": "invalid_bucket"},
        headers=headers,
    )
    assert bad_bucket.status_code == 422

    bad_budget = await client.post(
        "/api/v1/expense-categories",
        json={"name": "Misc", "bucket": "wants", "monthly_budget_paise": -100},
        headers=headers,
    )
    assert bad_budget.status_code == 422

    empty_name = await client.post(
        "/api/v1/expense-categories",
        json={"name": "", "bucket": "wants"},
        headers=headers,
    )
    assert empty_name.status_code == 422

    # Update category (including clearing nullable fields)
    updated = await client.patch(
        f"/api/v1/expense-categories/{groceries_id}",
        json={
            "name": "Household Groceries",
            "bucket": "excluded",
            "color": None,
            "monthly_budget_paise": None,
            "sort_order": 0,
        },
        headers=headers,
    )
    assert updated.status_code == 200, updated.text
    body = updated.json()
    assert body["name"] == "Household Groceries"
    assert body["bucket"] == "excluded"
    assert body["color"] is None
    assert body["monthly_budget_paise"] is None
    assert body["sort_order"] == 0

    # Duplicate rename rejected with 409
    dup_rename = await client.patch(
        f"/api/v1/expense-categories/{groceries_id}",
        json={"name": "dining"},
        headers=headers,
    )
    assert dup_rename.status_code == 409

    # Explicit null for required field on PATCH rejected
    bad_patch = await client.patch(
        f"/api/v1/expense-categories/{groceries_id}",
        json={"name": None},
        headers=headers,
    )
    assert bad_patch.status_code == 400

    # Missing category -> 404
    missing = await client.patch(
        "/api/v1/expense-categories/999999",
        json={"bucket": "wants"},
        headers=headers,
    )
    assert missing.status_code == 404

    # Activity events logged
    actions = list(
        (
            await session.execute(
                select(ActivityEvent.action).where(
                    ActivityEvent.entity_type == "expense_category"
                )
            )
        )
        .scalars()
        .all()
    )
    assert "expense_category.created" in actions
    assert "expense_category.updated" in actions


async def test_new_categories_append_after_defaults_and_preserve_explicit_sort_order(
    client: AsyncClient,
) -> None:
    headers = await _register_with_csrf(client)
    listed = (await client.get("/api/v1/expense-categories")).json()
    defaults = [c for c in listed if c["name"] in {
        "Housing", "Groceries", "Utilities", "Transport", "Health",
        "Outside Food", "Shopping", "Entertainment", "Investments",
    }]
    assert len(defaults) == 9
    max_default = max(c["sort_order"] for c in defaults)

    appended = await client.post(
        "/api/v1/expense-categories",
        json={"name": "Appended Wants", "bucket": "wants"},
        headers=headers,
    )
    assert appended.status_code == 200, appended.text
    assert appended.json()["sort_order"] == max_default + 10

    appended_again = await client.post(
        "/api/v1/expense-categories",
        json={"name": "Appended Second", "bucket": "needs"},
        headers=headers,
    )
    assert appended_again.status_code == 200, appended_again.text
    assert appended_again.json()["sort_order"] == max_default + 20

    pinned = await client.post(
        "/api/v1/expense-categories",
        json={"name": "Pinned First", "bucket": "needs", "sort_order": 0},
        headers=headers,
    )
    assert pinned.status_code == 200, pinned.text
    assert pinned.json()["sort_order"] == 0

    ordered = (await client.get("/api/v1/expense-categories")).json()
    names = [c["name"] for c in ordered]
    assert names[0] == "Pinned First"
    assert names[-2:] == ["Appended Wants", "Appended Second"]
    assert names.index("Investments") < names.index("Appended Wants")


async def test_expense_category_rename_budget_loan_guard_delete_and_audit(
    client: AsyncClient, session: AsyncSession
) -> None:
    headers = await _register_with_csrf(
        client,
        household_name="Category Lifecycle",
        name="Asha",
        email="category-lifecycle@example.com",
    )

    created = await client.post(
        "/api/v1/expense-categories",
        json={
            "name": "Dining",
            "bucket": "wants",
            "monthly_budget_paise": 300_000,
        },
        headers=headers,
    )
    assert created.status_code == 200, created.text
    dining = created.json()

    # Rename and case-insensitive duplicate handling.
    renamed = await client.patch(
        f"/api/v1/expense-categories/{dining['id']}",
        json={"name": "Dining Out"},
        headers=headers,
    )
    assert renamed.status_code == 200, renamed.text
    assert renamed.json()["name"] == "Dining Out"
    case_only = await client.patch(
        f"/api/v1/expense-categories/{dining['id']}",
        json={"name": "DINING OUT"},
        headers=headers,
    )
    assert case_only.status_code == 200, case_only.text
    assert case_only.json()["name"] == "DINING OUT"
    dup = await client.patch(
        f"/api/v1/expense-categories/{dining['id']}",
        json={"name": "groceries"},
        headers=headers,
    )
    assert dup.status_code == 409
    assert "already exists" in dup.json()["error"]["message"]
    whitespace = await client.patch(
        f"/api/v1/expense-categories/{dining['id']}",
        json={"name": "   "},
        headers=headers,
    )
    assert whitespace.status_code == 400

    # Budget update, clear, zero, and bounds validation.
    updated = await client.patch(
        f"/api/v1/expense-categories/{dining['id']}",
        json={"monthly_budget_paise": 450_000},
        headers=headers,
    )
    assert updated.status_code == 200, updated.text
    assert updated.json()["monthly_budget_paise"] == 450_000
    cleared = await client.patch(
        f"/api/v1/expense-categories/{dining['id']}",
        json={"monthly_budget_paise": None},
        headers=headers,
    )
    assert cleared.status_code == 200, cleared.text
    assert cleared.json()["monthly_budget_paise"] is None
    zero = await client.patch(
        f"/api/v1/expense-categories/{dining['id']}",
        json={"monthly_budget_paise": 0},
        headers=headers,
    )
    assert zero.status_code == 200, zero.text
    assert zero.json()["monthly_budget_paise"] == 0
    negative = await client.patch(
        f"/api/v1/expense-categories/{dining['id']}",
        json={"monthly_budget_paise": -1},
        headers=headers,
    )
    assert negative.status_code == 422
    overflow = await client.patch(
        f"/api/v1/expense-categories/{dining['id']}",
        json={"monthly_budget_paise": 2**63},
        headers=headers,
    )
    assert overflow.status_code == 422

    # Loan safeguard: blocked when expenses use the category, allowed when unused.
    used_cat = (
        await client.post(
            "/api/v1/expense-categories",
            json={"name": "Used Category", "bucket": "needs"},
            headers=headers,
        )
    ).json()
    expense = await client.post(
        "/api/v1/expenses",
        json={
            "on": date(2026, 10, 1).isoformat(),
            "label": "Used category expense",
            "amount_paise": 12_500,
            "category_id": used_cat["id"],
        },
        headers=headers,
    )
    assert expense.status_code == 200, expense.text
    blocked_loan = await client.patch(
        f"/api/v1/expense-categories/{used_cat['id']}",
        json={"bucket": "loan"},
        headers=headers,
    )
    assert blocked_loan.status_code == 400
    assert "cannot be changed to Loan" in blocked_loan.json()["error"]["message"]
    loan_ok = await client.patch(
        f"/api/v1/expense-categories/{dining['id']}",
        json={"bucket": "loan"},
        headers=headers,
    )
    assert loan_ok.status_code == 200, loan_ok.text
    assert loan_ok.json()["bucket"] == "loan"

    # Deleting a category referenced by expenses returns 409 and leaves it intact.
    used_delete = await client.delete(
        f"/api/v1/expense-categories/{used_cat['id']}",
        headers=headers,
    )
    assert used_delete.status_code == 409
    assert "used by 1 expense" in used_delete.json()["error"]["message"]

    # Deleting an unused default category works and GET does not reseed it.
    defaults = (await client.get("/api/v1/expense-categories")).json()
    entertainment = next(c for c in defaults if c["name"] == "Entertainment")
    delete_unused = await client.delete(
        f"/api/v1/expense-categories/{entertainment['id']}",
        headers=headers,
    )
    assert delete_unused.status_code == 200, delete_unused.text
    assert delete_unused.json() == {"status": "removed"}
    after = (await client.get("/api/v1/expense-categories")).json()
    assert entertainment["id"] not in {c["id"] for c in after}
    assert "Entertainment" not in {c["name"] for c in after}

    # Missing/cross-household delete returns 404.
    missing = await client.delete(
        "/api/v1/expense-categories/999999",
        headers=headers,
    )
    assert missing.status_code == 404

    # Audit event exists with the deleted entity metadata.
    events = list(
        (
            await session.execute(
                select(ActivityEvent).where(
                    ActivityEvent.entity_type == "expense_category",
                    ActivityEvent.entity_id == entertainment["id"],
                    ActivityEvent.action == "expense_category.deleted",
                )
            )
        )
        .scalars()
        .all()
    )
    assert len(events) == 1
    assert events[0].summary == "Deleted expense category 'Entertainment'"
    activity = await client.get(
        "/api/v1/activity",
        params={"entity_type": "expense_category", "entity_id": entertainment["id"]},
    )
    assert activity.status_code == 200, activity.text
    assert any(item["action"] == "expense_category.deleted" for item in activity.json())


async def test_new_household_receives_default_expense_categories(
    client: AsyncClient,
) -> None:
    headers = await _register_with_csrf(
        client, household_name="Defaults House", name="Asha", email="defaults@example.com"
    )

    listed = await client.get("/api/v1/expense-categories")
    assert listed.status_code == 200, listed.text
    categories = listed.json()
    by_name = {c["name"]: c for c in categories}
    assert set(by_name) == {
        "Housing",
        "Groceries",
        "Utilities",
        "Transport",
        "Health",
        "Outside Food",
        "Shopping",
        "Entertainment",
        "Investments",
    }
    assert {name: c["bucket"] for name, c in by_name.items()} == {
        "Housing": "needs",
        "Groceries": "needs",
        "Utilities": "needs",
        "Transport": "needs",
        "Health": "needs",
        "Outside Food": "wants",
        "Shopping": "wants",
        "Entertainment": "wants",
        "Investments": "investment",
    }
    assert all(c["bucket"] != "loan" for c in categories)

    # Renaming/reclassifying a default is preserved; listing again is read-only and does
    # not re-create the old default name or change the category count.
    groceries = by_name["Groceries"]
    updated = await client.patch(
        f"/api/v1/expense-categories/{groceries['id']}",
        json={"bucket": "wants", "name": "Food"},
        headers=headers,
    )
    assert updated.status_code == 200, updated.text
    assert updated.json()["bucket"] == "wants"
    assert updated.json()["name"] == "Food"
    re_listed = (await client.get("/api/v1/expense-categories")).json()
    assert len(re_listed) == len(categories)
    re_names = {c["name"] for c in re_listed}
    assert "Groceries" not in re_names
    assert "Food" in re_names
    re_updated = next(c for c in re_listed if c["id"] == groceries["id"])
    assert re_updated["bucket"] == "wants"


async def test_expenses_crud_filters_credit_card_and_cursor_pagination(
    client: AsyncClient,
) -> None:
    headers = await _register_with_csrf(client)

    # Use seeded default Groceries category; create a custom wants category, bank asset, and card
    cat_needs = await _category_by_name(client, "Groceries")
    cat_wants = (
        await client.post(
            "/api/v1/expense-categories",
            json={"name": "Dining", "bucket": "wants"},
            headers=headers,
        )
    ).json()
    bank = (
        await client.post(
            "/api/v1/assets",
            json={
                "category": "bank",
                "name": "Checking Account",
                "invested_paise": 500_000,
                "current_value_paise": 500_000,
            },
            headers=headers,
        )
    ).json()
    card = (
        await client.post(
            "/api/v1/credit-cards",
            json={
                "name": "Rewards Card",
                "issuer": "Sample Bank",
                "last4": "1234",
                "due_day": 15,
            },
            headers=headers,
        )
    ).json()

    # Seed 5 expenses across dates, including 2 on the same date for tie-breaking
    payloads = [
        {
            "on": "2026-10-01",
            "label": "Supermarket Run",
            "amount_paise": 250_000,
            "category_id": cat_needs["id"],
            "owner": "Asha",
            "payment_method": "upi",
            "asset_id": bank["id"],
            "note": "Weekly veggies",
            "source": "import",
            "external_ref": "row-1",
        },
        {
            "on": "2026-10-05",
            "label": "Coffee Shop",
            "amount_paise": 35_000,
            "category_id": cat_wants["id"],
            "owner": "Asha",
            "payment_method": "credit_card",
            "credit_card_id": card["id"],
        },
        {
            "on": "2026-10-05",
            "label": "Bakery Bread",
            "amount_paise": 20_000,
            "category_id": cat_needs["id"],
            "owner": "Asha",
            "payment_method": "cash",
        },
        {
            "on": "2026-10-12",
            "label": "Dinner Out",
            "amount_paise": 180_000,
            "category_id": cat_wants["id"],
            "owner": "Asha",
            "payment_method": "credit_card",
            "credit_card_id": card["id"],
            "note": "Birthday dinner",
        },
        {
            "on": "2026-09-28",
            "label": "Previous Month Fuel",
            "amount_paise": 150_000,
            "category_id": cat_needs["id"],
            "owner": "Asha",
            "payment_method": "debit_card",
        },
    ]
    created_ids: list[int] = []
    for p in payloads:
        resp = await client.post("/api/v1/expenses", json=p, headers=headers)
        assert resp.status_code == 200, resp.text
        created_ids.append(resp.json()["id"])

    # Duplicate external_ref for same source -> 409
    dup_ref = await client.post(
        "/api/v1/expenses",
        json={
            "on": "2026-10-01",
            "label": "Duplicate",
            "amount_paise": 1000,
            "source": "import",
            "external_ref": "row-1",
        },
        headers=headers,
    )
    assert dup_ref.status_code == 409

    # Invalid amount -> 422
    bad_amt = await client.post(
        "/api/v1/expenses",
        json={"on": "2026-10-01", "label": "Zero", "amount_paise": 0},
        headers=headers,
    )
    assert bad_amt.status_code == 422

    # Cursor pagination with limit=2 walks all 5 rows without duplicates or gaps
    seen_ids: list[int] = []
    cursor: str | None = None
    pages = 0
    while True:
        params: dict[str, str | int] = {"limit": 2}
        if cursor is not None:
            params["cursor"] = cursor
        page_resp = await client.get("/api/v1/expenses", params=params)
        assert page_resp.status_code == 200, page_resp.text
        page = page_resp.json()
        pages += 1
        seen_ids.extend(item["id"] for item in page["items"])
        cursor = page["next_cursor"]
        if cursor is None:
            break

    assert pages == 3
    assert len(seen_ids) == 5
    assert set(seen_ids) == set(created_ids)
    # Verify descending order by (on, id)
    assert seen_ids == [
        created_ids[3],  # 2026-10-12
        created_ids[2],  # 2026-10-05 higher id
        created_ids[1],  # 2026-10-05 lower id
        created_ids[0],  # 2026-10-01
        created_ids[4],  # 2026-09-28
    ]

    # Malformed cursor variants -> 400
    for bad in ("not-a-valid-cursor", "e30", "eyJvbiI6IjIwMjYtMTAtMDEiLCJpZCI6MH0", "eyJvbiI6ImJhZC1kYXRlIiwiaWQiOjF9"):
        bad_cursor = await client.get("/api/v1/expenses", params={"cursor": bad})
        assert bad_cursor.status_code == 400, f"Expected 400 for cursor={bad!r}, got {bad_cursor.status_code}"

    # Invalid month format -> 400
    bad_month = await client.get("/api/v1/expenses", params={"month": "2026-13"})
    assert bad_month.status_code == 400

    # Filters
    month_res = (await client.get("/api/v1/expenses", params={"month": "2026-10"})).json()
    assert len(month_res["items"]) == 4

    range_res = (
        await client.get(
            "/api/v1/expenses",
            params={"date_from": "2026-10-05", "date_to": "2026-10-12"},
        )
    ).json()
    assert len(range_res["items"]) == 3

    bad_range = await client.get(
        "/api/v1/expenses",
        params={"date_from": "2026-10-15", "date_to": "2026-10-05"},
    )
    assert bad_range.status_code == 400

    card_res = (
        await client.get("/api/v1/expenses", params={"credit_card_id": card["id"]})
    ).json()
    assert len(card_res["items"]) == 2
    assert all(item["credit_card_id"] == card["id"] for item in card_res["items"])

    bucket_res = (await client.get("/api/v1/expenses", params={"bucket": "wants"})).json()
    assert {item["label"] for item in bucket_res["items"]} == {"Coffee Shop", "Dinner Out"}

    search_res = (await client.get("/api/v1/expenses", params={"q": "birthday"})).json()
    assert len(search_res["items"]) == 1
    assert search_res["items"][0]["label"] == "Dinner Out"

    # LIKE wildcards in search are escaped literally
    pct_search = (await client.get("/api/v1/expenses", params={"q": "%"})).json()
    assert pct_search["items"] == []
    underscore_search = (await client.get("/api/v1/expenses", params={"q": "_____"})).json()
    assert underscore_search["items"] == []

    # GET single expense
    one_id = created_ids[1]
    one = await client.get(f"/api/v1/expenses/{one_id}")
    assert one.status_code == 200, one.text
    assert one.json()["credit_card_id"] == card["id"]

    # PATCH expense: update amount and unlink credit card + category
    patched = await client.patch(
        f"/api/v1/expenses/{one_id}",
        json={
            "amount_paise": 42_000,
            "credit_card_id": None,
            "category_id": None,
            "note": "Paid in cash instead",
            "payment_method": "cash",
        },
        headers=headers,
    )
    assert patched.status_code == 200, patched.text
    assert patched.json()["amount_paise"] == 42_000
    assert patched.json()["credit_card_id"] is None
    assert patched.json()["category_id"] is None
    assert patched.json()["note"] == "Paid in cash instead"
    assert patched.json()["payment_method"] == "cash"

    # DELETE expense
    deleted = await client.delete(f"/api/v1/expenses/{one_id}", headers=headers)
    assert deleted.status_code == 200, deleted.text
    assert deleted.json() == {"status": "removed"}
    assert (await client.get(f"/api/v1/expenses/{one_id}")).status_code == 404


async def test_money_flow_summary_endpoint(client: AsyncClient, session: AsyncSession) -> None:
    headers = await _register_with_csrf(client)

    # Income for 2026-10: 100,000.00 INR
    inc = await client.put(
        "/api/v1/income/2026-10",
        json={"take_home_paise": 10_000_000, "owner": "Asha"},
        headers=headers,
    )
    assert inc.status_code == 200, inc.text

    # Loan + payment in 2026-10: 20,000.00 INR
    loan = await client.post(
        "/api/v1/loans",
        json={
            "name": "Home Loan",
            "owner": "Asha",
            "principal_paise": 100_000_000,
            "outstanding_paise": 80_000_000,
            "interest_rate_pct": 8.5,
            "emi_paise": 2_000_000,
            "tenure_months": 120,
        },
        headers=headers,
    )
    assert loan.status_code == 200, loan.text
    pay = await client.post(
        f"/api/v1/loans/{loan.json()['id']}/payments",
        json={
            "on": "2026-10-05",
            "amount_paise": 2_000_000,
            "kind": "emi",
        },
        headers=headers,
    )
    assert pay.status_code == 200, pay.text

    # Categories & expenses
    needs_cat = await _category_by_name(client, "Groceries")
    wants_cat = (
        await client.post(
            "/api/v1/expense-categories",
            json={"name": "Dining", "bucket": "wants"},
            headers=headers,
        )
    ).json()
    loan_cat = (
        await client.post(
            "/api/v1/expense-categories",
            json={"name": "EMI Import", "bucket": "loan"},
            headers=headers,
        )
    ).json()

    await client.post(
        "/api/v1/expenses",
        json={
            "on": "2026-10-03",
            "label": "Monthly Groceries",
            "amount_paise": 1_500_000,
            "category_id": needs_cat["id"],
            "owner": "Asha",
        },
        headers=headers,
    )
    await client.post(
        "/api/v1/expenses",
        json={
            "on": "2026-10-08",
            "label": "Weekend Dinner",
            "amount_paise": 500_000,
            "category_id": wants_cat["id"],
            "owner": "Asha",
        },
        headers=headers,
    )
    # Loan-bucket expense must NOT double-count into spent
    household = await session.scalar(select(Household))
    session.add(
        Expense(
            household_id=household.id,
            on=date(2026, 10, 5),
            label="Imported EMI",
            amount_paise=2_000_000,
            category_id=loan_cat["id"],
            owner="Asha",
            source="import",
        )
    )
    await session.commit()
    # September expense excluded from October summary
    await client.post(
        "/api/v1/expenses",
        json={
            "on": date(2026, 9, 15).isoformat(),
            "label": "Old Groceries",
            "amount_paise": 900_000,
            "category_id": needs_cat["id"],
            "owner": "Asha",
        },
        headers=headers,
    )

    resp = await client.get(
        "/api/v1/expenses/summary",
        params={"month": "2026-10", "owner": "Asha"},
    )
    assert resp.status_code == 200, resp.text
    summary = resp.json()
    assert summary["month"] == "2026-10"
    assert summary["scope"] == "month"
    assert summary["owner"] == "Asha"
    assert summary["income_paise"] == 10_000_000
    assert summary["needs_paise"] == 1_500_000
    assert summary["wants_paise"] == 500_000
    assert summary["spent_paise"] == 2_000_000
    assert summary["loan_repayment_paise"] == 2_000_000
    assert summary["excluded_loan_paise"] == 2_000_000
    assert summary["total_outflow_paise"] == 4_000_000
    assert summary["cash_in_hand_paise"] == 6_000_000
    assert summary["expense_count"] == 2
    assert summary["total_expense_count"] == 3
    assert summary["spent_pct"] == 20.0
    assert summary["cash_in_hand_pct"] == 60.0
    assert len(summary["by_category"]) == 2
    assert summary["by_category"][0]["name"] == "Groceries"

    # All-time summary includes September expense
    all_resp = await client.get("/api/v1/expenses/summary")
    assert all_resp.status_code == 200, all_resp.text
    assert all_resp.json()["scope"] == "all"
    assert all_resp.json()["needs_paise"] == 2_400_000


async def test_expenses_cross_household_isolation(
    client: AsyncClient, session: AsyncSession
) -> None:
    headers_a = await _register_with_csrf(
        client, household_name="House A", name="Alice", email="alice@example.com"
    )
    cat_a = (
        await client.post(
            "/api/v1/expense-categories",
            json={"name": "Alice Groceries", "bucket": "needs"},
            headers=headers_a,
        )
    ).json()
    asset_a = (
        await client.post(
            "/api/v1/assets",
            json={
                "category": "bank",
                "name": "Alice Bank",
                "invested_paise": 100_000,
                "current_value_paise": 100_000,
            },
            headers=headers_a,
        )
    ).json()
    card_a = (
        await client.post(
            "/api/v1/credit-cards",
            json={"name": "Alice Card", "due_day": 10},
            headers=headers_a,
        )
    ).json()
    exp_a = (
        await client.post(
            "/api/v1/expenses",
            json={
                "on": "2026-10-10",
                "label": "Alice Expense",
                "amount_paise": 50_000,
                "category_id": cat_a["id"],
                "asset_id": asset_a["id"],
                "credit_card_id": card_a["id"],
                "payment_method": "credit_card",
            },
            headers=headers_a,
        )
    ).json()

    # Seed Household B directly and log in
    house_b = Household(name="House B")
    session.add(house_b)
    await session.flush()
    user_b = User(
        household_id=house_b.id,
        email="bob@example.com",
        name="Bob",
        password_hash=hash_password(PASSWORD),
    )
    session.add(user_b)
    await session.commit()

    await client.post("/api/v1/auth/logout", headers=headers_a)
    headers_b = await _login_with_csrf(client, "bob@example.com", PASSWORD)

    # Cannot see A's categories or expenses (listing stays read-only for a directly-created B)
    assert (await client.get("/api/v1/expense-categories")).json() == []
    assert (await client.get("/api/v1/expenses")).json() == {"items": [], "next_cursor": None}

    # Cannot read, update, or delete A's resources
    assert (await client.get(f"/api/v1/expenses/{exp_a['id']}")).status_code == 404
    assert (
        await client.patch(
            f"/api/v1/expenses/{exp_a['id']}",
            json={"label": "Tampered"},
            headers=headers_b,
        )
    ).status_code == 404
    assert (
        await client.delete(f"/api/v1/expenses/{exp_a['id']}", headers=headers_b)
    ).status_code == 404
    assert (
        await client.patch(
            f"/api/v1/expense-categories/{cat_a['id']}",
            json={"bucket": "excluded"},
            headers=headers_b,
        )
    ).status_code == 404
    assert (
        await client.delete(f"/api/v1/expense-categories/{cat_a['id']}", headers=headers_b)
    ).status_code == 404

    # Cannot reference A's category, asset, or card when creating an expense
    for bad_ref in (
        {"category_id": cat_a["id"]},
        {"asset_id": asset_a["id"]},
        {"credit_card_id": card_a["id"]},
    ):
        resp = await client.post(
            "/api/v1/expenses",
            json={"on": "2026-10-10", "label": "Cross Ref", "amount_paise": 1000, **bad_ref},
            headers=headers_b,
        )
        assert resp.status_code == 404, f"Expected 404 for {bad_ref}, got {resp.status_code}"

    # Create B's own expense and ensure PATCH cannot link to A's category/asset/card
    exp_b = (
        await client.post(
            "/api/v1/expenses",
            json={"on": "2026-10-10", "label": "Bob Expense", "amount_paise": 20_000},
            headers=headers_b,
        )
    ).json()
    for bad_ref in (
        {"category_id": cat_a["id"]},
        {"asset_id": asset_a["id"]},
        {"credit_card_id": card_a["id"]},
    ):
        resp = await client.patch(
            f"/api/v1/expenses/{exp_b['id']}",
            json=bad_ref,
            headers=headers_b,
        )
        assert resp.status_code == 404, f"Expected 404 for PATCH {bad_ref}, got {resp.status_code}"

    # B's summary excludes A's data
    summary_b = (
        await client.get("/api/v1/expenses/summary", params={"month": "2026-10"})
    ).json()
    assert summary_b["spent_paise"] == 20_000
    assert summary_b["expense_count"] == 1


async def test_uncategorized_wants_excluded_buckets_and_zero_income_summary(
    client: AsyncClient,
) -> None:
    headers = await _register_with_csrf(
        client, household_name="Buckets House", name="Nadia", email="nadia@example.com"
    )

    cat_inv = (
        await client.post(
            "/api/v1/expense-categories",
            json={"name": "Index Fund Import", "bucket": "investment"},
            headers=headers,
        )
    ).json()
    cat_excl = (
        await client.post(
            "/api/v1/expense-categories",
            json={"name": "Own Transfer", "bucket": "excluded"},
            headers=headers,
        )
    ).json()
    cat_wants = (
        await client.post(
            "/api/v1/expense-categories",
            json={"name": "Dining", "bucket": "wants"},
            headers=headers,
        )
    ).json()

    await client.post(
        "/api/v1/expenses",
        json={
            "on": "2026-11-02",
            "label": "Uncategorized Snack",
            "amount_paise": 15_000,
        },
        headers=headers,
    )
    await client.post(
        "/api/v1/expenses",
        json={
            "on": "2026-11-03",
            "label": "Cafe",
            "amount_paise": 25_000,
            "category_id": cat_wants["id"],
        },
        headers=headers,
    )
    await client.post(
        "/api/v1/expenses",
        json={
            "on": "2026-11-04",
            "label": "SIP Duplicate",
            "amount_paise": 100_000,
            "category_id": cat_inv["id"],
        },
        headers=headers,
    )
    await client.post(
        "/api/v1/expenses",
        json={
            "on": "2026-11-05",
            "label": "Self Transfer",
            "amount_paise": 50_000,
            "category_id": cat_excl["id"],
        },
        headers=headers,
    )

    # bucket=wants includes uncategorized rows consistently with summary
    wants_list = (
        await client.get("/api/v1/expenses", params={"month": "2026-11", "bucket": "wants"})
    ).json()
    assert {item["label"] for item in wants_list["items"]} == {"Uncategorized Snack", "Cafe"}

    # Zero-income month returns negative cash_in_hand_paise and None percentages
    summary = (
        await client.get("/api/v1/expenses/summary", params={"month": "2026-11"})
    ).json()
    assert summary["income_paise"] == 0
    assert summary["wants_paise"] == 40_000
    assert summary["spent_paise"] == 40_000
    assert summary["excluded_investment_paise"] == 100_000
    assert summary["excluded_other_paise"] == 50_000
    assert summary["cash_in_hand_paise"] == -40_000
    assert summary["expense_count"] == 2
    assert summary["total_expense_count"] == 4
    for pct_key in (
        "needs_pct",
        "wants_pct",
        "spent_pct",
        "insurance_pct",
        "loan_repayment_pct",
        "invested_pct",
        "cash_in_hand_pct",
    ):
        assert summary[pct_key] is None

    # Invalid month format rejected on summary endpoint
    bad_summary_month = await client.get(
        "/api/v1/expenses/summary", params={"month": "2026-13"}
    )
    assert bad_summary_month.status_code == 400


async def test_expenses_limit_bounds_validation(client: AsyncClient) -> None:
    await _register_with_csrf(
        client, household_name="Bounds House", name="Asha", email="bounds@example.com"
    )

    for bad_limit in (0, -1, 501):
        resp = await client.get("/api/v1/expenses", params={"limit": bad_limit})
        assert resp.status_code == 422, f"Expected 422 for limit={bad_limit}, got {resp.status_code}"

    for ok_limit in (1, 500):
        resp = await client.get("/api/v1/expenses", params={"limit": ok_limit})
        assert resp.status_code == 200, f"Expected 200 for limit={ok_limit}, got {resp.status_code}"


async def test_expenses_and_summary_view_id_scoping(
    client: AsyncClient, session: AsyncSession
) -> None:
    headers_a = await _register_with_csrf(
        client, household_name="View House A", name="Asha", email="viewa@example.com"
    )
    for name in ("Priya", "Vikram"):
        added = await client.post("/api/v1/owners", json={"name": name}, headers=headers_a)
        assert added.status_code == 200, added.text

    view_resp = await client.post(
        "/api/v1/views",
        json={"name": "Asha + Priya", "members": ["Asha", "Priya"]},
        headers=headers_a,
    )
    assert view_resp.status_code == 200, view_resp.text
    view_a_id = view_resp.json()["id"]

    # Income per owner in 2026-10
    for owner, amount in (("Asha", 5_000_000), ("Priya", 3_000_000), ("Vikram", 2_000_000)):
        inc = await client.put(
            "/api/v1/income/2026-10",
            json={"take_home_paise": amount, "owner": owner},
            headers=headers_a,
        )
        assert inc.status_code == 200, inc.text

    needs_cat = await _category_by_name(client, "Groceries")
    for owner, label, amount in (
        ("Asha", "Asha Groceries", 100_000),
        ("Priya", "Priya Groceries", 200_000),
        ("Vikram", "Vikram Groceries", 400_000),
    ):
        exp = await client.post(
            "/api/v1/expenses",
            json={
                "on": "2026-10-10",
                "label": label,
                "amount_paise": amount,
                "category_id": needs_cat["id"],
                "owner": owner,
            },
            headers=headers_a,
        )
        assert exp.status_code == 200, exp.text

    # Multi-member investment with split owner_allocations (Asha 40%, Priya 30%, Vikram 30%)
    mf = await client.post(
        "/api/v1/assets",
        json={
            "category": "mutual_funds",
            "name": "Family Index Fund",
            "invested_paise": 0,
            "current_value_paise": 0,
            "owner_allocations": {"Asha": 40, "Priya": 30, "Vikram": 30},
        },
        headers=headers_a,
    )
    assert mf.status_code == 200, mf.text
    inv_tx = await client.post(
        f"/api/v1/assets/{mf.json()['id']}/investment-transactions",
        json={
            "kind": "investment",
            "on": "2026-10-12",
            "amount_paise": 1_000_000,
        },
        headers=headers_a,
    )
    assert inv_tx.status_code == 200, inv_tx.text

    # List filtered by view_id includes only view members
    list_res = await client.get(
        "/api/v1/expenses", params={"month": "2026-10", "view_id": view_a_id}
    )
    assert list_res.status_code == 200, list_res.text
    assert {item["label"] for item in list_res.json()["items"]} == {
        "Asha Groceries",
        "Priya Groceries",
    }

    # Summary filtered by view_id combines only view members (including split investment share)
    summary_res = await client.get(
        "/api/v1/expenses/summary", params={"month": "2026-10", "view_id": view_a_id}
    )
    assert summary_res.status_code == 200, summary_res.text
    summary = summary_res.json()
    assert summary["income_paise"] == 8_000_000
    assert summary["needs_paise"] == 300_000
    assert summary["spent_paise"] == 300_000
    assert summary["invested_paise"] == 700_000
    assert summary["total_outflow_paise"] == 1_000_000
    assert summary["expense_count"] == 2
    assert summary["cash_in_hand_paise"] == 7_000_000

    # owner + view_id together rejected with 400
    for path in ("/api/v1/expenses", "/api/v1/expenses/summary"):
        both = await client.get(path, params={"owner": "Asha", "view_id": view_a_id})
        assert both.status_code == 400, f"Expected 400 for {path} with owner+view_id"

    # Unknown view_id rejected with 404
    for path in ("/api/v1/expenses", "/api/v1/expenses/summary"):
        missing = await client.get(path, params={"view_id": 999999})
        assert missing.status_code == 404, f"Expected 404 for {path} with missing view_id"

    # Cross-household view_id rejected with 404
    house_b = Household(name="View House B")
    session.add(house_b)
    await session.flush()
    user_b = User(
        household_id=house_b.id,
        email="viewb@example.com",
        name="Bob",
        password_hash=hash_password(PASSWORD),
    )
    session.add(user_b)
    await session.commit()

    await client.post("/api/v1/auth/logout", headers=headers_a)
    await _login_with_csrf(client, "viewb@example.com", PASSWORD)
    for path in ("/api/v1/expenses", "/api/v1/expenses/summary"):
        cross = await client.get(path, params={"view_id": view_a_id})
        assert cross.status_code == 404, f"Expected 404 for {path} with cross-household view_id"
