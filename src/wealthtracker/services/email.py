"""Resend-compatible transactional email delivery via an async HTTP client.

Used for optional reminder digests and password reset links. Delivery is opt-in: when
``WT_EMAIL_API_KEY`` is blank the client skips gracefully and callers handle the skipped
result (reminders keep in-app notifications). Logs never include the API key, recipients,
subject or message body.
"""

from __future__ import annotations

import logging
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Literal

import httpx

from wealthtracker.config import Settings, validate_outbound_url

logger = logging.getLogger(__name__)
EMAIL_TIMEOUT_SECONDS = 10.0
_USER_AGENT = "WealthTracker/0.1"

EmailStatus = Literal["sent", "skipped", "failed"]


@dataclass(frozen=True)
class EmailResult:
    status: EmailStatus
    detail: str | None = None

    @property
    def sent(self) -> bool:
        return self.status == "sent"


async def send_email(
    settings: Settings,
    *,
    to: str | Sequence[str],
    subject: str,
    text: str,
    transport: httpx.AsyncBaseTransport | None = None,
    timeout: float = EMAIL_TIMEOUT_SECONDS,
) -> EmailResult:
    """Send one plain-text email through a Resend-compatible JSON API.

    Never raises for delivery failures. ``transport`` exists for tests (httpx.MockTransport);
    production callers omit it.
    """
    if isinstance(to, str):
        recipients = [to.strip()] if to.strip() else []
    else:
        recipients = [str(address).strip() for address in to if str(address).strip()]

    if not settings.email_configured:
        logger.info("Email skipped: email is not configured")
        return EmailResult("skipped", "not_configured")
    if not recipients:
        logger.info("Email skipped: no active recipients")
        return EmailResult("skipped", "no_recipients")

    try:
        target_url = validate_outbound_url(
            settings.email_api_url,
            name="WT_EMAIL_API_URL",
            require_https=settings.is_production,
        )
    except ValueError:
        logger.warning("Email skipped: invalid email API URL")
        return EmailResult("failed", "invalid_url")

    payload = {
        "from": settings.email_from,
        "to": recipients,
        "subject": subject,
        "text": text,
    }
    headers = {
        "Authorization": f"Bearer {settings.email_api_key.get_secret_value()}",
        "Content-Type": "application/json",
        "Accept": "application/json",
        "User-Agent": _USER_AGENT,
    }
    try:
        async with httpx.AsyncClient(
            timeout=timeout, transport=transport, follow_redirects=False
        ) as client:
            response = await client.post(target_url, json=payload, headers=headers)
    except httpx.TimeoutException:
        logger.warning("Email delivery timed out")
        return EmailResult("failed", "timeout")
    except httpx.HTTPError as exc:
        logger.warning("Email delivery failed (%s)", type(exc).__name__)
        return EmailResult("failed", type(exc).__name__)
    except Exception as exc:  # noqa: BLE001 - delivery must never break the reminder job
        logger.warning("Email delivery failed (%s)", type(exc).__name__)
        return EmailResult("failed", type(exc).__name__)

    if response.is_success:
        logger.info("Email accepted by provider")
        return EmailResult("sent")
    logger.warning("Email rejected by provider (HTTP %s)", response.status_code)
    return EmailResult("failed", f"http_{response.status_code}")
