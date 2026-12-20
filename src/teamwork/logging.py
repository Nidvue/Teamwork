"""Structured JSON logging built only from the standard library."""

from __future__ import annotations

import contextvars
import datetime
import json
import logging
import os
import re
import secrets
import sys
import threading
from collections.abc import Mapping
from contextlib import suppress
from typing import Any, TextIO

_LEVELS = frozenset({"CRITICAL", "ERROR", "WARNING", "INFO", "DEBUG", "NOTSET"})
_SECRET_MARKERS = (
    "KEY",
    "TOKEN",
    "SECRET",
    "PASSWORD",
    "DSN",
    "URL",
    "URI",
    "AUTH",
    "CREDENTIAL",
    "COOKIE",
    "BEARER",
)
_URL_CRED_RE = re.compile(r"([A-Za-z][A-Za-z0-9+.-]*://)([^\s/@]+@)")
_REDACTED = "<redacted>"
_LOGGERS: tuple[str, ...] = ("teamwork", "teamwork.logging")

_sink: TextIO | None = None
_min_level: int = logging.INFO
_write_lock = threading.Lock()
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
    global _sink, _min_level
    name = level.upper() if isinstance(level, str) else ""
    if name not in _LEVELS:
        raise ValueError(f"unknown logging level: {level!r}")
    numeric = int(getattr(logging, name))
    for logger_name in _LOGGERS:
        logging.getLogger(logger_name).setLevel(numeric)
    _min_level = numeric
    _sink = sink


def new_correlation_id() -> str:
    """Return a fresh sixteen-character hex correlation id."""
    return secrets.token_hex(8)


def _redact_string(value: str) -> str:
    return _URL_CRED_RE.sub(r"\1<redacted>@", value)


def _redact_value(value: Any, seen: set[int]) -> Any:
    if value is None or isinstance(value, (bool, int, float)):
        return value
    if isinstance(value, str):
        return _redact_string(value)
    if isinstance(value, Mapping):
        obj_id = id(value)
        if obj_id in seen:
            return "<cycle>"
        seen.add(obj_id)
        try:
            return {
                str(name): _REDACTED if _is_secret_name(str(name)) else _redact_value(item, seen)
                for name, item in value.items()
            }
        finally:
            seen.discard(obj_id)
    if isinstance(value, list):
        obj_id = id(value)
        if obj_id in seen:
            return "<cycle>"
        seen.add(obj_id)
        try:
            return [_redact_value(item, seen) for item in value]
        finally:
            seen.discard(obj_id)
    if isinstance(value, tuple):
        obj_id = id(value)
        if obj_id in seen:
            return "<cycle>"
        seen.add(obj_id)
        try:
            return tuple(_redact_value(item, seen) for item in value)
        finally:
            seen.discard(obj_id)
    return _redact_string(str(value))


def _redact(fields: dict[str, Any]) -> dict[str, Any]:
    seen: set[int] = {id(fields)}
    return {
        name: _REDACTED if _is_secret_name(name) else _redact_value(value, seen)
        for name, value in fields.items()
    }


def _is_secret_name(name: str) -> bool:
    upper = name.upper()
    return any(marker in upper for marker in _SECRET_MARKERS)


def _level_value(level: str) -> int:
    name = level.upper() if isinstance(level, str) else ""
    if name in _LEVELS:
        return int(getattr(logging, name))
    return logging.INFO


def emit(
    event: str,
    *,
    level: str = "INFO",
    correlation_id: str | None = None,
    trace_id: str | None = None,
    parent_id: str | None = None,
    **fields: Any,
) -> dict[str, Any]:
    """Write exactly one JSON line to the configured sink when at or above _min_level."""
    level_name = level.upper() if isinstance(level, str) else str(level)
    record: dict[str, Any] = {
        "ts": datetime.datetime.now(datetime.UTC).replace(microsecond=0).isoformat(),
        "level": level_name,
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
    if _level_value(level_name) < _min_level:
        return record
    with suppress(Exception):
        encoded = json.dumps(record, sort_keys=True, ensure_ascii=False) + "\n"
        with _write_lock:
            stream = _sink if _sink is not None else sys.stderr
            stream.write(encoded)
            stream.flush()
    return record
