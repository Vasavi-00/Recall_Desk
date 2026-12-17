"""Structured logging with request ID correlation and secret redaction."""

from __future__ import annotations

import contextvars
import json
import logging
import re
import sys
from datetime import datetime, timezone
from typing import Any


request_id_var: contextvars.ContextVar[str] = contextvars.ContextVar("request_id", default="-")

_SECRET_PATTERNS = [
    re.compile(r"(gsk_[A-Za-z0-9_\-]{8,})"),
    re.compile(r"(hsk_[A-Za-z0-9_\-]{8,})"),
    re.compile(r"(Bearer\s+[A-Za-z0-9\._\-]{8,})", re.IGNORECASE),
    re.compile(r"(api[_-]?key\s*[:=]\s*['\"]?)([^'\"\s,}]+)", re.IGNORECASE),
]


def redact_secrets(text: str) -> str:
    """Scrub API keys and bearer tokens from log strings and safe error messages."""
    if not text:
        return text
    sanitized = text
    for pattern in _SECRET_PATTERNS:
        if pattern.groups == 2:
            sanitized = pattern.sub(r"\1[REDACTED]", sanitized)
        else:
            sanitized = pattern.sub("[REDACTED]", sanitized)
    return sanitized


class StructuredLogFormatter(logging.Formatter):
    """Formats log records as single-line structured JSON."""

    def format(self, record: logging.LogRecord) -> str:
        payload: dict[str, Any] = {
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "request_id": request_id_var.get("-"),
            "message": redact_secrets(record.getMessage()),
        }
        extra_fields = getattr(record, "extra_fields", None)
        if isinstance(extra_fields, dict):
            for key, value in extra_fields.items():
                if any(s in key.lower() for s in ("secret", "password", "token", "api_key")):
                    payload[key] = "[REDACTED]"
                elif isinstance(value, str):
                    payload[key] = redact_secrets(value)
                else:
                    payload[key] = value
        if record.exc_info:
            payload["exception"] = redact_secrets(self.formatException(record.exc_info))
        return json.dumps(payload, default=str)


def configure_logging(level: str = "INFO") -> None:
    """Configure root logger for RecallDesk."""
    root = logging.getLogger("recalldesk")
    if root.handlers:
        return
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(StructuredLogFormatter())
    root.addHandler(handler)
    root.setLevel(getattr(logging, level.upper(), logging.INFO))
    root.propagate = False


def get_logger(name: str) -> logging.Logger:
    """Return a namespaced RecallDesk logger."""
    configure_logging()
    return logging.getLogger(f"recalldesk.{name}")
