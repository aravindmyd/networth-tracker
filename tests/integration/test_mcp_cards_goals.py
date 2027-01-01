"""Integration tests for MCP Credit Cards & Bills and Goals tools."""

from __future__ import annotations

import json
import secrets
from contextlib import asynccontextmanager
from datetime import date
from typing import Any
from urllib.parse import parse_qs, urlsplit

import httpx
from fastapi import FastAPI
from httpx import ASGITransport
from sqlalchemy import select

import wealthtracker.main as main_module
from wealthtracker.auth.passwords import hash_password
from wealthtracker.config import Settings
from wealthtracker.db import session_factory
from wealthtracker.mcp.auth import mcp_auth_app
from wealthtracker.mcp.server import server as mcp_server
from wealthtracker.models import Asset, CashTransaction, Household, OAuthClient, User
from wealthtracker.oauth import issue_token_pair, pkce_s256
from wealthtracker.schemas import CreditCardCreate
from wealthtracker.services import credit_cards as credit_cards_service

PASSWORD = "WealthLedger#2026"
REDIRECT_URI = "https://agent.example/callback"


def _mcp_headers(token: str | None = None, session_id: str | None = None) -> dict[str, str]:
    headers = {
        "Accept": "application/json, text/event-stream",
        "Content-Type": "application/json",
    }
    if token:
        headers["Authorization"] = f"Bearer {token}"
    if session_id:
        headers["mcp-session-id"] = session_id
    return headers


def _parse_mcp_response(response: httpx.Response) -> Any:
    content_type = response.headers.get("content-type", "")
    if "text/event-stream" in content_type:
        messages: list[Any] = []
        for line in response.text.splitlines():
            if line.startswith("data:"):
                data = line[5:].strip()
                if data and data != "[DONE]":
                    messages.append(json.loads(data))
        return messages
    return response.json()


def mcp_result(response: httpx.Response) -> dict[str, Any]:
    assert response.status_code == 200, response.text
    parsed = _parse_mcp_response(response)
    messages = parsed if isinstance(parsed, list) else [parsed]
    for message in messages:
        if isinstance(message, dict) and "result" in message:
            return message["result"]
    raise AssertionError(f"No MCP result in {parsed!r}")


def mcp_tool_text(result: dict[str, Any]) -> str:
    content = result.get("content") or []
    return " ".join(str(item.get("text", "")) for item in content if isinstance(item, dict))


async def mcp_session(client: httpx.AsyncClient, token: str) -> str:
    response = await client.post(
        "/mcp/",
        headers=_mcp_headers(token),
        json={
            "jsonrpc": "2.0",
            "id": 1,
            "method": "initialize",
            "params": {
                "protocolVersion": "2025-06-18",
                "capabilities": {},
                "clientInfo": {"name": "batch2-test", "version": "0.1"},
            },
        },
    )
    assert response.status_code == 200, response.text
    session_id = response.headers.get("mcp-session-id")
    assert session_id, response.headers
    return session_id


async def mcp_call(
    client: httpx.AsyncClient,
    token: str,
    session_id: str,
    method: str,
    params: dict[str, Any] | None = None,
    *,
    request_id: int = 2,
) -> httpx.Response:
    payload: dict[str, Any] = {"jsonrpc": "2.0", "id": request_id, "method": method}
    if params is not None:
        payload["params"] = params
    return await client.post(
        "/mcp/",
        headers=_mcp_headers(token, session_id),
        json=payload,
    )


@asynccontextmanager
async def mcp_client_context():
    inner = mcp_server.streamable_http_app(streamable_http_path="/", host="0.0.0.0")
    app = FastAPI()
    app.mount("/mcp", mcp_auth_app(inner, main_module.settings))
    async with inner.router.lifespan_context(inner):
        transport = ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            yield client


async def register_user(client: httpx.AsyncClient, email: str) -> dict[str, Any]:
    response = await client.post(
        "/api/v1/auth/register",
        json={
            "household_name": f"Household {email}",
            "name": "Asha",
            "email": email,
            "password": PASSWORD,
        },
    )
    assert response.status_code == 200, response.text
    return response.json()


async def register_client(client: httpx.AsyncClient, *, scope: str) -> httpx.Response:
    return await client.post(
        "/oauth/register",
        json={
            "client_name": "Batch 2 Test Agent",
            "redirect_uris": [REDIRECT_URI],
            "scope": scope,
        },
    )


async def obtain_tokens(
    client: httpx.AsyncClient, client_id: str, *, scope: str
) -> dict[str, Any]:
    verifier = secrets.token_urlsafe(48)
    params = {
        "response_type": "code",
        "client_id": client_id,
        "redirect_uri": REDIRECT_URI,
        "scope": scope,
        "state": "state-123",
        "code_challenge": pkce_s256(verifier),
        "code_challenge_method": "S256",
    }
    authorize_response = await client.get(
        "/oauth/authorize", params=params, follow_redirects=False
    )
    assert authorize_response.status_code == 303, authorize_response.text
    consent = await client.get("/api/v1/oauth/consent", params=params)
    assert consent.status_code == 200, consent.text
    csrf_token = client.cookies.get("wt_csrf")
    assert csrf_token
    decision_response = await client.post(
        "/api/v1/oauth/consent",
        json={**params, "decision": "approve"},
        headers={"X-CSRF-Token": csrf_token},
    )
    assert decision_response.status_code == 200, decision_response.text
    code = parse_qs(urlsplit(decision_response.json()["redirect_to"]).query)["code"][0]
    token_response = await client.post(
        "/oauth/token",
        data={
            "grant_type": "authorization_code",
            "code": code,
            "redirect_uri": REDIRECT_URI,
            "client_id": client_id,
            "code_verifier": verifier,
        },
    )
    assert token_response.status_code == 200, token_response.text
    return token_response.json()

BATCH2_READ_TOOLS = frozenset(
    {
        "list_credit_cards",
        "list_credit_card_bills",
        "list_goals",
        "get_goals_summary",
        "get_goal",
    }
)
BATCH2_WRITE_TOOLS = frozenset(
    {
        "create_credit_card",
        "update_credit_card",
        "delete_credit_card",
        "upsert_credit_card_bill",
        "mark_credit_card_bill_paid",
        "toggle_credit_card_bill_split",
        "delete_credit_card_bill",
        "create_goal",
        "update_goal",
        "delete_goal",
    }
)


def _tool_json(result: dict[str, Any]) -> Any:
    assert not result.get("isError"), f"Unexpected tool error: {mcp_tool_text(result)}"
    structured = result.get("structuredContent")
    if isinstance(structured, dict) and "result" in structured:
        return structured["result"]
    if isinstance(structured, dict):
        return structured
    content = result.get("content") or []
    assert content, f"Empty tool content: {result!r}"
    return json.loads(content[0]["text"])


async def _call_tool(
    mcp_client,
    token: str,
    session_id: str,
    name: str,
    arguments: dict[str, Any] | None = None,
    *,
    request_id: int = 2,
) -> dict[str, Any]:
    response = await mcp_call(
        mcp_client,
        token,
        session_id,
        "tools/call",
        {"name": name, "arguments": arguments or {}},
        request_id=request_id,
    )
    return mcp_result(response)


async def _register_and_token(
    client,
    email: str,
    *,
    scope: str = "wealth:read wealth:write",
) -> tuple[dict[str, Any], str, str]:
    signup = await register_user(client, email=email)
    user_info = signup["user"]
    client_resp = await register_client(client, scope=scope)
    assert client_resp.status_code == 201, client_resp.text
    client_id = client_resp.json()["client_id"]
    tokens = await obtain_tokens(client, client_id, scope=scope)
    return user_info, tokens["access_token"], client_id


async def _issue_household_token(
    client_id: str,
    user_id: int,
    household_id: int,
    *,
    scopes: list[str],
) -> str:
    async with session_factory()() as fresh:
        client_row = await fresh.get(OAuthClient, client_id)
        assert client_row is not None
        issued = await issue_token_pair(
            fresh,
            client=client_row,
            user_id=user_id,
            household_id=household_id,
            scopes=scopes,
            audience="http://test/mcp/",
            settings=Settings(),
        )
        await fresh.commit()
        return issued.access_token


async def test_credit_cards_crud_and_statement_password_never_exposed(client, session):
    user_info, token, _ = await _register_and_token(client, "cc-crud@example.com")
    household_id = user_info["household_id"]
    plaintext_secret = "SUPER-SECRET-PDF-PW-9876"

    # Seed a card with an encrypted statement password via the service directly.
    seeded = await credit_cards_service.create_card(
        session,
        household_id,
        CreditCardCreate(
            name="Seeded Sapphire",
            issuer="HDFC",
            last4="1234",
            due_day=20,
            statement_day=1,
            statement_password=plaintext_secret,
        ),
        secret_key=Settings().secret_key,
    )

    async with mcp_client_context() as mcp_client:
        sid = await mcp_session(mcp_client, token)

        # Create a card via MCP
        created = _tool_json(
            await _call_tool(
                mcp_client,
                token,
                sid,
                "create_credit_card",
                {
                    "name": "Axis Magnus",
                    "issuer": "Axis",
                    "last4": "4321",
                    "owner": "Asha",
                    "credit_limit_paise": 50_000_000,
                    "statement_day": 5,
                    "due_day": 25,
                    "annual_fee_paise": 1_250_000,
                    "fee_waiver_spend_paise": 250_000_000,
                    "fee_renewal_month": 6,
                    "notes": "Travel card",
                },
            )
        )
        card_id = created["id"]
        assert created["name"] == "Axis Magnus"
        assert created["status"] == "active"
        assert created["has_statement_password"] is False
        assert "statement_password_enc" not in created
        assert "statement_password" not in created

        # List all cards — statement password & encrypted blob MUST NEVER appear.
        raw_list = await _call_tool(mcp_client, token, sid, "list_credit_cards")
        raw_text = json.dumps(raw_list)
        assert plaintext_secret not in raw_text
        assert "statement_password_enc" not in raw_text
        cards = _tool_json(raw_list)
        assert {c["id"] for c in cards} == {seeded.id, card_id}
        seeded_row = next(c for c in cards if c["id"] == seeded.id)
        assert seeded_row["has_statement_password"] is True
        assert "statement_password" not in seeded_row

        # Update card: fee waiver + close
        closed = _tool_json(
            await _call_tool(
                mcp_client,
                token,
                sid,
                "update_credit_card",
                {
                    "card_id": card_id,
                    "fee_waiver_spend_paise": 150_000_000,
                    "fee_renewal_month": 9,
                    "status": "closed",
                },
            )
        )
        assert closed["status"] == "closed"
        assert closed["closed_on"] is not None
        assert closed["fee_waiver_spend_paise"] == 150_000_000
        assert closed["fee_renewal_month"] == 9

        # Status filter works
        closed_cards = _tool_json(
            await _call_tool(mcp_client, token, sid, "list_credit_cards", {"status": "closed"})
        )
        assert [c["id"] for c in closed_cards] == [card_id]

        # Reopen card
        reopened = _tool_json(
            await _call_tool(
                mcp_client,
                token,
                sid,
                "update_credit_card",
                {"card_id": card_id, "status": "active"},
            )
        )
        assert reopened["status"] == "active"
        assert reopened["closed_on"] is None

        # Delete card
        deleted = _tool_json(
            await _call_tool(mcp_client, token, sid, "delete_credit_card", {"card_id": card_id})
        )
        assert deleted == {"status": "removed", "id": card_id}

        remaining = _tool_json(await _call_tool(mcp_client, token, sid, "list_credit_cards"))
        assert [c["id"] for c in remaining] == [seeded.id]


async def test_credit_card_bills_upsert_split_mark_paid_and_delete(client, session):
    user_info, token, _ = await _register_and_token(client, "cc-bills@example.com")
    household_id = user_info["household_id"]

    # Create a bank asset for paid_from_asset_id cash ledger check.
    bank = Asset(
        household_id=household_id,
        category="bank",
        name="HDFC Savings",
        invested_paise=10_000_000,
        current_value_paise=10_000_000,
        status="active",
    )
    session.add(bank)
    await session.commit()
    await session.refresh(bank)

    async with mcp_client_context() as mcp_client:
        sid = await mcp_session(mcp_client, token)

        card = _tool_json(
            await _call_tool(
                mcp_client,
                token,
                sid,
                "create_credit_card",
                {"name": "ICICI Amazon", "due_day": 15, "statement_day": 28},
            )
        )
        card_id = card["id"]

        # Upsert bill with a split
        bill = _tool_json(
            await _call_tool(
                mcp_client,
                token,
                sid,
                "upsert_credit_card_bill",
                {
                    "card_id": card_id,
                    "billing_month": "2026-04",
                    "statement_amount_paise": 5_000_000,
                    "splits": [
                        {
                            "member_label": "Friend",
                            "amount_paise": 1_500_000,
                            "reimbursed": False,
                            "note": "Dinner",
                        }
                    ],
                },
            )
        )
        bill_id = bill["id"]
        assert bill["status"] == "unpaid"
        assert bill["own_pocket_paise"] == 3_500_000
        assert len(bill["splits"]) == 1
        split_id = bill["splits"][0]["id"]

        # Filter bills by month and status
        filtered = _tool_json(
            await _call_tool(
                mcp_client,
                token,
                sid,
                "list_credit_card_bills",
                {"billing_month": "2026-04", "status": "unpaid"},
            )
        )
        assert [b["id"] for b in filtered] == [bill_id]

        no_paid = _tool_json(
            await _call_tool(
                mcp_client,
                token,
                sid,
                "list_credit_card_bills",
                {"billing_month": "2026-04", "status": "paid"},
            )
        )
        assert no_paid == []

        # Toggle split reimbursed
        split_out = _tool_json(
            await _call_tool(
                mcp_client,
                token,
                sid,
                "toggle_credit_card_bill_split",
                {"bill_id": bill_id, "split_id": split_id, "reimbursed": True},
            )
        )
        assert split_out["reimbursed"] is True

        # Mark bill paid from bank asset
        paid_bill = _tool_json(
            await _call_tool(
                mcp_client,
                token,
                sid,
                "mark_credit_card_bill_paid",
                {
                    "bill_id": bill_id,
                    "paid_amount_paise": 5_000_000,
                    "paid_on": "2026-04-10",
                    "paid_via_app": "CRED",
                    "paid_from_asset_id": bank.id,
                },
            )
        )
        assert paid_bill["status"] == "paid"
        assert paid_bill["paid_amount_paise"] == 5_000_000
        assert paid_bill["paid_on"] == "2026-04-10"
        assert paid_bill["paid_via_app"] == "CRED"
        assert paid_bill["paid_from_asset_id"] == bank.id

        # Verify cash ledger withdrawal recorded on the bank asset
        txns = (
            (
                await session.execute(
                    select(CashTransaction).where(CashTransaction.asset_id == bank.id)
                )
            )
            .scalars()
            .all()
        )
        assert len(txns) == 1
        assert txns[0].kind == "withdrawal"
        assert txns[0].amount_paise == 5_000_000

        # Delete bill
        deleted = _tool_json(
            await _call_tool(
                mcp_client, token, sid, "delete_credit_card_bill", {"bill_id": bill_id}
            )
        )
        assert deleted == {"status": "removed", "id": bill_id}
        after = _tool_json(await _call_tool(mcp_client, token, sid, "list_credit_card_bills"))
        assert after == []


async def test_goals_crud_summary_and_links(client, session):
    user_info, token, _ = await _register_and_token(client, "goals-mcp@example.com")
    household_id = user_info["household_id"]

    mf = Asset(
        household_id=household_id,
        category="mutual_funds",
        name="Nifty 50 Index",
        invested_paise=4_000_000,
        current_value_paise=5_000_000,
        status="active",
    )
    session.add(mf)
    await session.commit()
    await session.refresh(mf)

    async with mcp_client_context() as mcp_client:
        sid = await mcp_session(mcp_client, token)

        created = _tool_json(
            await _call_tool(
                mcp_client,
                token,
                sid,
                "create_goal",
                {
                    "name": "Emergency Fund",
                    "target_amount_paise": 10_000_000,
                    "target_date": date(2028, 12, 31).isoformat(),
                    "notes": "6 months runway",
                    "links": [
                        {
                            "link_type": "asset",
                            "asset_id": mf.id,
                            "allocation_pct": 60,
                        }
                    ],
                },
            )
        )
        goal_id = created["id"]
        assert created["current_paise"] == 3_000_000
        assert created["remaining_paise"] == 7_000_000
        assert created["progress_pct"] == 30.0
        assert len(created["breakdown"]) == 1
        assert created["breakdown"][0]["asset_name"] == "Nifty 50 Index"

        listed = _tool_json(await _call_tool(mcp_client, token, sid, "list_goals"))
        assert [g["id"] for g in listed["items"]] == [goal_id]
        assert listed["overlapping_asset_ids"] == []

        detail = _tool_json(
            await _call_tool(mcp_client, token, sid, "get_goal", {"goal_id": goal_id})
        )
        assert detail["id"] == goal_id
        assert detail["current_paise"] == 3_000_000

        summary = _tool_json(await _call_tool(mcp_client, token, sid, "get_goals_summary"))
        assert summary["active_goal_count"] == 1
        assert summary["total_target_paise"] == 10_000_000
        assert summary["total_current_paise"] == 3_000_000
        assert summary["total_remaining_paise"] == 7_000_000

        # Update goal: change target and link to full category
        updated = _tool_json(
            await _call_tool(
                mcp_client,
                token,
                sid,
                "update_goal",
                {
                    "goal_id": goal_id,
                    "target_amount_paise": 20_000_000,
                    "links": [{"link_type": "category", "category": "mutual_funds"}],
                },
            )
        )
        assert updated["current_paise"] == 5_000_000
        assert updated["progress_pct"] == 25.0

        # Delete goal
        deleted = _tool_json(
            await _call_tool(mcp_client, token, sid, "delete_goal", {"goal_id": goal_id})
        )
        assert deleted == {"status": "removed", "id": goal_id}
        empty_summary = _tool_json(await _call_tool(mcp_client, token, sid, "get_goals_summary"))
        assert empty_summary["active_goal_count"] == 0


async def test_batch2_oauth_scopes_and_household_isolation(client, session):
    user_a, token_a_read, client_id = await _register_and_token(
        client, "hh-a-read@example.com", scope="wealth:read wealth:write"
    )
    # Re-issue a read-only token for household A and a write token for household B.
    token_a_read = await _issue_household_token(
        client_id, user_a["id"], user_a["household_id"], scopes=["wealth:read"]
    )
    token_a_write = await _issue_household_token(
        client_id, user_a["id"], user_a["household_id"], scopes=["wealth:read", "wealth:write"]
    )

    hh_b = Household(name="Other Household B")
    session.add(hh_b)
    await session.flush()
    user_b = User(
        household_id=hh_b.id,
        email="hh-b-write@example.com",
        name="Other",
        password_hash=hash_password(PASSWORD),
    )
    session.add(user_b)
    await session.commit()
    token_b_write = await _issue_household_token(
        client_id, user_b.id, hh_b.id, scopes=["wealth:read", "wealth:write"]
    )
    hh_b_id = hh_b.id
    assert user_a["household_id"] != hh_b_id

    async with mcp_client_context() as mcp_client:
        sid_a = await mcp_session(mcp_client, token_a_read)
        sid_b = await mcp_session(mcp_client, token_b_write)

        # Read-only token sees only read tools (none of the 10 write tools)
        tools_res = mcp_result(await mcp_call(mcp_client, token_a_read, sid_a, "tools/list"))
        visible_names = {t["name"] for t in tools_res["tools"]}
        assert visible_names >= BATCH2_READ_TOOLS
        assert BATCH2_WRITE_TOOLS.isdisjoint(visible_names)
        assert not any("statement_password" in name for name in visible_names)

        # Read-only token gets 403 calling write tools
        forbidden = await mcp_call(
            mcp_client,
            token_a_read,
            sid_a,
            "tools/call",
            {
                "name": "create_credit_card",
                "arguments": {"name": "Blocked", "due_day": 10},
            },
        )
        assert forbidden.status_code == 403

        # Seed card, bill, and goal in household B
        card_b = _tool_json(
            await _call_tool(
                mcp_client,
                token_b_write,
                sid_b,
                "create_credit_card",
                {"name": "B Secret Card", "due_day": 12},
            )
        )
        bill_b = _tool_json(
            await _call_tool(
                mcp_client,
                token_b_write,
                sid_b,
                "upsert_credit_card_bill",
                {
                    "card_id": card_b["id"],
                    "billing_month": "2026-05",
                    "statement_amount_paise": 2_000_000,
                },
            )
        )
        goal_b = _tool_json(
            await _call_tool(
                mcp_client,
                token_b_write,
                sid_b,
                "create_goal",
                {"name": "B Secret Goal", "target_amount_paise": 5_000_000},
            )
        )

        # Household A cannot pass household B's household_id
        mismatch = await _call_tool(
            mcp_client,
            token_a_read,
            sid_a,
            "list_credit_cards",
            {"household_id": hh_b_id},
        )
        assert mismatch.get("isError") is True
        assert "household_id" in mcp_tool_text(mismatch)

        # Household A cannot read household B's goal by ID
        cross_goal = await _call_tool(
            mcp_client,
            token_a_read,
            sid_a,
            "get_goal",
            {"goal_id": goal_b["id"]},
        )
        assert cross_goal.get("isError") is True
        assert "not found" in mcp_tool_text(cross_goal).lower()

        # Household A list responses do not contain household B data
        cards_a = _tool_json(await _call_tool(mcp_client, token_a_read, sid_a, "list_credit_cards"))
        assert cards_a == []
        bills_a = _tool_json(
            await _call_tool(mcp_client, token_a_read, sid_a, "list_credit_card_bills")
        )
        assert bills_a == []
        goals_a = _tool_json(await _call_tool(mcp_client, token_a_read, sid_a, "list_goals"))
        assert goals_a["items"] == []

        # Household A write token cannot modify/delete household B's card/bill/goal
        sid_aw = await mcp_session(mcp_client, token_a_write)
        for name, args in (
            ("update_credit_card", {"card_id": card_b["id"], "name": "Hacked"}),
            ("delete_credit_card", {"card_id": card_b["id"]}),
            (
                "mark_credit_card_bill_paid",
                {"bill_id": bill_b["id"], "paid_amount_paise": 1},
            ),
            ("delete_credit_card_bill", {"bill_id": bill_b["id"]}),
            ("update_goal", {"goal_id": goal_b["id"], "name": "Hacked"}),
            ("delete_goal", {"goal_id": goal_b["id"]}),
        ):
            err = await _call_tool(mcp_client, token_a_write, sid_aw, name, args)
            assert err.get("isError") is True, f"Expected cross-household error for {name}"
            assert "not found" in mcp_tool_text(err).lower()
