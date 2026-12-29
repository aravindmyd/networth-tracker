"""Calendar totals and unified expense/loan entry API."""

from datetime import date

from sqlalchemy import select
from test_expenses_api import _register_with_csrf

from wealthtracker.models import Expense, Household, Loan, LoanPayment, LoanScheduleItem


async def test_calendar_complete_pagination_scoping_and_filters(client, session):
    headers = await _register_with_csrf(client)
    household = await session.scalar(select(Household))
    for name in ("Priya", "Vikram"):
        assert (await client.post("/api/v1/owners", json={"name": name}, headers=headers)).is_success
    view = (await client.post(
        "/api/v1/views", json={"name": "Priya", "members": ["Priya"]}, headers=headers
    )).json()
    category = (await client.post(
        "/api/v1/expense-categories", json={"name": "Food", "bucket": "needs"},
        headers=headers,
    )).json()
    legacy_category = (await client.post(
        "/api/v1/expense-categories", json={"name": "Loan", "bucket": "loan"},
        headers=headers,
    )).json()
    other = Household(name="Other")
    session.add(other)
    await session.flush()
    loans = [
        Loan(household_id=household.id, name="Home Loan", owner="Priya", principal_paise=1000),
        Loan(household_id=household.id, name="Other Loan", owner="Vikram", principal_paise=1000),
        Loan(household_id=other.id, name="Foreign Loan", owner="Priya", principal_paise=1000),
    ]
    session.add_all(loans)
    await session.flush()
    day = date(2020, 5, 5)
    session.add_all([
        Expense(household_id=household.id, on=day, label="Lunch", amount_paise=1,
                owner="Priya", category_id=category["id"], payment_method="cash")
        for _ in range(510)
    ])
    session.add_all([
        Expense(household_id=household.id, on=day, label="Old loan", amount_paise=10000,
                category_id=legacy_category["id"], source="import"),
        Expense(household_id=other.id, on=day, label="Foreign", amount_paise=5000, owner="Priya"),
        LoanPayment(loan_id=loans[0].id, on=day, amount_paise=20, note="Bank payment"),
        LoanPayment(loan_id=loans[0].id, on=day, amount_paise=30, is_prepayment=True),
        LoanPayment(loan_id=loans[1].id, on=day, amount_paise=40),
        LoanPayment(loan_id=loans[2].id, on=day, amount_paise=5000),
        LoanPayment(loan_id=loans[0].id, on=date(2999, 1, 1), amount_paise=900),
        LoanScheduleItem(loan_id=loans[0].id, number=1, due_on=day, emi_paise=700,
                         principal_paise=500, interest_paise=200, balance_paise=500),
    ])
    await session.commit()
    totals_url = "/api/v1/expenses/calendar/totals"
    entries_url = "/api/v1/expenses/calendar/entries"
    bounds = {"date_from": "2020-05-01", "date_to": "2020-05-31"}
    response = await client.get(totals_url, params=bounds)
    assert response.status_code == 200, response.text
    assert response.json()["days"] == [{"on": day.isoformat(), "total_paise": 600}]

    collected = []
    cursor = None
    while True:
        params = {"on": day.isoformat(), "limit": 73}
        if cursor:
            params["cursor"] = cursor
        response = await client.get(entries_url, params=params)
        assert response.status_code == 200, response.text
        body = response.json()
        collected.extend(body["items"])
        cursor = body["next_cursor"]
        if cursor is None:
            break
    assert len(collected) == 513
    assert sum(item["amount_paise"] for item in collected) == 600
    assert len({(item["kind"], item["id"]) for item in collected}) == 513
    assert [item["kind"] for item in collected[:3]] == ["loan_payment"] * 3
    assert collected[3]["kind"] == "expense"
    cursor = None
    boundary = []
    for _ in range(4):
        params = {"on": day.isoformat(), "limit": 1}
        if cursor:
            params["cursor"] = cursor
        page = (await client.get(entries_url, params=params)).json()
        boundary.extend(page["items"])
        cursor = page["next_cursor"]
    assert boundary == collected[:4]

    async def total(**filters):
        response = await client.get(totals_url, params={**bounds, **filters})
        assert response.status_code == 200, response.text
        return sum(day["total_paise"] for day in response.json()["days"])

    assert await total(owner="priya") == 560
    assert await total(view_id=view["id"]) == 560
    assert await total(owner="Vikram") == 40
    assert await total(bucket="loan") == 90
    assert await total(bucket="needs") == 510
    assert await total(category_id=category["id"]) == 510
    assert await total(category_id=legacy_category["id"]) == 0
    assert await total(payment_method="cash") == 510
    assert await total(credit_card_id=99) == 0
    assert await total(q="bank") == 20
    assert await total(q="lunch") == 510
    response = await client.get(entries_url, params={"on": day.isoformat(), "owner": "Vikram"})
    assert [(item["kind"], item["amount_paise"]) for item in response.json()["items"]] == [
        ("loan_payment", 40)
    ]
    assert (await client.get(totals_url, params={**bounds, "owner": "Priya",
                                                 "view_id": view["id"]})).status_code == 400
    assert (await client.get(totals_url, params={"date_from": "2999-01-01",
                                                 "date_to": "2999-01-01"})).json()["days"] == []
    assert (await client.get(totals_url, params={"date_from": "2020-01-01",
                                                 "date_to": "2020-04-01"})).status_code == 400
    assert (await client.get(entries_url, params={"on": "2020-05-06",
                                                  "cursor": "not-a-cursor"})).status_code == 400
    legacy = await client.get("/api/v1/expenses", params={"category_id": legacy_category["id"]})
    assert [item["label"] for item in legacy.json()["items"]] == ["Old loan"]


async def test_manual_loan_expenses_rejected_without_changing_existing_data(client, session):
    headers = await _register_with_csrf(client)
    household = await session.scalar(select(Household))
    loan_category = (await client.post(
        "/api/v1/expense-categories", json={"name": "Loan", "bucket": "loan"},
        headers=headers,
    )).json()
    food_category = (await client.post(
        "/api/v1/expense-categories", json={"name": "Food", "bucket": "needs"},
        headers=headers,
    )).json()
    payload = {"on": "2020-01-01", "label": "Payment", "amount_paise": 100,
               "category_id": loan_category["id"]}
    for source in ("web", "agent", "import"):
        response = await client.post("/api/v1/expenses", json={**payload, "source": source},
                                     headers=headers)
        assert response.status_code == 400
        assert "Loans tab" in response.json()["detail"]
    regular = await client.post("/api/v1/expenses",
                                json={**payload, "category_id": food_category["id"]},
                                headers=headers)
    assert regular.status_code == 200
    response = await client.patch(f"/api/v1/expenses/{regular.json()['id']}",
                                  json={"category_id": loan_category["id"]}, headers=headers)
    assert response.status_code == 400
    response = await client.patch(f"/api/v1/expense-categories/{food_category['id']}",
                                  json={"bucket": "loan"}, headers=headers)
    assert response.status_code == 400
    legacy = Expense(household_id=household.id, on=date(2020, 1, 1), label="Legacy",
                     amount_paise=100, category_id=loan_category["id"], source="import")
    session.add(legacy)
    await session.commit()
    response = await client.patch(f"/api/v1/expenses/{legacy.id}",
                                  json={"label": "Corrected legacy"}, headers=headers)
    assert response.status_code == 200
    response = await client.patch(
        f"/api/v1/expenses/{legacy.id}",
        json={"category_id": loan_category["id"]},
        headers=headers,
    )
    assert response.status_code == 200
    response = await client.patch(f"/api/v1/expenses/{legacy.id}",
                                  json={"category_id": None}, headers=headers)
    assert response.status_code == 200
