"""Unit tests for OAuth base URL derivation and reverse-proxy header handling."""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any

import pytest

from wealthtracker.config import Settings
from wealthtracker.oauth import request_base_url, scope_base_url


def _make_request(base_url: str, headers: dict[str, str] | None = None) -> Any:
    return SimpleNamespace(base_url=base_url, headers=headers or {})


def _make_scope(
    *,
    scheme: str = "http",
    headers: list[tuple[bytes, bytes]] | None = None,
    server: tuple[str, int] | None = ("127.0.0.1", 8000),
) -> dict[str, Any]:
    return {"scheme": scheme, "headers": headers or [], "server": server}


def test_public_base_url_always_wins_for_request_and_scope():
    settings = Settings(
        environment="development",
        public_base_url="https://wealth.example.com/",
    )
    req = _make_request(
        "http://localhost:8000/",
        headers={
            "X-Forwarded-Proto": "https",
            "X-Forwarded-Host": "evil.example.com",
            "Host": "evil.example.com",
        },
    )
    scope = _make_scope(
        scheme="http",
        headers=[
            (b"x-forwarded-proto", b"https"),
            (b"x-forwarded-host", b"evil.example.com"),
            (b"host", b"evil.example.com"),
        ],
    )
    assert request_base_url(req, settings) == "https://wealth.example.com"
    assert scope_base_url(scope, settings) == "https://wealth.example.com"


def test_request_base_url_honors_forwarded_headers_when_public_base_url_blank():
    settings = Settings(environment="development", public_base_url="")
    req = _make_request(
        "http://127.0.0.1:8000/",
        headers={
            "X-Forwarded-Proto": "https, http",
            "X-Forwarded-Host": "finance.home.arpa:8443, 127.0.0.1:8000",
        },
    )
    assert request_base_url(req, settings) == "https://finance.home.arpa:8443"


def test_scope_base_url_honors_forwarded_headers_when_public_base_url_blank():
    settings = Settings(environment="development", public_base_url="")
    scope = _make_scope(
        scheme="http",
        headers=[
            (b"x-forwarded-proto", b"https, http"),
            (b"x-forwarded-host", b"finance.home.arpa:8443, proxy.internal"),
            (b"host", b"127.0.0.1:8000"),
        ],
    )
    assert scope_base_url(scope, settings) == "https://finance.home.arpa:8443"


@pytest.mark.parametrize(
    ("proto", "host"),
    [
        ("javascript", "finance.home.arpa"),
        ("ftp", "finance.home.arpa"),
        ("https\r\nX-Injected: 1", "finance.home.arpa"),
        ("https", "evil.example/path"),
        ("https", "evil.example\\path"),
        ("https", "evil.example whitespace"),
        ("https", "user@evil.example"),
        ("https", "evil.example?q=1"),
        ("https", "evil.example#frag"),
        ("https", "evil.example\r\ninjected"),
        ("https", "evil.example:notaport"),
        ("https", ""),
    ],
)
def test_malformed_forwarded_headers_are_ignored(proto: str, host: str):
    settings = Settings(environment="development", public_base_url="")
    req = _make_request(
        "http://localhost:8000/",
        headers={
            "X-Forwarded-Proto": proto,
            "X-Forwarded-Host": host,
        },
    )
    scope = _make_scope(
        scheme="http",
        headers=[
            (b"x-forwarded-proto", proto.encode("latin-1")),
            (b"x-forwarded-host", host.encode("latin-1")),
            (b"host", b"localhost:8000"),
        ],
    )
    expected_host = "finance.home.arpa" if host == "finance.home.arpa" else "localhost:8000"
    expected_proto = "https" if proto == "https" else "http"
    assert request_base_url(req, settings) == f"{expected_proto}://{expected_host}"
    assert scope_base_url(scope, settings) == f"{expected_proto}://{expected_host}"


def test_scope_base_url_falls_back_to_server_when_no_host():
    settings = Settings(environment="development", public_base_url="")
    scope = _make_scope(scheme="http", headers=[], server=("127.0.0.1", 8000))
    assert scope_base_url(scope, settings) == "http://127.0.0.1:8000"


def test_scope_base_url_falls_back_to_localhost_without_host_or_server():
    settings = Settings(environment="development", public_base_url="")
    scope = _make_scope(scheme="http", headers=[], server=None)
    assert scope_base_url(scope, settings) == "http://localhost"
