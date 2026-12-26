"""Opaque token generation and at-rest hashing."""

from __future__ import annotations

import hashlib
import secrets


def generate_token() -> str:
    return secrets.token_urlsafe(32)


def generate_agent_token() -> str:
    """Generate a prefixed opaque REST agent token (stored only as a hash)."""
    return "wt_agent_" + secrets.token_urlsafe(32)


def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()
