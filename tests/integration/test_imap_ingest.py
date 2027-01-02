"""Unit + integration tests for read-only IMAP poller, Indian bank parser & pending inbox."""

from __future__ import annotations

import email.message
import sqlite3
from datetime import date
from unittest.mock import MagicMock

import pytest
from alembic import command
from alembic.config import Config

from wealthtracker.config import Settings
from wealthtracker.jobs.scheduler import create_scheduler
from wealthtracker.resources import resolve_migrations_dir
from wealthtracker.services import ingest_parser as parser
from wealthtracker.services.imap_poller import _fetch_messages_readonly


def _csrf_headers(client) -> dict[str, str]:
    token = client.cookies.get("wt_csrf", "")
    return {"X-CSRF-Token": token} if token else {}


async def _register(client, email_addr: str = "ingest@example.com") -> None:
    response = await client.post(
        "/api/v1/auth/register",
        json={
            "name": "Ingest Owner",
            "email": email_addr,
            "password": "StrongPassword!123",
        },
    )
    assert response.status_code in (200, 201), response.text


@pytest.mark.parametrize(
    ("subject", "body"),
    [
        ("HDFC OTP Alert", "Your OTP is 482910 for Rs. 500.00 txn at Amazon. Do not share."),
        ("One-Time Password", "Use one-time password 123456 to approve Rs. 1,000.00 debit."),
        ("Verification Code", "Your verification code for ICICI login is 889911."),
        ("Card Security", "Never share your CVV 123 or ATM PIN with anyone."),
        ("MPIN Reset", "Your MPIN has been changed for A/c XX1234."),
        ("Password Reset", "Click here to reset your password for netbanking."),
        ("Login Alert", "New login alert detected for your account on 02-01-2027."),
    ],
)
def test_security_messages_are_hard_dropped(subject: str, body: str):
    assert parser.parse_transaction_message(subject=subject, body=body) is None


@pytest.mark.parametrize(
    ("sender", "subject", "body", "expected_bank", "expected_dir", "expected_paise", "expected_hint"),
    [
        (
            "alerts@hdfcbank.net",
            "HDFC Bank Alert",
            "Rs. 1,250.50 debited from A/c XX1234 to VPA swiggy@icici on 02-01-2027.",
            "HDFC",
            "debit",
            125050,
            "1234",
        ),
        (
            "alert@icicibank.com",
            "ICICI Bank Transaction Alert",
            "INR 2,50,000.00 credited to Acct XX5678 from Acme Payroll on 01-Jan-2027.",
            "ICICI",
            "credit",
            25000000,
            "5678",
        ),
        (
            "alerts@sbi.co.in",
            "SBI Debit Alert",
            "Dear Customer, Rs.450.00 debited by transfer from A/c XXXXX9012 towards Zomato on 02/01/27.",
            "SBI",
            "debit",
            45000,
            "9012",
        ),
        (
            "alerts@axisbank.com",
            "Axis Bank Credit Card Alert",
            "INR 3,499.00 spent on Axis Bank Credit Card ending 4321 at Amazon India on 02-01-2027.",
            "Axis",
            "debit",
            349900,
            "4321",
        ),
        (
            "alerts@kotak.com",
            "Kotak Bank Alert",
            "Sent ₹12,34,567.89 from Kotak Bank A/c XX7890 to Builder Corp on 2027-01-02 via NEFT.",
            "Kotak",
            "debit",
            123456789,
            "7890",
        ),
        (
            "AmericanExpress@aexp.com",
            "Amex Purchase Alert",
            "INR 8,900.25 charged on your Amex card ending 1008 at Apple Store on 02 Jan 2027.",
            "Amex",
            "debit",
            890025,
            "1008",
        ),
        (
            "bank@unknown.example",
            "Transaction alert",
            "Rs. 799 credited to your account ending 6543 from Refund Desk on 02-01-2027.",
            None,
            "credit",
            79900,
            "6543",
        ),
        (
            "alerts@hdfcbank.bank.in",
            "You have done a UPI txn. Check details!",
            "Transaction Details: Rs.3759.56 has been debited from your RuPay Credit Card (ending 4541) on 01-01-2027.",
            "HDFC",
            "debit",
            375956,
            "4541",
        ),
        (
            "no-reply@amazonpay.in",
            "Your payment of ₹ 3004.0 to Airtel Postpaid New was successful",
            "Your payment to Airtel Postpaid New is Approved. Amount: ₹3004.0 Payment date: Friday, 01 January, 2027",
            None,
            "debit",
            300400,
            None,
        ),
    ],
)
def test_indian_bank_regex_parsing(
    sender: str,
    subject: str,
    body: str,
    expected_bank: str | None,
    expected_dir: str,
    expected_paise: int,
    expected_hint: str | None,
):
    parsed = parser.parse_transaction_message(sender=sender, subject=subject, body=body)
    assert parsed is not None
    assert parsed.bank == expected_bank
    assert parsed.direction == expected_dir
    assert parsed.amount_paise == expected_paise
    assert parsed.account_hint == expected_hint
    assert parsed.confidence == ("high" if expected_bank else "medium")


def test_html_only_email_parsing_and_snippet_scrubbing():
    html_body = """
    <html><head><style>.x{color:red}</style><script>alert(1)</script></head>
    <body>
      <p>Dear Customer,</p>
      <p><strong>Rs. 1,499.00</strong> debited from A/c 123456789012 at BigBasket on 02-01-2027.
      Ref 987654321098.</p>
    </body></html>
    """
    parsed = parser.parse_transaction_message(
        sender="alerts@hdfcbank.net",
        subject="HDFC Alert",
        body=html_body,
        is_html=True,
    )
    assert parsed is not None
    assert parsed.bank == "HDFC"
    assert parsed.amount_paise == 149900
    assert parsed.direction == "debit"
    assert parsed.merchant == "BigBasket"
    assert parsed.occurred_on == date(2027, 1, 2)
    assert "123456789012" not in parsed.raw_snippet
    assert "987654321098" not in parsed.raw_snippet
    assert "****9012" in parsed.raw_snippet


def test_imap_fetch_uses_readonly_and_body_peek(monkeypatch, tmp_path):
    msg = email.message.EmailMessage()
    msg["From"] = "alerts@hdfcbank.net"
    msg["Subject"] = "HDFC Bank Alert"
    msg["Date"] = "Fri, 02 Jan 2027 10:00:00 +0530"
    msg.set_content("Rs. 550.00 debited from A/c XX1234 at Blinkit on 02-01-2027.")
    raw = msg.as_bytes()

    mock_conn = MagicMock()
    mock_conn.select.return_value = ("OK", [b"1"])
    mock_conn.response.return_value = ("UIDVALIDITY", [b"123456"])

    def fake_uid(command: str, *args):
        if command == "SEARCH":
            return ("OK", [b"42"])
        if command == "FETCH":
            return ("OK", [(b"42 (BODY.PEEK[] {100})", raw)])
        raise AssertionError(f"Unexpected UID command: {command}")

    mock_conn.uid.side_effect = fake_uid

    mock_cls = MagicMock(return_value=mock_conn)
    monkeypatch.setattr("imaplib.IMAP4_SSL", mock_cls)

    settings = Settings(
        imap_enabled=True,
        imap_host="imap.example.com",
        imap_port=993,
        imap_username="user@example.com",
        imap_password="secret-app-password",
        imap_folder="BankAlerts",
        uploads_dir=str(tmp_path / "uploads"),
    )

    messages = _fetch_messages_readonly(settings)
    assert len(messages) == 1
    assert messages[0].subject == "HDFC Bank Alert"
    mock_cls.assert_called_once_with("imap.example.com", 993, timeout=20)
    mock_conn.login.assert_called_once_with("user@example.com", "secret-app-password")
    mock_conn.select.assert_called_once_with("BankAlerts", readonly=True)
    mock_conn.uid.assert_any_call("FETCH", "42", "(BODY.PEEK[])")
    mock_conn.logout.assert_called_once()


def test_imap_incremental_uid_cursor_and_uidvalidity_reset(monkeypatch, tmp_path):
    from wealthtracker.services.imap_poller import _fetch_messages_readonly_with_cursor

    msg = email.message.EmailMessage()
    msg["From"] = "alerts@hdfcbank.net"
    msg["Subject"] = "HDFC Bank Alert"
    msg["Date"] = "Fri, 02 Jan 2027 12:00:00 +0530"
    msg.set_content("Rs. 250.00 debited from A/c XX1234 at Swiggy on 02-01-2027.")
    raw = msg.as_bytes()

    search_queries: list[str] = []
    mock_conn = MagicMock()
    mock_conn.select.return_value = ("OK", [b"1"])
    mock_conn.response.return_value = ("UIDVALIDITY", [b"999"])

    def fake_uid(command: str, *args):
        if command == "SEARCH":
            search_queries.append(args[1])
            # RFC 3501 quirk: echoes old last_uid=100 alongside new UID=105.
            return ("OK", [b"100 105"])
        if command == "FETCH":
            return ("OK", [(b"105 (BODY.PEEK[] {100})", raw)])
        raise AssertionError(f"Unexpected UID command: {command}")

    mock_conn.uid.side_effect = fake_uid
    monkeypatch.setattr("imaplib.IMAP4_SSL", MagicMock(return_value=mock_conn))

    settings = Settings(
        imap_enabled=True,
        imap_host="imap.gmail.com",
        imap_port=993,
        imap_username="user@gmail.com",
        imap_password="app-password",
        imap_folder="INBOX",
        uploads_dir=str(tmp_path / "uploads"),
    )

    # Matching UIDVALIDITY -> incremental UID search, skips echoed UID 100, advances to 105.
    messages, new_uv, new_uid = _fetch_messages_readonly_with_cursor(
        settings, last_uid=100, uidvalidity="999"
    )
    assert search_queries == ["(UID 101:*)"]
    assert len(messages) == 1
    assert new_uv == "999"
    assert new_uid == 105
    mock_conn.uid.assert_any_call("FETCH", "105", "(BODY.PEEK[])")

    # Changed UIDVALIDITY -> falls back to SINCE backfill.
    search_queries.clear()
    _fetch_messages_readonly_with_cursor(settings, last_uid=105, uidvalidity="111")
    assert search_queries[0].startswith("(SINCE ")
    assert mock_conn.logout.call_count == 2


def test_scheduler_registers_imap_job_only_when_enabled_and_configured(tmp_path):
    disabled = Settings(
        metal_scheduler_enabled=False,
        imap_enabled=False,
        uploads_dir=str(tmp_path / "u1"),
    )
    assert create_scheduler(disabled).get_job("imap_ingest_poll") is None

    enabled = Settings(
        metal_scheduler_enabled=False,
        imap_enabled=True,
        imap_host="imap.example.com",
        imap_username="u@example.com",
        imap_password="pw",
        imap_poll_interval_minutes=15,
        uploads_dir=str(tmp_path / "u2"),
    )
    job = create_scheduler(enabled).get_job("imap_ingest_poll")
    assert job is not None


@pytest.mark.asyncio
async def test_ingest_webhook_dedup_otp_drop_confirm_ignore_and_size_limit(client):
    await _register(client)
    headers = _csrf_headers(client)

    # 1. Status is safe and never leaks credentials.
    status_res = await client.get("/api/v1/ingest/status")
    assert status_res.status_code == 200
    status_data = status_res.json()
    assert status_data["configured"] is False
    assert status_data["pending_count"] == 0
    assert "password" not in status_data
    assert "username" not in status_data

    # 2. Manual poll returns 400 when unconfigured.
    poll_res = await client.post("/api/v1/ingest/poll", headers=headers)
    assert poll_res.status_code == 400

    # 3. OTP webhook message is dropped and creates zero pending rows.
    otp_res = await client.post(
        "/api/v1/ingest/message",
        headers=headers,
        json={
            "source": "sms",
            "sender": "HDFCBK",
            "body": "Your OTP is 654321 for Rs. 1,000.00 transaction. Do not share.",
        },
    )
    assert otp_res.status_code == 200
    assert otp_res.json() == {"status": "dropped", "pending": None}

    # 4. Debit SMS is queued; repeating it returns duplicate.
    debit_payload = {
        "source": "sms",
        "sender": "HDFCBK",
        "body": "Rs. 1,250.00 debited from A/c XX1234 at Swiggy on 02-01-2027.",
    }
    first = await client.post("/api/v1/ingest/message", headers=headers, json=debit_payload)
    assert first.status_code == 200
    assert first.json()["status"] == "queued"
    debit_item = first.json()["pending"]
    assert debit_item["bank"] == "HDFC"
    assert debit_item["amount_paise"] == 125000
    assert debit_item["raw_snippet"] is not None

    dup = await client.post("/api/v1/ingest/message", headers=headers, json=debit_payload)
    assert dup.status_code == 200
    assert dup.json()["status"] == "duplicate"

    # 5. Credit SMS queued.
    credit_res = await client.post(
        "/api/v1/ingest/message",
        headers=headers,
        json={
            "source": "sms",
            "sender": "ICICIB",
            "body": "INR 50,000.00 credited to Acct XX5678 from Consulting Client on 02-01-2027.",
        },
    )
    assert credit_res.status_code == 200
    credit_item = credit_res.json()["pending"]

    # 6. Another debit to ignore.
    ignore_res = await client.post(
        "/api/v1/ingest/message",
        headers=headers,
        json={
            "source": "sms",
            "sender": "AXISBK",
            "body": "INR 299.00 spent on Axis Bank Credit Card ending 4321 at Spotify on 02-01-2027.",
        },
    )
    assert ignore_res.status_code == 200
    ignore_item = ignore_res.json()["pending"]

    # 7. Pending list shows 3 items.
    pending_list = await client.get("/api/v1/ingest/pending?status=pending")
    assert pending_list.status_code == 200
    assert len(pending_list.json()) == 3

    # 8. Confirm debit -> creates Expense(source="import") and clears raw_snippet.
    conf_debit = await client.post(
        f"/api/v1/ingest/pending/{debit_item['id']}/confirm",
        headers=headers,
        json={"merchant": "Swiggy Dinner"},
    )
    assert conf_debit.status_code == 200, conf_debit.text
    conf_debit_data = conf_debit.json()
    assert conf_debit_data["expense_id"] is not None
    assert conf_debit_data["pending"]["status"] == "confirmed"
    assert conf_debit_data["pending"]["raw_snippet"] is None
    assert conf_debit_data["pending"]["linked_expense_id"] == conf_debit_data["expense_id"]

    # Confirming debit created an Expense row with source="import".
    exp_res = await client.get(f"/api/v1/expenses/{conf_debit_data['expense_id']}")
    assert exp_res.status_code == 200
    assert exp_res.json()["source"] == "import"
    assert exp_res.json()["label"] == "Swiggy Dinner"
    assert exp_res.json()["amount_paise"] == 125000

    # 9. Confirm credit -> creates IncomeEntry and clears raw_snippet.
    conf_credit = await client.post(
        f"/api/v1/ingest/pending/{credit_item['id']}/confirm",
        headers=headers,
        json={"income_category": "freelance"},
    )
    assert conf_credit.status_code == 200, conf_credit.text
    conf_credit_data = conf_credit.json()
    assert conf_credit_data["income_entry_id"] is not None
    assert conf_credit_data["pending"]["status"] == "confirmed"
    assert conf_credit_data["pending"]["raw_snippet"] is None

    # 10. Ignore clears raw_snippet.
    ign = await client.post(
        f"/api/v1/ingest/pending/{ignore_item['id']}/ignore",
        headers=headers,
    )
    assert ign.status_code == 200
    assert ign.json()["status"] == "ignored"
    assert ign.json()["raw_snippet"] is None

    # 11. 16 KB body size limit returns 413.
    oversized = '{"source":"sms","body":"' + ("x" * (17 * 1024)) + '"}'
    big_res = await client.post(
        "/api/v1/ingest/message",
        headers={**headers, "Content-Type": "application/json"},
        content=oversized,
    )
    assert big_res.status_code == 413


def test_pending_transactions_migration_upgrade_downgrade(tmp_path, monkeypatch):
    db_path = tmp_path / "pending_mig.db"
    monkeypatch.setenv("WT_DATABASE_URL", f"sqlite+aiosqlite:///{db_path}")
    config = Config()
    config.set_main_option("script_location", str(resolve_migrations_dir()))

    command.upgrade(config, "a3b7c9d1e5f2")
    with sqlite3.connect(db_path) as conn:
        rev = conn.execute("SELECT version_num FROM alembic_version").fetchone()
        assert rev == ("a3b7c9d1e5f2",)
        tables = {
            r[0]
            for r in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")
        }
        assert "pending_transactions" in tables

    command.downgrade(config, "f9a4b6c8d2e1")
    with sqlite3.connect(db_path) as conn:
        rev = conn.execute("SELECT version_num FROM alembic_version").fetchone()
        assert rev == ("f9a4b6c8d2e1",)
        tables = {
            r[0]
            for r in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")
        }
        assert "pending_transactions" not in tables


def test_imap_configs_migration_upgrade_downgrade(tmp_path, monkeypatch):
    db_path = tmp_path / "imap_cfg_mig.db"
    monkeypatch.setenv("WT_DATABASE_URL", f"sqlite+aiosqlite:///{db_path}")
    config = Config()
    config.set_main_option("script_location", str(resolve_migrations_dir()))

    command.upgrade(config, "b4c8d2e6f1a3")
    with sqlite3.connect(db_path) as conn:
        rev = conn.execute("SELECT version_num FROM alembic_version").fetchone()
        assert rev == ("b4c8d2e6f1a3",)
        tables = {
            r[0]
            for r in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")
        }
        assert "imap_configs" in tables

    command.downgrade(config, "a3b7c9d1e5f2")
    with sqlite3.connect(db_path) as conn:
        rev = conn.execute("SELECT version_num FROM alembic_version").fetchone()
        assert rev == ("a3b7c9d1e5f2",)
        tables = {
            r[0]
            for r in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")
        }
        assert "imap_configs" not in tables


@pytest.mark.asyncio
async def test_imap_config_crud_encryption_env_fallback_and_test_endpoint(
    client, session, monkeypatch
):
    from sqlalchemy import select

    from wealthtracker.models import ImapConfig

    await _register(client, email_addr="imapcfg@example.com")
    headers = _csrf_headers(client)

    # Initially unconfigured (source = "none").
    cfg0 = await client.get("/api/v1/ingest/config")
    assert cfg0.status_code == 200
    assert cfg0.json()["source"] == "none"
    assert cfg0.json()["has_password"] is False

    # Set .env fallback values.
    monkeypatch.setenv("WT_IMAP_ENABLED", "true")
    monkeypatch.setenv("WT_IMAP_HOST", "imap.env.example")
    monkeypatch.setenv("WT_IMAP_USERNAME", "envuser@example.com")
    monkeypatch.setenv("WT_IMAP_PASSWORD", "env-secret-pw")
    monkeypatch.setenv("WT_IMAP_FOLDER", "EnvAlerts")

    env_cfg = await client.get("/api/v1/ingest/config")
    assert env_cfg.status_code == 200
    assert env_cfg.json()["source"] == "env"
    assert env_cfg.json()["host"] == "imap.env.example"
    assert env_cfg.json()["has_password"] is True
    assert "password" not in env_cfg.json()
    assert "env-secret-pw" not in env_cfg.text

    # Save UI config -> overrides .env fallback, encrypts password at rest.
    save_res = await client.put(
        "/api/v1/ingest/config",
        headers=headers,
        json={
            "enabled": True,
            "host": "imap.gmail.com",
            "port": 993,
            "username": "uiuser@gmail.com",
            "password": "super-secret-app-password",
            "folder": "BankAlerts",
            "poll_interval_minutes": 10,
            "lookback_days": 5,
            "sender_allowlist": "hdfcbank.net",
        },
    )
    assert save_res.status_code == 200, save_res.text
    saved_data = save_res.json()
    assert saved_data["source"] == "ui"
    assert saved_data["host"] == "imap.gmail.com"
    assert saved_data["has_password"] is True
    assert "password" not in saved_data
    assert "super-secret-app-password" not in save_res.text

    # Verify password is Fernet-encrypted at rest (never stored in plaintext).
    row = await session.scalar(select(ImapConfig))
    assert row is not None
    assert row.password_enc is not None
    assert "super-secret-app-password" not in row.password_enc

    # Update with blank password -> preserves existing encrypted password.
    upd_res = await client.put(
        "/api/v1/ingest/config",
        headers=headers,
        json={
            "enabled": False,
            "host": "imap.gmail.com",
            "port": 993,
            "username": "uiuser@gmail.com",
            "password": "",
            "folder": "INBOX",
            "poll_interval_minutes": 20,
            "lookback_days": 7,
        },
    )
    assert upd_res.status_code == 200
    assert upd_res.json()["has_password"] is True
    assert upd_res.json()["folder"] == "INBOX"
    assert upd_res.json()["enabled"] is False
    await session.refresh(row)
    assert row.password_enc is not None
    assert "super-secret-app-password" not in row.password_enc

    # Status reflects UI override.
    status_res = await client.get("/api/v1/ingest/status")
    assert status_res.status_code == 200
    assert status_res.json()["source"] == "ui"
    assert status_res.json()["configured"] is True
    assert status_res.json()["folder"] == "INBOX"

    # Test connection uses readonly=True and never leaks secrets.
    mock_conn = MagicMock()
    mock_conn.select.return_value = ("OK", [b"42"])
    mock_cls = MagicMock(return_value=mock_conn)
    monkeypatch.setattr("imaplib.IMAP4_SSL", mock_cls)

    test_res = await client.post("/api/v1/ingest/config/test", headers=headers, json={})
    assert test_res.status_code == 200
    assert test_res.json() == {"ok": True, "message_count": 42, "folder": "INBOX", "error": None}
    mock_conn.select.assert_called_once_with("INBOX", readonly=True)
    mock_conn.login.assert_called_once_with("uiuser@gmail.com", "super-secret-app-password")
    mock_conn.logout.assert_called_once()

    # Delete UI config -> falls back to .env!
    del_res = await client.delete("/api/v1/ingest/config", headers=headers)
    assert del_res.status_code == 200
    assert del_res.json()["source"] == "env"
    assert del_res.json()["host"] == "imap.env.example"
    assert del_res.json()["folder"] == "EnvAlerts"


def test_promo_coupon_and_marketing_emails_are_dropped():
    assert (
        parser.parse_transaction_message(
            sender="offers@shop.example",
            subject="Exclusive Offer!",
            body="Use coupon code SAVE50 for flat ₹300 off on your next order. Shop now! T&C apply.",
        )
        is None
    )
    assert (
        parser.parse_transaction_message(
            sender="marketing@hdfcbank.net",
            subject="Reward points at every step",
            body=(
                "Congratulations! Earn reward points at every step with HDFC card starting at Rs. 375. "
                "Upgrade now. Limited time offer valid till Sunday. Unsubscribe."
            ),
        )
        is None
    )


def test_disclaimer_and_footer_phrases_never_become_merchant():
    p1 = parser.parse_transaction_message(
        sender="alerts@hdfcbank.net",
        subject="HDFC Bank Debit Alert",
        body=(
            "Rs. 300.00 has been debited from A/c XX4541 on 02-01-2027. "
            "This email was sent from an email address that can't receive emails. Do not reply."
        ),
    )
    assert p1 is not None
    assert "email address" not in p1.merchant.lower()
    assert "receive emails" not in p1.merchant.lower()

    p2 = parser.parse_transaction_message(
        sender="alerts@icicibank.com",
        subject="ICICI Bank Alert",
        body=(
            "Rs. 249.00 has been debited from A/c XX9988 on 02-01-2027. "
            "Prices are valid from the time this email was sent."
        ),
    )
    assert p2 is not None
    assert "the time" not in p2.merchant.lower()
    assert "email was sent" not in p2.merchant.lower()


def test_refund_with_purchase_and_disclaimer_is_credit():
    parsed = parser.parse_transaction_message(
        sender="alerts@icicibank.com",
        subject="Refund Update",
        body=(
            "INR 1,299.00 has been credited to your account XX5678 as refund processed "
            "for your purchase on 01-01-2027. If not done by you, call customer care."
        ),
    )
    assert parsed is not None
    assert parsed.direction == "credit"
    assert parsed.amount_paise == 129900
    assert parsed.account_hint == "5678"


@pytest.mark.asyncio
async def test_ignore_all_and_confirm_with_direction_override(client):
    await _register(client, email_addr="override@example.com")
    headers = _csrf_headers(client)

    # Queue a debit item, then flip its direction to credit on confirm.
    res1 = await client.post(
        "/api/v1/ingest/message",
        headers=headers,
        json={
            "source": "sms",
            "sender": "HDFCBK",
            "body": "Rs. 750.00 debited from A/c XX1234 at Refund Desk on 02-01-2027.",
        },
    )
    assert res1.status_code == 200
    item1 = res1.json()["pending"]
    assert item1["direction"] == "debit"

    conf = await client.post(
        f"/api/v1/ingest/pending/{item1['id']}/confirm",
        headers=headers,
        json={"direction": "credit", "income_category": "other"},
    )
    assert conf.status_code == 200, conf.text
    conf_data = conf.json()
    assert conf_data["income_entry_id"] is not None
    assert conf_data["expense_id"] is None
    assert conf_data["pending"]["direction"] == "credit"
    assert conf_data["pending"]["raw_snippet"] is None

    # Queue two more pending items and clear them with ignore-all.
    for merchant, amount in (("NoiseOne", "100.00"), ("NoiseTwo", "200.00")):
        q = await client.post(
            "/api/v1/ingest/message",
            headers=headers,
            json={
                "source": "sms",
                "sender": "AXISBK",
                "body": f"INR {amount} spent on Axis Bank Credit Card ending 4321 at {merchant} on 02-01-2027.",
            },
        )
        assert q.status_code == 200
        assert q.json()["status"] == "queued"

    ign_all = await client.post("/api/v1/ingest/pending/ignore-all", headers=headers)
    assert ign_all.status_code == 200
    assert ign_all.json() == {"ignored_count": 2}

    pending_after = await client.get("/api/v1/ingest/pending?status=pending")
    assert pending_after.status_code == 200
    assert pending_after.json() == []

    ignored_after = await client.get("/api/v1/ingest/pending?status=ignored")
    assert ignored_after.status_code == 200
    assert len(ignored_after.json()) == 2
    assert all(row["raw_snippet"] is None for row in ignored_after.json())


def test_clean_merchant_labels_for_amazon_pay_and_hdfc_generic_subjects():
    amazon = parser.parse_transaction_message(
        sender="no-reply@amazonpay.in",
        subject="Your payment of ₹ 3004.0 to Airtel Postpaid New was successful",
        body="Your payment to Airtel Postpaid New is Approved. Amount: ₹3004.0",
    )
    assert amazon is not None
    assert amazon.merchant == "Airtel Postpaid New"
    assert amazon.amount_paise == 300400

    hdfc_upi = parser.parse_transaction_message(
        sender="alerts@hdfcbank.bank.in",
        subject="❗ You have done a UPI txn. Check details!",
        body="Transaction Details: Rs.3759.56 has been debited from your RuPay Credit Card (ending 4541).",
    )
    assert hdfc_upi is not None
    assert hdfc_upi.merchant == "HDFC debit"
    assert hdfc_upi.amount_paise == 375956

    hdfc_update = parser.parse_transaction_message(
        sender="alerts@hdfcbank.bank.in",
        subject="View: Account update for your HDFC Bank A/c",
        body="Rs. 3,000.00 credited to your HDFC Bank A/c XX1234 on 01-01-2027.",
    )
    assert hdfc_update is not None
    assert hdfc_update.direction == "credit"
    assert hdfc_update.merchant == "HDFC credit"


@pytest.mark.asyncio
async def test_imap_poll_skips_credit_emails(session):
    from wealthtracker.models import Household
    from wealthtracker.services.imap_poller import ingest_message_text

    household = Household(name="Expense Only HH")
    session.add(household)
    await session.flush()

    row, created, dropped = await ingest_message_text(
        session,
        household.id,
        source="email",
        sender="alerts@hdfcbank.bank.in",
        subject="View: Account update for your HDFC Bank A/c",
        body="Rs. 3,000.00 credited to your HDFC Bank A/c XX1234 on 01-01-2027.",
        debits_only=True,
        commit=False,
    )
    assert row is None
    assert created is False
    assert dropped is True

    debit_row, debit_created, debit_dropped = await ingest_message_text(
        session,
        household.id,
        source="email",
        sender="alerts@hdfcbank.bank.in",
        subject="❗ You have done a UPI txn. Check details!",
        body="Rs.3759.56 has been debited from your RuPay Credit Card (ending 4541) on 01-01-2027.",
        debits_only=True,
        commit=False,
    )
    assert debit_row is not None
    assert debit_created is True
    assert debit_dropped is False
    assert debit_row.amount_paise == 375956
    assert debit_row.merchant == "HDFC debit"


@pytest.mark.parametrize(
    ("sender", "subject", "body"),
    [
        (
            "hsbc@hsbc.bank.in",
            "Confirmation: Credit card payment posted",
            "We're pleased to confirm that your payment of Rs. 1,10,740.78 "
            "has been posted to your credit card ending 1443.",
        ),
        (
            "protect@cred.club",
            "your credit card bill payment was successful",
            "Your credit card payment was successful in 4.8 seconds. "
            "HDFC Bank 4541 amount paid ₹2,788.00 credited to card Dec 31, 2026.",
        ),
        (
            "alerts@cred.club",
            "CRED payment received",
            "Payment of Rs. 25,000.00 paid towards HDFC Credit Card ending 1234 via CRED on 02-01-2027.",
        ),
        (
            "alerts@hdfcbank.bank.in",
            "You have done a UPI txn. Check details!",
            "Rs.1611.00 is debited from your account ending 6672 "
            "towards VPA cred.club@axisb (CRED Club) on 30-12-26.",
        ),
        (
            "alerts@hdfcbank.bank.in",
            "You have done a UPI txn. Check details!",
            "Rs.571.00 is debited from your account ending 6672 "
            "towards VPA *****club@axisb (CRED Club) on 30-12-26.",
        ),
    ],
)
def test_credit_card_bill_payments_are_dropped(sender: str, subject: str, body: str):
    assert parser.is_credit_card_bill_payment(subject, body) is True
    assert parser.parse_transaction_message(sender=sender, subject=subject, body=body) is None


def test_pending_matcher_fuzzy_rules_and_limits():
    from wealthtracker.services import pending_matcher as pm

    base_date = date(2027, 1, 2)
    # Round up to nearest ₹10: 478 -> 480, 1131 -> 1140, 2788 != 3004.
    assert pm.round_up_10_paise(47800) == 48000
    assert pm.round_up_10_paise(113100) == 114000
    assert pm.amounts_match(47800, 48000) is True
    assert pm.amounts_match(47800, 48100) is False
    assert pm.amounts_match(113100, 114000) is True
    assert pm.amounts_match(113100, 114100) is False
    assert pm.amounts_match(278800, 300400) is False

    matches = pm.match_pending_item(
        pending_id=42,
        direction="debit",
        amount_paise=47800,
        occurred_on=base_date,
        expenses=[
            pm.CandidateExpense(
                id=1, label="Coffee Rounded", amount_paise=48000, on=date(2027, 1, 1)
            ),
            pm.CandidateExpense(
                id=2, label="Too High", amount_paise=48100, on=date(2027, 1, 4)
            ),
            pm.CandidateExpense(
                id=3,
                label="Self Confirmed",
                amount_paise=47800,
                on=base_date,
                external_ref="pending:42:abcdef",
            ),
            pm.CandidateExpense(
                id=4, label="Too Far Date", amount_paise=47800, on=date(2027, 1, 10)
            ),
        ],
        loan_payments=[
            pm.CandidateLoanPayment(
                id=10, label="Home Loan EMI", amount_paise=48000, on=date(2027, 1, 6)
            ),
        ],
        recurring_expenses=[
            pm.CandidateRecurringExpense(
                id=20,
                label="Broadband Bill",
                amount_paise=48000,
                day_of_month=5,
                next_due_date=date(2027, 1, 5),
                active=True,
            ),
            pm.CandidateRecurringExpense(
                id=21,
                label="Inactive Bill",
                amount_paise=47800,
                day_of_month=2,
                next_due_date=base_date,
                active=False,
            ),
            pm.CandidateRecurringExpense(
                id=22,
                label="DOM Match",
                amount_paise=47800,
                day_of_month=3,
                next_due_date=date(2027, 2, 3),
                active=True,
            ),
        ],
    )
    # Capped at 3, sorted by smallest abs(delta_paise).
    assert len(matches) == 3
    assert [(m.kind, m.label, m.delta_paise) for m in matches] == [
        ("recurring_expense", "DOM Match", 0),
        ("expense", "Coffee Rounded", 200),
        ("recurring_expense", "Broadband Bill", 200),
    ]

    # Credit pending items are never matched against outflows.
    assert (
        pm.match_pending_item(
            pending_id=43,
            direction="credit",
            amount_paise=133000,
            occurred_on=base_date,
            expenses=[
                pm.CandidateExpense(id=1, label="Exact", amount_paise=133000, on=base_date)
            ],
            loan_payments=[],
            recurring_expenses=[],
        )
        == []
    )


@pytest.mark.asyncio
async def test_pending_inbox_fuzzy_duplicate_matches_integration(client, session):
    from sqlalchemy import select

    from wealthtracker.models import Expense, Loan, LoanPayment, RecurringExpense, User

    await _register(client, email_addr="dupmatch@example.com")
    headers = _csrf_headers(client)

    user = await session.scalar(select(User).where(User.email == "dupmatch@example.com"))
    assert user is not None
    hh_id = user.household_id

    # Seed existing expenses, loan payment, and recurring bill around ₹1,330 on 2027-01-02.
    session.add_all(
        [
            Expense(
                household_id=hh_id,
                on=date(2027, 1, 1),
                label="Logged Expense Exact",
                amount_paise=113100,
                payment_method="upi",
            ),
            Expense(
                household_id=hh_id,
                on=date(2027, 1, 4),
                label="Logged Expense Rounded",
                amount_paise=114000,
                payment_method="upi",
            ),
            Expense(
                household_id=hh_id,
                on=date(2027, 1, 2),
                label="Unrelated Big Expense",
                amount_paise=130000,
                payment_method="upi",
            ),
        ]
    )
    loan = Loan(
        household_id=hh_id,
        type="personal",
        name="Home Loan EMI",
        principal_paise=10000000,
        emi_paise=113500,
        status="active",
    )
    session.add(loan)
    await session.flush()
    session.add(
        LoanPayment(
            loan_id=loan.id,
            on=date(2027, 1, 6),  # +4 days (within ±5 day loan window)
            amount_paise=113500,
            principal_paise=100000,
            interest_paise=13500,
        )
    )
    session.add(
        RecurringExpense(
            household_id=hh_id,
            label="Internet Bill",
            amount_paise=114000,
            day_of_month=5,
            next_due_date=date(2027, 1, 5),  # +3 days (within ±5 day recurring window)
            cadence="monthly",
            active=True,
        )
    )
    await session.commit()

    # Ingest a ₹1,131 debit email (matches ₹1,131..₹1,140, NOT ₹1,300).
    q1 = await client.post(
        "/api/v1/ingest/message",
        headers=headers,
        json={
            "source": "email",
            "sender": "alerts@hdfcbank.net",
            "subject": "HDFC Bank Alert",
            "body": "Rs. 1,131.00 debited from A/c XX1234 at Electricity Co on 02-01-2027.",
        },
    )
    assert q1.status_code == 200
    assert q1.json()["status"] == "queued"

    q2 = await client.post(
        "/api/v1/ingest/message",
        headers=headers,
        json={
            "source": "email",
            "sender": "alerts@hdfcbank.net",
            "subject": "HDFC Bank Alert",
            "body": "Rs. 2,500.00 debited from A/c XX1234 at Far Merchant on 02-01-2027.",
        },
    )
    assert q2.status_code == 200
    assert q2.json()["status"] == "queued"

    res = await client.get("/api/v1/ingest/pending?status=pending")
    assert res.status_code == 200
    items = {item["merchant"]: item for item in res.json()}

    matched_item = items["Electricity Co"]
    matches = matched_item["possible_matches"]
    assert len(matches) == 3  # capped at 3
    labels = {m["label"] for m in matches}
    assert "Unrelated Big Expense" not in labels
    assert any(m["kind"] == "expense" and m["amount_paise"] == 113100 for m in matches)
    assert any(
        m["kind"] == "loan_payment"
        and m["label"] == "Home Loan EMI"
        and m["amount_paise"] == 113500
        for m in matches
    )

    # Confirm the loan payment and recurring bill match directly when expenses are absent.
    from sqlalchemy import delete

    await session.execute(delete(Expense).where(Expense.household_id == hh_id))
    await session.commit()

    res2 = await client.get("/api/v1/ingest/pending?status=pending")
    assert res2.status_code == 200
    items2 = {item["merchant"]: item for item in res2.json()}
    loan_and_rec = items2["Electricity Co"]["possible_matches"]
    assert {m["kind"] for m in loan_and_rec} == {"loan_payment", "recurring_expense"}
    assert any(
        m["kind"] == "loan_payment"
        and m["label"] == "Home Loan EMI"
        and m["delta_paise"] == 400
        for m in loan_and_rec
    )
    assert any(
        m["kind"] == "recurring_expense"
        and m["label"] == "Internet Bill"
        and m["delta_paise"] == 900
        for m in loan_and_rec
    )

    # Non-matching ₹2,500 debit has zero possible matches against ₹1,300/₹1,350 records.
    assert items2["Far Merchant"]["possible_matches"] == []


@pytest.mark.asyncio
async def test_default_keyword_category_suggestion_broad_hints(session):
    from wealthtracker.models import ExpenseCategory, Household
    from wealthtracker.services.imap_poller import _suggest_category_id

    hh = Household(name="Category Hint HH")
    session.add(hh)
    await session.flush()

    bills = ExpenseCategory(household_id=hh.id, name="Bills & Utilities", bucket="needs")
    food = ExpenseCategory(household_id=hh.id, name="Food", bucket="wants")
    health = ExpenseCategory(household_id=hh.id, name="Health", bucket="needs")
    session.add_all([bills, food, health])
    await session.flush()

    assert (
        await _suggest_category_id(session, hh.id, "Airtel Postpaid New", "debit")
        == bills.id
    )
    assert await _suggest_category_id(session, hh.id, "Swiggy", "debit") == food.id
    assert (
        await _suggest_category_id(session, hh.id, "Apollo Pharmacy", "debit")
        == health.id
    )
    assert await _suggest_category_id(session, hh.id, "Swiggy", "credit") is None

