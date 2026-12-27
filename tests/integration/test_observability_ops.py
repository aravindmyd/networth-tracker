"""Operational readiness, request ids, error tracking hook and scheduler alert tests."""

from __future__ import annotations

import http.client
import json
import logging
import os
import re
import socket
import subprocess
import sys
import time
from pathlib import Path

import httpx
import pytest
import yaml
from fastapi import FastAPI, Request

from wealthtracker import main as main_module
from wealthtracker.auth.rate_limit import RateLimitUnavailableError
from wealthtracker.config import Settings
from wealthtracker.jobs import scheduler as scheduler_module
from wealthtracker.observability import (
    RequestObservabilityMiddleware,
    get_request_id,
    validate_request_id,
)
from wealthtracker.security import security_middleware

PROJECT_ROOT = Path(__file__).resolve().parents[2]


async def test_health_and_ready_probes_happy_and_failures(client, monkeypatch, caplog):
    health = await client.get("/health")
    assert health.status_code == 200
    assert health.json()["status"] == "ok"
    assert validate_request_id(health.headers["x-request-id"]) is not None

    ready = await client.get("/ready", headers={"X-Request-ID": "ready-ok-1"})
    assert ready.status_code == 200
    assert ready.headers["x-request-id"] == "ready-ok-1"
    assert ready.headers["cache-control"] == "no-store"
    assert ready.headers["x-content-type-options"] == "nosniff"
    assert ready.headers["x-frame-options"] == "DENY"
    body = ready.json()
    assert body["status"] == "ready"
    assert body["checks"] == {"database": "ok", "rate_limit_store": "ok"}
    assert body["app"] == "Wealth Tracker"

    async def broken_database(_timeout: float) -> None:
        raise RuntimeError("postgres password=db-secret-token")

    monkeypatch.setattr(main_module, "check_database", broken_database)
    caplog.set_level(logging.WARNING)
    db_failed = await client.get("/ready")
    assert db_failed.status_code == 503
    assert db_failed.headers["retry-after"] == "1"
    assert db_failed.headers["cache-control"] == "no-store"
    assert db_failed.json()["status"] == "not_ready"
    assert db_failed.json()["checks"] == {
        "database": "unavailable",
        "rate_limit_store": "ok",
    }
    assert "db-secret-token" not in db_failed.text
    assert "Readiness database check failed (RuntimeError)" in caplog.text
    assert "db-secret-token" not in caplog.text

    async def healthy_database(_timeout: float) -> None:
        return None

    async def broken_store() -> None:
        raise RateLimitUnavailableError("Rate limiting is temporarily unavailable.")

    monkeypatch.setattr(main_module, "check_database", healthy_database)
    monkeypatch.setattr(main_module, "ping_rate_limit_store", broken_store)
    store_failed = await client.get("/ready")
    assert store_failed.status_code == 503
    assert store_failed.json()["checks"] == {
        "database": "ok",
        "rate_limit_store": "unavailable",
    }

    async def slow_store() -> None:
        raise TimeoutError

    monkeypatch.setattr(main_module, "ping_rate_limit_store", slow_store)
    timed_out = await client.get("/ready")
    assert timed_out.status_code == 503
    assert timed_out.json()["checks"]["rate_limit_store"] == "unavailable"


async def test_database_probe_uses_real_sqlite_select_one(tmp_path, monkeypatch):
    from sqlalchemy.ext.asyncio import create_async_engine

    from wealthtracker.observability import check_database

    engine = create_async_engine(f"sqlite+aiosqlite:///{tmp_path / 'ready.db'}")
    monkeypatch.setattr("wealthtracker.db.get_engine", lambda: engine)
    await check_database(timeout_seconds=2.0)
    await engine.dispose()

    class BrokenConnection:
        async def __aenter__(self):
            raise RuntimeError("database unavailable")

        async def __aexit__(self, *_args):
            return False

    class BrokenEngine:
        def connect(self):
            return BrokenConnection()

    monkeypatch.setattr("wealthtracker.db.get_engine", lambda: BrokenEngine())
    with pytest.raises(RuntimeError, match="database unavailable"):
        await check_database(timeout_seconds=1.0)


async def test_ready_respects_production_https_guardrail():
    production = Settings(
        _env_file=None,
        environment="production",
        force_https=True,
        secret_key="s" * 40,
        public_base_url="https://wealth.example.com",
    )
    application = FastAPI()

    @application.get("/ready")
    async def ready() -> dict[str, str]:
        return {"status": "ready"}

    application.middleware("http")(security_middleware(production))
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=application), base_url="http://wealth.example.com"
    ) as c:
        redirect = await c.get("/ready")
        assert redirect.status_code == 307
        assert redirect.headers["location"] == "https://wealth.example.com/ready"
        assert redirect.headers["cache-control"] == "no-store"
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=application), base_url="https://wealth.example.com"
    ) as c:
        secure = await c.get("/ready")
        assert secure.status_code == 200
        assert secure.headers["cache-control"] == "no-store"
        csp = secure.headers["content-security-policy"]
        assert "default-src 'self'" in csp
        assert "frame-ancestors 'none'" in csp


async def test_real_app_request_id_access_log_and_query_redaction(client, caplog):
    caplog.set_level(logging.INFO, logger="wealthtracker.access")
    response = await client.get(
        "/api/v1/networth", headers={"X-Request-ID": "real-req-123"}
    )
    assert response.status_code == 401
    assert response.headers["x-request-id"] == "real-req-123"
    assert response.headers["cache-control"] == "no-store"
    records = [r for r in caplog.records if r.name == "wealthtracker.access"]
    assert records
    latest = records[-1]
    assert latest.event == "http_request"
    assert latest.request_id == "real-req-123"
    assert latest.method == "GET"
    assert latest.path == "/api/v1/networth"
    assert latest.status == 401
    assert latest.duration_ms >= 0

    caplog.clear()
    reset = await client.get(
        "/reset-password?token=super-secret-reset-token",
        headers={"X-Request-ID": "reset-req-1"},
    )
    assert reset.status_code == 200
    assert reset.headers["x-request-id"] == "reset-req-1"
    access_records = [r for r in caplog.records if r.name == "wealthtracker.access"]
    assert access_records[-1].path == "/reset-password"
    assert "super-secret-reset-token" not in caplog.text
    assert "token=" not in caplog.text

    generated = await client.get("/health", headers={"X-Request-ID": "bad id"})
    assert validate_request_id(generated.headers["x-request-id"]) is not None
    assert generated.headers["x-request-id"] != "bad id"


async def test_security_middleware_error_hook_is_safe_and_failure_tolerant(
    monkeypatch, caplog
):
    captured: list[dict[str, object]] = []

    async def fake_report(settings, exc, *, method=None, path=None, status=500, request_id=None, transport=None):
        captured.append(
            {
                "error_type": type(exc).__name__,
                "request_id": request_id,
                "method": method,
                "path": path,
                "status": status,
            }
        )
        return True

    monkeypatch.setattr("wealthtracker.security.report_unhandled_error", fake_report)
    settings = Settings(_env_file=None, environment="development")
    application = FastAPI()
    application.middleware("http")(security_middleware(settings))
    application.add_middleware(RequestObservabilityMiddleware)

    @application.post("/api/v1/boom")
    async def boom(request: Request) -> dict[str, str]:
        await request.body()
        raise RuntimeError("password=body-secret email=user@example.com")

    caplog.set_level(logging.INFO)
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=application), base_url="http://test"
    ) as c:
        response = await c.post(
            "/api/v1/boom?token=query-secret",
            content=b'{"password":"body-secret","email":"user@example.com"}',
            headers={"Content-Type": "application/json", "X-Request-ID": "err-req-1"},
        )
    assert response.status_code == 500
    error_body = response.json()
    assert error_body["error"]["code"] == "internal_error"
    assert error_body["error"]["message"] == "Internal server error"
    assert error_body["detail"] == "Internal server error"
    assert error_body["error"]["request_id"] == "err-req-1"
    assert response.headers["x-request-id"] == "err-req-1"
    assert response.headers["cache-control"] == "no-store"
    assert response.headers["x-content-type-options"] == "nosniff"
    assert response.headers["x-frame-options"] == "DENY"
    assert captured == [
        {
            "error_type": "RuntimeError",
            "request_id": "err-req-1",
            "method": "POST",
            "path": "/api/v1/boom",
            "status": 500,
        }
    ]
    assert "api_error request_id=err-req-1 status=500 code=internal_error" in caplog.text
    assert "exception=RuntimeError" in caplog.text
    for secret in ("body-secret", "query-secret", "user@example.com"):
        assert secret not in response.text
        assert secret not in caplog.text
    assert get_request_id() is None

    # A failing tracking hook must not escape or strip security headers from the 500.
    async def raising_hook(*_args, **_kwargs):
        raise RuntimeError("hook-secret-down")

    monkeypatch.setattr("wealthtracker.security.report_unhandled_error", raising_hook)
    caplog.clear()
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=application), base_url="http://test"
    ) as c:
        failed_hook = await c.post(
            "/api/v1/boom", content=b"{}", headers={"Content-Type": "application/json"}
        )
    assert failed_hook.status_code == 500
    assert failed_hook.headers["x-frame-options"] == "DENY"
    assert "Error tracking hook failed (RuntimeError)" in caplog.text
    assert "hook-secret-down" not in caplog.text


async def test_scheduler_job_failures_alert_and_never_raise(monkeypatch, caplog):
    class DummySession:
        async def __aenter__(self):
            return object()

        async def __aexit__(self, *_args):
            return False

    def dummy_session_factory():
        return lambda: DummySession()

    async def failing_runner(*_args, **_kwargs):
        raise RuntimeError("secret database details")

    alerts: list[dict[str, object]] = []

    async def fake_alert(settings, *, source, event, summary, details=None, transport=None, timeout=None):
        alerts.append(
            {
                "source": source,
                "event": event,
                "summary": summary,
                "details": details,
            }
        )
        return True

    monkeypatch.setattr(scheduler_module, "session_factory", dummy_session_factory)
    monkeypatch.setattr(scheduler_module, "send_alert", fake_alert)
    monkeypatch.setattr(
        scheduler_module.metal_rates_service, "refresh_metal_rates", failing_runner
    )
    monkeypatch.setattr(
        scheduler_module.history_service, "generate_auto_snapshots", failing_runner
    )
    monkeypatch.setattr(
        scheduler_module.reminders_service, "run_daily_reminders", failing_runner
    )
    monkeypatch.setattr(
        scheduler_module.investments_service, "run_monthly_investments", failing_runner
    )
    settings = Settings(_env_file=None)
    caplog.set_level(logging.ERROR)
    await scheduler_module.run_metal_rate_refresh(settings)
    await scheduler_module.run_month_end_snapshot(settings)
    await scheduler_module.run_reminders(settings)
    await scheduler_module.run_monthly_investments(settings)

    assert [alert["source"] for alert in alerts] == ["scheduler"] * 4
    assert [alert["event"] for alert in alerts] == ["job_failed"] * 4
    assert [alert["details"]["job"] for alert in alerts] == [
        "daily_metal_rate_refresh",
        "month_end_snapshot",
        "send_reminders",
        "monthly_investments",
    ]
    assert all(alert["details"]["error_type"] == "RuntimeError" for alert in alerts)
    assert "secret database details" not in caplog.text
    assert all("secret database details" not in str(alert) for alert in alerts)

    async def broken_alert(*_args, **_kwargs):
        raise RuntimeError("alert endpoint down")

    monkeypatch.setattr(scheduler_module, "send_alert", broken_alert)
    caplog.clear()
    caplog.set_level(logging.WARNING)
    await scheduler_module.run_metal_rate_refresh(settings)
    assert "Scheduler alert delivery failed (RuntimeError)" in caplog.text
    assert "alert endpoint down" not in caplog.text


async def test_ready_checks_run_concurrently_and_share_one_deadline(client, monkeypatch):
    import asyncio

    async def slow_database(_timeout: float) -> None:
        await asyncio.sleep(0.15)

    async def slow_store() -> None:
        await asyncio.sleep(0.15)

    monkeypatch.setattr(main_module, "check_database", slow_database)
    monkeypatch.setattr(main_module, "ping_rate_limit_store", slow_store)
    start = time.monotonic()
    response = await client.get("/ready")
    elapsed = time.monotonic() - start
    assert response.status_code == 200
    assert response.json()["checks"] == {"database": "ok", "rate_limit_store": "ok"}
    assert elapsed < 0.27  # concurrent (~0.15s) not sequential (~0.30s)

    started: list[str] = []

    async def hanging_database(_timeout: float) -> None:
        started.append("database")
        await asyncio.sleep(5)

    async def hanging_store() -> None:
        started.append("rate_limit_store")
        await asyncio.sleep(5)

    monkeypatch.setattr(main_module, "check_database", hanging_database)
    monkeypatch.setattr(main_module, "ping_rate_limit_store", hanging_store)
    monkeypatch.setattr(main_module.settings, "readiness_timeout_seconds", 0.06)
    start = time.monotonic()
    timed_out = await client.get("/ready")
    elapsed = time.monotonic() - start
    assert timed_out.status_code == 503
    assert timed_out.json()["checks"] == {
        "database": "unavailable",
        "rate_limit_store": "unavailable",
    }
    # Both probes start concurrently, and the whole response is bounded by one deadline.
    assert set(started) == {"database", "rate_limit_store"}
    assert elapsed < 0.35


async def test_ready_trailing_slash_is_no_store_redirect(client):
    response = await client.get("/ready/", follow_redirects=False)
    assert response.status_code in {307, 308}
    assert response.headers["location"].endswith("/ready")
    assert response.headers["cache-control"] == "no-store"


def _free_loopback_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def test_production_healthcheck_commands_succeed_with_forwarded_header_against_real_app(tmp_path):
    compose = yaml.safe_load((PROJECT_ROOT / "docker-compose.yml").read_text(encoding="utf-8"))
    healthcheck = compose["services"]["app"]["healthcheck"]
    assert healthcheck["timeout"] == "15s"
    compose_test = healthcheck["test"]
    assert compose_test[:2] == ["CMD", "python"]
    compose_command = compose_test[3]
    dockerfile = (PROJECT_ROOT / "Dockerfile").read_text(encoding="utf-8")
    assert "--timeout=15s" in dockerfile
    match = re.search(r"^    CMD (\[.*\])$", dockerfile, re.MULTILINE)
    assert match
    docker_command = json.loads(match.group(1))[2]
    for command in (compose_command, docker_command):
        assert "/ready" in command
        assert "X-Forwarded-Proto" in command
        assert "WT_READINESS_TIMEOUT_SECONDS" in command
        assert "timeout=t" in command

    db_path = tmp_path / "prod-healthcheck.db"
    env = {key: value for key, value in os.environ.items() if not key.startswith("WT_")}
    env.update(
        {
            "PYTHONPATH": str(PROJECT_ROOT / "src")
            + (os.pathsep + env["PYTHONPATH"] if env.get("PYTHONPATH") else ""),
            "WT_ENVIRONMENT": "production",
            "WT_DATABASE_URL": f"sqlite+aiosqlite:///{db_path}",
            "WT_AUTO_CREATE_TABLES": "false",
            "WT_SECRET_KEY": "s" * 64,
            "WT_PUBLIC_BASE_URL": "https://wealth.example.test",
            "WT_FORCE_HTTPS": "true",
            "WT_SESSION_COOKIE_SECURE": "true",
            "WT_METAL_SCHEDULER_ENABLED": "false",
            "WT_RATE_LIMIT_REDIS_URL": "",
            "WT_MCP_ENABLED": "false",
            "WT_UPLOADS_DIR": str(tmp_path / "uploads"),
            "WT_READINESS_TIMEOUT_SECONDS": "2",
            "WT_ERROR_TRACKING_DSN": "",
            "WT_ERROR_TRACKING_WEBHOOK_URL": "",
            "WT_ALERT_WEBHOOK_URL": "",
            "FORWARDED_ALLOW_IPS": "127.0.0.1",
        }
    )
    migrate = subprocess.run(
        [sys.executable, "-m", "wealthtracker", "migrate"],
        cwd=tmp_path,
        env=env,
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert migrate.returncode == 0, migrate.stderr
    port = _free_loopback_port()
    proc = subprocess.Popen(
        [
            sys.executable,
            "-m",
            "uvicorn",
            "wealthtracker.main:app",
            "--host",
            "127.0.0.1",
            "--port",
            str(port),
            "--proxy-headers",
            "--forwarded-allow-ips",
            "127.0.0.1",
            "--no-access-log",
        ],
        cwd=tmp_path,
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
    )

    def request(path: str, headers: dict[str, str] | None = None):
        connection = http.client.HTTPConnection("127.0.0.1", port, timeout=3)
        try:
            connection.request("GET", path, headers=headers or {})
            response = connection.getresponse()
            body = response.read()
            response_headers = {key.lower(): value for key, value in response.getheaders()}
            return response.status, body, response_headers
        finally:
            connection.close()

    try:
        deadline = time.monotonic() + 20
        last_error: Exception | None = None
        while time.monotonic() < deadline:
            if proc.poll() is not None:
                output = proc.stdout.read() if proc.stdout else ""
                raise AssertionError(f"uvicorn exited early ({proc.returncode}): {output}")
            try:
                status, body, headers = request(
                    "/ready", {"X-Forwarded-Proto": "https"}
                )
                if status == 200:
                    break
            except OSError as exc:
                last_error = exc
            time.sleep(0.1)
        else:
            raise AssertionError(f"production server did not become ready: {last_error}")
        assert status == 200, body
        ready_body = json.loads(body)
        assert ready_body["status"] == "ready"
        assert ready_body["checks"] == {"database": "ok", "rate_limit_store": "ok"}
        assert headers["cache-control"] == "no-store"

        # Plain loopback HTTP without trusted forwarded header still redirects (guardrail
        # intact) and the redirect is no-store.
        direct_status, _, direct_headers = request("/ready")
        assert direct_status == 307
        assert direct_headers["location"].startswith("https://")
        assert direct_headers["location"].endswith("/ready")
        assert direct_headers["cache-control"] == "no-store"

        # Run the exact Compose and Dockerfile healthcheck commands against the real
        # production server (only the test loopback port is substituted).
        for command in (compose_command, docker_command):
            test_command = command.replace("127.0.0.1:8000", f"127.0.0.1:{port}")
            result = subprocess.run(
                [sys.executable, "-c", test_command],
                cwd=tmp_path,
                env=env,
                capture_output=True,
                text=True,
                timeout=10,
            )
            assert result.returncode == 0, (result.stdout, result.stderr)
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=10)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait(timeout=10)


async def test_ready_cancellation_cancels_inner_probes_promptly(monkeypatch):
    import asyncio

    started: set[str] = set()
    cancelled: set[str] = set()
    both_started = asyncio.Event()

    async def slow_database(_timeout: float) -> None:
        started.add("database")
        if len(started) == 2:
            both_started.set()
        try:
            await asyncio.sleep(30)
        except asyncio.CancelledError:
            cancelled.add("database")
            raise

    async def slow_store() -> None:
        started.add("rate_limit_store")
        if len(started) == 2:
            both_started.set()
        try:
            await asyncio.sleep(30)
        except asyncio.CancelledError:
            cancelled.add("rate_limit_store")
            raise

    monkeypatch.setattr(main_module, "check_database", slow_database)
    monkeypatch.setattr(main_module, "ping_rate_limit_store", slow_store)
    request_task = asyncio.create_task(main_module.readiness())
    await asyncio.wait_for(both_started.wait(), timeout=2)
    request_task.cancel()
    start = time.monotonic()
    with pytest.raises(asyncio.CancelledError):
        await request_task
    elapsed = time.monotonic() - start
    assert elapsed < 1.0
    assert cancelled == {"database", "rate_limit_store"}
