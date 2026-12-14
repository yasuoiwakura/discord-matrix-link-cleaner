from __future__ import annotations

import logging

from linkcleaner.logging_setup import SecretRedactingFilter


def _record(message: str, exc_info: object = None) -> logging.LogRecord:
    return logging.LogRecord(
        name="test",
        level=logging.ERROR,
        pathname=__file__,
        lineno=1,
        msg=message,
        args=(),
        exc_info=exc_info,
    )


def test_filter_redacts_configured_secrets_and_token_patterns() -> None:
    filter_ = SecretRedactingFilter(["super-secret"])
    record = _record("token=super-secret access_token=abc123 Authorization: Bearer xyz789")

    assert filter_.filter(record) is True
    message = record.getMessage()
    assert "super-secret" not in message
    assert "abc123" not in message
    assert "xyz789" not in message
    assert "[REDACTED]" in message


def test_filter_redacts_exception_tracebacks() -> None:
    filter_ = SecretRedactingFilter(["super-secret"])
    try:
        raise RuntimeError("failed with super-secret")
    except RuntimeError:
        import sys

        record = _record("boom", exc_info=sys.exc_info())

    filter_.filter(record)
    assert record.exc_text is not None
    assert "super-secret" not in record.exc_text
    assert "[REDACTED]" in record.exc_text
