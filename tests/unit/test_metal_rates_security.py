"""Scheme and redirect hardening tests for outbound metal-rate fetches."""

from __future__ import annotations

import httpx
import pytest

from wealthtracker.config import Settings
from wealthtracker.services import metal_rates as metal_rates_service


class _RecordingClient:
    """Drop-in AsyncClient stub capturing kwargs and refusing redirects."""

    last_kwargs: dict = {}
    requests: list[str] = []
    status_code: int = 302

    def __init__(self, *args, **kwargs) -> None:
        type(self).last_kwargs = kwargs

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return False

    async def get(self, url: str) -> httpx.Response:
        type(self).requests.append(url)
        return httpx.Response(
            type(self).status_code,
            headers={"Location": "https://attacker.example.test/redirect"},
        )


async def test_goodreturns_disables_redirects_and_fails_on_302(monkeypatch):
    _RecordingClient.last_kwargs = {}
    _RecordingClient.requests = []
    _RecordingClient.status_code = 302
    monkeypatch.setattr(metal_rates_service.httpx, "AsyncClient", _RecordingClient)

    settings = Settings(_env_file=None, metal_provider="goodreturns")
    with pytest.raises(RuntimeError, match="GoodReturns returned 302 for gold rates"):
        await metal_rates_service.fetch_live_rates(settings)

    assert _RecordingClient.last_kwargs.get("follow_redirects") is False
    assert settings.metal_goodreturns_gold_url in _RecordingClient.requests
    assert all("attacker.example.test" not in url for url in _RecordingClient.requests)


async def test_spot_disables_redirects_and_fails_on_302(monkeypatch):
    _RecordingClient.last_kwargs = {}
    _RecordingClient.requests = []
    _RecordingClient.status_code = 302
    monkeypatch.setattr(metal_rates_service.httpx, "AsyncClient", _RecordingClient)

    settings = Settings(_env_file=None, metal_provider="spot")
    with pytest.raises(RuntimeError, match="metal rate provider returned 302"):
        await metal_rates_service.fetch_live_rates(settings)

    assert _RecordingClient.last_kwargs.get("follow_redirects") is False
    assert settings.metal_rate_gold_url in _RecordingClient.requests
    assert all("attacker.example.test" not in url for url in _RecordingClient.requests)


@pytest.mark.parametrize("bad_url", ["file:///etc/passwd", "ftp://rates.example.test/gold"])
async def test_fetch_live_rates_rejects_disallowed_schemes(monkeypatch, bad_url):
    monkeypatch.setattr(metal_rates_service.httpx, "AsyncClient", _RecordingClient)
    _RecordingClient.requests = []

    gr_settings = Settings(_env_file=None, metal_provider="goodreturns")
    gr_settings.metal_goodreturns_gold_url = bad_url
    with pytest.raises(RuntimeError, match="invalid GoodReturns URL"):
        await metal_rates_service.fetch_live_rates(gr_settings)

    spot_settings = Settings(_env_file=None, metal_provider="spot")
    spot_settings.metal_rate_gold_url = bad_url
    with pytest.raises(RuntimeError, match="invalid metal rate URL"):
        await metal_rates_service.fetch_live_rates(spot_settings)

    assert _RecordingClient.requests == []


async def test_fetch_live_rates_rejects_plain_http_in_production(monkeypatch):
    monkeypatch.setattr(metal_rates_service.httpx, "AsyncClient", _RecordingClient)
    _RecordingClient.requests = []

    gr_settings = Settings(_env_file=None, environment="production", metal_provider="goodreturns")
    gr_settings.metal_goodreturns_gold_url = "http://external.example.test/gold.html"
    with pytest.raises(RuntimeError, match="invalid GoodReturns URL"):
        await metal_rates_service.fetch_live_rates(gr_settings)

    spot_settings = Settings(_env_file=None, environment="production", metal_provider="spot")
    spot_settings.metal_rate_gold_url = "http://external.example.test/gold.json"
    with pytest.raises(RuntimeError, match="invalid metal rate URL"):
        await metal_rates_service.fetch_live_rates(spot_settings)

    assert _RecordingClient.requests == []


async def test_fetch_live_rates_allows_loopback_http(monkeypatch):
    _RecordingClient.last_kwargs = {}
    _RecordingClient.requests = []
    _RecordingClient.status_code = 404
    monkeypatch.setattr(metal_rates_service.httpx, "AsyncClient", _RecordingClient)

    settings = Settings(
        _env_file=None,
        environment="production",
        metal_provider="goodreturns",
        metal_goodreturns_gold_url="http://127.0.0.1:8080/gold.html",
        metal_goodreturns_silver_url="http://localhost:8080/silver.html",
        metal_goodreturns_platinum_url="http://127.0.0.1:8080/platinum.html",
    )
    with pytest.raises(RuntimeError, match="GoodReturns returned 404 for gold rates"):
        await metal_rates_service.fetch_live_rates(settings)

    assert _RecordingClient.requests[0] == "http://127.0.0.1:8080/gold.html"
