"""Integration tests for MCP deep ledger tools (assets/loans/insurance/cash/business/investment/metal rates)."""

from __future__ import annotations

import json
import secrets
from contextlib import asynccontextmanager
from typing import Any
from urllib.parse import parse_qs, urlsplit

import httpx
from fastapi import FastAPI
from httpx import ASGITransport

import wealthtracker.main as main_module
from wealthtracker.auth.passwords import hash_password
from wealthtracker.db import session_factory
from wealthtracker.mcp.auth import mcp_auth_app
from wealthtracker.mcp.server import server as mcp_server
from wealthtracker.models import Asset, Household, InsurancePolicy, Loan, User
from wealthtracker.oauth import pkce_s256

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


def mcp_tool_json(result: dict[str, Any]) -> Any:
    assert not result.get("isError"), result
    content = result.get("content") or []
    assert content, result
    return json.loads(content[0]["text"])


def mcp_tool_list(result: dict[str, Any]) -> list[Any]:
    assert not result.get("isError"), result
    content = result.get("content") or []
    return [json.loads(item["text"]) for item in content]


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
                "clientInfo": {"name": "batch4-test", "version": "0.1"},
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


async def call_tool(
    client: httpx.AsyncClient,
    token: str,
    session_id: str,
    name: str,
    arguments: dict[str, Any],
) -> httpx.Response:
    return await mcp_call(
        client,
        token,
        session_id,
        "tools/call",
        {"name": name, "arguments": arguments},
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


async def _register_user(client: httpx.AsyncClient, email: str) -> dict[str, Any]:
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


async def _obtain_tokens(
    client: httpx.AsyncClient, *, scope: str
) -> dict[str, Any]:
    reg = await client.post(
        "/oauth/register",
        json={
            "client_name": "Batch 4 Test Agent",
            "redirect_uris": [REDIRECT_URI],
            "scope": scope,
        },
    )
    assert reg.status_code == 201, reg.text
    client_id = reg.json()["client_id"]
    verifier = secrets.token_urlsafe(48)
    params = {
        "response_type": "code",
        "client_id": client_id,
        "redirect_uri": REDIRECT_URI,
        "scope": scope,
        "state": "state-b4",
        "code_challenge": pkce_s256(verifier),
        "code_challenge_method": "S256",
    }
    auth_resp = await client.get(
        "/oauth/authorize", params=params, follow_redirects=False
    )
    assert auth_resp.status_code == 303, auth_resp.text
    consent = await client.get("/api/v1/oauth/consent", params=params)
    assert consent.status_code == 200, consent.text
    csrf_token = client.cookies.get("wt_csrf")
    assert csrf_token
    approve = await client.post(
        "/api/v1/oauth/consent",
        json={**params, "decision": "approve"},
        headers={"X-CSRF-Token": csrf_token},
    )
    assert approve.status_code == 200, approve.text
    code = parse_qs(urlsplit(approve.json()["redirect_to"]).query)["code"][0]
    token_resp = await client.post(
        "/oauth/token",
        data={
            "grant_type": "authorization_code",
            "code": code,
            "redirect_uri": REDIRECT_URI,
            "client_id": client_id,
            "code_verifier": verifier,
        },
    )
    assert token_resp.status_code == 200, token_resp.text
    return token_resp.json()


async def test_mcp_ledger_crud_lifecycle(client, monkeypatch) -> None:
    monkeypatch.setattr(main_module.settings, "mcp_enabled", True)
    await _register_user(client, "b4owner@example.com")
    tokens = await _obtain_tokens(client, scope="wealth:read wealth:write")
    token = tokens["access_token"]

    async with mcp_client_context() as mcp_client:
        sid = await mcp_session(mcp_client, token)

        # --- Metal rates: unseeded returns graceful error dict, then record & read ---
        unseeded = mcp_tool_json(
            mcp_result(await call_tool(mcp_client, token, sid, "get_latest_metal_rates", {}))
        )
        assert unseeded == {"error": "no metal rates recorded yet"}

        recorded_rates = mcp_tool_json(
            mcp_result(
                await call_tool(
                    mcp_client,
                    token,
                    sid,
                    "record_metal_rates",
                    {
                        "gold24k_per_gram": "8000",
                        "gold22k_per_gram": "7350",
                        "silver999_per_gram": "95",
                    },
                )
            )
        )
        assert recorded_rates["override"] is True
        assert recorded_rates["gold24k_per_gram"] == 8000.0

        latest_rates = mcp_tool_json(
            mcp_result(await call_tool(mcp_client, token, sid, "get_latest_metal_rates", {}))
        )
        assert latest_rates["gold24k_per_gram"] == 8000.0
        assert latest_rates["silver999_per_gram"] == 95.0

        # --- Assets depth: update_asset & list_asset_valuations ---
        created_asset = mcp_tool_json(
            mcp_result(
                await call_tool(
                    mcp_client,
                    token,
                    sid,
                    "create_asset",
                    {
                        "name": "Savings Account",
                        "category": "bank",
                        "invested_paise": 100_000,
                        "current_value_paise": 100_000,
                    },
                )
            )
        )
        bank_id = created_asset["id"]

        updated_asset = mcp_tool_json(
            mcp_result(
                await call_tool(
                    mcp_client,
                    token,
                    sid,
                    "update_asset",
                    {"asset_id": bank_id, "name": "Primary Savings", "notes": "Salary"},
                )
            )
        )
        assert updated_asset["name"] == "Primary Savings"
        assert updated_asset["notes"] == "Salary"

        mcp_tool_json(
            mcp_result(
                await call_tool(
                    mcp_client,
                    token,
                    sid,
                    "record_valuation",
                    {"asset_id": bank_id, "value_paise": 125_000, "note": "Check"},
                )
            )
        )
        valuations = mcp_tool_list(
            mcp_result(
                await call_tool(mcp_client, token, sid, "list_asset_valuations", {"asset_id": bank_id})
            )
        )
        assert isinstance(valuations, list)
        assert len(valuations) >= 1
        assert any(v["value_paise"] == 125_000 for v in valuations)

        # --- Cash ledger ---
        cash_entry = mcp_tool_json(
            mcp_result(
                await call_tool(
                    mcp_client,
                    token,
                    sid,
                    "create_cash_transaction",
                    {
                        "asset_id": bank_id,
                        "kind": "deposit",
                        "amount_paise": 50_000,
                        "counterparty": "Employer",
                        "note": "Bonus",
                    },
                )
            )
        )
        assert cash_entry["amount_paise"] == 50_000
        cash_list = mcp_tool_json(
            mcp_result(
                await call_tool(mcp_client, token, sid, "list_cash_transactions", {"asset_id": bank_id})
            )
        )
        assert cash_list["balance_paise"] == 50_000
        assert len(cash_list["entries"]) == 1

        cash_del = mcp_tool_json(
            mcp_result(
                await call_tool(
                    mcp_client,
                    token,
                    sid,
                    "delete_cash_transaction",
                    {"asset_id": bank_id, "entry_id": cash_entry["id"]},
                )
            )
        )
        assert cash_del["status"] == "removed"
        assert cash_del["balance_paise"] == 0

        # --- Loans depth: update_loan, get_loan_schedule, list_loan_payments ---
        loan = mcp_tool_json(
            mcp_result(
                await call_tool(
                    mcp_client,
                    token,
                    sid,
                    "create_loan",
                    {
                        "name": "Car Loan",
                        "principal_paise": 500_000_00,
                        "annual_rate_pct": "9.5",
                        "tenure_months": 12,
                        "type": "personal",
                        "lender": "HDFC",
                    },
                )
            )
        )
        loan_id = loan["id"]

        updated_loan = mcp_tool_json(
            mcp_result(
                await call_tool(
                    mcp_client,
                    token,
                    sid,
                    "update_loan",
                    {"loan_id": loan_id, "name": "EV Car Loan", "lender": "ICICI"},
                )
            )
        )
        assert updated_loan["name"] == "EV Car Loan"
        assert updated_loan["lender"] == "ICICI"

        schedule = mcp_tool_list(
            mcp_result(
                await call_tool(mcp_client, token, sid, "get_loan_schedule", {"loan_id": loan_id})
            )
        )
        assert isinstance(schedule, list)
        assert len(schedule) == 12

        mcp_tool_json(
            mcp_result(
                await call_tool(
                    mcp_client,
                    token,
                    sid,
                    "record_loan_payment",
                    {"loan_id": loan_id, "amount_paise": schedule[0]["emi_paise"]},
                )
            )
        )
        payments = mcp_tool_list(
            mcp_result(
                await call_tool(mcp_client, token, sid, "list_loan_payments", {"loan_id": loan_id})
            )
        )
        assert isinstance(payments, list)
        assert len(payments) == 1

        # --- Insurance depth: get, update, delete ---
        policy = mcp_tool_json(
            mcp_result(
                await call_tool(
                    mcp_client,
                    token,
                    sid,
                    "create_insurance_policy",
                    {
                        "name": "Term Cover",
                        "category": "life",
                        "insurer": "LIC",
                        "premium_paise": 1_200_000,
                        "frequency": "annual",
                    },
                )
            )
        )
        policy_id = policy["id"]

        fetched_policy = mcp_tool_json(
            mcp_result(
                await call_tool(
                    mcp_client, token, sid, "get_insurance_policy", {"policy_id": policy_id}
                )
            )
        )
        assert fetched_policy["name"] == "Term Cover"

        updated_policy = mcp_tool_json(
            mcp_result(
                await call_tool(
                    mcp_client,
                    token,
                    sid,
                    "update_insurance_policy",
                    {"policy_id": policy_id, "name": "Term Shield", "premium_paise": 1_500_000},
                )
            )
        )
        assert updated_policy["name"] == "Term Shield"
        assert updated_policy["premium_paise"] == 1_500_000

        deleted_policy = mcp_tool_json(
            mcp_result(
                await call_tool(
                    mcp_client, token, sid, "delete_insurance_policy", {"policy_id": policy_id}
                )
            )
        )
        assert deleted_policy == {"status": "removed", "id": policy_id}

        missing_policy = mcp_tool_json(
            mcp_result(
                await call_tool(
                    mcp_client, token, sid, "get_insurance_policy", {"policy_id": policy_id}
                )
            )
        )
        assert missing_policy == {"error": "policy not found"}

        # --- Business transactions ---
        biz = mcp_tool_json(
            mcp_result(
                await call_tool(
                    mcp_client,
                    token,
                    sid,
                    "create_asset",
                    {
                        "name": "Cafe Venture",
                        "category": "business",
                        "invested_paise": 0,
                        "current_value_paise": 0,
                    },
                )
            )
        )
        biz_id = biz["id"]

        biz_tx = mcp_tool_json(
            mcp_result(
                await call_tool(
                    mcp_client,
                    token,
                    sid,
                    "create_business_transaction",
                    {
                        "asset_id": biz_id,
                        "kind": "investment",
                        "amount_paise": 200_000,
                        "note": "Seed capital",
                    },
                )
            )
        )
        biz_summary = mcp_tool_json(
            mcp_result(
                await call_tool(
                    mcp_client, token, sid, "list_business_transactions", {"asset_id": biz_id}
                )
            )
        )
        assert biz_summary["total_invested_paise"] == 200_000
        assert any(t["id"] == biz_tx["id"] for t in biz_summary["transactions"])

        biz_del = mcp_tool_json(
            mcp_result(
                await call_tool(
                    mcp_client,
                    token,
                    sid,
                    "delete_business_transaction",
                    {"asset_id": biz_id, "transaction_id": biz_tx["id"]},
                )
            )
        )
        assert biz_del == {"status": "removed", "id": biz_tx["id"]}

        # --- Investment transactions ---
        inv = mcp_tool_json(
            mcp_result(
                await call_tool(
                    mcp_client,
                    token,
                    sid,
                    "create_asset",
                    {
                        "name": "Nifty Index Fund",
                        "category": "mutual_funds",
                        "invested_paise": 0,
                        "current_value_paise": 0,
                    },
                )
            )
        )
        inv_id = inv["id"]

        inv_tx = mcp_tool_json(
            mcp_result(
                await call_tool(
                    mcp_client,
                    token,
                    sid,
                    "create_investment_transaction",
                    {
                        "asset_id": inv_id,
                        "kind": "investment",
                        "amount_paise": 50_000_00,
                        "note": "SIP",
                    },
                )
            )
        )
        assert inv_tx["amount_paise"] == 50_000_00

        inv_summary = mcp_tool_json(
            mcp_result(
                await call_tool(
                    mcp_client, token, sid, "list_investment_transactions", {"asset_id": inv_id}
                )
            )
        )
        assert inv_summary["total_contributions_paise"] == 50_000_00
        assert any(t["id"] == inv_tx["id"] for t in inv_summary["transactions"])

        inv_del = mcp_tool_json(
            mcp_result(
                await call_tool(
                    mcp_client,
                    token,
                    sid,
                    "delete_investment_transaction",
                    {"asset_id": inv_id, "transaction_id": inv_tx["id"]},
                )
            )
        )
        assert inv_del == {"status": "removed", "id": inv_tx["id"]}


async def test_mcp_ledger_scope_and_household_isolation(client, monkeypatch) -> None:
    monkeypatch.setattr(main_module.settings, "mcp_enabled", True)
    await _register_user(client, "owner1@example.com")
    read_tokens = await _obtain_tokens(client, scope="wealth:read")
    read_token = read_tokens["access_token"]
    full_tokens = await _obtain_tokens(client, scope="wealth:read wealth:write")
    full_token = full_tokens["access_token"]

    async with session_factory()() as session:
        other_hh = Household(name="Other Household")
        session.add(other_hh)
        await session.flush()
        other_user = User(
            household_id=other_hh.id,
            email="other@example.com",
            name="Other",
            role="owner",
            password_hash=hash_password(PASSWORD),
        )
        other_asset = Asset(
            household_id=other_hh.id,
            category="bank",
            name="Other Bank",
            invested_paise=10_000,
            current_value_paise=10_000,
        )
        other_loan = Loan(
            household_id=other_hh.id,
            type="personal",
            name="Other Loan",
            principal_paise=100_000,
            annual_rate_pct=10,
            tenure_months=12,
            emi_paise=8792,
            outstanding_principal_paise=100_000,
            remaining_total_paise=105_500,
        )
        other_policy = InsurancePolicy(
            household_id=other_hh.id,
            category="life",
            name="Other Policy",
            premium_paise=50_000,
            frequency="annual",
        )
        session.add_all([other_user, other_asset, other_loan, other_policy])
        await session.flush()
        other_hh_id = other_hh.id
        other_asset_id = other_asset.id
        other_loan_id = other_loan.id
        other_policy_id = other_policy.id
        await session.commit()

    async with mcp_client_context() as mcp_client:
        # Read-only scope rejects write tools with 403
        read_sid = await mcp_session(mcp_client, read_token)
        for write_name, args in (
            ("update_asset", {"asset_id": other_asset_id, "name": "Nope"}),
            ("update_loan", {"loan_id": other_loan_id, "name": "Nope"}),
            ("delete_insurance_policy", {"policy_id": other_policy_id}),
            (
                "create_cash_transaction",
                {"asset_id": other_asset_id, "kind": "deposit", "amount_paise": 100},
            ),
            ("record_metal_rates", {"gold24k_per_gram": "9000"}),
        ):
            resp = await call_tool(mcp_client, read_token, read_sid, write_name, args)
            assert resp.status_code == 403, f"{write_name}: {resp.status_code} {resp.text}"

        # Cross-household read isolation
        full_sid = await mcp_session(mcp_client, full_token)
        missing_policy = mcp_tool_json(
            mcp_result(
                await call_tool(
                    mcp_client, full_token, full_sid, "get_insurance_policy", {"policy_id": other_policy_id}
                )
            )
        )
        assert missing_policy == {"error": "policy not found"}

        for name, args in (
            ("list_asset_valuations", {"asset_id": other_asset_id}),
            ("get_loan_schedule", {"loan_id": other_loan_id}),
            ("list_loan_payments", {"loan_id": other_loan_id}),
            ("list_cash_transactions", {"asset_id": other_asset_id}),
            ("update_asset", {"asset_id": other_asset_id, "name": "Steal"}),
            ("delete_insurance_policy", {"policy_id": other_policy_id}),
            ("get_latest_metal_rates", {"household_id": other_hh_id}),
        ):
            res = mcp_result(await call_tool(mcp_client, full_token, full_sid, name, args))
            assert res.get("isError") is True, f"{name} should fail cross-household: {res}"
