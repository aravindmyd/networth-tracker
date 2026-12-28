"""Integration tests for credit cards and monthly bill REST API (#304)."""

from __future__ import annotations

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

PASSWORD = "StrongVault#2026"
STMT_SECRET = "PDF-Stmt-Pass-9876"


async def _register_with_csrf(
    client: AsyncClient,
    *,
    household_name: str = "Cards Test",
    name: str = "Asha",
    email: str = "cards@example.com",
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


async def test_credit_card_full_lifecycle_and_password_security(
    client: AsyncClient, session: AsyncSession
) -> None:
    headers = await _register_with_csrf(client)

    # Create bank asset for optional paid_from_asset_id link
    bank = await client.post(
        "/api/v1/assets",
        json={
            "category": "bank",
            "name": "HDFC Savings",
            "invested_paise": 500_000,
            "current_value_paise": 500_000,
        },
        headers=headers,
    )
    assert bank.status_code == 200, bank.text
    bank_id = bank.json()["id"]

    # Create non-cash asset to test rejection
    gold = await client.post(
        "/api/v1/assets",
        json={
            "category": "gold",
            "name": "Gold Coin",
            "invested_paise": 100_000,
            "current_value_paise": 100_000,
        },
        headers=headers,
    )
    assert gold.status_code == 200, gold.text
    gold_id = gold.json()["id"]

    # 1. Create card with encrypted statement password
    create = await client.post(
        "/api/v1/credit-cards",
        json={
            "name": "HDFC Infinia",
            "issuer": "HDFC",
            "last4": "4242",
            "owner": "Asha",
            "credit_limit_paise": 1_000_000_00,
            "statement_day": 15,
            "due_day": 5,
            "annual_fee_paise": 125_000_0,
            "fee_waiver_spend_paise": 100_000_000,
            "fee_renewal_month": 3,
            "statement_password": STMT_SECRET,
            "notes": "Primary rewards card",
        },
        headers=headers,
    )
    assert create.status_code == 200, create.text
    card = create.json()
    card_id = card["id"]
    assert card["has_statement_password"] is True
    assert "statement_password" not in card
    assert "statement_password_enc" not in card
    assert STMT_SECRET not in create.text

    # Verify password is encrypted at rest in DB
    db_card = await session.get(CreditCard, card_id)
    assert db_card is not None
    assert db_card.statement_password_enc is not None
    assert db_card.statement_password_enc != STMT_SECRET

    # 2. List cards hides password
    listed = await client.get("/api/v1/credit-cards")
    assert listed.status_code == 200, listed.text
    assert len(listed.json()) == 1
    assert listed.json()[0]["has_statement_password"] is True
    assert STMT_SECRET not in listed.text
    assert "statement_password_enc" not in listed.json()[0]

    # 3. Session-only reveal returns password with Cache-Control: no-store
    reveal = await client.get(f"/api/v1/credit-cards/{card_id}/statement-password")
    assert reveal.status_code == 200, reveal.text
    assert reveal.headers.get("cache-control") == "no-store"
    assert reveal.json() == {"statement_password": STMT_SECRET}

    # Bearer token (even an agent token) must be rejected on statement-password reveal
    tok_resp = await client.post(
        "/api/v1/agent-tokens",
        json={"name": "readonly-agent", "scopes": ["wealth:read"]},
        headers=headers,
    )
    assert tok_resp.status_code == 200, tok_resp.text
    raw_token = tok_resp.json()["token"]
    bearer_reveal = await client.get(
        f"/api/v1/credit-cards/{card_id}/statement-password",
        headers={"Authorization": f"Bearer {raw_token}"},
    )
    assert bearer_reveal.status_code == 401

    # Bearer token can still read non-sensitive card list
    bearer_list = await client.get(
        "/api/v1/credit-cards",
        headers={"Authorization": f"Bearer {raw_token}"},
    )
    assert bearer_list.status_code == 200
    assert STMT_SECRET not in bearer_list.text

    # 4. Update card without touching password preserves it
    upd = await client.patch(
        f"/api/v1/credit-cards/{card_id}",
        json={"notes": "Updated note"},
        headers=headers,
    )
    assert upd.status_code == 200, upd.text
    assert upd.json()["notes"] == "Updated note"
    assert upd.json()["has_statement_password"] is True

    # 5. Upsert bill with splits & auto-computed due_date + own_pocket_paise
    bill_resp = await client.put(
        f"/api/v1/credit-cards/{card_id}/bills/2026-12",
        json={
            "statement_date": "2026-12-15",
            "statement_amount_paise": 100_000,
            "note": "December statement",
            "splits": [
                {"member_label": "Ravi", "amount_paise": 30_000, "note": "Flight"},
                {"member_label": "Others", "amount_paise": 15_000},
            ],
        },
        headers=headers,
    )
    assert bill_resp.status_code == 200, bill_resp.text
    bill = bill_resp.json()
    bill_id = bill["id"]
    # statement_day=15, due_day=5 <= 15 -> rolls into Jan 2027
    assert bill["due_date"] == "2027-01-05"
    assert bill["own_pocket_paise"] == 55_000
    assert bill["status"] == "unpaid"
    assert len(bill["splits"]) == 2
    ravi_split_id = bill["splits"][0]["id"]

    # 6. Reject over-split
    oversplit = await client.put(
        f"/api/v1/credit-cards/{card_id}/bills/2026-12",
        json={
            "statement_amount_paise": 100_000,
            "splits": [
                {"member_label": "Ravi", "amount_paise": 70_000},
                {"member_label": "Others", "amount_paise": 40_000},
            ],
        },
        headers=headers,
    )
    assert oversplit.status_code == 400

    # 7. Zero-amount statement defaults directly to paid
    zero_bill = await client.put(
        f"/api/v1/credit-cards/{card_id}/bills/2026-11",
        json={"statement_amount_paise": 0},
        headers=headers,
    )
    assert zero_bill.status_code == 200, zero_bill.text
    assert zero_bill.json()["status"] == "paid"
    assert zero_bill.json()["own_pocket_paise"] == 0
    zero_bill_id = zero_bill.json()["id"]

    # 8. Filter bills by billing_month and status
    dec_bills = await client.get("/api/v1/credit-card-bills?billing_month=2026-12")
    assert dec_bills.status_code == 200
    assert [b["id"] for b in dec_bills.json()] == [bill_id]

    paid_bills = await client.get("/api/v1/credit-card-bills?status=paid")
    assert paid_bills.status_code == 200
    assert [b["id"] for b in paid_bills.json()] == [zero_bill_id]

    # 9. Toggle split reimbursed
    tog = await client.patch(
        f"/api/v1/credit-card-bills/{bill_id}/splits/{ravi_split_id}",
        json={"reimbursed": True},
        headers=headers,
    )
    assert tog.status_code == 200, tog.text
    assert tog.json()["reimbursed"] is True

    # 10. Reject paid_from_asset_id when not bank/cash
    bad_pay = await client.post(
        f"/api/v1/credit-card-bills/{bill_id}/pay",
        json={
            "paid_amount_paise": 100_000,
            "paid_on": "2027-01-02",
            "paid_from_asset_id": gold_id,
        },
        headers=headers,
    )
    assert bad_pay.status_code == 400

    # 11. Partial payment
    partial = await client.post(
        f"/api/v1/credit-card-bills/{bill_id}/pay",
        json={
            "paid_amount_paise": 40_000,
            "paid_on": "2027-01-01",
            "paid_via_app": "CRED",
        },
        headers=headers,
    )
    assert partial.status_code == 200, partial.text
    assert partial.json()["status"] == "partial"
    assert partial.json()["paid_via_app"] == "CRED"

    # 12. Full payment linked to bank asset creates cash ledger withdrawal
    paid = await client.post(
        f"/api/v1/credit-card-bills/{bill_id}/pay",
        json={
            "paid_amount_paise": 100_000,
            "paid_on": "2027-01-02",
            "paid_via_app": "HDFC NetBanking",
            "paid_from_asset_id": bank_id,
        },
        headers=headers,
    )
    assert paid.status_code == 200, paid.text
    assert paid.json()["status"] == "paid"
    assert paid.json()["paid_amount_paise"] == 100_000
    assert paid.json()["paid_from_asset_id"] == bank_id

    ledger = await client.get(f"/api/v1/assets/{bank_id}/cash-transactions")
    assert ledger.status_code == 200
    entries = ledger.json()["entries"]
    assert len(entries) == 1
    assert entries[0]["kind"] == "withdrawal"
    # Only the delta (100_000 - 40_000 = 60_000) is withdrawn after step 11's partial payment
    assert entries[0]["amount_paise"] == 60_000
    assert entries[0]["counterparty"] == "HDFC Infinia"

    # 13. Activity log never contains plaintext statement password
    events = list((await session.execute(select(ActivityEvent))).scalars().all())
    assert any(e.action == "credit_card.created" for e in events)
    assert any(e.action == "credit_card_bill.saved" for e in events)
    assert any(e.action == "credit_card_bill.paid" for e in events)
    for event in events:
        assert STMT_SECRET not in (event.summary or "")

    # 14. Clear statement password via empty string
    clr = await client.patch(
        f"/api/v1/credit-cards/{card_id}",
        json={"statement_password": ""},
        headers=headers,
    )
    assert clr.status_code == 200
    assert clr.json()["has_statement_password"] is False
    reveal_after = await client.get(f"/api/v1/credit-cards/{card_id}/statement-password")
    assert reveal_after.status_code == 200
    assert reveal_after.json() == {"statement_password": None}

    # 15. Delete single bill removes its splits
    del_bill = await client.delete(f"/api/v1/credit-card-bills/{bill_id}", headers=headers)
    assert del_bill.status_code == 200
    remaining_splits = list(
        (
            await session.execute(
                select(CreditCardBillSplit).where(CreditCardBillSplit.bill_id == bill_id)
            )
        )
        .scalars()
        .all()
    )
    assert remaining_splits == []

    # 16. Delete card removes remaining bills and splits
    re_bill = await client.put(
        f"/api/v1/credit-cards/{card_id}/bills/2027-01",
        json={
            "statement_amount_paise": 50_000,
            "splits": [{"member_label": "Others", "amount_paise": 10_000}],
        },
        headers=headers,
    )
    assert re_bill.status_code == 200
    re_bill_id = re_bill.json()["id"]

    del_card = await client.delete(f"/api/v1/credit-cards/{card_id}", headers=headers)
    assert del_card.status_code == 200
    session.expire_all()
    assert await session.get(CreditCard, card_id) is None
    assert await session.get(CreditCardBill, re_bill_id) is None
    remaining_after_card = list(
        (
            await session.execute(
                select(CreditCardBillSplit).where(CreditCardBillSplit.bill_id == re_bill_id)
            )
        )
        .scalars()
        .all()
    )
    assert remaining_after_card == []


async def test_credit_card_payment_withdrawal_delta_and_idempotency(
    client: AsyncClient,
) -> None:
    headers = await _register_with_csrf(
        client,
        household_name="Delta Test",
        name="Asha",
        email="delta@example.com",
    )
    bank = await client.post(
        "/api/v1/assets",
        json={
            "category": "bank",
            "name": "Checking",
            "invested_paise": 0,
            "current_value_paise": 0,
        },
        headers=headers,
    )
    assert bank.status_code == 200, bank.text
    bank_id = bank.json()["id"]

    card = await client.post(
        "/api/v1/credit-cards",
        json={"name": "Amex Plat", "due_day": 10},
        headers=headers,
    )
    assert card.status_code == 200, card.text
    card_id = card.json()["id"]

    bill = await client.put(
        f"/api/v1/credit-cards/{card_id}/bills/2026-12",
        json={"statement_amount_paise": 100_000},
        headers=headers,
    )
    assert bill.status_code == 200, bill.text
    bill_id = bill.json()["id"]

    # Partial payment: 40_000 -> withdraws 40_000
    p1 = await client.post(
        f"/api/v1/credit-card-bills/{bill_id}/pay",
        json={
            "paid_amount_paise": 40_000,
            "paid_on": "2026-12-05",
            "paid_from_asset_id": bank_id,
        },
        headers=headers,
    )
    assert p1.status_code == 200, p1.text
    assert p1.json()["status"] == "partial"

    # Full payment: 100_000 -> withdraws only delta 60_000
    p2 = await client.post(
        f"/api/v1/credit-card-bills/{bill_id}/pay",
        json={
            "paid_amount_paise": 100_000,
            "paid_on": "2026-12-08",
            "paid_from_asset_id": bank_id,
        },
        headers=headers,
    )
    assert p2.status_code == 200, p2.text
    assert p2.json()["status"] == "paid"

    # Repeat same total: 100_000 -> withdraws nothing (no double debit)
    p3 = await client.post(
        f"/api/v1/credit-card-bills/{bill_id}/pay",
        json={
            "paid_amount_paise": 100_000,
            "paid_on": "2026-12-09",
            "paid_from_asset_id": bank_id,
        },
        headers=headers,
    )
    assert p3.status_code == 200, p3.text
    assert p3.json()["status"] == "paid"

    ledger = await client.get(f"/api/v1/assets/{bank_id}/cash-transactions")
    assert ledger.status_code == 200, ledger.text
    entries = ledger.json()["entries"]
    assert [e["amount_paise"] for e in entries] == [40_000, 60_000]
    assert sum(e["amount_paise"] for e in entries) == 100_000


async def test_credit_card_cross_household_isolation(
    client: AsyncClient, session: AsyncSession
) -> None:
    # Household A setup
    headers_a = await _register_with_csrf(
        client,
        household_name="Household A",
        name="Alice",
        email="alice@example.com",
    )
    bank_a = await client.post(
        "/api/v1/assets",
        json={
            "category": "bank",
            "name": "Alice Bank",
            "invested_paise": 0,
            "current_value_paise": 0,
        },
        headers=headers_a,
    )
    assert bank_a.status_code == 200, bank_a.text
    bank_a_id = bank_a.json()["id"]

    card_a = await client.post(
        "/api/v1/credit-cards",
        json={
            "name": "Alice Card",
            "due_day": 15,
            "statement_password": "AliceOnlyPassword!",
        },
        headers=headers_a,
    )
    assert card_a.status_code == 200, card_a.text
    card_a_id = card_a.json()["id"]

    bill_a = await client.put(
        f"/api/v1/credit-cards/{card_a_id}/bills/2026-12",
        json={
            "statement_amount_paise": 50_000,
            "splits": [{"member_label": "Others", "amount_paise": 10_000}],
        },
        headers=headers_a,
    )
    assert bill_a.status_code == 200, bill_a.text
    bill_a_id = bill_a.json()["id"]
    split_a_id = bill_a.json()["splits"][0]["id"]

    # Switch to Household B (registration closes after the first household, so seed directly)
    await client.post("/api/v1/auth/logout", headers=headers_a)
    hh_b = Household(name="Household B")
    session.add(hh_b)
    await session.flush()
    user_b = User(
        household_id=hh_b.id,
        name="Bob",
        email="bob@example.com",
        password_hash=hash_password(PASSWORD),
        role="owner",
        active=True,
    )
    session.add(user_b)
    await session.commit()
    login_b = await client.post(
        "/api/v1/auth/login",
        json={"email": "bob@example.com", "password": PASSWORD},
    )
    assert login_b.status_code == 200, login_b.text
    csrf_b = client.cookies.get("wt_csrf")
    assert csrf_b
    headers_b = {"X-CSRF-Token": csrf_b}

    assert (await client.get("/api/v1/credit-cards")).json() == []
    assert (await client.get("/api/v1/credit-card-bills")).json() == []

    assert (
        await client.patch(
            f"/api/v1/credit-cards/{card_a_id}",
            json={"notes": "hijack"},
            headers=headers_b,
        )
    ).status_code == 404
    assert (
        await client.delete(
            f"/api/v1/credit-cards/{card_a_id}",
            headers=headers_b,
        )
    ).status_code == 404
    assert (
        await client.get(
            f"/api/v1/credit-cards/{card_a_id}/statement-password",
        )
    ).status_code == 404
    assert (
        await client.put(
            f"/api/v1/credit-cards/{card_a_id}/bills/2026-12",
            json={"statement_amount_paise": 1_000},
            headers=headers_b,
        )
    ).status_code == 404
    assert (
        await client.post(
            f"/api/v1/credit-card-bills/{bill_a_id}/pay",
            json={"paid_amount_paise": 50_000},
            headers=headers_b,
        )
    ).status_code == 404
    assert (
        await client.patch(
            f"/api/v1/credit-card-bills/{bill_a_id}/splits/{split_a_id}",
            json={"reimbursed": True},
            headers=headers_b,
        )
    ).status_code == 404
    assert (
        await client.delete(
            f"/api/v1/credit-card-bills/{bill_a_id}",
            headers=headers_b,
        )
    ).status_code == 404

    # Household B cannot link Household A's bank asset when paying its own bill
    card_b = await client.post(
        "/api/v1/credit-cards",
        json={"name": "Bob Card", "due_day": 15},
        headers=headers_b,
    )
    assert card_b.status_code == 200, card_b.text
    card_b_id = card_b.json()["id"]

    bill_b = await client.put(
        f"/api/v1/credit-cards/{card_b_id}/bills/2026-12",
        json={"statement_amount_paise": 20_000},
        headers=headers_b,
    )
    assert bill_b.status_code == 200, bill_b.text
    bill_b_id = bill_b.json()["id"]

    cross_pay = await client.post(
        f"/api/v1/credit-card-bills/{bill_b_id}/pay",
        json={"paid_amount_paise": 20_000, "paid_from_asset_id": bank_a_id},
        headers=headers_b,
    )
    assert cross_pay.status_code == 404
