"""Unit tests for activity cursor encoding and decoding."""

from __future__ import annotations

from datetime import UTC, datetime

import pytest

from wealthtracker.services.errors import DomainError
from wealthtracker.services.history import decode_activity_cursor, encode_activity_cursor


def test_activity_cursor_round_trip() -> None:
    ts = datetime(2026, 12, 28, 9, 15, 30, 123456, tzinfo=UTC)
    token = encode_activity_cursor(ts, 42)
    decoded_ts, decoded_id = decode_activity_cursor(token)
    assert decoded_ts == ts
    assert decoded_id == 42


def test_activity_cursor_rejects_invalid_tokens() -> None:
    for bad in ("", "   ", "not-base64!!!", "e30", "eyJ0IjoiYmFkIiwiaWQiOjF9"):
        with pytest.raises(DomainError):
            decode_activity_cursor(bad)
