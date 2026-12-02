"""Unit: stdlib OTLP HTTP exporter verdicts against a local collector."""

from __future__ import annotations

import json
import threading
from collections.abc import Iterator
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, HTTPServer
from typing import Any

import pytest

from teamwork.otlp import OTLPExporter


@pytest.fixture(autouse=True)
def _direct_localhost(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in (
        "HTTP_PROXY",
        "http_proxy",
        "HTTPS_PROXY",
        "https_proxy",
        "ALL_PROXY",
        "all_proxy",
    ):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("no_proxy", "127.0.0.1,localhost")


def _handler(state: dict[str, Any], status: int) -> type[BaseHTTPRequestHandler]:
    class CaptureHandler(BaseHTTPRequestHandler):
        def do_POST(self) -> None:
            length = int(self.headers.get("Content-Length", "0"))
            state["path"] = self.path
            state["body"] = self.rfile.read(length)
            state["headers"] = {key.lower(): value for key, value in self.headers.items()}
            self.send_response(status)
            self.end_headers()

        def log_message(self, fmt: str, *args: Any) -> None:
            return

    return CaptureHandler


@contextmanager
def _server(handler: type[BaseHTTPRequestHandler]) -> Iterator[str]:
    server = HTTPServer(("127.0.0.1", 0), handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{server.server_address[1]}"
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)


def test_export_posts_json_document_and_returns_ok() -> None:
    state: dict[str, Any] = {}
    document = {"resourceMetrics": [{"scopeMetrics": []}]}
    with _server(_handler(state, 200)) as base:
        verdict = OTLPExporter(f"{base}/v1/metrics").export(document)
    assert verdict["ok"] is True
    assert verdict["status"] == 200
    assert "reason" in verdict
    assert state["path"] == "/v1/metrics"
    assert json.loads(state["body"].decode("utf-8")) == document
    assert state["headers"]["content-type"] == "application/json"


def test_export_returns_failed_verdict_on_server_error() -> None:
    state: dict[str, Any] = {}
    with _server(_handler(state, 500)) as base:
        verdict = OTLPExporter(base).export({"x": 1})
    assert verdict["ok"] is False
    assert verdict["status"] == 500
    assert "reason" in verdict


def test_export_returns_failed_verdict_on_unreachable_endpoint() -> None:
    verdict = OTLPExporter("http://127.0.0.1:1/v1/metrics", timeout=0.5).export({"x": 1})
    assert verdict["ok"] is False
    assert verdict["status"] == 0
    assert "reason" in verdict


def test_export_returns_failed_verdict_on_empty_endpoint() -> None:
    verdict = OTLPExporter("").export({"x": 1})
    assert verdict["ok"] is False
    assert verdict["status"] == 0
    assert "reason" in verdict


def test_export_merges_custom_headers() -> None:
    state: dict[str, Any] = {}
    with _server(_handler(state, 200)) as base:
        verdict = OTLPExporter(base, headers={"X-Trace-Id": "T-0053"}).export({"x": 1})
    assert verdict["ok"] is True
    assert state["headers"]["x-trace-id"] == "T-0053"
    assert state["headers"]["content-type"] == "application/json"
