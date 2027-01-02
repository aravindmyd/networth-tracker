"""Optional local SLM fallback parser (Ollama / OpenAI-compatible chat completions).

Called ONLY after the hard-drop security filter (OTP/PIN/CVV/password/login) and only
when the fast deterministic regex parser returns None. Strictly validates all returned
JSON in Python before returning a ParsedTransaction. Uses existing httpx and stdlib only.
"""

from __future__ import annotations

import contextlib
import json
import logging
import os
import re
import tempfile
import time
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any, Literal

import httpx
from cryptography.fernet import InvalidToken
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from wealthtracker.auth.secrets import decrypt_slm_api_key
from wealthtracker.config import Settings, validate_outbound_url
from wealthtracker.models import SlmConfig
from wealthtracker.schemas import SlmConfigOut, SlmConfigSource, SlmTestOut, SlmTestSampleOut
from wealthtracker.services.ingest_parser import (
    _NOISE_RE,
    Confidence,
    Direction,
    ParsedTransaction,
    PaymentMethod,
    _clean_merchant,
    _is_valid_merchant,
    _strip_boilerplate,
    compute_fingerprint,
    detect_bank,
    detect_payment_method,
    is_security_message,
    parse_transaction_date,
    scrub_snippet,
)

logger = logging.getLogger(__name__)

_MAX_SLM_INPUT_CHARS = 2000
_MAX_ERROR_LENGTH = 200
_STATUS_FILENAME = "slm_ingest_status.json"
_ALLOWED_PAYMENT_METHODS: frozenset[str] = frozenset(
    {"upi", "credit_card", "debit_card", "bank_transfer", "cash", "other"}
)
_LAST4_RE = re.compile(r"^\d{4}$")
_JSON_OBJECT_RE = re.compile(r"\{.*\}", re.DOTALL)
_USD_TOKEN_RE = re.compile(r"(?:\$\s*[0-9]|\busd\b)", re.IGNORECASE)
_INR_TOKEN_RE = re.compile(r"(?:₹|\brs\.?\b|\binr\b)", re.IGNORECASE)
_FX_CACHE: dict[str, tuple[float, Decimal]] = {}
_FX_CACHE_TTL_SECONDS = 3600.0

_SYSTEM_PROMPT = (
    "You extract completed Indian bank, UPI, and card transaction alerts into strict JSON. "
    "Return ONLY a single JSON object with no markdown or commentary. "
    "If the message is a coupon, promotion, offer, newsletter, statement summary, "
    "balance-only alert, payment reminder, overdue/outstanding balance notice, invoice due, "
    "upcoming renewal, future due date, or NOT a real completed debit/credit transaction, return "
    '{"is_transaction": false}. '
    "Otherwise return: "
    '{"is_transaction": true, "direction": "debit"|"credit", '
    '"amount_rupees": <positive number>, "currency": "INR"|"USD"|"<3-letter code>", '
    '"merchant": "<merchant or payer name>", '
    '"bank": "<bank name or null>", "last4": "<exactly 4 digits or null>", '
    '"payment_method": "upi"|"credit_card"|"debit_card"|"bank_transfer"|"cash"|"other", '
    '"date": "YYYY-MM-DD" or null}.'
)

_CATEGORY_SYSTEM_PROMPT = (
    "You classify an Indian household expense into exactly ONE category from the provided list. "
    "Return ONLY a single JSON object with no markdown or commentary: "
    '{"category": "<exact name from list>"} '
    'or {"category": null} if none fits clearly.'
)

_TEST_SUBJECT = "HDFC Bank Alert"
_TEST_BODY = (
    "Dear Customer, Rs. 425.50 has been debited from your HDFC Bank A/c XX1234 "
    "towards Blue Tokai Coffee on 2027-01-02 via UPI."
)


@dataclass(frozen=True)
class ResolvedSlmConfig:
    source: SlmConfigSource
    enabled: bool
    base_url: str | None
    model: str
    api_key: str | None
    timeout_seconds: float
    updated_at: datetime | None = None

    @property
    def configured(self) -> bool:
        return bool(self.base_url and self.model)

    def to_public_out(self, settings: Settings | None = None) -> SlmConfigOut:
        record = read_slm_status_record(settings) if settings is not None else {}
        raw_status = record.get("last_status")
        last_status: Literal["ok", "error", "never"] = (
            raw_status if raw_status in ("ok", "error", "never") else "never"
        )
        raw_latency = record.get("last_latency_ms")
        last_latency_ms = int(raw_latency) if isinstance(raw_latency, (int, float)) else None
        raw_error = record.get("last_error")
        last_error = raw_error if isinstance(raw_error, str) and raw_error else None
        raw_tested = record.get("last_tested_at")
        last_tested_at: datetime | None = None
        if isinstance(raw_tested, str) and raw_tested:
            with contextlib.suppress(ValueError):
                last_tested_at = datetime.fromisoformat(raw_tested)
        return SlmConfigOut(
            source=self.source,
            enabled=self.enabled,
            base_url=self.base_url,
            model=self.model,
            has_api_key=bool(self.api_key),
            timeout_seconds=self.timeout_seconds,
            updated_at=self.updated_at,
            last_status=last_status,
            last_latency_ms=last_latency_ms,
            last_error=last_error,
            last_tested_at=last_tested_at,
        )


def _status_file_path(settings: Settings) -> Path:
    uploads_path = Path(settings.uploads_dir).expanduser()
    return uploads_path / _STATUS_FILENAME


def read_slm_status_record(settings: Settings) -> dict[str, Any]:
    path = _status_file_path(settings)
    if not path.is_file():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, json.JSONDecodeError):
        return {}


def write_slm_status_record(
    settings: Settings,
    *,
    last_status: Literal["ok", "error", "never"],
    last_latency_ms: int | None = None,
    last_error: str | None = None,
    last_tested_at: datetime | None = None,
) -> None:
    path = _status_file_path(settings)
    payload = {
        "last_status": last_status,
        "last_latency_ms": int(last_latency_ms) if last_latency_ms is not None else None,
        "last_error": last_error,
        "last_tested_at": (last_tested_at or datetime.now(UTC)).isoformat(),
    }
    tmp_name: str | None = None
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp_name = tempfile.mkstemp(dir=str(path.parent), prefix=".slm_status_")
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(payload, fh)
        os.replace(tmp_name, path)
    except OSError as exc:
        logger.warning("Could not persist SLM status file (%s)", type(exc).__name__)
        if tmp_name is not None:
            with contextlib.suppress(OSError):
                os.unlink(tmp_name)


def clear_slm_status_record(settings: Settings) -> None:
    path = _status_file_path(settings)
    with contextlib.suppress(OSError):
        path.unlink()


def validate_slm_base_url(url: str) -> str:
    """Validate an SLM base URL strictly allowing http:// or https:// with no credentials."""
    return validate_outbound_url(url, name="SLM base URL").rstrip("/")


def _config_from_settings(settings: Settings) -> ResolvedSlmConfig:
    api_key = settings.slm_api_key.get_secret_value() if settings.slm_api_key else None
    source: SlmConfigSource = "env" if settings.slm_configured else "none"
    return ResolvedSlmConfig(
        source=source,
        enabled=bool(settings.slm_enabled),
        base_url=settings.slm_base_url,
        model=settings.slm_model or "qwen2.5:1.5b",
        api_key=api_key or None,
        timeout_seconds=float(settings.slm_timeout_seconds),
        updated_at=None,
    )


async def resolve_slm_settings(
    session: AsyncSession,
    household_id: int,
    settings: Settings,
) -> ResolvedSlmConfig:
    """Resolve effective SLM settings: UI DB config first, then .env fallback."""
    row = await session.scalar(
        select(SlmConfig).where(SlmConfig.household_id == household_id)
    )
    if row is not None and row.base_url and row.model:
        decrypted: str | None = None
        if row.api_key_enc:
            try:
                decrypted = decrypt_slm_api_key(row.api_key_enc, settings.secret_key)
            except (InvalidToken, ValueError):
                logger.warning(
                    "Saved SLM API key could not be decrypted for household %s",
                    household_id,
                )
                decrypted = None
        return ResolvedSlmConfig(
            source="ui",
            enabled=bool(row.enabled),
            base_url=row.base_url.rstrip("/"),
            model=row.model,
            api_key=decrypted,
            timeout_seconds=float(row.timeout_seconds),
            updated_at=row.updated_at,
        )
    return _config_from_settings(settings)


def sanitize_slm_error(exc: BaseException, *, api_key: str | None = None) -> str:
    """Return a short safe error string without leaking API keys."""
    name = type(exc).__name__
    msg = str(exc) or name
    if api_key and api_key in msg:
        msg = msg.replace(api_key, "[redacted]")
    compact = " ".join(msg.split())
    if len(compact) > _MAX_ERROR_LENGTH:
        compact = compact[: _MAX_ERROR_LENGTH - 3].rstrip() + "..."
    return f"{name}: {compact}" if compact and compact != name else name


def is_obvious_promo_or_noise(subject: str | None, clean_body: str) -> bool:
    """Return True for obvious promo, coupon, unsubscribe, or balance-only messages."""
    combined = f"{subject or ''}\n{clean_body}".strip()
    return bool(_NOISE_RE.search(combined))


def _extract_json_object(content: str) -> dict[str, Any] | None:
    """Parse JSON directly, falling back to extracting the first {...} object block."""
    raw = content.strip()
    if not raw:
        return None
    try:
        parsed = json.loads(raw)
        return parsed if isinstance(parsed, dict) else None
    except json.JSONDecodeError:
        pass
    match = _JSON_OBJECT_RE.search(raw)
    if not match:
        return None
    try:
        parsed = json.loads(match.group(0))
        return parsed if isinstance(parsed, dict) else None
    except json.JSONDecodeError:
        return None


def _parse_iso_date_or_fallback(
    value: Any, *, raw_combined: str, fallback_date: date | None
) -> date:
    if isinstance(value, str):
        candidate = value.strip()[:10]
        try:
            return date.fromisoformat(candidate)
        except ValueError:
            pass
    return parse_transaction_date(raw_combined, fallback_date=fallback_date)


async def fetch_usd_to_inr_rate(
    *, transport: httpx.AsyncBaseTransport | None = None
) -> Decimal | None:
    """Fetch live USD->INR rate using the configured metal_rate_fx_url with a 1h cache."""
    now = time.monotonic()
    cached = _FX_CACHE.get("USD_INR")
    if cached is not None and (now - cached[0]) < _FX_CACHE_TTL_SECONDS:
        return cached[1]
    try:
        fx_url = validate_outbound_url(
            Settings().metal_rate_fx_url,
            name="WT_METAL_RATE_FX_URL",
            require_https=True,
        )
        async with httpx.AsyncClient(
            timeout=6.0, follow_redirects=False, transport=transport
        ) as client:
            resp = await client.get(fx_url)
        if resp.status_code != 200:
            return None
        payload = resp.json()
        raw_rate = payload.get("rates", {}).get("INR")
        if raw_rate is None:
            return None
        rate = Decimal(str(raw_rate))
        if not rate.is_finite() or rate <= 0:
            return None
        _FX_CACHE["USD_INR"] = (now, rate)
        return rate
    except Exception:  # noqa: BLE001
        return None


def _detect_currency(data: dict[str, Any], raw_combined: str) -> str:
    raw_currency = data.get("currency")
    if isinstance(raw_currency, str):
        code = raw_currency.strip().upper()
        if code in {"INR", "USD", "EUR", "GBP"}:
            return code
    # Guard against SLMs treating a "$" / USD amount as INR.
    if _USD_TOKEN_RE.search(raw_combined) and not _INR_TOKEN_RE.search(raw_combined):
        return "USD"
    return "INR"


def _validate_slm_payload(
    data: dict[str, Any],
    *,
    raw_plain: str,
    subject: str | None,
    sender: str | None,
    fallback_date: date | None,
    usd_inr_rate: Decimal | None = None,
) -> ParsedTransaction | None:
    """Strictly validate SLM JSON output in Python; return None on any invalid/non-txn value."""
    if data.get("is_transaction") is not True:
        return None

    direction_raw = data.get("direction")
    if not isinstance(direction_raw, str):
        return None
    direction_norm = direction_raw.strip().lower()
    if direction_norm not in {"debit", "credit"}:
        return None
    direction: Direction = "debit" if direction_norm == "debit" else "credit"

    amount_raw = data.get("amount_rupees")
    if isinstance(amount_raw, bool) or amount_raw is None:
        return None
    try:
        amount_val = Decimal(str(amount_raw).replace(",", "").strip())
    except (InvalidOperation, ValueError):
        return None
    if not amount_val.is_finite() or amount_val <= 0:
        return None

    raw_combined = f"{subject or ''}\n{raw_plain}".strip()
    currency = _detect_currency(data, raw_combined)
    conversion_prefix = ""
    if currency == "USD":
        if usd_inr_rate is None or usd_inr_rate <= 0:
            return None
        rupees = amount_val * usd_inr_rate
        conversion_prefix = (
            f"[Converted from USD ${amount_val:.2f} @ ₹{usd_inr_rate:.2f}/USD] "
        )
    elif currency != "INR":
        return None
    else:
        rupees = amount_val

    amount_paise = int((rupees * 100).to_integral_value())
    if amount_paise <= 0:
        return None

    merchant_raw = data.get("merchant")
    if not isinstance(merchant_raw, str):
        return None
    merchant = _clean_merchant(merchant_raw)
    if not _is_valid_merchant(merchant):
        return None

    bank_raw = data.get("bank")
    bank: str | None = None
    if isinstance(bank_raw, str):
        cleaned_bank = " ".join(bank_raw.split()).strip()[:60]
        if cleaned_bank and cleaned_bank.lower() not in {"null", "none", "unknown", "n/a"}:
            bank = cleaned_bank
    if bank is None:
        bank = detect_bank(sender, subject, raw_plain)

    last4_raw = data.get("last4")
    account_hint: str | None = None
    if isinstance(last4_raw, str):
        digits = last4_raw.strip()
        if _LAST4_RE.fullmatch(digits):
            account_hint = digits
    elif isinstance(last4_raw, int) and not isinstance(last4_raw, bool):
        digits = f"{last4_raw:04d}" if 0 <= last4_raw <= 9999 else ""
        if _LAST4_RE.fullmatch(digits):
            account_hint = digits

    raw_combined = f"{subject or ''}\n{raw_plain}".strip()
    pm_raw = data.get("payment_method")
    payment_method: PaymentMethod
    if isinstance(pm_raw, str) and pm_raw.strip().lower() in _ALLOWED_PAYMENT_METHODS:
        payment_method = pm_raw.strip().lower()  # type: ignore[assignment]
    else:
        payment_method = detect_payment_method(raw_combined, bank)

    occurred_on = _parse_iso_date_or_fallback(
        data.get("date"), raw_combined=raw_combined, fallback_date=fallback_date
    )
    ref_date = fallback_date or datetime.now().date()
    if occurred_on > ref_date + timedelta(days=1):
        # Future-dated alerts are reminders / due dates, not completed transactions.
        return None

    confidence: Confidence = "high" if (bank is not None and account_hint is not None) else "medium"
    fingerprint = compute_fingerprint(
        direction=direction,
        amount_paise=amount_paise,
        occurred_on=occurred_on,
        account_hint=account_hint,
        merchant=merchant,
    )
    base_snippet = scrub_snippet(raw_plain or (subject or ""), max_len=240)
    snippet = (
        f"{conversion_prefix}{base_snippet}"[:240]
        if conversion_prefix
        else base_snippet
    )

    return ParsedTransaction(
        bank=bank,
        direction=direction,
        amount_paise=amount_paise,
        occurred_on=occurred_on,
        merchant=merchant,
        account_hint=account_hint,
        payment_method=payment_method,
        confidence=confidence,
        fingerprint=fingerprint,
        raw_snippet=snippet,
    )


async def _post_slm_json(
    config: ResolvedSlmConfig,
    *,
    system_prompt: str,
    user_prompt: str,
    transport: httpx.AsyncBaseTransport | None = None,
) -> dict[str, Any] | None:
    if not config.base_url:
        raise ValueError("SLM base URL is required")
    base_url = validate_slm_base_url(config.base_url)
    endpoint = f"{base_url}/chat/completions"

    headers: dict[str, str] = {"Content-Type": "application/json"}
    if config.api_key:
        headers["Authorization"] = f"Bearer {config.api_key}"

    payload: dict[str, Any] = {
        "model": config.model,
        "temperature": 0,
        "response_format": {"type": "json_object"},
        "messages": [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_prompt},
        ],
    }

    async with httpx.AsyncClient(
        timeout=config.timeout_seconds,
        transport=transport,
    ) as client:
        response = await client.post(endpoint, headers=headers, json=payload)
        response.raise_for_status()
        body = response.json()

    if not isinstance(body, dict):
        return None
    choices = body.get("choices")
    if not isinstance(choices, list) or not choices:
        return None
    message = choices[0].get("message") if isinstance(choices[0], dict) else None
    content = message.get("content") if isinstance(message, dict) else None
    if not isinstance(content, str):
        return None
    return _extract_json_object(content)


async def _call_slm_chat_completions(
    config: ResolvedSlmConfig,
    *,
    subject: str | None,
    sender: str | None,
    clean_body: str,
    transport: httpx.AsyncBaseTransport | None = None,
) -> dict[str, Any] | None:
    user_parts: list[str] = []
    if sender:
        user_parts.append(f"From: {sender[:160]}")
    if subject:
        user_parts.append(f"Subject: {subject[:240]}")
    user_parts.append(f"Body:\n{clean_body[:_MAX_SLM_INPUT_CHARS]}")
    user_prompt = "\n".join(user_parts)
    return await _post_slm_json(
        config,
        system_prompt=_SYSTEM_PROMPT,
        user_prompt=user_prompt,
        transport=transport,
    )


async def suggest_category_with_slm(
    config: ResolvedSlmConfig | None,
    *,
    merchant: str,
    subject: str | None = None,
    body_snippet: str | None = None,
    categories: list[str],
    transport: httpx.AsyncBaseTransport | None = None,
) -> str | None:
    """Suggest a single exact household expense category name via the configured SLM.

    Defense-in-depth: never makes a network call when disabled/unconfigured, when
    categories are empty, or when ``is_security_message`` triggers. Returns strictly
    one exact match (case-insensitive) from ``categories`` or ``None``.
    """
    if config is None or not config.enabled or not config.configured:
        return None
    cleaned_cats: dict[str, str] = {}
    for name in categories:
        stripped = " ".join(name.split()).strip()
        if stripped:
            cleaned_cats.setdefault(stripped.lower(), stripped)
    if not cleaned_cats:
        return None
    if is_security_message(subject, body_snippet or merchant):
        return None

    user_parts = [f"Categories: {json.dumps(list(cleaned_cats.values()))}"]
    user_parts.append(f"Merchant: {merchant[:160]}")
    if subject:
        user_parts.append(f"Subject: {subject[:240]}")
    if body_snippet:
        user_parts.append(f"Snippet: {body_snippet[:400]}")
    user_prompt = "\n".join(user_parts)

    try:
        data = await _post_slm_json(
            config,
            system_prompt=_CATEGORY_SYSTEM_PROMPT,
            user_prompt=user_prompt,
            transport=transport,
        )
    except Exception as exc:  # noqa: BLE001
        logger.warning("SLM category suggestion failed (%s)", type(exc).__name__)
        return None

    if data is None:
        return None
    raw_cat = data.get("category")
    if not isinstance(raw_cat, str):
        return None
    key = " ".join(raw_cat.split()).strip().lower()
    if not key or key in {"null", "none", "unknown", "n/a"}:
        return None
    return cleaned_cats.get(key)


async def parse_with_slm(
    config: ResolvedSlmConfig,
    *,
    plain_body: str,
    subject: str | None = None,
    sender: str | None = None,
    fallback_date: date | None = None,
    transport: httpx.AsyncBaseTransport | None = None,
) -> ParsedTransaction | None:
    """Call the configured OpenAI-compatible SLM endpoint and strictly validate its JSON.

    Defense-in-depth: re-checks ``is_security_message`` so OTP/PIN/CVV messages can never
    leave the process even if called directly.
    """
    if not config.configured:
        return None
    if is_security_message(subject, plain_body):
        return None

    clean_body = _strip_boilerplate(plain_body)
    if not clean_body and not subject:
        return None

    try:
        data = await _call_slm_chat_completions(
            config,
            subject=subject,
            sender=sender,
            clean_body=clean_body,
            transport=transport,
        )
    except Exception as exc:  # noqa: BLE001
        logger.warning("SLM parse fallback failed (%s)", type(exc).__name__)
        return None

    if data is None:
        return None

    raw_combined = f"{subject or ''}\n{plain_body}".strip()
    currency = _detect_currency(data, raw_combined)
    usd_inr_rate: Decimal | None = None
    if currency == "USD":
        usd_inr_rate = await fetch_usd_to_inr_rate()

    return _validate_slm_payload(
        data,
        raw_plain=plain_body,
        subject=subject,
        sender=sender,
        fallback_date=fallback_date,
        usd_inr_rate=usd_inr_rate,
    )


async def test_slm_connection(
    config: ResolvedSlmConfig,
    *,
    transport: httpx.AsyncBaseTransport | None = None,
) -> SlmTestOut:
    """Send a synthetic HDFC alert to the SLM endpoint and return latency + parsed sample."""
    if not config.base_url:
        return SlmTestOut(ok=False, model=config.model, error="SLM base URL is required")
    try:
        validate_slm_base_url(config.base_url)
    except ValueError as exc:
        return SlmTestOut(
            ok=False,
            model=config.model,
            error=sanitize_slm_error(exc, api_key=config.api_key),
        )

    started = time.monotonic()
    try:
        data = await _call_slm_chat_completions(
            config,
            subject=_TEST_SUBJECT,
            sender="alerts@hdfcbank.net",
            clean_body=_TEST_BODY,
            transport=transport,
        )
    except Exception as exc:  # noqa: BLE001
        return SlmTestOut(
            ok=False,
            model=config.model,
            error=sanitize_slm_error(exc, api_key=config.api_key),
        )

    latency_ms = int((time.monotonic() - started) * 1000)
    if data is None:
        return SlmTestOut(
            ok=False,
            latency_ms=latency_ms,
            model=config.model,
            error="Model response did not contain valid JSON",
        )

    parsed = _validate_slm_payload(
        data,
        raw_plain=_TEST_BODY,
        subject=_TEST_SUBJECT,
        sender="alerts@hdfcbank.net",
        fallback_date=date(2027, 1, 2),
    )
    if parsed is None:
        return SlmTestOut(
            ok=False,
            latency_ms=latency_ms,
            model=config.model,
            error="Model response failed transaction schema validation",
        )

    return SlmTestOut(
        ok=True,
        latency_ms=latency_ms,
        model=config.model,
        sample_parsed=SlmTestSampleOut(
            direction=parsed.direction,
            amount_paise=parsed.amount_paise,
            merchant=parsed.merchant,
            bank=parsed.bank,
            account_hint=parsed.account_hint,
            payment_method=parsed.payment_method,
            occurred_on=parsed.occurred_on,
        ),
    )
