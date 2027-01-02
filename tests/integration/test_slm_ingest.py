"""Unit + integration tests for optional local SLM fallback parser (issue #496)."""

from __future__ import annotations

import json
import sqlite3
from datetime import date

import httpx
import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import select

from wealthtracker.auth.secrets import decrypt_slm_api_key
from wealthtracker.config import Settings
from wealthtracker.db import session_factory
from wealthtracker.models import Household, SlmConfig
from wealthtracker.resources import resolve_migrations_dir
from wealthtracker.services import imap_poller, slm_parser


def _csrf_headers(client) -> dict[str, str]:
    token = client.cookies.get("wt_csrf", "")
    return {"X-CSRF-Token": token} if token else {}


async def _register(client, email_addr: str = "slm@example.com") -> None:
    response = await client.post(
        "/api/v1/auth/register",
        json={
            "name": "SLM Owner",
            "email": email_addr,
            "password": "StrongPassword!123",
        },
    )
    assert response.status_code in (200, 201), response.text


def _slm_cfg(
    *,
    enabled: bool = True,
    base_url: str = "http://ollama:11434/v1",
    model: str = "qwen2.5:1.5b",
    api_key: str | None = None,
    timeout_seconds: float = 15.0,
) -> slm_parser.ResolvedSlmConfig:
    return slm_parser.ResolvedSlmConfig(
        source="ui",
        enabled=enabled,
        base_url=base_url,
        model=model,
        api_key=api_key,
        timeout_seconds=timeout_seconds,
    )


def _mock_chat_response(content: str, *, status_code: int = 200) -> httpx.Response:
    return httpx.Response(
        status_code,
        json={"choices": [{"message": {"content": content}}]},
    )


@pytest.mark.asyncio
async def test_otp_message_never_calls_slm(client):
    await _register(client, "slm-otp@example.com")
    calls = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return _mock_chat_response('{"is_transaction": false}')

    transport = httpx.MockTransport(handler)
    async with session_factory()() as session:
        hh = await session.scalar(select(Household).limit(1))
        assert hh is not None
        row, created, dropped = await imap_poller.ingest_message_text(
            session,
            hh.id,
            source="sms",
            subject="Bank Alert",
            body="Your OTP is 784321 for Rs. 1,500.00 card purchase. Do not share.",
            slm_config=_slm_cfg(),
            slm_transport=transport,
        )
    assert row is None
    assert created is False
    assert dropped is True
    assert calls == 0


@pytest.mark.asyncio
async def test_regex_hit_short_circuits_slm(client):
    await _register(client, "slm-regex@example.com")
    calls = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return _mock_chat_response('{"is_transaction": false}')

    transport = httpx.MockTransport(handler)
    async with session_factory()() as session:
        hh = await session.scalar(select(Household).limit(1))
        assert hh is not None
        row, created, dropped = await imap_poller.ingest_message_text(
            session,
            hh.id,
            source="email",
            sender="alerts@hdfcbank.net",
            subject="HDFC Bank Alert",
            body="Rs. 1,250.50 debited from A/c XX1234 to VPA swiggy@icici on 02-01-2027.",
            slm_config=_slm_cfg(),
            slm_transport=transport,
        )
    assert dropped is False
    assert created is True
    assert row is not None
    assert row.amount_paise == 125050
    assert calls == 0


@pytest.mark.asyncio
async def test_regex_miss_falls_back_to_slm_and_creates_exact_paise(client):
    await _register(client, "slm-fallback@example.com")
    seen_requests: list[dict] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen_requests.append(json.loads(request.content.decode("utf-8")))
        assert request.url == httpx.URL("http://ollama:11434/v1/chat/completions")
        return _mock_chat_response(
            json.dumps(
                {
                    "is_transaction": True,
                    "direction": "debit",
                    "amount_rupees": 749.25,
                    "merchant": "Blue Tokai Coffee",
                    "bank": "HDFC",
                    "last4": "4321",
                    "payment_method": "upi",
                    "date": "2027-01-02",
                }
            )
        )

    transport = httpx.MockTransport(handler)
    async with session_factory()() as session:
        hh = await session.scalar(select(Household).limit(1))
        assert hh is not None
        row, created, dropped = await imap_poller.ingest_message_text(
            session,
            hh.id,
            source="email",
            sender="alerts@hdfcbank.net",
            subject="Card activity notice",
            # Intentionally phrased so deterministic regex misses it.
            body="Friendly note: your recent coffee outing settled for 749.25 INR at Blue Tokai Coffee.",
            fallback_date=date(2027, 1, 2),
            slm_config=_slm_cfg(),
            slm_transport=transport,
        )
    assert len(seen_requests) >= 1
    assert seen_requests[0]["model"] == "qwen2.5:1.5b"
    assert seen_requests[0]["temperature"] == 0
    assert seen_requests[0]["response_format"] == {"type": "json_object"}
    assert dropped is False
    assert created is True
    assert row is not None
    assert row.amount_paise == 74925
    assert row.direction == "debit"
    assert row.merchant == "Blue Tokai Coffee"
    assert row.bank == "HDFC"
    assert row.account_hint == "4321"
    assert row.confidence == "high"
    assert row.occurred_on == date(2027, 1, 2)


@pytest.mark.asyncio
async def test_slm_non_transaction_is_dropped(client):
    await _register(client, "slm-drop@example.com")

    def handler(request: httpx.Request) -> httpx.Response:
        return _mock_chat_response('{"is_transaction": false}')

    transport = httpx.MockTransport(handler)
    async with session_factory()() as session:
        hh = await session.scalar(select(Household).limit(1))
        assert hh is not None
        row, created, dropped = await imap_poller.ingest_message_text(
            session,
            hh.id,
            source="email",
            sender="info@example.com",
            subject="Monthly summary",
            body="Thanks for being a valued member this month.",
            slm_config=_slm_cfg(),
            slm_transport=transport,
        )
    assert row is None
    assert created is False
    assert dropped is True


@pytest.mark.asyncio
async def test_slm_malformed_json_and_negative_amount_rejected():
    cfg = _slm_cfg()
    bad_responses = [
        "not json at all",
        json.dumps(
            {
                "is_transaction": True,
                "direction": "debit",
                "amount_rupees": -50,
                "merchant": "Swiggy",
            }
        ),
        json.dumps(
            {
                "is_transaction": True,
                "direction": "sideways",
                "amount_rupees": 100,
                "merchant": "Swiggy",
            }
        ),
        json.dumps(
            {
                "is_transaction": True,
                "direction": "debit",
                "amount_rupees": 100,
                "merchant": "click here",
            }
        ),
    ]
    for payload in bad_responses:
        transport = httpx.MockTransport(lambda _req, p=payload: _mock_chat_response(p))
        result = await slm_parser.parse_with_slm(
            cfg,
            plain_body="Some unusual bank alert text",
            fallback_date=date(2027, 1, 2),
            transport=transport,
        )
        assert result is None


@pytest.mark.asyncio
async def test_slm_json_fence_fallback_works():
    cfg = _slm_cfg()
    fenced = (
        "Here is the JSON:\n"
        '{"is_transaction": true, "direction": "credit", "amount_rupees": 1200, '
        '"merchant": "Acme Refund", "bank": null, "last4": "not4digits", '
        '"payment_method": "bank_transfer", "date": "2027-01-02"}'
    )
    transport = httpx.MockTransport(lambda _req: _mock_chat_response(fenced))
    result = await slm_parser.parse_with_slm(
        cfg,
        plain_body="Refund received from Acme Refund",
        fallback_date=date(2027, 1, 2),
        transport=transport,
    )
    assert result is not None
    assert result.direction == "credit"
    assert result.amount_paise == 120000
    assert result.account_hint is None
    assert result.confidence == "medium"


@pytest.mark.asyncio
async def test_slm_config_crud_encryption_and_env_fallback(client, monkeypatch):
    await _register(client, "slm-crud@example.com")
    headers = _csrf_headers(client)

    # Initial state with no env or UI config.
    res = await client.get("/api/v1/ingest/slm/config")
    assert res.status_code == 200, res.text
    assert res.json()["source"] == "none"
    assert res.json()["enabled"] is False
    assert res.json()["has_api_key"] is False

    # Reject non-http(s) URLs.
    bad = await client.put(
        "/api/v1/ingest/slm/config",
        headers=headers,
        json={"enabled": True, "base_url": "ftp://ollama:11434/v1", "model": "qwen2.5:1.5b"},
    )
    assert bad.status_code == 400

    # Save config with API key; verify key is never returned and is Fernet-encrypted in DB.
    saved = await client.put(
        "/api/v1/ingest/slm/config",
        headers=headers,
        json={
            "enabled": True,
            "base_url": "http://ollama:11434/v1/",
            "model": "qwen2.5:1.5b",
            "api_key": "super-secret-slm-key",
            "timeout_seconds": 20,
        },
    )
    assert saved.status_code == 200, saved.text
    body = saved.json()
    assert body["source"] == "ui"
    assert body["enabled"] is True
    assert body["base_url"] == "http://ollama:11434/v1"
    assert body["has_api_key"] is True
    assert "super-secret-slm-key" not in saved.text

    async with session_factory()() as session:
        row = await session.scalar(select(SlmConfig).limit(1))
        assert row is not None
        assert row.api_key_enc is not None
        assert "super-secret-slm-key" not in row.api_key_enc
        assert decrypt_slm_api_key(row.api_key_enc, Settings().secret_key) == "super-secret-slm-key"

    # Set env fallback, delete UI config, verify .env fallback activates.
    monkeypatch.setenv("WT_SLM_ENABLED", "true")
    monkeypatch.setenv("WT_SLM_BASE_URL", "http://host.docker.internal:11434/v1")
    monkeypatch.setenv("WT_SLM_MODEL", "llama3.2:1b")
    deleted = await client.delete("/api/v1/ingest/slm/config", headers=headers)
    assert deleted.status_code == 200, deleted.text
    fallback = deleted.json()
    assert fallback["source"] == "env"
    assert fallback["enabled"] is True
    assert fallback["base_url"] == "http://host.docker.internal:11434/v1"
    assert fallback["model"] == "llama3.2:1b"


@pytest.mark.asyncio
async def test_slm_test_endpoint_and_sanitized_errors(client, monkeypatch):
    await _register(client, "slm-test@example.com")
    headers = _csrf_headers(client)

    async def fake_test_ok(cfg):
        return slm_parser.SlmTestOut(
            ok=True,
            latency_ms=42,
            model=cfg.model,
            sample_parsed=slm_parser.SlmTestSampleOut(
                direction="debit",
                amount_paise=42550,
                merchant="Blue Tokai Coffee",
                bank="HDFC",
                account_hint="1234",
                payment_method="upi",
                occurred_on=date(2027, 1, 2),
            ),
        )

    monkeypatch.setattr(slm_parser, "test_slm_connection", fake_test_ok)
    res = await client.post(
        "/api/v1/ingest/slm/test",
        headers=headers,
        json={"base_url": "http://ollama:11434/v1", "model": "qwen2.5:1.5b"},
    )
    assert res.status_code == 200, res.text
    data = res.json()
    assert data["ok"] is True
    assert data["latency_ms"] == 42
    assert data["sample_parsed"]["amount_paise"] == 42550

    # Direct sanitization test: API key must never leak in error text.
    secret = "sk-very-secret-token-123"
    err = slm_parser.sanitize_slm_error(
        RuntimeError(f"auth failed for {secret}"),
        api_key=secret,
    )
    assert secret not in err
    assert "[redacted]" in err


def test_slm_migration_upgrade_and_downgrade(tmp_path, monkeypatch):
    db_file = tmp_path / "slm_migration.db"
    monkeypatch.setenv("WT_DATABASE_URL", f"sqlite+aiosqlite:///{db_file}")
    cfg = Config()
    cfg.set_main_option("script_location", str(resolve_migrations_dir()))

    command.upgrade(cfg, "head")
    with sqlite3.connect(db_file) as conn:
        tables = {
            row[0]
            for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()
        }
    assert "slm_configs" in tables

    command.downgrade(cfg, "b4c8d2e6f1a3")
    with sqlite3.connect(db_file) as conn:
        tables_after = {
            row[0]
            for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()
        }
    assert "slm_configs" not in tables_after


@pytest.mark.asyncio
async def test_slm_category_suggestion_fallback_and_validation(client):
    from wealthtracker.models import ExpenseCategory

    await _register(client, "slm-cat@example.com")
    async with session_factory()() as session:
        hh = await session.scalar(select(Household).limit(1))
        assert hh is not None
        custom_cat = ExpenseCategory(household_id=hh.id, name="Pet Care", bucket="wants")
        session.add(custom_cat)
        await session.commit()
        await session.refresh(custom_cat)
        custom_cat_id = custom_cat.id

    # 1. Keyword miss on regex-parsed debit triggers SLM category suggestion.
    calls = 0

    def pick_pet_care(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return _mock_chat_response('{"category": "pet care"}')

    async with session_factory()() as session:
        hh = await session.scalar(select(Household).limit(1))
        assert hh is not None
        row, created, dropped = await imap_poller.ingest_message_text(
            session,
            hh.id,
            source="email",
            sender="alerts@hdfcbank.net",
            subject="HDFC Bank Alert",
            body="Rs. 850.00 debited from A/c XX1234 at Happy Paws Grooming on 02-01-2027.",
            slm_config=_slm_cfg(),
            slm_transport=httpx.MockTransport(pick_pet_care),
        )
    assert dropped is False
    assert created is True
    assert row is not None
    assert calls == 1
    assert row.suggested_category_id == custom_cat_id

    # 2. Unknown category name, null, malformed JSON, and transport error return None.
    for resp_or_exc in (
        _mock_chat_response('{"category": "Invented Category"}'),
        _mock_chat_response('{"category": null}'),
        _mock_chat_response("not json"),
        None,
    ):
        def handler(request: httpx.Request, r=resp_or_exc) -> httpx.Response:
            if r is None:
                raise httpx.ConnectError("connection refused")
            return r

        result = await slm_parser.suggest_category_with_slm(
            _slm_cfg(),
            merchant="Random Corner Shop",
            subject="Debit alert",
            body_snippet="Rs. 200 debited",
            categories=["Food", "Pet Care"],
            transport=httpx.MockTransport(handler),
        )
        assert result is None

    # 3. Disabled/unconfigured SLM never makes a network call.
    net_calls = 0

    def should_not_call(request: httpx.Request) -> httpx.Response:
        nonlocal net_calls
        net_calls += 1
        return _mock_chat_response('{"category": "Pet Care"}')

    transport = httpx.MockTransport(should_not_call)
    assert (
        await slm_parser.suggest_category_with_slm(
            _slm_cfg(enabled=False),
            merchant="Happy Paws",
            categories=["Pet Care"],
            transport=transport,
        )
        is None
    )
    assert (
        await slm_parser.suggest_category_with_slm(
            _slm_cfg(base_url=""),
            merchant="Happy Paws",
            categories=["Pet Care"],
            transport=transport,
        )
        is None
    )
    assert (
        await slm_parser.suggest_category_with_slm(
            None,
            merchant="Happy Paws",
            categories=["Pet Care"],
            transport=transport,
        )
        is None
    )
    assert net_calls == 0


def test_reminders_and_future_dates_dropped_and_usd_converted():
    from decimal import Decimal

    # 1. Payment reminder / outstanding balance email is caught as noise before SLM.
    assert slm_parser.is_obvious_promo_or_noise(
        "[GitHub] Reminder: Your outstanding balance is due for payment",
        "Your GitHub balance of $11.14 is due on 7 Jan 2027.",
    )

    # 2. Even if called directly, a future-dated alert is rejected.
    future = slm_parser._validate_slm_payload(
        {
            "is_transaction": True,
            "direction": "debit",
            "amount_rupees": 11.14,
            "currency": "USD",
            "merchant": "GitHub",
            "date": "2027-01-07",
        },
        raw_plain="Balance $11.14 due",
        subject="GitHub",
        sender="support@github.com",
        fallback_date=date(2027, 1, 2),
        usd_inr_rate=Decimal("85.50"),
    )
    assert future is None

    # 3. Real USD debit converts to INR and tags the snippet.
    converted = slm_parser._validate_slm_payload(
        {
            "is_transaction": True,
            "direction": "debit",
            "amount_rupees": 11.14,
            "currency": "USD",
            "merchant": "GitHub",
            "date": "2027-01-02",
        },
        raw_plain="Your card was charged $11.14 by GitHub.",
        subject="GitHub receipt",
        sender="receipts@github.com",
        fallback_date=date(2027, 1, 2),
        usd_inr_rate=Decimal("85.50"),
    )
    assert converted is not None
    assert converted.amount_paise == 95247
    assert converted.raw_snippet.startswith("[Converted from USD $11.14 @ ₹85.50/USD] ")

    # 4. Missing FX rate refuses to store $11.14 as ₹11.14.
    no_fx = slm_parser._validate_slm_payload(
        {
            "is_transaction": True,
            "direction": "debit",
            "amount_rupees": 11.14,
            "merchant": "GitHub",
            "date": "2027-01-02",
        },
        raw_plain="Your card was charged $11.14 by GitHub.",
        subject="GitHub receipt",
        sender="receipts@github.com",
        fallback_date=date(2027, 1, 2),
        usd_inr_rate=None,
    )
    assert no_fx is None


def test_status_writers_use_uploads_dir_and_swallow_permission_error(tmp_path, monkeypatch):
    uploads = tmp_path / "uploads"
    settings = Settings(_env_file=None, uploads_dir=str(uploads))

    slm_parser.write_slm_status_record(settings, last_status="ok", last_latency_ms=123)
    assert (uploads / "slm_ingest_status.json").is_file()
    assert slm_parser.read_slm_status_record(settings)["last_latency_ms"] == 123

    imap_poller.write_ingest_status_record(settings, last_status="ok", last_imported_count=2)
    assert (uploads / "imap_ingest_status.json").is_file()
    assert imap_poller.read_ingest_status_record(settings)["last_imported_count"] == 2

    def deny_mkstemp(*args, **kwargs):
        raise PermissionError("read-only filesystem")

    monkeypatch.setattr("tempfile.mkstemp", deny_mkstemp)
    slm_parser.write_slm_status_record(settings, last_status="ok", last_latency_ms=99)
    imap_poller.write_ingest_status_record(settings, last_status="ok", last_imported_count=3)

