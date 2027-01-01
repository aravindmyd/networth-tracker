"""Integration tests for MCP batch 3 tools (notifications, household/owners, views, snapshots, income entries)."""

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
from wealthtracker.models import ActivityEvent, Asset, Household, OAuthClient, User
from wealthtracker.oauth import issue_token_pair
from wealthtracker.services import income as income_service

PASSWORD = "WealthLedger#2026"
RESOURCE = "http://test/mcp/"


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


async def _mcp_call(
    client: httpx.AsyncClient,
    token: str,
    session_id: str | None,
    method: str,
    params: dict[str, Any] | None = None,
    msg_id: int = 1,
) -> httpx.Response:
    payload: dict[str, Any] = {"jsonrpc": "2.0", "id": msg_id, "method": method}
    if params is not None:
        payload["params"] = params
    return await client.post("/mcp/", headers=_mcp_headers(token, session_id), json=payload)


async def _mcp_session(client: httpx.AsyncClient, token: str) -> str:
    init = await _mcp_call(
        client,
        token,
        None,
        "initialize",
        {
            "protocolVersion": "2025-06-18",
            "capabilities": {},
            "clientInfo": {"name": "admin-income-test", "version": "0.1"},
        },
        msg_id=1,
    )
    assert init.status_code == 200, init.text
    session_id = init.headers.get("mcp-session-id")
    assert session_id
    return session_id


async def _call_tool(
    client: httpx.AsyncClient,
    token: str,
    session_id: str,
    name: str,
    arguments: dict[str, Any] | None = None,
) -> dict[str, Any]:
    return _mcp_result(
        await _mcp_call(
            client,
            token,
            session_id,
            "tools/call",
            {"name": name, "arguments": arguments or {}},
            msg_id=2,
        )
    )


async def _setup_tokens(client_id: str = "test-admin-income-client") -> dict[str, Any]:
    async with session_factory()() as session:
        hh1 = Household(name="Primary Household")
        session.add(hh1)
        await session.flush()
        user1 = User(
            household_id=hh1.id,
            name="Primary Owner",
            email="owner-batch3@example.com",
            password_hash=hash_password(PASSWORD),
            role="owner",
        )
        session.add(user1)
        await session.flush()
        hh1_id = hh1.id

        hh2 = Household(name="Other Household")
        session.add(hh2)
        await session.flush()
        user2 = User(
            household_id=hh2.id,
            name="Other Owner",
            email="other-batch3@example.com",
            password_hash=hash_password(PASSWORD),
            role="owner",
        )
        session.add(user2)
        await session.flush()

        oauth_client = OAuthClient(
            client_id=client_id,
            client_name="Batch3 Test Agent",
            redirect_uris=["https://agent.example/cb"],
            scopes=["wealth:read", "wealth:write"],
        )
        session.add(oauth_client)
        await session.flush()

        t1_full = await issue_token_pair(
            session,
            client=oauth_client,
            user_id=user1.id,
            household_id=hh1_id,
            scopes=["wealth:read", "wealth:write"],
            audience=RESOURCE,
            settings=main_module.settings,
        )
        t1_read = await issue_token_pair(
            session,
            client=oauth_client,
            user_id=user1.id,
            household_id=hh1_id,
            scopes=["wealth:read"],
            audience=RESOURCE,
            settings=main_module.settings,
        )
        t2_full = await issue_token_pair(
            session,
            client=oauth_client,
            user_id=user2.id,
            household_id=hh2.id,
            scopes=["wealth:read", "wealth:write"],
            audience=RESOURCE,
            settings=main_module.settings,
        )
        await session.commit()
        return {
            "hh1_id": hh1_id,
            "hh2_id": hh2.id,
            "t1_full": t1_full.access_token,
            "t1_read": t1_read.access_token,
            "t2_full": t2_full.access_token,
        }


@asynccontextmanager
async def _mcp_client():
    inner = mcp_server.streamable_http_app(streamable_http_path="/", host="0.0.0.0")
    app = FastAPI()
    app.mount("/mcp", mcp_auth_app(inner, main_module.settings))
    async with inner.router.lifespan_context(inner):
        transport = ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            yield client


async def test_mcp_admin_income_crud_and_isolation(client: httpx.AsyncClient) -> None:
    tokens = await _setup_tokens()

    # Seed one asset in household 1 for snapshot calculation and one legacy income record
    async with session_factory()() as session:
        asset = Asset(
            household_id=tokens["hh1_id"],
            name="Liquid Bank",
            category="bank",
            invested_paise=1_000_000,
            current_value_paise=1_250_000,
        )
        session.add(asset)
        # Seed a reminder notification event directly so list/dismiss/restore exercise real rows
        event = ActivityEvent(
            household_id=tokens["hh1_id"],
            action="reminder.stale_valuation",
            entity_type="asset",
            entity_id=1,
            summary="Asset valuation is stale",
            after_json={"kind": "stale_valuation", "source_type": "asset", "source_id": 1},
        )
        session.add(event)
        await income_service.upsert_income(
            session,
            tokens["hh1_id"],
            month="2026-04",
            take_home_paise=10_000_000,
            owner=None,
            commit=False,
        )
        await session.commit()

    async with _mcp_client() as mcp_client:
        if True:
            # --- Read-only OAuth scope returns 403 on write tools ---
            read_session = await _mcp_session(mcp_client, tokens["t1_read"])
            denied = await _mcp_call(
                mcp_client,
                tokens["t1_read"],
                read_session,
                "tools/call",
                {"name": "create_owner", "arguments": {"name": "Blocked"}},
            )
            assert denied.status_code == 403
            assert denied.json()["required_scope"] == "wealth:write"

            full_session = await _mcp_session(mcp_client, tokens["t1_full"])
            other_session = await _mcp_session(mcp_client, tokens["t2_full"])

            # --- Household & Owners ---
            hh = _tool_payload(await _call_tool(mcp_client, tokens["t1_full"], full_session, "get_household"))
            assert hh["id"] == tokens["hh1_id"]

            owners_before = _tool_payload(
                await _call_tool(mcp_client, tokens["t1_full"], full_session, "list_owners")
            )
            assert isinstance(owners_before, list)

            aravind = _tool_payload(
                await _call_tool(
                    mcp_client, tokens["t1_full"], full_session, "create_owner", {"name": "Aravind"}
                )
            )
            meera = _tool_payload(
                await _call_tool(
                    mcp_client, tokens["t1_full"], full_session, "create_owner", {"name": "Meera"}
                )
            )
            assert aravind["name"] == "Aravind"
            assert aravind["active"] is True

            renamed = _tool_payload(
                await _call_tool(
                    mcp_client,
                    tokens["t1_full"],
                    full_session,
                    "update_owner",
                    {"owner_id": meera["id"], "name": "Meera K", "active": False},
                )
            )
            assert renamed["name"] == "Meera K"
            assert renamed["active"] is False

            # Cross-household isolation for update_owner
            cross_owner = await _call_tool(
                mcp_client,
                tokens["t2_full"],
                other_session,
                "update_owner",
                {"owner_id": aravind["id"], "name": "Hijacked"},
            )
            assert "not found" in _tool_error_text(cross_owner).lower()

            # --- Custom Views ---
            view = _tool_payload(
                await _call_tool(
                    mcp_client,
                    tokens["t1_full"],
                    full_session,
                    "create_custom_view",
                    {"name": "Couple", "members": ["Aravind", "Meera K"]},
                )
            )
            assert view["name"] == "Couple"
            assert view["members"] == ["Aravind", "Meera K"]

            views = _tool_payload(
                await _call_tool(mcp_client, tokens["t1_full"], full_session, "list_custom_views")
            )
            assert any(v["id"] == view["id"] for v in views)

            updated_view = _tool_payload(
                await _call_tool(
                    mcp_client,
                    tokens["t1_full"],
                    full_session,
                    "update_custom_view",
                    {"view_id": view["id"], "name": "Core Household", "members": ["Aravind"]},
                )
            )
            assert updated_view["name"] == "Core Household"
            assert updated_view["members"] == ["Aravind"]

            # Cross-household isolation for custom view delete
            cross_view = await _call_tool(
                mcp_client,
                tokens["t2_full"],
                other_session,
                "delete_custom_view",
                {"view_id": view["id"]},
            )
            assert "not found" in _tool_error_text(cross_view).lower()

            deleted_view = _tool_payload(
                await _call_tool(
                    mcp_client,
                    tokens["t1_full"],
                    full_session,
                    "delete_custom_view",
                    {"view_id": view["id"]},
                )
            )
            assert deleted_view == {"status": "removed", "id": view["id"]}

            # --- Notifications ---
            # Also exercise dismiss/restore with a valid synthetic key
            test_key = "stale_valuation:asset:1:none"
            notifs_before = _tool_payload(
                await _call_tool(mcp_client, tokens["t1_full"], full_session, "list_notifications")
            )
            assert isinstance(notifs_before, list)

            dismissed = _tool_payload(
                await _call_tool(
                    mcp_client,
                    tokens["t1_full"],
                    full_session,
                    "dismiss_notification",
                    {"key": test_key},
                )
            )
            assert dismissed["item_key"] == test_key
            assert dismissed["dismissed"] is True

            restored = _tool_payload(
                await _call_tool(
                    mcp_client,
                    tokens["t1_full"],
                    full_session,
                    "restore_notification",
                    {"key": test_key},
                )
            )
            assert restored["item_key"] == test_key
            assert restored["dismissed"] is False

            dismissed_all = _tool_payload(
                await _call_tool(
                    mcp_client,
                    tokens["t1_full"],
                    full_session,
                    "dismiss_all_notifications",
                    {"item_keys": [test_key]},
                )
            )
            assert dismissed_all["dismissed_count"] == 1
            assert dismissed_all["item_keys"] == [test_key]

            # --- Snapshots ---
            snap = _tool_payload(
                await _call_tool(
                    mcp_client,
                    tokens["t1_full"],
                    full_session,
                    "create_net_worth_snapshot",
                    {"month": "2026-04", "note": "Month-end close"},
                )
            )
            assert snap["month"] == "2026-04"
            assert snap["source"] == "manual"
            assert snap["note"] == "Month-end close"
            assert snap["assets_paise"] == 1_250_000
            assert snap["net_worth_paise"] == 1_250_000

            # --- Itemized Income Entries (including legacy Base income auto-seed & sync) ---
            bonus = _tool_payload(
                await _call_tool(
                    mcp_client,
                    tokens["t1_full"],
                    full_session,
                    "create_income_entry",
                    {
                        "month": "2026-04",
                        "label": "Annual bonus",
                        "category": "bonus",
                        "amount_paise": 2_500_000,
                        "received_on": "2026-04-15",
                        "note": "FY26 payout",
                    },
                )
            )
            assert bonus["label"] == "Annual bonus"
            assert bonus["category"] == "bonus"
            assert bonus["amount_paise"] == 2_500_000

            entries = _tool_payload(
                await _call_tool(
                    mcp_client,
                    tokens["t1_full"],
                    full_session,
                    "list_income_entries",
                    {"month": "2026-04", "owner": ""},
                )
            )
            labels = {e["label"] for e in entries}
            assert labels == {"Base income", "Annual bonus"}

            # Confirm income_records synced to 10_000_000 + 2_500_000 = 12_500_000
            income_rows = _tool_payload(
                await _call_tool(mcp_client, tokens["t1_full"], full_session, "list_income")
            )
            apr_unassigned = [r for r in income_rows if r["month"] == "2026-04" and r["owner"] is None]
            assert len(apr_unassigned) == 1
            assert apr_unassigned[0]["take_home_paise"] == 12_500_000

            updated_bonus = _tool_payload(
                await _call_tool(
                    mcp_client,
                    tokens["t1_full"],
                    full_session,
                    "update_income_entry",
                    {"entry_id": bonus["id"], "amount_paise": 3_000_000, "note": "Revised"},
                )
            )
            assert updated_bonus["amount_paise"] == 3_000_000
            assert updated_bonus["note"] == "Revised"

            income_rows_after_update = _tool_payload(
                await _call_tool(mcp_client, tokens["t1_full"], full_session, "list_income")
            )
            apr_after = [r for r in income_rows_after_update if r["month"] == "2026-04" and r["owner"] is None]
            assert apr_after[0]["take_home_paise"] == 13_000_000

            # Cross-household isolation for income entry delete
            cross_income = await _call_tool(
                mcp_client,
                tokens["t2_full"],
                other_session,
                "delete_income_entry",
                {"entry_id": bonus["id"]},
            )
            assert "not found" in _tool_error_text(cross_income).lower()

            deleted_bonus = _tool_payload(
                await _call_tool(
                    mcp_client,
                    tokens["t1_full"],
                    full_session,
                    "delete_income_entry",
                    {"entry_id": bonus["id"]},
                )
            )
            assert deleted_bonus == {"status": "removed", "id": bonus["id"]}

            income_rows_after_delete = _tool_payload(
                await _call_tool(mcp_client, tokens["t1_full"], full_session, "list_income")
            )
            apr_final = [r for r in income_rows_after_delete if r["month"] == "2026-04" and r["owner"] is None]
            assert apr_final[0]["take_home_paise"] == 10_000_000

            # Other household sees zero owners from household 1
            other_owners = _tool_payload(
                await _call_tool(mcp_client, tokens["t2_full"], other_session, "list_owners")
            )
            assert other_owners == []
