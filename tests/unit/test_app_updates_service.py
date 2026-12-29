"""Unit tests for server-side latest-release detection and SemVer comparison."""

from __future__ import annotations

import json

import httpx
import pytest

from wealthtracker.config import Settings
from wealthtracker.services import app_updates


@pytest.fixture(autouse=True)
def _reset_cache():
    app_updates.clear_release_cache()
    yield
    app_updates.clear_release_cache()


def test_semver_comparison_handles_prefixes_prereleases_and_invalid_inputs():
    assert app_updates.normalize_version(" v1.17.12 ") == "1.17.12"
    assert app_updates.normalize_version("V2.0.0") == "2.0.0"
    assert app_updates.normalize_version("1.17.10") == "1.17.10"

    assert app_updates.is_newer_version("1.17.10", "v1.17.12") is True
    assert app_updates.is_newer_version("1.17.10", "1.17.12") is True
    assert app_updates.is_newer_version("1.17.10", "1.17.10") is False
    assert app_updates.is_newer_version("1.17.12", "v1.17.10") is False
    assert app_updates.is_newer_version("1.9.9", "1.10.0") is True
    assert app_updates.is_newer_version("1.17.10-rc.1", "v1.17.10") is True
    assert app_updates.is_newer_version("1.17.10", "v1.17.10-rc.1") is False
    assert app_updates.is_newer_version("1.17.10-rc.2", "v1.17.10-rc.10") is True
    assert app_updates.is_newer_version("1.17.10+build.1", "1.17.10+build.2") is False
    assert app_updates.is_newer_version("1.17.10", "not-a-version") is False
    assert app_updates.compare_semver("invalid", "1.0.0") is None


async def test_fetch_latest_release_disabled_makes_no_http_call():
    called = False

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal called
        called = True
        return httpx.Response(200, json={"tag_name": "v1.17.12"})

    cfg = Settings(update_check_enabled=False)
    result = await app_updates.fetch_latest_release(
        "1.17.10", settings=cfg, transport=httpx.MockTransport(handler)
    )
    assert called is False
    assert result.release_check_status == "disabled"
    assert result.latest_version is None
    assert result.update_available is False


async def test_fetch_latest_release_detects_newer_version_and_caches_until_refresh():
    calls = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        tag = "v1.17.12" if calls == 1 else "v1.17.13"
        return httpx.Response(
            200,
            json={
                "tag_name": tag,
                "html_url": f"https://github.com/aravindmyd/networth-tracker/releases/tag/{tag}",
            },
        )

    cfg = Settings(
        update_check_enabled=True,
        update_check_releases_url="https://api.github.com/repos/aravindmyd/networth-tracker/releases/latest",
        update_check_cache_ttl_seconds=1800,
    )
    transport = httpx.MockTransport(handler)

    first = await app_updates.fetch_latest_release("1.17.10", settings=cfg, transport=transport)
    assert first.release_check_status == "ok"
    assert first.latest_version == "1.17.12"
    assert first.update_available is True
    assert first.release_url == "https://github.com/aravindmyd/networth-tracker/releases/tag/v1.17.12"
    assert first.checked_at is not None
    assert calls == 1

    # Second call uses cache and recomputes update_available against caller's version.
    cached_same = await app_updates.fetch_latest_release("1.17.12", settings=cfg, transport=transport)
    assert cached_same.latest_version == "1.17.12"
    assert cached_same.update_available is False
    assert calls == 1

    # refresh=True bypasses the cache.
    refreshed = await app_updates.fetch_latest_release(
        "1.17.12", settings=cfg, refresh=True, transport=transport
    )
    assert refreshed.latest_version == "1.17.13"
    assert refreshed.update_available is True
    assert calls == 2


@pytest.mark.parametrize(
    ("status_code", "body", "expected_error"),
    [
        (403, {"message": "API rate limit exceeded"}, "rate-limited"),
        (429, {"message": "Too many requests"}, "rate-limited"),
        (404, {"message": "Not Found"}, "No published release"),
        (502, {"message": "Bad Gateway"}, "HTTP 502"),
        (200, "not-json", "invalid response"),
        (200, {"tag_name": "nightly"}, "invalid version tag"),
    ],
)
async def test_fetch_latest_release_handles_non_200_and_bad_payloads(
    status_code: int, body: object, expected_error: str
):
    def handler(request: httpx.Request) -> httpx.Response:
        if isinstance(body, str):
            return httpx.Response(status_code, text=body)
        return httpx.Response(status_code, content=json.dumps(body))

    cfg = Settings(
        update_check_enabled=True,
        update_check_releases_url="https://example.test/releases/latest",
    )
    result = await app_updates.fetch_latest_release(
        "1.17.10", settings=cfg, refresh=True, transport=httpx.MockTransport(handler)
    )
    assert result.release_check_status == "unavailable"
    assert result.latest_version is None
    assert result.update_available is False
    assert result.release_check_error is not None
    assert expected_error in result.release_check_error


async def test_fetch_latest_release_handles_timeout_and_network_error():
    cfg = Settings(
        update_check_enabled=True,
        update_check_releases_url="https://example.test/releases/latest",
    )

    def timeout_handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("timed out")

    timed_out = await app_updates.fetch_latest_release(
        "1.17.10", settings=cfg, refresh=True, transport=httpx.MockTransport(timeout_handler)
    )
    assert timed_out.release_check_status == "unavailable"
    assert "timed out" in (timed_out.release_check_error or "").lower()

    def connect_handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("offline")

    offline = await app_updates.fetch_latest_release(
        "1.17.10", settings=cfg, refresh=True, transport=httpx.MockTransport(connect_handler)
    )
    assert offline.release_check_status == "unavailable"
    assert "could not reach" in (offline.release_check_error or "").lower()
