"""Regression tests for FORWARDED_ALLOW_IPS hardening and X-Forwarded-For spoofing (issue #88)."""

from __future__ import annotations

import ipaddress
import re
from pathlib import Path

import httpx
import yaml
from fastapi import FastAPI, Request
from httpx import ASGITransport
from uvicorn.middleware.proxy_headers import ProxyHeadersMiddleware

from wealthtracker.auth.rate_limit import InMemoryRateLimitStore, RateLimiter
from wealthtracker.config import Settings
from wealthtracker.security import rate_limit_middleware

PROJECT_ROOT = Path(__file__).resolve().parents[2]
_ENV_DEFAULT_RE = re.compile(r"^\$\{FORWARDED_ALLOW_IPS:-([^}]+)\}$")


def _compose_default_forwarded_allow_ips() -> str:
    compose = yaml.safe_load((PROJECT_ROOT / "docker-compose.yml").read_text(encoding="utf-8"))
    raw = compose["services"]["app"]["environment"]["FORWARDED_ALLOW_IPS"]
    assert isinstance(raw, str)
    assert "*" not in raw
    match = _ENV_DEFAULT_RE.fullmatch(raw)
    assert match is not None, f"Expected overridable default for FORWARDED_ALLOW_IPS, got {raw!r}"
    return match.group(1)


def _build_proxied_app(trusted_hosts: str) -> ProxyHeadersMiddleware:
    store = InMemoryRateLimitStore()
    settings = Settings(
        _env_file=None,
        api_rate_limit_max_requests=1,
        api_rate_limit_window_seconds=60,
    )
    app = FastAPI()
    app.middleware("http")(
        rate_limit_middleware(settings, limiter=RateLimiter("api", store=store))
    )

    @app.get("/api/v1/ping")
    async def ping(request: Request) -> dict[str, str]:
        return {
            "client": request.client.host if request.client else "",
            "scheme": request.url.scheme,
        }

    return ProxyHeadersMiddleware(app, trusted_hosts=trusted_hosts)


def test_compose_forwarded_allow_ips_is_restricted_and_preserves_caddy():
    default_allow_ips = _compose_default_forwarded_allow_ips()
    entries = [item.strip() for item in default_allow_ips.split(",") if item.strip()]
    assert entries
    networks = [ipaddress.ip_network(entry, strict=False) for entry in entries]

    # Loopback and standard Docker bridge addresses (used by bundled Caddy) are trusted.
    assert any(ipaddress.ip_address("127.0.0.1") in net for net in networks)
    assert any(ipaddress.ip_address("172.18.0.3") in net for net in networks)

    # Wildcard / catch-all and typical LAN client ranges must not be trusted by default.
    for forbidden in ("0.0.0.0/0", "::/0", "10.0.0.0/8", "192.168.0.0/16"):
        assert ipaddress.ip_network(forbidden) not in networks


def test_nginx_docs_overwrite_x_forwarded_for():
    deployment_doc = (PROJECT_ROOT / "docs" / "DEPLOYMENT.md").read_text(encoding="utf-8")
    assert "$proxy_add_x_forwarded_for" not in deployment_doc
    assert "proxy_set_header X-Forwarded-For $remote_addr;" in deployment_doc


async def test_spoofed_xff_cannot_bypass_ip_rate_limits():
    trusted_hosts = _compose_default_forwarded_allow_ips()
    proxied_app = _build_proxied_app(trusted_hosts)

    async def call(client_ip: str, headers: dict[str, str]) -> httpx.Response:
        transport = ASGITransport(app=proxied_app, client=(client_ip, 12345))
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as http:
            return await http.get("/api/v1/ping", headers=headers)

    # Untrusted direct peer cannot spoof X-Forwarded-For or X-Forwarded-Proto.
    first = await call(
        "203.0.113.10",
        {"X-Forwarded-For": "1.2.3.4", "X-Forwarded-Proto": "https"},
    )
    assert first.status_code == 200
    assert first.json() == {"client": "203.0.113.10", "scheme": "http"}
    second = await call("203.0.113.10", {"X-Forwarded-For": "5.6.7.8"})
    assert second.status_code == 429

    # Behind a trusted Docker proxy, prepended attacker XFF entries are ignored (right-to-left).
    proxied_first = await call(
        "172.18.0.3",
        {"X-Forwarded-For": "1.2.3.4, 198.51.100.7", "X-Forwarded-Proto": "https"},
    )
    assert proxied_first.status_code == 200
    assert proxied_first.json() == {"client": "198.51.100.7", "scheme": "https"}
    proxied_second = await call(
        "172.18.0.3",
        {"X-Forwarded-For": "5.6.7.8, 198.51.100.7", "X-Forwarded-Proto": "https"},
    )
    assert proxied_second.status_code == 429

    # LAN client IPs (e.g. 192.168.x.x) are not trusted as proxies, so prepending cannot spoof them.
    lan_first = await call(
        "172.18.0.3",
        {"X-Forwarded-For": "1.2.3.4, 192.168.1.50", "X-Forwarded-Proto": "https"},
    )
    assert lan_first.status_code == 200
    assert lan_first.json() == {"client": "192.168.1.50", "scheme": "https"}
    lan_second = await call(
        "172.18.0.3",
        {"X-Forwarded-For": "5.6.7.8, 192.168.1.50", "X-Forwarded-Proto": "https"},
    )
    assert lan_second.status_code == 429

    # Distinct clients behind bundled Caddy still get independent rate-limit buckets.
    caddy_a = await call(
        "172.18.0.3",
        {"X-Forwarded-For": "198.51.100.10", "X-Forwarded-Proto": "https"},
    )
    caddy_b = await call(
        "172.18.0.3",
        {"X-Forwarded-For": "198.51.100.11", "X-Forwarded-Proto": "https"},
    )
    assert caddy_a.status_code == 200
    assert caddy_b.status_code == 200
    assert caddy_a.json() == {"client": "198.51.100.10", "scheme": "https"}
    assert caddy_b.json() == {"client": "198.51.100.11", "scheme": "https"}
    caddy_a_repeat = await call(
        "172.18.0.3",
        {"X-Forwarded-For": "198.51.100.10", "X-Forwarded-Proto": "https"},
    )
    assert caddy_a_repeat.status_code == 429
