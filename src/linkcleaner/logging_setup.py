"""Logging setup with secret redaction."""

from __future__ import annotations

import logging
import re
import sys
from collections.abc import Iterable

_REDACTION_PATTERNS = (
    re.compile(r"(?i)(access_token=)[^&\s]+"),
    re.compile(r"(?i)(authorization:\s*bearer\s+)[^\s]+"),
)
_EXCEPTION_FORMATTER = logging.Formatter()


class SecretRedactingFilter(logging.Filter):
    """Remove configured secrets and common token patterns from log records."""

    def __init__(self, secrets: Iterable[str]) -> None:
        super().__init__()
        self._secrets = tuple(
            sorted({secret for secret in secrets if secret}, key=len, reverse=True)
        )

    def _redact(self, text: str) -> str:
        for secret in self._secrets:
            text = text.replace(secret, "[REDACTED]")
        for pattern in _REDACTION_PATTERNS:
            text = pattern.sub(r"\1[REDACTED]", text)
        return text

    def filter(self, record: logging.LogRecord) -> bool:
        try:
            message = record.getMessage()
        except Exception:  # pragma: no cover - malformed log call
            return True

        redacted = self._redact(message)
        if redacted != message:
            record.msg = redacted
            record.args = ()

        # Exception tracebacks bypass LogRecord.getMessage(), so redact them
        # explicitly before the formatter renders the record.
        if record.exc_info and not record.exc_text:
            try:
                record.exc_text = _EXCEPTION_FORMATTER.formatException(record.exc_info)
            except Exception:  # pragma: no cover - defensive
                record.exc_text = None
        if record.exc_text:
            record.exc_text = self._redact(record.exc_text)
            record.exc_info = None
        if record.stack_info:
            record.stack_info = self._redact(record.stack_info)
        return True


def configure_logging(level_name: str, secrets: Iterable[str]) -> None:
    level = getattr(logging, level_name.upper(), logging.INFO)
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(
        logging.Formatter(
            fmt="%(asctime)s %(levelname)-8s %(name)s: %(message)s",
            datefmt="%Y-%m-%dT%H:%M:%S%z",
        )
    )
    handler.addFilter(SecretRedactingFilter(secrets))

    root = logging.getLogger()
    root.handlers.clear()
    root.setLevel(level)
    root.addHandler(handler)

    # Third-party libraries can be chatty.  Keep them at warning level even in
    # debug mode so tokens or message bodies never end up in logs by accident.
    for name in ("aiohttp", "asyncio", "discord", "nio"):
        logging.getLogger(name).setLevel(logging.WARNING)
