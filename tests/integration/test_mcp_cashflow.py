"""Integration tests for MCP cashflow tools (expenses, categories, recurring, income reads)."""

from __future__ import annotations

import json
from contextlib import asynccontextmanager
from typing import Any

import httpx
from fastapi import FastAPI
from httpx import ASGITransport

import wealthtracker.main as main_module
from wealthtracker.auth.passwords import hash_password
from wealthtracker.db import session_factory
from wealthtracker.mcp.auth import mcp_auth_app
from wealthtracker.mcp.server import server as mcp_server
from wealthtracker.models import Household, OAuthClient, User
from wealthtracker.oauth import issue_token_pair

PASSWORD = "WealthLedger#2026"
RESOURCE = "http://test/mcp/"

CASHFLOW_READ_TOOLS = {
    "list_expenses",
    "get_expense",
    "get_expense_summary",
    "list_expense_categories",
    "list_recurring_expenses",
    "list_income",
    "get_latest_income",
}
CASHFLOW_WRITE_TOOLS = {
    "create_expense",
    "update_expense",
    "delete_expense",
    "create_expense_category",
    "update_expense_category",
    "delete_expense_category",
    "create_recurring_expense",
    "update_recurring_expense",
    "delete_recurring_expense",
    "log_recurring_expense",
}


def _mcp_headers(token: str, session_id: str | None = None) -> dict[str, str]:
    headers = {
        "Accept": "application/json, text/event-stream",
        "Content-Type": "application/json",
        "Authorization": f"Bearer {token}",
    }
    if session_id:
        headers["mcp-session-id"] = session_id
    return headers


def _parse_mcp(response: httpx.Response) -> Any:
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


def _mcp_result(response: httpx.Response) -> dict[str, Any]:
    assert response.status_code == 200, response.text
    parsed = _parse_mcp(response)
    messages = parsed if isinstance(parsed, list) else [parsed]
    for message in messages:
        if isinstance(message, dict) and "result" in message:
            return message["result"]
    raise AssertionError(f"No MCP result in {parsed!r}")


def _tool_payload(result: dict[str, Any]) -> Any:
    assert not result.get("isError"), f"Unexpected tool error: {result!r}"
    if "structuredContent" in result and result["structuredContent"] is not None:
        structured = result["structuredContent"]
        if isinstance(structured, dict) and list(structured.keys()) == ["result"]:
            return structured["result"]
        return structured
    content = result.get("content") or []
    texts = [str(item.get("text", "")) for item in content if isinstance(item, dict)]
    assert texts, f"Empty tool content: {result!r}"
    if len(texts) == 1:
        return json.loads(texts[0])
    return [json.loads(t) for t in texts]


def _tool_error_text(result: dict[str, Any]) -> str:
    assert result.get("isError"), f"Expected tool error, got: {result!r}"
    content = result.get("content") or []
    return " ".join(str(item.get("text", "")) for item in content if isinstance(item, dict))


@asynccontextmanager
async def _mcp_client():
    inner = mcp_server.streamable_http_app(streamable_http_path="/", host="0.0.0.0")
    app = FastAPI()
    app.mount("/mcp", mcp_auth_app(inner, main_module.settings))
    async with inner.router.lifespan_context(inner):
        transport = ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            yield client


async def _init_session(client: httpx.AsyncClient, token: str) -> str:
    resp = await client.post(
        "/mcp/",
        headers=_mcp_headers(token),
        json={
            "jsonrpc": "2.0",
            "id": 1,
            "method": "initialize",
            "params": {
                "protocolVersion": "2025-06-18",
                "capabilities": {},
                "clientInfo": {"name": "cashflow-test", "version": "0.1"},
            },
        },
    )
    assert resp.status_code == 200, resp.text
    sid = resp.headers.get("mcp-session-id")
    assert sid
    return sid


async def _call_tool(
    client: httpx.AsyncClient,
    token: str,
    sid: str,
    name: str,
    arguments: dict[str, Any] | None = None,
    req_id: int = 2,
) -> httpx.Response:
    return await client.post(
        "/mcp/",
        headers=_mcp_headers(token, sid),
        json={
            "jsonrpc": "2.0",
            "id": req_id,
            "method": "tools/call",
            "params": {"name": name, "arguments": arguments or {}},
        },
    )


async def _seed_household_with_tokens(
    email: str, household_name: str, scopes: list[str]
) -> tuple[int, str]:
    async with session_factory()() as session:
        household = Household(name=household_name)
        session.add(household)
        await session.flush()
        user = User(
            household_id=household.id,
            name=household_name,
            email=email,
            password_hash=hash_password(PASSWORD),
        )
        session.add(user)
        oauth_client = OAuthClient(
            client_id=f"client-{email}",
            client_name=f"Agent {household_name}",
            redirect_uris=["https://agent.example/cb"],
            scopes=scopes,
        )
        session.add(oauth_client)
        await session.flush()
        issued = await issue_token_pair(
            session,
            client=oauth_client,
            user_id=user.id,
            household_id=household.id,
            scopes=scopes,
            audience=RESOURCE,
            settings=main_module.settings,
        )
        await session.commit()
        return household.id, issued.access_token


async def test_mcp_cashflow_full_lifecycle(client):
    _hid, token = await _seed_household_with_tokens(
        "cashflow-rw@example.com",
        "Cashflow Home",
        ["wealth:read", "wealth:write"],
    )

    async with _mcp_client() as mcp:
        sid = await _init_session(mcp, token)

        # --- Categories ---
        cat = _tool_payload(
            _mcp_result(
                await _call_tool(
                    mcp,
                    token,
                    sid,
                    "create_expense_category",
                    {
                        "name": "Dining",
                        "bucket": "wants",
                        "monthly_budget_paise": 500000,
                    },
                )
            )
        )
        assert cat["name"] == "Dining"
        assert cat["bucket"] == "wants"
        assert cat["monthly_budget_paise"] == 500000
        cat_id = cat["id"]

        cats = _tool_payload(
            _mcp_result(await _call_tool(mcp, token, sid, "list_expense_categories"))
        )
        assert [c["id"] for c in cats] == [cat_id]

        cat_updated = _tool_payload(
            _mcp_result(
                await _call_tool(
                    mcp,
                    token,
                    sid,
                    "update_expense_category",
                    {
                        "category_id": cat_id,
                        "name": "Dining Out",
                        "monthly_budget_paise": 800000,
                    },
                )
            )
        )
        assert cat_updated["name"] == "Dining Out"
        assert cat_updated["bucket"] == "wants"
        assert cat_updated["monthly_budget_paise"] == 800000

        # --- Income (seed via existing write tool, verify read tools) ---
        _tool_payload(
            _mcp_result(
                await _call_tool(
                    mcp,
                    token,
                    sid,
                    "update_monthly_income",
                    {"month": "2026-04", "take_home_paise": 10000000},
                )
            )
        )
        _tool_payload(
            _mcp_result(
                await _call_tool(
                    mcp,
                    token,
                    sid,
                    "update_monthly_income",
                    {"month": "2026-05", "take_home_paise": 12000000},
                )
            )
        )
        all_income = _tool_payload(
            _mcp_result(await _call_tool(mcp, token, sid, "list_income"))
        )
        assert len(all_income) == 2
        latest = _tool_payload(
            _mcp_result(await _call_tool(mcp, token, sid, "get_latest_income"))
        )
        assert len(latest) == 1
        assert latest[0]["month"] == "2026-05"
        assert latest[0]["take_home_paise"] == 12000000

        # --- Expenses ---
        exp = _tool_payload(
            _mcp_result(
                await _call_tool(
                    mcp,
                    token,
                    sid,
                    "create_expense",
                    {
                        "on": "2026-05-10",
                        "label": "Coffee & Brunch",
                        "amount_paise": 150000,
                        "category_id": cat_id,
                        "payment_method": "upi",
                        "note": "Weekend",
                    },
                )
            )
        )
        assert exp["source"] == "agent"
        assert exp["amount_paise"] == 150000
        exp_id = exp["id"]

        listed = _tool_payload(
            _mcp_result(
                await _call_tool(mcp, token, sid, "list_expenses", {"month": "2026-05"})
            )
        )
        assert len(listed["items"]) == 1
        assert listed["items"][0]["id"] == exp_id

        fetched = _tool_payload(
            _mcp_result(
                await _call_tool(mcp, token, sid, "get_expense", {"expense_id": exp_id})
            )
        )
        assert fetched["label"] == "Coffee & Brunch"

        summary = _tool_payload(
            _mcp_result(
                await _call_tool(
                    mcp, token, sid, "get_expense_summary", {"month": "2026-05"}
                )
            )
        )
        assert summary["income_paise"] == 12000000
        assert summary["wants_paise"] == 150000
        assert summary["spent_paise"] == 150000

        updated_exp = _tool_payload(
            _mcp_result(
                await _call_tool(
                    mcp,
                    token,
                    sid,
                    "update_expense",
                    {"expense_id": exp_id, "amount_paise": 200000},
                )
            )
        )
        assert updated_exp["amount_paise"] == 200000
        assert updated_exp["label"] == "Coffee & Brunch"

        deleted_exp = _tool_payload(
            _mcp_result(
                await _call_tool(mcp, token, sid, "delete_expense", {"expense_id": exp_id})
            )
        )
        assert deleted_exp["status"] == "removed"

        missing = _tool_payload(
            _mcp_result(
                await _call_tool(mcp, token, sid, "get_expense", {"expense_id": exp_id})
            )
        )
        assert missing == {"error": "expense not found"}

        # --- Recurring Expenses ---
        rec = _tool_payload(
            _mcp_result(
                await _call_tool(
                    mcp,
                    token,
                    sid,
                    "create_recurring_expense",
                    {
                        "label": "Broadband",
                        "amount_paise": 117900,
                        "category_id": cat_id,
                        "payment_method": "upi",
                        "cadence": "monthly",
                        "day_of_month": 5,
                        "next_due_date": "2026-05-05",
                    },
                )
            )
        )
        rec_id = rec["id"]
        assert rec["next_due_date"] == "2026-05-05"

        recs = _tool_payload(
            _mcp_result(await _call_tool(mcp, token, sid, "list_recurring_expenses"))
        )
        assert [r["id"] for r in recs] == [rec_id]

        rec_updated = _tool_payload(
            _mcp_result(
                await _call_tool(
                    mcp,
                    token,
                    sid,
                    "update_recurring_expense",
                    {"recurring_id": rec_id, "amount_paise": 129900},
                )
            )
        )
        assert rec_updated["amount_paise"] == 129900

        logged = _tool_payload(
            _mcp_result(
                await _call_tool(
                    mcp,
                    token,
                    sid,
                    "log_recurring_expense",
                    {"recurring_id": rec_id, "on": "2026-05-05"},
                )
            )
        )
        assert logged["recurring_expense"]["next_due_date"] == "2026-06-05"
        assert logged["recurring_expense"]["last_logged_on"] == "2026-05-05"
        assert logged["expense"]["amount_paise"] == 129900
        logged_exp_id = logged["expense"]["id"]

        # Clean up expense so category can be deleted.
        _tool_payload(
            _mcp_result(
                await _call_tool(
                    mcp, token, sid, "delete_expense", {"expense_id": logged_exp_id}
                )
            )
        )
        rec_deleted = _tool_payload(
            _mcp_result(
                await _call_tool(
                    mcp, token, sid, "delete_recurring_expense", {"recurring_id": rec_id}
                )
            )
        )
        assert rec_deleted["status"] == "removed"

        cat_deleted = _tool_payload(
            _mcp_result(
                await _call_tool(
                    mcp, token, sid, "delete_expense_category", {"category_id": cat_id}
                )
            )
        )
        assert cat_deleted["status"] == "removed"


async def test_mcp_cashflow_scopes_and_isolation(client):
    hid_a, token_a_rw = await _seed_household_with_tokens(
        "cf-a@example.com", "Household A", ["wealth:read", "wealth:write"]
    )
    _hid_a2, token_a_ro = await _seed_household_with_tokens(
        "cf-a-ro@example.com", "Household A RO", ["wealth:read"]
    )
    _hid_b, token_b_rw = await _seed_household_with_tokens(
        "cf-b@example.com", "Household B", ["wealth:read", "wealth:write"]
    )

    async with _mcp_client() as mcp:
        sid_ro = await _init_session(mcp, token_a_ro)

        # tools/list exposes cashflow reads, hides cashflow writes for read-only token
        list_res = _mcp_result(
            await mcp.post(
                "/mcp/",
                headers=_mcp_headers(token_a_ro, sid_ro),
                json={"jsonrpc": "2.0", "id": 10, "method": "tools/list"},
            )
        )
        visible_tools = {t["name"] for t in list_res["tools"]}
        assert visible_tools >= CASHFLOW_READ_TOOLS
        assert CASHFLOW_WRITE_TOOLS.isdisjoint(visible_tools)

        # Every cashflow write tool is rejected with 403 insufficient_scope
        for tool_name in sorted(CASHFLOW_WRITE_TOOLS):
            resp = await _call_tool(mcp, token_a_ro, sid_ro, tool_name, {})
            assert resp.status_code == 403, f"Expected 403 for {tool_name}, got {resp.status_code}"
            assert resp.json().get("error") == "insufficient_scope"

        # Seed records in Household A
        sid_a = await _init_session(mcp, token_a_rw)
        cat_a = _tool_payload(
            _mcp_result(
                await _call_tool(
                    mcp,
                    token_a_rw,
                    sid_a,
                    "create_expense_category",
                    {"name": "Groceries", "bucket": "needs"},
                )
            )
        )
        exp_a = _tool_payload(
            _mcp_result(
                await _call_tool(
                    mcp,
                    token_a_rw,
                    sid_a,
                    "create_expense",
                    {
                        "on": "2026-05-01",
                        "label": "Private Groceries",
                        "amount_paise": 50000,
                        "category_id": cat_a["id"],
                    },
                )
            )
        )
        rec_a = _tool_payload(
            _mcp_result(
                await _call_tool(
                    mcp,
                    token_a_rw,
                    sid_a,
                    "create_recurring_expense",
                    {
                        "label": "Rent",
                        "amount_paise": 2500000,
                        "day_of_month": 1,
                        "next_due_date": "2026-06-01",
                    },
                )
            )
        )

        # Household B cannot override household_id or touch Household A's IDs
        sid_b = await _init_session(mcp, token_b_rw)

        mismatch = _mcp_result(
            await _call_tool(
                mcp, token_b_rw, sid_b, "list_expenses", {"household_id": hid_a}
            )
        )
        assert "household_id" in _tool_error_text(mismatch)

        hidden = _tool_payload(
            _mcp_result(
                await _call_tool(
                    mcp, token_b_rw, sid_b, "get_expense", {"expense_id": exp_a["id"]}
                )
            )
        )
        assert hidden == {"error": "expense not found"}

        del_exp = _mcp_result(
            await _call_tool(
                mcp, token_b_rw, sid_b, "delete_expense", {"expense_id": exp_a["id"]}
            )
        )
        assert "not found" in _tool_error_text(del_exp).lower()

        upd_cat = _mcp_result(
            await _call_tool(
                mcp,
                token_b_rw,
                sid_b,
                "update_expense_category",
                {"category_id": cat_a["id"], "name": "Hacked"},
            )
        )
        assert "not found" in _tool_error_text(upd_cat).lower()

        log_rec = _mcp_result(
            await _call_tool(
                mcp,
                token_b_rw,
                sid_b,
                "log_recurring_expense",
                {"recurring_id": rec_a["id"]},
            )
        )
        assert "not found" in _tool_error_text(log_rec).lower()
