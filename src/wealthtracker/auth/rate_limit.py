"""Small in-process sliding-window limiters for sign-in and password-reset attempts.

Single-process only (appropriate for the current single Uvicorn worker deployment); a shared
store (Redis/DB) should replace this when running multiple workers.
"""

from __future__ import annotations

import math
import threading
import time


class LoginRateLimiter:
    def __init__(self) -> None:
        self._failures: dict[str, list[float]] = {}
        self._lock = threading.Lock()

    def _prune(self, key: str, now: float, window_seconds: int) -> list[float]:
        cutoff = now - window_seconds
        entries = [stamp for stamp in self._failures.get(key, []) if stamp > cutoff]
        if entries:
            self._failures[key] = entries
        else:
            self._failures.pop(key, None)
        return entries

    def retry_after(self, key: str, *, max_attempts: int, window_seconds: int) -> int | None:
        """Seconds until another attempt is allowed, or None if not limited."""
        if max_attempts <= 0:
            return None
        now = time.monotonic()
        with self._lock:
            entries = self._prune(key, now, window_seconds)
            if len(entries) >= max_attempts:
                return max(1, math.ceil(entries[0] + window_seconds - now))
        return None

    def record_failure(self, key: str, *, window_seconds: int) -> None:
        now = time.monotonic()
        with self._lock:
            entries = self._prune(key, now, window_seconds)
            entries.append(now)
            self._failures[key] = entries
            # Bound memory if an attacker cycles through many keys.
            if len(self._failures) > 10_000:
                for stale in list(self._failures)[:5_000]:
                    self._failures.pop(stale, None)

    def reset(self, key: str) -> None:
        with self._lock:
            self._failures.pop(key, None)

    def clear_all(self) -> None:
        """Test helper: forget all tracked failures."""
        with self._lock:
            self._failures.clear()


login_rate_limiter = LoginRateLimiter()
password_reset_request_limiter = LoginRateLimiter()
password_reset_confirm_limiter = LoginRateLimiter()
