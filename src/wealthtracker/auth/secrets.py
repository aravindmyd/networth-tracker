"""Symmetric encryption helpers for sensitive per-record secrets (e.g. statement passwords)."""

from __future__ import annotations

import base64
import hashlib

from cryptography.fernet import Fernet


def _derive_fernet_key(secret_key: str) -> bytes:
    digest = hashlib.sha256(secret_key.encode("utf-8")).digest()
    return base64.urlsafe_b64encode(digest)


def encrypt_statement_password(plaintext: str, secret_key: str) -> str:
    """Encrypt a credit-card statement password using Fernet derived from ``secret_key``."""
    fernet = Fernet(_derive_fernet_key(secret_key))
    return fernet.encrypt(plaintext.encode("utf-8")).decode("ascii")


def decrypt_statement_password(token: str, secret_key: str) -> str:
    """Decrypt a Fernet-encrypted statement password using ``secret_key``."""
    fernet = Fernet(_derive_fernet_key(secret_key))
    return fernet.decrypt(token.encode("ascii")).decode("utf-8")
