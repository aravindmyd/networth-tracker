"""Pure stdlib RFC 6238 TOTP and single-use recovery code helpers."""

from __future__ import annotations

import base64
import hashlib
import hmac
import secrets
import struct
import time
from urllib.parse import quote

DEFAULT_PERIOD = 30
DEFAULT_DIGITS = 6
_RECOVERY_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"  # excludes ambiguous 0/O/1/I


def generate_totp_secret(num_bytes: int = 20) -> str:
    """Return a random Base32-encoded TOTP secret without padding."""
    return base64.b32encode(secrets.token_bytes(num_bytes)).decode("ascii").rstrip("=")


def _decode_secret(secret: str) -> bytes:
    cleaned = secret.strip().replace(" ", "").upper()
    padding = "=" * (-len(cleaned) % 8)
    return base64.b32decode(cleaned + padding, casefold=True)


def totp_step(at: int | float | None = None, *, period: int = DEFAULT_PERIOD) -> int:
    ts = int(time.time() if at is None else at)
    return ts // period


def _hotp(key: bytes, counter: int, digits: int = DEFAULT_DIGITS) -> str:
    msg = struct.pack(">Q", counter)
    digest = hmac.new(key, msg, hashlib.sha1).digest()
    offset = digest[-1] & 0x0F
    code_int = (struct.unpack(">I", digest[offset : offset + 4])[0] & 0x7FFFFFFF) % (10**digits)
    return str(code_int).zfill(digits)


def totp_code(
    secret: str,
    at: int | float | None = None,
    *,
    period: int = DEFAULT_PERIOD,
    digits: int = DEFAULT_DIGITS,
) -> str:
    """Generate the RFC 6238 TOTP code for ``secret`` at timestamp ``at`` (default: now)."""
    key = _decode_secret(secret)
    return _hotp(key, totp_step(at, period=period), digits=digits)


def verify_totp_code(
    secret: str,
    code: str,
    *,
    at: int | float | None = None,
    period: int = DEFAULT_PERIOD,
    digits: int = DEFAULT_DIGITS,
    window: int = 1,
    last_used_step: int | None = None,
) -> int | None:
    """Verify a TOTP code with constant-time comparison and replay rejection.

    Returns the matched time step integer when valid and newer than ``last_used_step``,
    or ``None`` otherwise.
    """
    cleaned = code.strip().replace(" ", "")
    if len(cleaned) != digits or not cleaned.isdigit():
        return None
    try:
        key = _decode_secret(secret)
    except Exception:
        return None
    current = totp_step(at, period=period)
    matched: int | None = None
    for delta in range(-window, window + 1):
        step = current + delta
        if step < 0:
            continue
        candidate = _hotp(key, step, digits=digits)
        if hmac.compare_digest(candidate, cleaned):
            if last_used_step is not None and step <= last_used_step:
                return None
            matched = step
    return matched


def provisioning_uri(secret: str, email: str, issuer: str = "Wealth Tracker") -> str:
    """Build an otpauth://totp URI suitable for QR code generation."""
    label = quote(f"{issuer}:{email}", safe="")
    return (
        f"otpauth://totp/{label}"
        f"?secret={quote(secret, safe='')}"
        f"&issuer={quote(issuer, safe='')}"
        f"&algorithm=SHA1&digits={DEFAULT_DIGITS}&period={DEFAULT_PERIOD}"
    )


def generate_recovery_codes(count: int = 8) -> list[str]:
    """Generate ``count`` human-readable single-use recovery codes (XXXX-XXXX)."""
    codes: list[str] = []
    for _ in range(count):
        raw = "".join(secrets.choice(_RECOVERY_ALPHABET) for _ in range(8))
        codes.append(f"{raw[:4]}-{raw[4:]}")
    return codes


def normalize_recovery_code(code: str) -> str:
    return "".join(ch for ch in code.upper() if ch.isalnum())


def hash_recovery_code(code: str) -> str:
    normalized = normalize_recovery_code(code)
    return hashlib.sha256(normalized.encode("utf-8")).hexdigest()


def verify_and_consume_recovery_code(code: str, hashes: list[str]) -> list[str] | None:
    """Match a recovery code against stored SHA-256 hashes and remove it if found.

    Returns the remaining hashes list when matched, or ``None`` otherwise.
    """
    normalized = normalize_recovery_code(code)
    if len(normalized) < 8:
        return None
    candidate = hashlib.sha256(normalized.encode("utf-8")).hexdigest()
    match_idx: int | None = None
    for idx, stored in enumerate(hashes):
        if hmac.compare_digest(stored, candidate):
            match_idx = idx
    if match_idx is None:
        return None
    return [h for idx, h in enumerate(hashes) if idx != match_idx]
