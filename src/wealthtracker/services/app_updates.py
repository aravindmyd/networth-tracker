"""Server-side latest-release detection against the GitHub Releases API."""

from __future__ import annotations

import logging
import re
import time
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Literal
from urllib.parse import urlsplit

import httpx

from wealthtracker.config import Settings

logger = logging.getLogger(__name__)

ReleaseCheckStatus = Literal["ok", "disabled", "unavailable"]

_SEMVER_RE = re.compile(
    r"^[vV]?(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)"
    r"(?:-([0-9A-Za-z-]+(?:\.[0-9A-Za-z-]+)*))?"
    r"(?:\+[0-9A-Za-z-]+(?:\.[0-9A-Za-z-]+)*)?$"
)

_NEGATIVE_CACHE_TTL_SECONDS = 60.0


@dataclass(frozen=True)
class ReleaseCheckResult:
    """Normalized outcome of checking the latest published release."""

    latest_version: str | None = None
    release_url: str | None = None
    update_available: bool = False
    release_check_status: ReleaseCheckStatus = "disabled"
    release_check_error: str | None = None
    checked_at: str | None = None


_ParsedSemver = tuple[int, int, int, tuple[str, ...]]

# Keyed by releases URL so overrides in tests/config never collide.
_release_cache: dict[str, tuple[float, ReleaseCheckResult]] = {}


def clear_release_cache() -> None:
    """Clear the in-memory latest-release cache (primarily for tests)."""
    _release_cache.clear()


def normalize_version(raw: str | None) -> str:
    """Trim whitespace and a single leading ``v``/``V`` prefix from a version string."""
    if not isinstance(raw, str):
        return ""
    value = raw.strip()
    if len(value) >= 2 and value[0] in ("v", "V") and value[1].isdigit():
        return value[1:]
    return value


def parse_semver(raw: str | None) -> _ParsedSemver | None:
    """Parse a SemVer 2.0 version string (optional leading ``v``), ignoring build metadata."""
    if not isinstance(raw, str):
        return None
    match = _SEMVER_RE.fullmatch(raw.strip())
    if not match:
        return None
    major, minor, patch = int(match.group(1)), int(match.group(2)), int(match.group(3))
    prerelease = tuple(match.group(4).split(".")) if match.group(4) else ()
    return (major, minor, patch, prerelease)


def _compare_prerelease(left: tuple[str, ...], right: tuple[str, ...]) -> int:
    if not left and not right:
        return 0
    if not left:
        return 1
    if not right:
        return -1
    for l_part, r_part in zip(left, right, strict=False):
        if l_part == r_part:
            continue
        l_num = l_part.isdigit()
        r_num = r_part.isdigit()
        if l_num and r_num:
            return -1 if int(l_part) < int(r_part) else 1
        if l_num:
            return -1
        if r_num:
            return 1
        return -1 if l_part < r_part else 1
    if len(left) == len(right):
        return 0
    return -1 if len(left) < len(right) else 1


def compare_semver(left: str | None, right: str | None) -> int | None:
    """Compare two SemVer strings; returns -1, 0, 1, or None if either is not valid SemVer."""
    parsed_left = parse_semver(left)
    parsed_right = parse_semver(right)
    if parsed_left is None or parsed_right is None:
        return None
    left_core = parsed_left[:3]
    right_core = parsed_right[:3]
    if left_core != right_core:
        return -1 if left_core < right_core else 1
    return _compare_prerelease(parsed_left[3], parsed_right[3])


def is_newer_version(current: str | None, candidate: str | None) -> bool:
    """Return True when ``candidate`` is a strictly newer SemVer version than ``current``."""
    compared = compare_semver(current, candidate)
    return compared == -1


def _sanitize_release_url(raw: object) -> str | None:
    if not isinstance(raw, str):
        return None
    url = raw.strip()
    if not url or any(ch.isspace() or ord(ch) < 32 for ch in url):
        return None
    try:
        parsed = urlsplit(url)
    except ValueError:
        return None
    if parsed.scheme.lower() not in {"http", "https"} or not parsed.hostname:
        return None
    return url


def _now_iso() -> str:
    return datetime.now(UTC).isoformat().replace("+00:00", "Z")


def _unavailable(message: str, checked_at: str) -> ReleaseCheckResult:
    return ReleaseCheckResult(
        latest_version=None,
        release_url=None,
        update_available=False,
        release_check_status="unavailable",
        release_check_error=message,
        checked_at=checked_at,
    )


def _with_update_flag(result: ReleaseCheckResult, current_version: str) -> ReleaseCheckResult:
    if result.release_check_status != "ok" or not result.latest_version:
        return result
    return ReleaseCheckResult(
        latest_version=result.latest_version,
        release_url=result.release_url,
        update_available=is_newer_version(current_version, result.latest_version),
        release_check_status=result.release_check_status,
        release_check_error=None,
        checked_at=result.checked_at,
    )


async def fetch_latest_release(
    current_version: str,
    *,
    settings: Settings | None = None,
    refresh: bool = False,
    transport: httpx.AsyncBaseTransport | None = None,
) -> ReleaseCheckResult:
    """Fetch the latest published release with TTL caching and graceful offline fallback.

    Never raises network or parsing errors. ``transport`` exists for unit/integration tests
    using ``httpx.MockTransport``.
    """
    cfg = settings if settings is not None else Settings()
    releases_url = cfg.update_check_releases_url.strip()
    if not cfg.update_check_enabled or not releases_url:
        return ReleaseCheckResult(release_check_status="disabled")

    now_mono = time.monotonic()
    if not refresh:
        cached = _release_cache.get(releases_url)
        if cached is not None and now_mono < cached[0]:
            return _with_update_flag(cached[1], current_version)

    checked_at = _now_iso()
    headers = {
        "Accept": "application/vnd.github+json",
        "User-Agent": f"wealthtracker/{normalize_version(current_version) or 'unknown'}",
    }

    result: ReleaseCheckResult
    ttl = float(cfg.update_check_cache_ttl_seconds)
    try:
        async with httpx.AsyncClient(
            timeout=cfg.update_check_timeout_seconds,
            follow_redirects=False,
            transport=transport,
        ) as client:
            response = await client.get(releases_url, headers=headers)
    except httpx.TimeoutException:
        logger.debug("Release check timed out")
        result = _unavailable("Release check timed out.", checked_at)
        ttl = min(ttl, _NEGATIVE_CACHE_TTL_SECONDS)
    except httpx.HTTPError:
        logger.debug("Release check failed due to network error")
        result = _unavailable("Could not reach release server.", checked_at)
        ttl = min(ttl, _NEGATIVE_CACHE_TTL_SECONDS)
    else:
        if response.status_code in (403, 429):
            result = _unavailable("Release check rate-limited.", checked_at)
            ttl = min(ttl, _NEGATIVE_CACHE_TTL_SECONDS)
        elif response.status_code == 404:
            result = _unavailable("No published release found.", checked_at)
            ttl = min(ttl, _NEGATIVE_CACHE_TTL_SECONDS)
        elif response.status_code != 200:
            result = _unavailable(
                f"Release check failed (HTTP {response.status_code}).",
                checked_at,
            )
            ttl = min(ttl, _NEGATIVE_CACHE_TTL_SECONDS)
        else:
            try:
                payload = response.json()
            except ValueError:
                payload = None
            if not isinstance(payload, dict):
                result = _unavailable(
                    "Release server returned an invalid response.",
                    checked_at,
                )
                ttl = min(ttl, _NEGATIVE_CACHE_TTL_SECONDS)
            else:
                tag_name = payload.get("tag_name")
                latest = normalize_version(tag_name) if isinstance(tag_name, str) else ""
                if not latest or parse_semver(latest) is None:
                    result = _unavailable(
                        "Release server returned an invalid version tag.",
                        checked_at,
                    )
                    ttl = min(ttl, _NEGATIVE_CACHE_TTL_SECONDS)
                else:
                    result = ReleaseCheckResult(
                        latest_version=latest,
                        release_url=_sanitize_release_url(payload.get("html_url")),
                        update_available=is_newer_version(current_version, latest),
                        release_check_status="ok",
                        release_check_error=None,
                        checked_at=checked_at,
                    )

    _release_cache[releases_url] = (now_mono + ttl, result)
    return result
