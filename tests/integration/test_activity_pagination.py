"""Integration tests for cursor-paginated and filtered activity endpoints."""

from __future__ import annotations

from datetime import date, timedelta

from httpx import AsyncClient

PASSWORD = "WealthLedger#2026"


async def _register_with_csrf(client: AsyncClient) -> dict[str, str]:
    resp = await client.post(
        "/api/v1/auth/register",
        json={
            "household_name": "Activity Test",
            "name": "Asha",
            "email": "activity@example.com",
            "password": PASSWORD,
        },
    )
    assert resp.status_code == 200, resp.text
    token = client.cookies.get("wt_csrf")
    assert token
    return {"X-CSRF-Token": token}


async def test_activity_page_cursor_and_filters(client: AsyncClient) -> None:
    headers = await _register_with_csrf(client)
    names = ["Alpha Cash", "Beta Cash", "Gamma Cash", "Delta Cash", "Epsilon Cash"]
    for name in names:
        resp = await client.post(
            "/api/v1/assets",
            json={
                "category": "cash",
                "name": name,
                "invested_paise": 10_000,
                "current_value_paise": 10_000,
            },
            headers=headers,
        )
        assert resp.status_code == 200, resp.text

    seen_ids: list[int] = []
    cursor: str | None = None
    pages = 0
    while True:
        params: dict[str, str | int] = {"limit": 2, "entity_type": "asset"}
        if cursor is not None:
            params["cursor"] = cursor
        page_resp = await client.get("/api/v1/activity/page", params=params)
        assert page_resp.status_code == 200, page_resp.text
        payload = page_resp.json()
        items = payload["items"]
        assert len(items) <= 2
        for item in items:
            assert item["id"] not in seen_ids
            seen_ids.append(item["id"])
        pages += 1
        cursor = payload["next_cursor"]
        if cursor is None:
            break
    assert pages >= 3
    assert len(seen_ids) == 5

    # Search filter matches summary substring
    q_resp = await client.get("/api/v1/activity/page", params={"q": "Gamma Cash"})
    assert q_resp.status_code == 200, q_resp.text
    q_items = q_resp.json()["items"]
    assert len(q_items) == 1
    assert "Gamma Cash" in q_items[0]["summary"]

    # Date filter: future date returns empty
    tomorrow = (date.today() + timedelta(days=1)).isoformat()
    empty_resp = await client.get("/api/v1/activity/page", params={"date_from": tomorrow})
    assert empty_resp.status_code == 200, empty_resp.text
    assert empty_resp.json() == {"items": [], "next_cursor": None}

    # Invalid cursor returns 400
    bad_cursor = await client.get("/api/v1/activity/page", params={"cursor": "bad!!!"})
    assert bad_cursor.status_code == 400

    # Invalid date range returns 400
    bad_range = await client.get(
        "/api/v1/activity/page",
        params={"date_from": tomorrow, "date_to": date.today().isoformat()},
    )
    assert bad_range.status_code == 400
