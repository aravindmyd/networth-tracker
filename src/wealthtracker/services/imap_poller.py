"""Read-only IMAP email poller and pending transaction ingest service.

Uses Python stdlib ``imaplib`` and ``email`` only. Always selects the mailbox with
``readonly=True`` and fetches messages with ``BODY.PEEK[]`` so emails are never marked
read, altered, or deleted. Credentials are never logged or returned in API responses.
"""

from __future__ import annotations

import asyncio
import contextlib
import email
import imaplib
import json
import logging
import os
import tempfile
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from email.header import decode_header, make_header
from email.utils import parseaddr, parsedate_to_datetime
from pathlib import Path
from typing import Any, Literal

import httpx
from cryptography.fernet import InvalidToken
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from wealthtracker.auth.secrets import decrypt_imap_password
from wealthtracker.config import Settings
from wealthtracker.models import ExpenseCategory, Household, ImapConfig, PendingTransaction
from wealthtracker.schemas import (
    ImapConfigOut,
    ImapConfigSource,
    ImapTestOut,
    IngestPollOut,
    IngestStatusOut,
)
from wealthtracker.services.errors import DomainError
from wealthtracker.services.ingest_parser import (
    html_to_text,
    is_credit_card_bill_payment,
    is_security_message,
    parse_transaction_message,
)
from wealthtracker.services.slm_parser import (
    ResolvedSlmConfig,
    is_obvious_promo_or_noise,
    parse_with_slm,
    resolve_slm_settings,
    suggest_category_with_slm,
)

logger = logging.getLogger(__name__)

_STATUS_FILENAME = "imap_ingest_status.json"
_IMAP_TIMEOUT_SECONDS = 20
_MAX_FETCH_MESSAGES = 500
_MAX_ERROR_LENGTH = 200


class ImapIngestError(DomainError):
    """Raised when an IMAP poll fails or is not configured."""

    status_code = 400

    def __init__(self, message: str, *, status_code: int = 400) -> None:
        super().__init__(message)
        self.status_code = status_code


@dataclass(frozen=True)
class RawEmailMessage:
    sender: str | None
    subject: str | None
    body: str
    is_html: bool
    received_on: date | None


@dataclass(frozen=True)
class ResolvedImapConfig:
    source: ImapConfigSource
    enabled: bool
    host: str | None
    port: int
    username: str | None
    password: str | None
    folder: str
    poll_interval_minutes: int
    lookback_days: int
    sender_allowlist: str | None
    updated_at: datetime | None = None

    @property
    def configured(self) -> bool:
        return bool(self.host and self.username and self.password)

    @property
    def sender_allowlist_entries(self) -> tuple[str, ...]:
        if not self.sender_allowlist:
            return ()
        return tuple(
            entry.strip().lower()
            for entry in self.sender_allowlist.split(",")
            if entry.strip()
        )

    def to_public_out(self) -> ImapConfigOut:
        return ImapConfigOut(
            source=self.source,
            enabled=self.enabled,
            host=self.host,
            port=self.port,
            username=self.username,
            has_password=bool(self.password),
            folder=self.folder,
            poll_interval_minutes=self.poll_interval_minutes,
            lookback_days=self.lookback_days,
            sender_allowlist=self.sender_allowlist,
            updated_at=self.updated_at,
        )


def _config_from_settings(settings: Settings) -> ResolvedImapConfig:
    pw = settings.imap_password.get_secret_value() if settings.imap_password else None
    source: ImapConfigSource = "env" if settings.imap_configured else "none"
    return ResolvedImapConfig(
        source=source,
        enabled=settings.imap_enabled,
        host=settings.imap_host,
        port=settings.imap_port,
        username=settings.imap_username,
        password=pw or None,
        folder=settings.imap_folder,
        poll_interval_minutes=settings.imap_poll_interval_minutes,
        lookback_days=settings.imap_lookback_days,
        sender_allowlist=settings.imap_sender_allowlist,
        updated_at=None,
    )


async def resolve_imap_settings(
    session: AsyncSession,
    household_id: int,
    settings: Settings,
) -> ResolvedImapConfig:
    """Resolve effective IMAP settings: UI DB config first, then .env fallback."""
    row = await session.scalar(
        select(ImapConfig).where(ImapConfig.household_id == household_id)
    )
    if row is not None and row.host and row.username and row.password_enc:
        decrypted: str | None = None
        try:
            decrypted = decrypt_imap_password(row.password_enc, settings.secret_key)
        except (InvalidToken, ValueError):
            logger.warning("Saved IMAP password could not be decrypted for household %s", household_id)
            decrypted = None
        return ResolvedImapConfig(
            source="ui",
            enabled=bool(row.enabled),
            host=row.host,
            port=row.port,
            username=row.username,
            password=decrypted,
            folder=row.folder or "INBOX",
            poll_interval_minutes=row.poll_interval_minutes,
            lookback_days=row.lookback_days,
            sender_allowlist=row.sender_allowlist,
            updated_at=row.updated_at,
        )
    return _config_from_settings(settings)


def _status_file_path(settings: Settings) -> Path:
    uploads_path = Path(settings.uploads_dir).expanduser()
    return uploads_path / _STATUS_FILENAME


def _sanitize_error(
    exc: BaseException,
    config: ResolvedImapConfig | Settings,
) -> str:
    """Return a short safe error string with no credentials."""
    name = type(exc).__name__
    msg = str(exc) or name
    secrets: list[str] = []
    if isinstance(config, ResolvedImapConfig):
        if config.username:
            secrets.append(config.username)
        if config.password:
            secrets.append(config.password)
    else:
        if config.imap_username:
            secrets.append(config.imap_username)
        if config.imap_password is not None:
            pw = config.imap_password.get_secret_value()
            if pw:
                secrets.append(pw)
    for secret in secrets:
        if secret and secret in msg:
            msg = msg.replace(secret, "[redacted]")
    compact = " ".join(msg.split())
    if len(compact) > _MAX_ERROR_LENGTH:
        compact = compact[: _MAX_ERROR_LENGTH - 3].rstrip() + "..."
    return f"{name}: {compact}" if compact and compact != name else name


def read_ingest_status_record(settings: Settings) -> dict[str, Any]:
    path = _status_file_path(settings)
    if not path.is_file():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, json.JSONDecodeError):
        return {}


def write_ingest_status_record(
    settings: Settings,
    *,
    last_status: Literal["ok", "error", "never"] | None = None,
    last_error: str | None = None,
    last_imported_count: int | None = None,
    last_poll_at: datetime | None = None,
    sync_in_progress: bool = False,
    sync_stage: Literal["idle", "connecting", "parsing", "done", "error"] = "idle",
    sync_total: int = 0,
    sync_processed: int = 0,
    sync_imported: int = 0,
    sync_duplicates: int = 0,
    sync_dropped: int = 0,
    sync_detail: str | None = None,
    cursor_scope: str | None = None,
    uidvalidity: str | None = None,
    last_uid: int | None = None,
) -> None:
    path = _status_file_path(settings)
    prev = read_ingest_status_record(settings)
    payload = {
        "last_poll_at": (
            last_poll_at.isoformat()
            if last_poll_at is not None
            else prev.get("last_poll_at")
        ),
        "last_status": last_status if last_status is not None else prev.get("last_status", "never"),
        "last_error": last_error if last_status is not None else prev.get("last_error"),
        "last_imported_count": (
            int(last_imported_count)
            if last_imported_count is not None
            else int(prev.get("last_imported_count") or 0)
        ),
        "sync_in_progress": bool(sync_in_progress),
        "sync_stage": sync_stage,
        "sync_total": int(sync_total),
        "sync_processed": int(sync_processed),
        "sync_imported": int(sync_imported),
        "sync_duplicates": int(sync_duplicates),
        "sync_dropped": int(sync_dropped),
        "sync_detail": sync_detail,
        "cursor_scope": cursor_scope if cursor_scope is not None else prev.get("cursor_scope"),
        "uidvalidity": uidvalidity if uidvalidity is not None else prev.get("uidvalidity"),
        "last_uid": int(last_uid) if last_uid is not None else prev.get("last_uid"),
    }
    tmp_name: str | None = None
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp_name = tempfile.mkstemp(dir=str(path.parent), prefix=".imap_status_")
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(payload, fh)
        os.replace(tmp_name, path)
    except OSError as exc:
        logger.warning("Could not persist IMAP status file (%s)", type(exc).__name__)
        if tmp_name is not None:
            with contextlib.suppress(OSError):
                os.unlink(tmp_name)


def get_ingest_status(
    settings: Settings,
    *,
    pending_count: int,
    resolved: ResolvedImapConfig | None = None,
) -> IngestStatusOut:
    cfg = resolved if resolved is not None else _config_from_settings(settings)
    record = read_ingest_status_record(settings)
    raw_last_poll = record.get("last_poll_at")
    last_poll_at: datetime | None = None
    if isinstance(raw_last_poll, str) and raw_last_poll:
        with contextlib.suppress(ValueError):
            last_poll_at = datetime.fromisoformat(raw_last_poll)
    raw_status = record.get("last_status")
    last_status: Literal["ok", "error", "never"] = (
        raw_status if raw_status in {"ok", "error", "never"} else "never"
    )
    last_error = record.get("last_error") if isinstance(record.get("last_error"), str) else None
    last_imported = record.get("last_imported_count")
    last_imported_count = int(last_imported) if isinstance(last_imported, int) else 0
    raw_stage = record.get("sync_stage")
    sync_stage: Literal["idle", "connecting", "parsing", "done", "error"] = (
        raw_stage if raw_stage in {"idle", "connecting", "parsing", "done", "error"} else "idle"
    )
    return IngestStatusOut(
        configured=cfg.configured,
        enabled=cfg.enabled,
        source=cfg.source,
        folder=cfg.folder,
        poll_interval_minutes=cfg.poll_interval_minutes,
        last_poll_at=last_poll_at,
        last_status=last_status,
        last_error=last_error,
        last_imported_count=last_imported_count,
        pending_count=pending_count,
        sync_in_progress=bool(record.get("sync_in_progress", False)),
        sync_stage=sync_stage,
        sync_total=int(record.get("sync_total") or 0),
        sync_processed=int(record.get("sync_processed") or 0),
        sync_imported=int(record.get("sync_imported") or 0),
        sync_duplicates=int(record.get("sync_duplicates") or 0),
        sync_dropped=int(record.get("sync_dropped") or 0),
        sync_detail=(
            record.get("sync_detail") if isinstance(record.get("sync_detail"), str) else None
        ),
    )


def _decode_mime_header(value: str | None) -> str | None:
    if not value:
        return None
    try:
        decoded = str(make_header(decode_header(value))).strip()
        return decoded[:240] if decoded else None
    except Exception:  # noqa: BLE001
        return value.strip()[:240] or None


def _sender_allowed(sender: str | None, allowlist: tuple[str, ...]) -> bool:
    if not allowlist:
        return True
    if not sender:
        return False
    _, addr = parseaddr(sender)
    candidate = (addr or sender).strip().lower()
    for entry in allowlist:
        if entry.startswith("@"):
            if candidate.endswith(entry):
                return True
        elif "@" in entry:
            if candidate == entry:
                return True
        else:
            if candidate.endswith(f"@{entry}") or candidate.endswith(f".{entry}"):
                return True
    return False


def _extract_email_body(msg: email.message.Message) -> tuple[str, bool]:
    plain_parts: list[str] = []
    html_parts: list[str] = []
    if msg.is_multipart():
        for part in msg.walk():
            disposition = str(part.get("Content-Disposition") or "").lower()
            if "attachment" in disposition:
                continue
            ctype = part.get_content_type().lower()
            payload = part.get_payload(decode=True)
            if not isinstance(payload, bytes):
                continue
            charset = part.get_content_charset() or "utf-8"
            try:
                text = payload.decode(charset, errors="replace")
            except LookupError:
                text = payload.decode("utf-8", errors="replace")
            if ctype == "text/plain":
                plain_parts.append(text)
            elif ctype == "text/html":
                html_parts.append(text)
    else:
        payload = msg.get_payload(decode=True)
        if isinstance(payload, bytes):
            charset = msg.get_content_charset() or "utf-8"
            try:
                text = payload.decode(charset, errors="replace")
            except LookupError:
                text = payload.decode("utf-8", errors="replace")
            if msg.get_content_type().lower() == "text/html":
                html_parts.append(text)
            else:
                plain_parts.append(text)
    if plain_parts:
        return "\n".join(plain_parts), False
    if html_parts:
        return "\n".join(html_parts), True
    return "", False


def _test_imap_connection_sync(config: ResolvedImapConfig) -> int:
    """Connect over SSL, login, select(readonly=True), logout and return message count."""
    if not (config.host and config.username and config.password):
        raise ImapIngestError("IMAP host, username, and password are required")
    conn = imaplib.IMAP4_SSL(config.host, config.port, timeout=_IMAP_TIMEOUT_SECONDS)
    try:
        conn.login(config.username, config.password)
        status, data = conn.select(config.folder, readonly=True)
        if status != "OK":
            raise ImapIngestError("Failed to open IMAP folder in read-only mode")
        count = 0
        if data and data[0]:
            with contextlib.suppress(ValueError, TypeError):
                count = int(data[0])
        return count
    finally:
        with contextlib.suppress(Exception):
            conn.logout()


async def test_imap_connection(config: ResolvedImapConfig) -> ImapTestOut:
    """Test an IMAP connection in read-only mode without leaking credentials."""
    if not config.configured:
        return ImapTestOut(
            ok=False,
            folder=config.folder,
            error="IMAP host, username, and app password are required",
        )
    try:
        count = await asyncio.to_thread(_test_imap_connection_sync, config)
    except Exception as exc:  # noqa: BLE001
        return ImapTestOut(
            ok=False,
            folder=config.folder,
            error=_sanitize_error(exc, config),
        )
    return ImapTestOut(ok=True, message_count=count, folder=config.folder)


def _cursor_scope(cfg: ResolvedImapConfig) -> str:
    return f"{(cfg.host or '').strip().lower()}|{(cfg.username or '').strip().lower()}|{cfg.folder}"


def _read_uidvalidity(conn: imaplib.IMAP4_SSL) -> str | None:
    try:
        _, values = conn.response("UIDVALIDITY")
    except Exception:  # noqa: BLE001
        return None
    if not values or values[0] is None:
        return None
    raw = values[0]
    text = raw.decode("ascii", errors="ignore").strip() if isinstance(raw, bytes) else str(raw).strip()
    return text or None


def _parse_uid_int(raw_uid: bytes | str) -> int | None:
    text = raw_uid.decode("ascii", errors="ignore").strip() if isinstance(raw_uid, bytes) else str(raw_uid).strip()
    if text.isdigit():
        return int(text)
    return None


def _fetch_messages_readonly_with_cursor(
    config: ResolvedImapConfig | Settings,
    *,
    last_uid: int | None = None,
    uidvalidity: str | None = None,
    on_progress: Callable[[str, int, int], None] | None = None,
) -> tuple[list[RawEmailMessage], str | None, int | None]:
    """Connect over SSL, select readonly=True, and fetch new emails via IMAP UID + BODY.PEEK[].

    Uses incremental ``UID <last_uid+1>:*`` sync when ``uidvalidity`` matches and
    ``last_uid`` is present; otherwise runs a ``SINCE <lookback_days>`` initial backfill.
    Returns ``(messages, new_uidvalidity, new_last_uid)``.
    """
    cfg = _config_from_settings(config) if isinstance(config, Settings) else config
    host = cfg.host
    username = cfg.username
    password = cfg.password
    if not (host and username and password):
        raise ImapIngestError("IMAP email ingest is not configured")

    since_date = (datetime.now(UTC) - timedelta(days=cfg.lookback_days)).strftime("%d-%b-%Y")
    allowlist = cfg.sender_allowlist_entries
    results: list[RawEmailMessage] = []

    conn = imaplib.IMAP4_SSL(host, cfg.port, timeout=_IMAP_TIMEOUT_SECONDS)
    try:
        conn.login(username, password)
        status, _ = conn.select(cfg.folder, readonly=True)
        if status != "OK":
            raise ImapIngestError("Failed to open IMAP folder in read-only mode")

        current_uidvalidity = _read_uidvalidity(conn)
        can_incremental = (
            last_uid is not None
            and last_uid > 0
            and current_uidvalidity is not None
            and uidvalidity is not None
            and current_uidvalidity == uidvalidity
        )

        if can_incremental:
            assert last_uid is not None
            if on_progress is not None:
                on_progress(f"Checking for new emails (since UID {last_uid})...", 0, 0)
            status, data = conn.uid("SEARCH", None, f"(UID {last_uid + 1}:*)")  # type: ignore[arg-type]
        else:
            if on_progress is not None:
                on_progress(f"Initial sync: searching emails since {since_date}...", 0, 0)
            status, data = conn.uid("SEARCH", None, f"(SINCE {since_date})")  # type: ignore[arg-type]

        if status != "OK" or not data or not data[0]:
            return [], current_uidvalidity, last_uid if can_incremental else None

        raw_uids = data[0].split()
        parsed_uids: list[int] = []
        for raw_uid in raw_uids:
            uid_int = _parse_uid_int(raw_uid)
            if uid_int is None:
                continue
            if can_incremental and last_uid is not None and uid_int <= last_uid:
                # RFC 3501: UID n:* may return n-1 when n > max UID in mailbox.
                continue
            parsed_uids.append(uid_int)

        if not parsed_uids:
            return [], current_uidvalidity, last_uid if can_incremental else None

        parsed_uids.sort()
        new_last_uid = parsed_uids[-1]
        if not can_incremental and len(parsed_uids) > _MAX_FETCH_MESSAGES:
            target_uids = parsed_uids[-_MAX_FETCH_MESSAGES:]
        else:
            target_uids = parsed_uids
        total_ids = len(target_uids)
        if on_progress is not None:
            mode_label = "new email(s)" if can_incremental else "email(s)"
            on_progress(f"Fetching 0 of {total_ids} {mode_label}...", 0, total_ids)

        # Batch IMAP UID FETCH in chunks of 10 to avoid sequential round-trips on Gmail.
        batch_size = 10
        processed_ids = 0
        for start in range(0, total_ids, batch_size):
            chunk = target_uids[start : start + batch_size]
            fetch_target = ",".join(str(uid) for uid in chunk)
            fetch_status, fetch_data = conn.uid("FETCH", fetch_target, "(BODY.PEEK[])")
            if fetch_status == "OK" and fetch_data:
                raw_items = [
                    item[1]
                    for item in fetch_data
                    if isinstance(item, tuple) and len(item) >= 2 and isinstance(item[1], bytes)
                ]
                for raw_bytes in reversed(raw_items):
                    msg = email.message_from_bytes(raw_bytes)
                    sender = _decode_mime_header(msg.get("From"))
                    if not _sender_allowed(sender, allowlist):
                        continue
                    subject = _decode_mime_header(msg.get("Subject"))
                    body, is_html = _extract_email_body(msg)
                    received_on: date | None = None
                    date_header = msg.get("Date")
                    if date_header:
                        with contextlib.suppress(ValueError, TypeError, IndexError):
                            received_on = parsedate_to_datetime(date_header).date()
                    results.append(
                        RawEmailMessage(
                            sender=sender,
                            subject=subject,
                            body=body,
                            is_html=is_html,
                            received_on=received_on,
                        )
                    )
            processed_ids += len(chunk)
            if on_progress is not None:
                mode_label = "new email(s)" if can_incremental else "email(s)"
                on_progress(
                    f"Fetching {processed_ids} of {total_ids} {mode_label}...",
                    processed_ids,
                    total_ids,
                )
    finally:
        with contextlib.suppress(Exception):
            conn.logout()
    return results, current_uidvalidity, new_last_uid


def _fetch_messages_readonly(
    config: ResolvedImapConfig | Settings,
    *,
    on_progress: Callable[[str, int, int], None] | None = None,
) -> list[RawEmailMessage]:
    """Compatibility wrapper returning fetched messages only."""
    messages, _, _ = _fetch_messages_readonly_with_cursor(config, on_progress=on_progress)
    return messages


_CATEGORY_KEYWORD_MAP: tuple[tuple[tuple[str, ...], tuple[str, ...]], ...] = (
    (
        (
            "swiggy",
            "zomato",
            "dominos",
            "starbucks",
            "mcdonald",
            "kfc",
            "restaurant",
            "cafe",
            "bakery",
            "food",
        ),
        ("dining", "food", "eat", "restaurant"),
    ),
    (
        (
            "bigbasket",
            "blinkit",
            "zepto",
            "dmart",
            "instamart",
            "jiomart",
            "grocer",
            "supermarket",
            "fresh",
        ),
        ("grocer", "supermarket", "food"),
    ),
    (
        (
            "bescom",
            "airtel",
            "jio",
            "vi ",
            "vodafone",
            "bsnl",
            "act fibernet",
            "tataplay",
            "electricity",
            "broadband",
            "postpaid",
            "prepaid",
            "recharge",
            "water bill",
            "gas bill",
            "bill",
        ),
        ("util", "bill", "telecom", "internet", "phone", "mobile"),
    ),
    (
        (
            "uber",
            "ola",
            "rapido",
            "metro",
            "irctc",
            "petrol",
            "diesel",
            "fuel",
            "shell",
            "hpcl",
            "bpcl",
            "iocl",
            "fastag",
            "parking",
        ),
        ("transport", "travel", "commute", "fuel", "auto"),
    ),
    (
        (
            "amazon",
            "flipkart",
            "myntra",
            "ajio",
            "nykaa",
            "meesho",
            "croma",
            "reliance digital",
            "lifestyle",
            "westside",
        ),
        ("shopping", "retail", "clothes", "apparel"),
    ),
    (
        (
            "netflix",
            "spotify",
            "hotstar",
            "prime video",
            "youtube",
            "bookmyshow",
            "pvr",
            "inox",
            "playstation",
            "steam",
            "icloud",
            "google one",
        ),
        ("entertain", "subscri", "media", "leisure"),
    ),
    (
        (
            "apollo",
            "pharmeasy",
            "1mg",
            "tata 1mg",
            "netmeds",
            "practo",
            "hospital",
            "clinic",
            "pharmacy",
            "medical",
            "diagnostic",
        ),
        ("health", "medical", "pharma"),
    ),
    (
        (
            "makemytrip",
            "goibibo",
            "cleartrip",
            "indigo",
            "air india",
            "vistara",
            "airbnb",
            "oyo",
            "booking.com",
        ),
        ("travel", "vacation", "trip", "holiday"),
    ),
)


async def _suggest_category_id(
    session: AsyncSession,
    household_id: int,
    merchant: str,
    direction: str,
    *,
    subject: str | None = None,
    categories: list[ExpenseCategory] | None = None,
) -> int | None:
    if direction != "debit":
        return None
    lower = f"{merchant} {subject or ''}".lower()
    cats = (
        categories
        if categories is not None
        else list(
            (
                await session.execute(
                    select(ExpenseCategory).where(ExpenseCategory.household_id == household_id)
                )
            )
            .scalars()
            .all()
        )
    )
    if not cats:
        return None
    for keywords, cat_hints in _CATEGORY_KEYWORD_MAP:
        if any(k in lower for k in keywords):
            for hint in cat_hints:
                for cat in cats:
                    if hint in cat.name.lower():
                        return cat.id
    return None


async def ingest_message_text(
    session: AsyncSession,
    household_id: int,
    *,
    source: Literal["email", "sms"],
    body: str,
    subject: str | None = None,
    sender: str | None = None,
    is_html: bool = False,
    fallback_date: date | None = None,
    commit: bool = True,
    debits_only: bool = False,
    slm_config: ResolvedSlmConfig | None = None,
    slm_transport: httpx.AsyncBaseTransport | None = None,
) -> tuple[PendingTransaction | None, bool, bool]:
    """Parse, filter, deduplicate and insert a single message into pending_transactions.

    3-stage hybrid pipeline:
    1. Hard-drop security filter (OTP/PIN/CVV/password/login) runs FIRST in memory.
    2. Fast deterministic regex parser runs locally (0 ms, no external call).
    3. Optional local SLM fallback runs ONLY when regex misses, SLM is enabled &
       configured, and the message is not obvious spam/promo/unsubscribe noise.

    Returns ``(row, created, dropped)``.
    - If hard-dropped (OTP/PIN/CVV/noise/unparsed): ``(None, False, True)``.
    - If duplicate fingerprint already exists: ``(existing_or_none, False, False)``.
    - If inserted: ``(row, True, False)``.
    """
    plain = html_to_text(body) if is_html else " ".join((body or "").split()).strip()
    clean_subject = " ".join((subject or "").split()).strip() or None
    if not plain and not clean_subject:
        return None, False, True

    # Stage 1: Hard-drop security filter FIRST in memory (NEVER sent to any SLM).
    if is_security_message(clean_subject, plain):
        return None, False, True

    # Stage 1b: Skip credit card bill payments before regex or SLM.
    if is_credit_card_bill_payment(clean_subject, plain):
        return None, False, True

    # Stage 2: Fast deterministic regex parser.
    parsed = parse_transaction_message(
        body=plain,
        subject=clean_subject,
        sender=sender,
        is_html=False,
        fallback_date=fallback_date,
    )

    # Stage 3: Optional local SLM fallback only on regex miss + non-promo noise.
    if (
        parsed is None
        and slm_config is not None
        and slm_config.enabled
        and slm_config.configured
        and not is_obvious_promo_or_noise(clean_subject, plain)
    ):
        parsed = await parse_with_slm(
            slm_config,
            plain_body=plain,
            subject=clean_subject,
            sender=sender,
            fallback_date=fallback_date,
            transport=slm_transport,
        )

    if parsed is None:
        return None, False, True

    if debits_only and parsed.direction != "debit":
        return None, False, True

    existing = await session.scalar(
        select(PendingTransaction).where(
            PendingTransaction.household_id == household_id,
            PendingTransaction.fingerprint == parsed.fingerprint,
        )
    )
    if existing is not None:
        return existing, False, False

    suggested_cat_id: int | None = None
    if parsed.direction == "debit":
        cats = list(
            (
                await session.execute(
                    select(ExpenseCategory).where(ExpenseCategory.household_id == household_id)
                )
            )
            .scalars()
            .all()
        )
        suggested_cat_id = await _suggest_category_id(
            session,
            household_id,
            parsed.merchant,
            parsed.direction,
            subject=clean_subject,
            categories=cats,
        )
        if (
            suggested_cat_id is None
            and slm_config is not None
            and slm_config.enabled
            and slm_config.configured
            and cats
        ):
            slm_cat_name = await suggest_category_with_slm(
                slm_config,
                merchant=parsed.merchant,
                subject=clean_subject,
                body_snippet=parsed.raw_snippet,
                categories=[c.name for c in cats],
                transport=slm_transport,
            )
            if slm_cat_name is not None:
                target = slm_cat_name.lower()
                for cat in cats:
                    if cat.name.lower() == target:
                        suggested_cat_id = cat.id
                        break
    row = PendingTransaction(
        household_id=household_id,
        source=source,
        bank=parsed.bank,
        sender=sender[:160] if sender else None,
        subject=subject[:240] if subject else None,
        occurred_on=parsed.occurred_on,
        direction=parsed.direction,
        amount_paise=parsed.amount_paise,
        merchant=parsed.merchant,
        account_hint=parsed.account_hint,
        payment_method=parsed.payment_method,
        suggested_category_id=suggested_cat_id,
        confidence=parsed.confidence,
        status="pending",
        fingerprint=parsed.fingerprint,
        raw_snippet=parsed.raw_snippet,
    )
    try:
        async with session.begin_nested():
            session.add(row)
            await session.flush()
    except IntegrityError:
        existing_after = await session.scalar(
            select(PendingTransaction).where(
                PendingTransaction.household_id == household_id,
                PendingTransaction.fingerprint == parsed.fingerprint,
            )
        )
        return existing_after, False, False

    if commit:
        await session.commit()
        await session.refresh(row)
    return row, True, False


async def count_pending(session: AsyncSession, household_id: int) -> int:
    value = await session.scalar(
        select(func.count(PendingTransaction.id)).where(
            PendingTransaction.household_id == household_id,
            PendingTransaction.status == "pending",
        )
    )
    return int(value or 0)


async def poll_household_imap(
    session: AsyncSession,
    household_id: int,
    settings: Settings,
) -> IngestPollOut:
    """Fetch recent messages over read-only IMAP and persist new pending transactions."""
    resolved = await resolve_imap_settings(session, household_id, settings)
    if not resolved.configured:
        raise ImapIngestError("IMAP email ingest is not configured", status_code=400)

    now = datetime.now(UTC)
    scope = _cursor_scope(resolved)
    prev_record = read_ingest_status_record(settings)
    prev_scope = prev_record.get("cursor_scope")
    stored_uidvalidity = (
        prev_record.get("uidvalidity")
        if prev_scope == scope and isinstance(prev_record.get("uidvalidity"), str)
        else None
    )
    raw_last_uid = prev_record.get("last_uid") if prev_scope == scope else None
    stored_last_uid = raw_last_uid if isinstance(raw_last_uid, int) and raw_last_uid > 0 else None

    write_ingest_status_record(
        settings,
        sync_in_progress=True,
        sync_stage="connecting",
        sync_detail="Connecting to mail server (read-only)...",
    )

    def _on_fetch_progress(detail: str, done: int, total: int) -> None:
        write_ingest_status_record(
            settings,
            sync_in_progress=True,
            sync_stage="connecting",
            sync_total=total,
            sync_processed=done,
            sync_detail=detail,
        )

    try:
        messages, new_uidvalidity, new_last_uid = await asyncio.to_thread(
            _fetch_messages_readonly_with_cursor,
            resolved,
            last_uid=stored_last_uid,
            uidvalidity=stored_uidvalidity,
            on_progress=_on_fetch_progress,
        )
    except ImapIngestError as exc:
        safe_err = _sanitize_error(exc, resolved)
        write_ingest_status_record(
            settings,
            last_status="error",
            last_error=safe_err,
            last_imported_count=0,
            last_poll_at=now,
            sync_in_progress=False,
            sync_stage="error",
            sync_detail=safe_err,
        )
        raise ImapIngestError(safe_err, status_code=exc.status_code) from None
    except Exception as exc:  # noqa: BLE001
        safe_err = _sanitize_error(exc, resolved)
        write_ingest_status_record(
            settings,
            last_status="error",
            last_error=safe_err,
            last_imported_count=0,
            last_poll_at=now,
            sync_in_progress=False,
            sync_stage="error",
            sync_detail=safe_err,
        )
        logger.warning("IMAP poll failed (%s)", type(exc).__name__)
        raise ImapIngestError(safe_err, status_code=502) from None

    slm_config = await resolve_slm_settings(session, household_id, settings)
    slm_active = bool(slm_config.enabled and slm_config.configured)
    total_messages = len(messages)
    imported_count = 0
    duplicate_count = 0
    dropped_count = 0
    detail_suffix = " (SLM enabled)" if slm_active else ""
    write_ingest_status_record(
        settings,
        sync_in_progress=True,
        sync_stage="parsing",
        sync_total=total_messages,
        sync_processed=0,
        sync_detail=f"Checking 0 of {total_messages} email(s){detail_suffix}...",
    )
    for idx, msg in enumerate(messages, start=1):
        write_ingest_status_record(
            settings,
            sync_in_progress=True,
            sync_stage="parsing",
            sync_total=total_messages,
            sync_processed=idx - 1,
            sync_imported=imported_count,
            sync_duplicates=duplicate_count,
            sync_dropped=dropped_count,
            sync_detail=f"Checking {idx} of {total_messages} email(s){detail_suffix}...",
        )
        _, created, dropped = await ingest_message_text(
            session,
            household_id,
            source="email",
            body=msg.body,
            subject=msg.subject,
            sender=msg.sender,
            is_html=msg.is_html,
            fallback_date=msg.received_on,
            commit=False,
            debits_only=True,
            slm_config=slm_config,
        )
        if dropped:
            dropped_count += 1
        elif created:
            imported_count += 1
        else:
            duplicate_count += 1

    await session.commit()
    write_ingest_status_record(
        settings,
        last_status="ok",
        last_error=None,
        last_imported_count=imported_count,
        last_poll_at=now,
        sync_in_progress=False,
        sync_stage="done",
        sync_total=total_messages,
        sync_processed=total_messages,
        sync_imported=imported_count,
        sync_duplicates=duplicate_count,
        sync_dropped=dropped_count,
        sync_detail=None,
        cursor_scope=scope,
        uidvalidity=new_uidvalidity,
        last_uid=new_last_uid,
    )
    return IngestPollOut(
        scanned=len(messages),
        imported=imported_count,
        duplicates=duplicate_count,
        dropped=dropped_count,
        polled_at=now,
    )


async def run_scheduled_imap_poll(session: AsyncSession, settings: Settings) -> int:
    """Poll IMAP for every household that has an enabled and configured IMAP setup."""
    household_ids = list((await session.execute(select(Household.id))).scalars().all())
    total_imported = 0
    for household_id in household_ids:
        resolved = await resolve_imap_settings(session, household_id, settings)
        if not (resolved.enabled and resolved.configured):
            continue
        try:
            result = await poll_household_imap(session, household_id, settings)
            total_imported += result.imported
        except ImapIngestError:
            logger.warning("Scheduled IMAP poll skipped household %s after error", household_id)
    return total_imported
