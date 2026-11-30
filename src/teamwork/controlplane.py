"""Stdlib HTTP Control Plane server exposing /healthz, /readyz, /metrics, and signed /webhook."""

from __future__ import annotations

import hashlib
import hmac
import json
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

from . import events, health, telemetry


class ControlPlaneState:
    """Shared runtime state served by the HTTP control plane."""

    def __init__(
        self,
        repo: Path,
        team_root: Path | None = None,
        db_path: Path | None = None,
        sink: telemetry.TelemetryCollector | None = None,
        bus: events.EventBus | None = None,
        signing_key: bytes | None = None,
    ) -> None:
        self.repo = Path(repo)
        self.team_root = Path(team_root) if team_root is not None else None
        self.db_path = Path(db_path) if db_path is not None else None
        self.sink = sink if sink is not None else telemetry.TelemetryCollector()
        self.bus = bus if bus is not None else events.EventBus()
        self.signing_key = signing_key


def verify_webhook_signature(body: bytes, header_sig: str, secret: bytes) -> bool:
    """Verify ``sha256=<hex>`` HMAC signature on an incoming webhook payload."""
    cleaned = (header_sig or "").strip()
    if cleaned.startswith("sha256="):
        cleaned = cleaned[7:]
    if not cleaned:
        return False
    expected = hmac.new(secret, body, hashlib.sha256).hexdigest()
    return hmac.compare_digest(cleaned, expected)


def make_handler(state: ControlPlaneState) -> type[BaseHTTPRequestHandler]:
    """Bind ``state`` to an HTTP request handler class for ThreadingHTTPServer."""

    class ControlPlaneHandler(BaseHTTPRequestHandler):
        def log_message(self, format: str, *args: Any) -> None:
            return None

        def _send(self, code: int, content_type: str, body: bytes) -> None:
            self.send_response(code)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self) -> None:
            if self.path == "/healthz":
                report = health.run_health_check(
                    repo=state.repo, team_root=state.team_root, db_path=state.db_path
                )
                code = (
                    HTTPStatus.SERVICE_UNAVAILABLE
                    if report.status == health.STATUS_FAIL
                    else HTTPStatus.OK
                )
                self._send(int(code), "application/json", report.to_json().encode("utf-8"))
                return
            if self.path == "/readyz":
                report = health.run_health_check(
                    repo=state.repo, team_root=state.team_root, db_path=state.db_path
                )
                ready = report.status != health.STATUS_FAIL
                code = HTTPStatus.OK if ready else HTTPStatus.SERVICE_UNAVAILABLE
                payload = json.dumps({"ready": ready, "status": report.status}).encode("utf-8")
                self._send(int(code), "application/json", payload)
                return
            if self.path == "/metrics":
                body = state.sink.render_prometheus().encode("utf-8")
                self._send(int(HTTPStatus.OK), "text/plain; version=0.0.4", body)
                return
            self._send(int(HTTPStatus.NOT_FOUND), "application/json", b'{"error":"not_found"}')

        def do_POST(self) -> None:
            if self.path != "/webhook":
                self._send(int(HTTPStatus.NOT_FOUND), "application/json", b'{"error":"not_found"}')
                return
            length = int(self.headers.get("Content-Length") or "0")
            raw = self.rfile.read(length)
            if state.signing_key is not None:
                sig = self.headers.get("X-Teamwork-Signature") or ""
                if not verify_webhook_signature(raw, sig, state.signing_key):
                    self._send(
                        int(HTTPStatus.UNAUTHORIZED),
                        "application/json",
                        b'{"error":"invalid_signature"}',
                    )
                    return
            try:
                data = json.loads(raw.decode("utf-8"))
            except ValueError:
                self._send(
                    int(HTTPStatus.BAD_REQUEST),
                    "application/json",
                    b'{"error":"invalid_json"}',
                )
                return
            event_type = str(data.get("event_type") or "webhook.received")
            payload = data.get("payload") if isinstance(data.get("payload"), dict) else data
            emitted = state.bus.emit(event_type, payload)
            state.sink.record_counter("teamwork_webhooks_total", 1.0, {"event": event_type})
            resp = json.dumps({"accepted": True, "event_type": emitted["event_type"]}).encode(
                "utf-8"
            )
            self._send(int(HTTPStatus.ACCEPTED), "application/json", resp)

    return ControlPlaneHandler


def create_server(
    state: ControlPlaneState,
    host: str = "127.0.0.1",
    port: int = 0,
) -> ThreadingHTTPServer:
    """Create a bound ThreadingHTTPServer ready to serve enterprise control-plane probes."""
    return ThreadingHTTPServer((host, port), make_handler(state))
