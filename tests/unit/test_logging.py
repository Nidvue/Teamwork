"""Owner: developer. Layer: unit. Area: logging."""

from __future__ import annotations

import datetime
import io
import json
import logging as stdlib_logging
import os
import subprocess
import sys
from collections.abc import Iterator
from pathlib import Path
from typing import Any, TextIO, cast

import pytest

from teamwork import logging as event_log
from teamwork import mcp

_LOGGER_NAMES = ("teamwork", "teamwork.logging")


@pytest.fixture(autouse=True)
def reset_logging() -> Iterator[None]:
    original = {name: stdlib_logging.getLogger(name).level for name in _LOGGER_NAMES}
    event_log.configure()
    yield
    event_log.configure()
    for name, level in original.items():
        stdlib_logging.getLogger(name).setLevel(level)


def test_configure_sets_level_and_sink() -> None:
    sink = io.StringIO()
    event_log.configure("DEBUG", sink)
    for name in _LOGGER_NAMES:
        assert stdlib_logging.getLogger(name).level == stdlib_logging.DEBUG
    record = event_log.emit("probe", level="DEBUG", detail=1)
    assert record["level"] == "DEBUG"
    assert json.loads(sink.getvalue().splitlines()[0]) == record


def test_configure_reset_returns_to_current_stderr(capsys: pytest.CaptureFixture[str]) -> None:
    event_log.configure("WARNING", io.StringIO())
    event_log.configure()
    for name in _LOGGER_NAMES:
        assert stdlib_logging.getLogger(name).level == stdlib_logging.INFO
    event_log.emit("after-reset")
    captured = capsys.readouterr()
    assert "after-reset" in captured.err
    assert captured.out == ""


@pytest.mark.parametrize("bad", ["NOPE", "", "debug ", "trace"])
def test_invalid_level_raises_and_preserves_state(bad: str) -> None:
    sink = io.StringIO()
    event_log.configure("DEBUG", sink)
    with pytest.raises(ValueError):
        event_log.configure(bad)
    assert stdlib_logging.getLogger("teamwork").level == stdlib_logging.DEBUG
    event_log.emit("still-configured")
    assert len(sink.getvalue().splitlines()) == 1


def test_new_correlation_id_shape_and_uniqueness() -> None:
    ids = [event_log.new_correlation_id() for _ in range(64)]
    assert all(len(value) == 16 for value in ids)
    assert all(int(value, 16) >= 0 for value in ids)
    assert len(set(ids)) == len(ids)


def test_emit_returns_record_and_writes_one_line() -> None:
    sink = io.StringIO()
    event_log.configure(sink=sink)
    record = event_log.emit("ping", alpha=1, beta="two")
    assert isinstance(record, dict)
    assert set(record) == {"ts", "level", "event", "correlation_id", "fields"}
    assert record["event"] == "ping"
    assert record["level"] == "INFO"
    assert record["fields"] == {"alpha": 1, "beta": "two"}
    assert len(record["correlation_id"]) == 16
    timestamp = datetime.datetime.fromisoformat(str(record["ts"]))
    assert timestamp.tzinfo == datetime.UTC
    lines = sink.getvalue().splitlines()
    assert len(lines) == 1
    assert json.loads(lines[0]) == record


def test_emit_accepts_explicit_correlation_id_and_level() -> None:
    sink = io.StringIO()
    event_log.configure(sink=sink)
    record = event_log.emit("custom", level="warning", correlation_id="abc123", note="kept")
    assert record["correlation_id"] == "abc123"
    assert record["level"] == "WARNING"
    assert json.loads(sink.getvalue()) == record


def test_secret_named_fields_are_redacted() -> None:
    sink = io.StringIO()
    event_log.configure(sink=sink)
    record = event_log.emit(
        "connect",
        api_key="k",
        AuthToken="t",
        client_secret="s",
        PASSWORD="p",
        monkey="m",
        harmless="visible",
    )
    assert record["fields"] == {
        "api_key": "<redacted>",
        "AuthToken": "<redacted>",
        "client_secret": "<redacted>",
        "PASSWORD": "<redacted>",
        "monkey": "<redacted>",
        "harmless": "visible",
    }
    assert json.loads(sink.getvalue())["fields"] == record["fields"]
    assert "visible" in sink.getvalue()


class BrokenSink:
    def __init__(self, error: Exception) -> None:
        self.error = error

    def write(self, text: str) -> int:
        raise self.error

    def flush(self) -> None:
        raise self.error


@pytest.mark.parametrize(
    "error", [OSError("closed"), ValueError("bad"), TypeError("bad"), RuntimeError("bad")]
)
def test_sink_failure_does_not_raise(error: Exception) -> None:
    event_log.configure(sink=cast(TextIO, BrokenSink(error)))
    record = event_log.emit("unwritable", detail="still returned")
    assert record["event"] == "unwritable"
    assert record["fields"] == {"detail": "still returned"}


def test_emit_with_unserializable_field_does_not_raise() -> None:
    sink = io.StringIO()
    event_log.configure(sink=sink)
    record = event_log.emit("odd", payload=object())
    assert record["event"] == "odd"
    logged = json.loads(sink.getvalue())
    assert logged["event"] == "odd"
    assert isinstance(logged["fields"]["payload"], str)


def test_import_has_no_output_or_files(tmp_path: Path) -> None:
    src = Path(event_log.__file__).resolve().parents[1]
    env = dict(os.environ)
    env["PYTHONPATH"] = str(src)
    code = (
        "import os,sys;"
        "before=sorted(os.listdir('.'));"
        "import teamwork.logging;"
        "after=sorted(os.listdir('.'));"
        "sys.exit(0 if before==after else 3)"
    )
    run = subprocess.run(
        [sys.executable, "-c", code],
        cwd=tmp_path,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert run.returncode == 0, run.stderr
    assert run.stdout == ""
    assert run.stderr == ""


def test_serve_logs_each_request_without_changing_response_bytes(tmp_path: Path) -> None:
    server = mcp.MCPServer(tmp_path / "project")
    sink = io.StringIO()
    event_log.configure(sink=sink)
    requests = [
        '{"jsonrpc":"2.0","id":1,"method":"ping"}',
        "{broken",
        '{"jsonrpc":"2.0","id":2,"method":"tools/call","params":'
        '{"name":"nope","arguments":{"api_key":"HIDDEN-TOKEN"}}}',
    ]
    expected: list[dict[str, Any]] = [
        server.handle(json.loads(requests[0])),
        server.handle(json.loads(requests[2])),
    ]
    try:
        json.loads(requests[1])
    except ValueError as exc:
        parse_response = mcp._rpc_error(None, mcp.PARSE_ERROR, f"parse error: {exc}")
    else:
        raise AssertionError("bad JSON was accepted")
    expected.insert(1, parse_response)
    encoded = [json.dumps(item, sort_keys=True, ensure_ascii=False) + "\n" for item in expected]

    output = io.StringIO()
    assert server.serve(io.StringIO("\n".join(requests) + "\n"), output) == 0
    assert output.getvalue() == "".join(encoded)

    records = [json.loads(line) for line in sink.getvalue().splitlines()]
    assert len(records) == len(requests)
    assert [item["event"] for item in records] == ["mcp.request"] * len(requests)
    assert [item["fields"]["method"] for item in records] == [
        "ping",
        "<parse_error>",
        "tools/call",
    ]
    assert [item["fields"]["status"] for item in records] == ["ok", "error", "error"]
    ids = [item["correlation_id"] for item in records]
    assert len(set(ids)) == len(ids)
    assert "HIDDEN-TOKEN" not in sink.getvalue()
