"""Credit card closed_on lifecycle, API response, and export/import coverage."""

from __future__ import annotations

import copy
import csv
import io
from datetime import date

from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from wealthtracker.models import ActivityEvent
from wealthtracker.services import credit_cards as credit_cards_service
from wealthtracker.services import csv_import as csv_import_service
from wealthtracker.services.csv_import import CSV_IMPORT_HEADERS
from wealthtracker.services.export_import import _CSV_HEADERS

PASSWORD = "StrongVault#2026"


async def _register(client: AsyncClient, *, email: str = "closed@example.com") -> dict:
    response = await client.post(
        "/api/v1/auth/register",
        json={
            "household_name": "Closed Date Household",
            "name": "Asha",
            "email": email,
            "password": PASSWORD,
        },
    )
    assert response.status_code == 200, response.text
    return {"X-CSRF-Token": client.cookies.get("wt_csrf") or ""}


async def test_close_reopen_reclose_updates_closed_on_and_audit(
    client: AsyncClient, session: AsyncSession, monkeypatch
) -> None:
    headers = await _register(client)
    first_day = date(2026, 12, 29)
    second_day = date(2027, 1, 5)
    monkeypatch.setattr(credit_cards_service, "business_today", lambda: first_day)

    created = await client.post(
        "/api/v1/credit-cards",
        json={"name": "Lifecycle Card", "due_day": 10},
        headers=headers,
    )
    assert created.status_code == 200, created.text
    card = created.json()
    assert card["status"] == "active"
    assert card["closed_on"] is None
    card_id = card["id"]

    closed = await client.patch(
        f"/api/v1/credit-cards/{card_id}",
        json={"status": "closed"},
        headers=headers,
    )
    assert closed.status_code == 200, closed.text
    assert closed.json()["status"] == "closed"
    assert closed.json()["closed_on"] == "2026-12-29"

    monkeypatch.setattr(credit_cards_service, "business_today", lambda: second_day)
    # Patching other fields keeps the existing closed date.
    preserved = await client.patch(
        f"/api/v1/credit-cards/{card_id}",
        json={"notes": "Still closed"},
        headers=headers,
    )
    assert preserved.status_code == 200, preserved.text
    assert preserved.json()["status"] == "closed"
    assert preserved.json()["closed_on"] == "2026-12-29"

    reopened = await client.patch(
        f"/api/v1/credit-cards/{card_id}",
        json={"status": "active"},
        headers=headers,
    )
    assert reopened.status_code == 200, reopened.text
    assert reopened.json()["status"] == "active"
    assert reopened.json()["closed_on"] is None

    reclosed = await client.patch(
        f"/api/v1/credit-cards/{card_id}",
        json={"status": "closed"},
        headers=headers,
    )
    assert reclosed.status_code == 200, reclosed.text
    assert reclosed.json()["status"] == "closed"
    assert reclosed.json()["closed_on"] == "2027-01-05"

    # Creating a card directly in closed status stamps the business date too.
    direct_closed = await client.post(
        "/api/v1/credit-cards",
        json={"name": "Already Closed", "due_day": 11, "status": "closed"},
        headers=headers,
    )
    assert direct_closed.status_code == 200, direct_closed.text
    assert direct_closed.json()["closed_on"] == "2027-01-05"

    events = list((await session.execute(select(ActivityEvent))).scalars().all())
    updates = [event for event in events if event.action == "credit_card.updated"]
    assert len(updates) >= 4
    assert all(event.summary == "Updated credit card Lifecycle Card" for event in updates[:4])


async def test_closed_on_round_trips_through_json_export_and_import(
    client: AsyncClient, monkeypatch
) -> None:
    headers = await _register(client, email="closed-export@example.com")
    frozen_day = date(2026, 12, 29)
    monkeypatch.setattr(credit_cards_service, "business_today", lambda: frozen_day)
    monkeypatch.setattr(csv_import_service, "business_today", lambda: frozen_day)
    created = await client.post(
        "/api/v1/credit-cards",
        json={"name": "Export Card", "due_day": 10, "last4": "4242"},
        headers=headers,
    )
    assert created.status_code == 200, created.text
    card_id = created.json()["id"]
    closed = await client.patch(
        f"/api/v1/credit-cards/{card_id}",
        json={"status": "closed"},
        headers=headers,
    )
    assert closed.status_code == 200, closed.text

    exported = await client.get("/api/v1/export")
    assert exported.status_code == 200, exported.text
    backup = exported.json()
    card_row = next(row for row in backup["credit_cards"] if row["name"] == "Export Card")
    assert card_row["status"] == "closed"
    assert card_row["closed_on"] == "2026-12-29"

    # CSV export carries closed_on and CSV import restores it.
    cards_csv = await client.get("/api/v1/export/credit_cards.csv")
    assert cards_csv.status_code == 200, cards_csv.text
    assert cards_csv.text.splitlines()[0] == ",".join(_CSV_HEADERS["credit_cards"])
    csv_row = next(csv.DictReader(io.StringIO(cards_csv.text)))
    assert csv_row["closed_on"] == "2026-12-29"

    replace = await client.post(
        "/api/v1/import?mode=replace&confirm=replace",
        json=backup,
        headers=headers,
    )
    assert replace.status_code == 200, replace.text
    restored = (await client.get("/api/v1/credit-cards")).json()
    assert restored[0]["status"] == "closed"
    assert restored[0]["closed_on"] == "2026-12-29"

    # CSV import preserves explicit closed_on; omitting it on a closed row uses today.
    buffer = io.StringIO(newline="")
    writer = csv.writer(buffer, lineterminator="\n")
    writer.writerow(CSV_IMPORT_HEADERS["credit_cards"])
    for row in (
        {
            "name": "CSV Dated Card",
            "due_day": "12",
            "status": "closed",
            "closed_on": "2026-11-30",
        },
        {"name": "CSV Default Card", "due_day": "13", "status": "closed"},
    ):
        writer.writerow([row.get(header, "") for header in CSV_IMPORT_HEADERS["credit_cards"]])
    imported = await client.post(
        "/api/v1/import/credit_cards.csv?dry_run=false",
        content=buffer.getvalue().encode("utf-8"),
        headers={**headers, "Content-Type": "text/csv; charset=utf-8"},
    )
    assert imported.status_code == 200, imported.text
    cards = {row["name"]: row for row in (await client.get("/api/v1/credit-cards")).json()}
    assert cards["CSV Dated Card"]["closed_on"] == "2026-11-30"
    assert cards["CSV Default Card"]["closed_on"] == "2026-12-29"

    # Older backups without closed_on still import closed cards, preserving None.
    legacy = copy.deepcopy(backup)
    legacy["credit_cards"][0].pop("closed_on")
    legacy_replace = await client.post(
        "/api/v1/import?mode=replace&confirm=replace",
        json=legacy,
        headers=headers,
    )
    assert legacy_replace.status_code == 200, legacy_replace.text
    legacy_cards = (await client.get("/api/v1/credit-cards")).json()
    assert legacy_cards[0]["status"] == "closed"
    assert legacy_cards[0]["closed_on"] is None

    active_with_closed_on = copy.deepcopy(backup)
    active_with_closed_on["credit_cards"][0]["status"] = "active"
    invalid = await client.post(
        "/api/v1/import?mode=replace&confirm=replace",
        json=active_with_closed_on,
        headers=headers,
    )
    assert invalid.status_code == 400
    assert "closed_on" in invalid.json()["detail"]


async def test_legacy_credit_cards_csv_without_closed_on_column(
    client: AsyncClient, monkeypatch
) -> None:
    headers = await _register(client, email="closed-legacy-csv@example.com")
    frozen_day = date(2026, 12, 29)
    monkeypatch.setattr(csv_import_service, "business_today", lambda: frozen_day)

    legacy_headers = [
        column for column in CSV_IMPORT_HEADERS["credit_cards"] if column != "closed_on"
    ]
    assert "closed_on" not in legacy_headers
    buffer = io.StringIO(newline="")
    writer = csv.writer(buffer, lineterminator="\n")
    writer.writerow(legacy_headers)
    for row in (
        {"name": "Legacy Active Card", "due_day": "5"},
        {"name": "Legacy Closed Card", "due_day": "6", "status": "closed"},
    ):
        writer.writerow([row.get(header, "") for header in legacy_headers])
    body = buffer.getvalue().encode("utf-8")

    preview = await client.post(
        "/api/v1/import/credit_cards.csv?dry_run=true",
        content=body,
        headers={**headers, "Content-Type": "text/csv; charset=utf-8"},
    )
    assert preview.status_code == 200, preview.text
    assert preview.json()["valid"] is True
    assert preview.json()["counts"] == {"credit_cards": 2}

    imported = await client.post(
        "/api/v1/import/credit_cards.csv?dry_run=false",
        content=body,
        headers={**headers, "Content-Type": "text/csv; charset=utf-8"},
    )
    assert imported.status_code == 200, imported.text
    cards = {row["name"]: row for row in (await client.get("/api/v1/credit-cards")).json()}
    assert cards["Legacy Active Card"]["status"] == "active"
    assert cards["Legacy Active Card"]["closed_on"] is None
    assert cards["Legacy Closed Card"]["status"] == "closed"
    assert cards["Legacy Closed Card"]["closed_on"] == "2026-12-29"
