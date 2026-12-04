"""Stdlib HTTP Control Plane server exposing /healthz, /readyz, /metrics, and signed /webhook."""

from __future__ import annotations

import hashlib
import hmac
import json
import os
import threading
import time
from collections.abc import Iterator
from contextlib import contextmanager
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

from . import events, health, telemetry

SHUTDOWN_TIMEOUT = 5.0
SERVE_POLL_INTERVAL = 0.1
MAX_BODY_BYTES = 1024 * 1024
REQUEST_TIMEOUT_SECONDS = 5.0
READYZ_CACHE_SECONDS = 5.0
RATE_WINDOW_SECONDS = 1.0
RATE_MAX_REQUESTS = 60
IDEMPOTENCY_WINDOW_SECONDS = 600.0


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
        if bus is None and self.team_root is not None:
            bus = events.EventBus(log_path=self.team_root / "Runtime" / "Events.jsonl")
        self.bus = bus if bus is not None else events.EventBus()
        self.signing_key = signing_key
        self.stopped = threading.Event()
        self._in_flight = 0
        self._in_flight_lock = threading.Lock()
        self._idle = threading.Event()
        self._idle.set()
        self._seen_events: dict[str, float] = {}
        self._rate_counts: dict[str, tuple[float, int]] = {}
        self._guard_lock = threading.Lock()
        self._ready_cache: dict | None = None
        self._ready_cache_at = 0.0

    def remember_event_id(self, event_id: str) -> bool:
        """Return True only for a delivery not seen inside the dedupe window."""
        now = time.monotonic()
        with self._guard_lock:
            stale = [
                key
                for key, seen_at in self._seen_events.items()
                if now - seen_at > IDEMPOTENCY_WINDOW_SECONDS
            ]
            for key in stale:
                self._seen_events.pop(key, None)
            if event_id in self._seen_events:
                return False
            self._seen_events[event_id] = now
            return True

    def allow_request(self, client_ip: str) -> bool:
        """Bound requests per client inside a fixed window."""
        now = time.monotonic()
        with self._guard_lock:
            window_start, count = self._rate_counts.get(client_ip, (now, 0))
            if now - window_start >= RATE_WINDOW_SECONDS:
                window_start, count = now, 0
            if count >= RATE_MAX_REQUESTS:
                return False
            self._rate_counts[client_ip] = (window_start, count + 1)
            return True

    def readyz(self, probe):
        """Cache a dependency probe for a short window so polling stays cheap."""
        now = time.monotonic()
        if self._ready_cache is not None and now - self._ready_cache_at < READYZ_CACHE_SECONDS:
            return self._ready_cache
        value = probe()
        self._ready_cache = value
        self._ready_cache_at = now
        return value

    def request_stop(self) -> None:
        """Mark the control plane stopped so new work is no longer accepted."""
        self.stopped.set()

    def record_request(self, path: str) -> None:
        """Count a request with a bounded label set so /metrics is live."""
        name = path.split("?", 1)[0]
        label = (
            name.lstrip("/") if name in ("/healthz", "/readyz", "/metrics", "/webhook") else "other"
        )
        self.sink.record_counter("teamwork_requests_total", 1.0, {"path": label})

    @contextmanager
    def track_request(self) -> Iterator[None]:
        """Count an in-flight request so shutdown can drain it within a bound."""
        with self._in_flight_lock:
            self._in_flight += 1
            self._idle.clear()
            self.sink.record_gauge("teamwork_in_flight", float(self._in_flight))
        try:
            yield
        finally:
            with self._in_flight_lock:
                self._in_flight -= 1
                self.sink.record_gauge("teamwork_in_flight", float(self._in_flight))
                if self._in_flight == 0:
                    self._idle.set()

    def drain(self, timeout: float = SHUTDOWN_TIMEOUT) -> bool:
        """Wait for in-flight requests; return False when the bound expires."""
        deadline = time.monotonic() + max(0.0, timeout)
        while True:
            with self._in_flight_lock:
                if self._in_flight == 0:
                    return True
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                return False
            self._idle.wait(remaining)


def begin_shutdown(server: ThreadingHTTPServer, state: ControlPlaneState) -> None:
    """Ask serve_forever to stop from a helper thread, safe inside a signal handler."""
    state.request_stop()
    threading.Thread(target=server.shutdown, daemon=True).start()


def finish_shutdown(
    server: ThreadingHTTPServer,
    state: ControlPlaneState,
    timeout: float = SHUTDOWN_TIMEOUT,
) -> bool:
    """Drain in-flight requests within the bound, then close the listener."""
    drained = state.drain(timeout)
    server.server_close()
    return drained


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
            if state.stopped.is_set():
                self._send(
                    int(HTTPStatus.SERVICE_UNAVAILABLE), "application/json", b'{"error":"stopping"}'
                )
                return
            state.record_request(str(getattr(self, "path", "")))
            with state.track_request():
                if self.path == "/healthz":
                    self._send(int(HTTPStatus.OK), "application/json", b'{"status":"ok"}')
                    return
                if self.path == "/readyz":

                    def probe() -> dict:
                        report = health.run_health_check(
                            repo=state.repo,
                            team_root=state.team_root,
                            db_path=state.db_path,
                            skip_git_check=os.environ.get("TEAMWORK_SKIP_GIT_CHECK") == "1",
                        )
                        return {
                            "ready": report.status == health.STATUS_OK,
                            "status": report.status,
                        }

                    value = state.readyz(probe)
                    code = HTTPStatus.OK if value["ready"] else HTTPStatus.SERVICE_UNAVAILABLE
                    self._send(int(code), "application/json", json.dumps(value).encode("utf-8"))
                    return
                if self.path == "/metrics":
                    body = state.sink.render_prometheus().encode("utf-8")
                    self._send(int(HTTPStatus.OK), "text/plain; version=0.0.4", body)
                    return
                self._send(int(HTTPStatus.NOT_FOUND), "application/json", b'{"error":"not_found"}')

        def do_POST(self) -> None:
            if state.stopped.is_set():
                self._send(
                    int(HTTPStatus.SERVICE_UNAVAILABLE), "application/json", b'{"error":"stopping"}'
                )
                return
            state.record_request(str(getattr(self, "path", "")))
            with state.track_request():
                if self.path != "/webhook":
                    self._send(
                        int(HTTPStatus.NOT_FOUND), "application/json", b'{"error":"not_found"}'
                    )
                    return
                client = getattr(self, "client_address", ("local", 0))[0]
                if not state.allow_request(str(client)):
                    self._send(
                        int(HTTPStatus.TOO_MANY_REQUESTS),
                        "application/json",
                        b'{"error":"rate_limited"}',
                    )
                    return
                connection = getattr(self, "connection", None)
                if connection is not None:
                    connection.settimeout(REQUEST_TIMEOUT_SECONDS)
                try:
                    length = int(self.headers.get("Content-Length") or "0")
                except (TypeError, ValueError):
                    self._send(
                        int(HTTPStatus.BAD_REQUEST),
                        "application/json",
                        b'{"error":"invalid_content_length"}',
                    )
                    return
                if length < 0 or length > MAX_BODY_BYTES:
                    rfile = getattr(self, "rfile", None)
                    if rfile is not None and length > 0:
                        try:
                            rfile.read(min(length, MAX_BODY_BYTES + 1))
                        except OSError:
                            pass
                    self._send(
                        int(HTTPStatus.REQUEST_ENTITY_TOO_LARGE),
                        "application/json",
                        b'{"error":"body_too_large"}',
                    )
                    return
                raw = self.rfile.read(length)
                signing_key = state.signing_key
                if not signing_key:
                    self._send(
                        int(HTTPStatus.UNAUTHORIZED),
                        "application/json",
                        b'{"error":"missing_signing_key"}',
                    )
                    return
                sig = self.headers.get("X-Teamwork-Signature") or ""
                if not verify_webhook_signature(raw, sig, signing_key):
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
                delivery_id = str(data.get("event_id") or data.get("id") or "")
                if delivery_id and not state.remember_event_id(delivery_id):
                    self._send(
                        int(HTTPStatus.ACCEPTED),
                        "application/json",
                        json.dumps({"accepted": True, "duplicate": True}).encode("utf-8"),
                    )
                    return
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
