"""Authenticated encryption helpers for optional sensitive user fields."""

from __future__ import annotations

import base64

from cryptography.fernet import Fernet
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

_KEY_INFO = b"wealthtracker:statement-password:v1"
_IMAP_KEY_INFO = b"wealthtracker:imap-password:v1"
_SLM_KEY_INFO = b"wealthtracker:slm-api-key:v1"
_BACKUP_KEY_INFO = b"wealthtracker:backup-secret-key:v1"


def _derive_fernet_key(secret_key: str, *, info: bytes = _KEY_INFO) -> bytes:
    """Derive a domain-separated 32-byte Fernet key from ``secret_key`` via HKDF-SHA256."""
    if not secret_key or not secret_key.strip():
        raise ValueError("secret_key must be non-empty")
    hkdf = HKDF(
        algorithm=hashes.SHA256(),
        length=32,
        salt=None,
        info=info,
    )
    raw = hkdf.derive(secret_key.encode("utf-8"))
    return base64.urlsafe_b64encode(raw)


def encrypt_statement_password(plaintext: str, secret_key: str) -> str:
    """Encrypt an optional statement PDF password using Fernet."""
    fernet = Fernet(_derive_fernet_key(secret_key, info=_KEY_INFO))
    return fernet.encrypt(plaintext.encode("utf-8")).decode("ascii")


def decrypt_statement_password(token: str, secret_key: str) -> str:
    """Decrypt a Fernet-encrypted statement PDF password.

    Raises ``cryptography.fernet.InvalidToken`` if the key or token is invalid.
    """
    fernet = Fernet(_derive_fernet_key(secret_key, info=_KEY_INFO))
    return fernet.decrypt(token.encode("ascii")).decode("utf-8")


def encrypt_imap_password(plaintext: str, secret_key: str) -> str:
    """Encrypt an IMAP app password using a domain-separated Fernet key."""
    fernet = Fernet(_derive_fernet_key(secret_key, info=_IMAP_KEY_INFO))
    return fernet.encrypt(plaintext.encode("utf-8")).decode("ascii")


def decrypt_imap_password(token: str, secret_key: str) -> str:
    """Decrypt a Fernet-encrypted IMAP app password.

    Raises ``cryptography.fernet.InvalidToken`` if the key or token is invalid.
    """
    fernet = Fernet(_derive_fernet_key(secret_key, info=_IMAP_KEY_INFO))
    return fernet.decrypt(token.encode("ascii")).decode("utf-8")


def encrypt_slm_api_key(plaintext: str, secret_key: str) -> str:
    """Encrypt an optional SLM API key using a domain-separated Fernet key."""
    fernet = Fernet(_derive_fernet_key(secret_key, info=_SLM_KEY_INFO))
    return fernet.encrypt(plaintext.encode("utf-8")).decode("ascii")


def decrypt_slm_api_key(token: str, secret_key: str) -> str:
    """Decrypt a Fernet-encrypted SLM API key.

    Raises ``cryptography.fernet.InvalidToken`` if the key or token is invalid.
    """
    fernet = Fernet(_derive_fernet_key(secret_key, info=_SLM_KEY_INFO))
    return fernet.decrypt(token.encode("ascii")).decode("utf-8")


def encrypt_backup_secret_key(plaintext: str, secret_key: str) -> str:
    """Encrypt an S3/B2 secret access key using a domain-separated Fernet key."""
    fernet = Fernet(_derive_fernet_key(secret_key, info=_BACKUP_KEY_INFO))
    return fernet.encrypt(plaintext.encode("utf-8")).decode("ascii")


def decrypt_backup_secret_key(token: str, secret_key: str) -> str:
    """Decrypt a Fernet-encrypted S3/B2 secret access key.

    Raises ``cryptography.fernet.InvalidToken`` if the key or token is invalid.
    """
    fernet = Fernet(_derive_fernet_key(secret_key, info=_BACKUP_KEY_INFO))
    return fernet.decrypt(token.encode("ascii")).decode("utf-8")
