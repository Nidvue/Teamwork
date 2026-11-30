"""Structured JSON logging built only from the standard library."""

from __future__ import annotations

import contextvars
import datetime
import json
import logging
import os
import secrets
import sys
from contextlib import suppress
from typing import Any, TextIO

_LEVELS = frozenset({"CRITICAL", "ERROR", "WARNING", "INFO", "DEBUG", "NOTSET"})
_SECRET_MARKERS = ("KEY", "TOKEN", "SECRET", "PASSWORD")
_REDACTED = "<redacted>"
_LOGGERS: tuple[str, ...] = ("teamwork", "teamwork.logging")

_sink: TextIO | None = None
_correlation: contextvars.ContextVar[str] = contextvars.ContextVar(
    "teamwork_correlation_id", default=""
)


def configure_from_env() -> None:
    """Apply the operator log level once at a process entry point."""
    configure(os.environ.get("TEAMWORK_LOG_LEVEL", "INFO"))


def bind_correlation(correlation_id: str | None = None) -> str:
    """Bind a correlation id to this context and return it."""
    value = correlation_id if correlation_id is not None else new_correlation_id()
    _correlation.set(value)
    return value


def configure(level: str = "INFO", sink: TextIO | None = None) -> None:
    """Set the process-wide minimum level and the JSON line sink."""
    global _sink
    name = level.upper() if isinstance(level, str) else ""
    if name not in _LEVELS:
        raise ValueError(f"unknown logging level: {level!r}")
    numeric = int(getattr(logging, name))
    for logger_name in _LOGGERS:
        logging.getLogger(logger_name).setLevel(numeric)
    _sink = sink


def new_correlation_id() -> str:
    """Return a fresh sixteen-character hex correlation id."""
    return secrets.token_hex(8)


def _redact(fields: dict[str, Any]) -> dict[str, Any]:
    return {name: _REDACTED if _is_secret_name(name) else value for name, value in fields.items()}


def _is_secret_name(name: str) -> bool:
    upper = name.upper()
    return any(marker in upper for marker in _SECRET_MARKERS)


def emit(
    event: str,
    *,
    level: str = "INFO",
    correlation_id: str | None = None,
    trace_id: str | None = None,
    parent_id: str | None = None,
    **fields: Any,
) -> dict[str, Any]:
    """Write exactly one JSON line to the configured sink and return the record."""
    record: dict[str, Any] = {
        "ts": datetime.datetime.now(datetime.UTC).replace(microsecond=0).isoformat(),
        "level": level.upper() if isinstance(level, str) else str(level),
        "event": event,
        "correlation_id": correlation_id
        if correlation_id is not None
        else (_correlation.get() or new_correlation_id()),
        "fields": _redact(fields),
    }
    if trace_id is not None:
        record["trace_id"] = trace_id
    if parent_id is not None:
        record["parent_id"] = parent_id
    with suppress(Exception):
        stream = _sink if _sink is not None else sys.stderr
        stream.write(json.dumps(record, sort_keys=True, ensure_ascii=False) + "\n")
        stream.flush()
    return record
