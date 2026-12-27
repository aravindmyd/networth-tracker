"""Regression tests for redacting sensitive query parameters from uvicorn access logs."""

from __future__ import annotations

import logging

import pytest

from wealthtracker.security import (
    AccessLogRedactionFilter,
    install_access_log_redaction_filter,
    redact_sensitive_query_params,
)


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("/reset-password?token=raw-reset-secret", "/reset-password?token=[REDACTED]"),
        (
            "/reset-password?foo=1&token=raw-reset-secret&bar=2",
            "/reset-password?foo=1&token=[REDACTED]&bar=2",
        ),
        ("/reset-password?TOKEN=raw-reset-secret", "/reset-password?TOKEN=[REDACTED]"),
        ("/reset-password?%74oken=raw-reset-secret", "/reset-password?%74oken=[REDACTED]"),
        ("/reset-password?%2574oken=raw-reset-secret", "/reset-password?%2574oken=[REDACTED]"),
        ("/reset-password??token=raw-reset-secret", "/reset-password??token=[REDACTED]"),
        ("/reset-password?foo=1?token=raw-reset-secret", "/reset-password?foo=1?token=[REDACTED]"),
        (
            "/reset-password?token=first&token=second",
            "/reset-password?token=[REDACTED]&token=[REDACTED]",
        ),
        ("/reset-password?token=", "/reset-password?token=[REDACTED]"),
        ("/reset-password?token=secret-1;keep=yes", "/reset-password?token=[REDACTED];keep=yes"),
        ("/reset-password?token=secret-1#section", "/reset-password?token=[REDACTED]#section"),
        (
            "/oauth/authorize?client_id=cid&code=auth-code&state=csrf-state&code_verifier=pkce",
            "/oauth/authorize?client_id=cid&code=[REDACTED]&state=[REDACTED]&code_verifier=[REDACTED]",
        ),
        ("/api/v1/assets?page=2&sort=name", "/api/v1/assets?page=2&sort=name"),
        ("/health", "/health"),
        ("/reset-password?token=[REDACTED]", "/reset-password?token=[REDACTED]"),
    ],
)
def test_redact_sensitive_query_params(raw: str, expected: str) -> None:
    assert redact_sensitive_query_params(raw) == expected


def test_access_log_filter_redacts_uvicorn_5_tuple_record() -> None:
    raw_token = "s3cr3t-reset-token-abc123"
    record = logging.LogRecord(
        name="uvicorn.access",
        level=logging.INFO,
        pathname=__file__,
        lineno=1,
        msg='%s - "%s %s HTTP/%s" %d',
        args=("127.0.0.1:54321", "GET", f"/reset-password?token={raw_token}", "1.1", 200),
        exc_info=None,
    )

    log_filter = AccessLogRedactionFilter()
    assert log_filter.filter(record) is True
    assert isinstance(record.args, tuple)
    assert len(record.args) == 5
    assert record.args[2] == "/reset-password?token=[REDACTED]"
    formatted = record.getMessage()
    assert raw_token not in formatted
    assert "/reset-password?token=[REDACTED]" in formatted


def test_access_log_filter_redacts_preformatted_message() -> None:
    raw_token = "preformatted-secret-token"
    record = logging.LogRecord(
        name="uvicorn.access",
        level=logging.INFO,
        pathname=__file__,
        lineno=1,
        msg=f'127.0.0.1:54321 - "GET /reset-password?token={raw_token} HTTP/1.1" 200',
        args=(),
        exc_info=None,
    )

    assert AccessLogRedactionFilter().filter(record) is True
    formatted = record.getMessage()
    assert raw_token not in formatted
    assert "/reset-password?token=[REDACTED]" in formatted


def test_access_log_filter_redacts_dict_args() -> None:
    raw_token = "dict-arg-secret-token"
    record = logging.LogRecord(
        name="uvicorn.access",
        level=logging.INFO,
        pathname=__file__,
        lineno=1,
        msg="%(method)s %(path)s",
        args={"method": "GET", "path": f"/reset-password?token={raw_token}"},
        exc_info=None,
    )

    assert AccessLogRedactionFilter().filter(record) is True
    formatted = record.getMessage()
    assert raw_token not in formatted
    assert "/reset-password?token=[REDACTED]" in formatted


def test_install_access_log_redaction_filter_is_idempotent() -> None:
    logger_name = "test.uvicorn.access.redaction"
    target = logging.getLogger(logger_name)
    target.filters.clear()
    try:
        install_access_log_redaction_filter(logger_name)
        install_access_log_redaction_filter(logger_name)
        matching = [f for f in target.filters if isinstance(f, AccessLogRedactionFilter)]
        assert len(matching) == 1
    finally:
        target.filters.clear()


def test_access_log_filter_preserves_uvicorn_access_formatter() -> None:
    from uvicorn.logging import AccessFormatter

    raw_token = "formatter-secret-token"
    record = logging.LogRecord(
        name="uvicorn.access",
        level=logging.INFO,
        pathname=__file__,
        lineno=1,
        msg='%s - "%s %s HTTP/%s" %d',
        args=("127.0.0.1:54321", "GET", f"/reset-password?token={raw_token}", "1.1", 200),
        exc_info=None,
    )

    assert AccessLogRedactionFilter().filter(record) is True
    formatter = AccessFormatter(
        fmt='%(client_addr)s - "%(request_line)s" %(status_code)s',
        use_colors=False,
    )
    output = formatter.format(record)
    assert raw_token not in output
    assert "/reset-password?token=[REDACTED]" in output
    assert "200 OK" in output


def test_dictconfig_preserves_installed_access_log_redaction_filter() -> None:
    import logging.config

    logger_name = "test.uvicorn.access.dictconfig"
    target = logging.getLogger(logger_name)
    target.filters.clear()
    try:
        install_access_log_redaction_filter(logger_name)
        logging.config.dictConfig(
            {
                "version": 1,
                "disable_existing_loggers": False,
                "loggers": {
                    logger_name: {
                        "level": "INFO",
                        "propagate": False,
                    }
                },
            }
        )
        matching = [f for f in target.filters if isinstance(f, AccessLogRedactionFilter)]
        assert len(matching) == 1
    finally:
        target.filters.clear()
