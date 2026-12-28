"""Authenticated encryption helpers for optional sensitive user fields."""

from __future__ import annotations

import base64

from cryptography.fernet import Fernet
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

_KEY_INFO = b"wealthtracker:statement-password:v1"


def _derive_fernet_key(secret_key: str) -> bytes:
    """Derive a domain-separated 32-byte Fernet key from ``secret_key`` via HKDF-SHA256."""
    if not secret_key or not secret_key.strip():
        raise ValueError("secret_key must be non-empty")
    hkdf = HKDF(
        algorithm=hashes.SHA256(),
        length=32,
        salt=None,
        info=_KEY_INFO,
    )
    raw = hkdf.derive(secret_key.encode("utf-8"))
    return base64.urlsafe_b64encode(raw)


def encrypt_statement_password(plaintext: str, secret_key: str) -> str:
    """Encrypt an optional statement PDF password using Fernet."""
    fernet = Fernet(_derive_fernet_key(secret_key))
    return fernet.encrypt(plaintext.encode("utf-8")).decode("ascii")


def decrypt_statement_password(token: str, secret_key: str) -> str:
    """Decrypt a Fernet-encrypted statement PDF password.

    Raises ``cryptography.fernet.InvalidToken`` if the key or token is invalid.
    """
    fernet = Fernet(_derive_fernet_key(secret_key))
    return fernet.decrypt(token.encode("ascii")).decode("utf-8")
