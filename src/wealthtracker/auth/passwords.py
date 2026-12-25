"""Password hashing (Argon2id), password policy and timing helpers."""

from __future__ import annotations

from argon2 import PasswordHasher, Type

PASSWORD_MIN_LENGTH = 12
PASSWORD_MAX_LENGTH = 128

# Explicit Argon2id baseline (64 MiB, 3 passes, 4 lanes, 16-byte salt, 32-byte hash).
_hasher = PasswordHasher(
    time_cost=3,
    memory_cost=65536,
    parallelism=4,
    hash_len=32,
    salt_len=16,
    type=Type.ID,
)

# Verified for unknown users so a failed login takes roughly the same time either way.
DUMMY_PASSWORD_HASH = _hasher.hash("wealth-tracker-dummy-timing-equalizer")

_COMMON_PASSWORDS = {
    "password1234",
    "password12345",
    "password123!",
    "passw0rd1234",
    "123456789012",
    "qwertyuiop12",
    "letmein12345",
    "welcome12345",
    "admin1234567",
    "iloveyou1234",
    "abc123456789",
    "football1234",
}


def validate_password_strength(
    password: str, *, email: str | None = None, name: str | None = None
) -> None:
    """Raise ValueError when a new password does not meet the policy.

    Policy favours length: 12–128 characters, not blank/padded, at least 5 distinct characters,
    not in a small common-password list, and not containing the user's email local part or name.
    Existing users with older shorter passwords can still sign in; the policy applies to new
    registrations and password changes.
    """
    if len(password) < PASSWORD_MIN_LENGTH:
        raise ValueError(f"Password must be at least {PASSWORD_MIN_LENGTH} characters.")
    if len(password) > PASSWORD_MAX_LENGTH:
        raise ValueError(f"Password must be at most {PASSWORD_MAX_LENGTH} characters.")
    if not password.strip() or password.strip() != password:
        raise ValueError("Password cannot be blank or start/end with spaces.")
    if len(set(password)) < 5:
        raise ValueError("Choose a stronger password with more variety.")
    lowered = password.lower()
    if lowered in _COMMON_PASSWORDS:
        raise ValueError("Choose a stronger password.")
    if email:
        local = email.split("@", 1)[0].strip().lower()
        if len(local) >= 4 and local in lowered:
            raise ValueError("Password must not contain your email address.")
    if name:
        cleaned_name = name.strip().lower()
        if len(cleaned_name) >= 4 and cleaned_name in lowered:
            raise ValueError("Password must not contain your name.")


def hash_password(password: str) -> str:
    return _hasher.hash(password)


def verify_password(password: str, password_hash: str) -> bool:
    try:
        return bool(_hasher.verify(password_hash, password))
    except Exception:
        return False


def needs_rehash(password_hash: str) -> bool:
    """True when a stored hash uses weaker/outdated Argon2 parameters."""
    try:
        return bool(_hasher.check_needs_rehash(password_hash))
    except Exception:
        return True
