"""Stdlib HTTP Control Plane server exposing /healthz, /readyz, /metrics, and signed /webhook."""

from __future__ import annotations

import hashlib
import hmac
import ipaddress
import json
import os
import re
import socket
import socketserver
import threading
import time
from collections.abc import Iterator, Mapping, Sequence
from contextlib import contextmanager, suppress
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from . import events, health, telemetry

SHUTDOWN_TIMEOUT = 5.0
SERVE_POLL_INTERVAL = 0.1
MAX_BODY_BYTES = 1024 * 1024
REQUEST_TIMEOUT_SECONDS = 5.0
READYZ_CACHE_SECONDS = 5.0
RATE_WINDOW_SECONDS = 1.0
RATE_MAX_REQUESTS = 60
IDEMPOTENCY_WINDOW_SECONDS = 660.0
WEBHOOK_MAX_SKEW_SECONDS = 300
MAX_EVENT_ID_LENGTH = 256
MAX_SEEN_EVENTS = 10000
MAX_RATE_CLIENTS = 10000
MAX_WEBHOOK_LABELS = 64
MAX_ACTIVE_HANDLERS = 128

_EVENT_LABEL_SANITIZE_RE = re.compile(r"[^a-zA-Z0-9_.:-]+")
_DECIMAL_RE = re.compile(r"^[0-9]+$")
_PLACEHOLDER_RE = re.compile(r"<REPLACE_WITH_[^>]+>")


def _is_placeholder_secret(value: str) -> bool:
    return _PLACEHOLDER_RE.fullmatch(value.strip()) is not None


def _sanitize_event_label(event_type: str) -> str:
    cleaned = _EVENT_LABEL_SANITIZE_RE.sub("_", str(event_type or "")).strip("_")
    if not cleaned or len(cleaned) > 128:
        return "other"
    return cleaned


def _unwrap_ip(
    addr: ipaddress.IPv4Address | ipaddress.IPv6Address,
) -> ipaddress.IPv4Address | ipaddress.IPv6Address:
    if isinstance(addr, ipaddress.IPv6Address) and addr.ipv4_mapped is not None:
        return addr.ipv4_mapped
    return addr


def _parse_trusted_proxies(
    raw: str | Sequence[str] | None,
) -> tuple[ipaddress.IPv4Network | ipaddress.IPv6Network, ...]:
    if raw is None:
        return ()
    items = raw.split(",") if isinstance(raw, str) else list(raw)
    networks: list[ipaddress.IPv4Network | ipaddress.IPv6Network] = []
    for entry in items:
        token = str(entry).strip()
        if not token:
            continue
        try:
            networks.append(ipaddress.ip_network(token, strict=False))
        except ValueError:
            continue
    return tuple(networks)


def _ip_in_networks(
    addr: ipaddress.IPv4Address | ipaddress.IPv6Address,
    networks: tuple[ipaddress.IPv4Network | ipaddress.IPv6Network, ...],
) -> bool:
    unwrapped = _unwrap_ip(addr)
    return any(unwrapped in net for net in networks)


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
        auth_token: str | None = None,
        allow_unauthenticated_readyz: bool | None = None,
        trusted_proxies: str | Sequence[str] | None = None,
        max_seen_events: int = MAX_SEEN_EVENTS,
        max_rate_clients: int = MAX_RATE_CLIENTS,
        max_webhook_labels: int = MAX_WEBHOOK_LABELS,
    ) -> None:
        self.repo = Path(repo)
        self.team_root = Path(team_root) if team_root is not None else None
        self.db_path = Path(db_path) if db_path is not None else None
        self.sink = sink if sink is not None else telemetry.TelemetryCollector()
        if signing_key:
            try:
                decoded_key = signing_key.decode("utf-8")
            except UnicodeDecodeError:
                decoded_key = ""
            if decoded_key and _is_placeholder_secret(decoded_key):
                raise ValueError("signing_key must not be a placeholder value")
        secret = signing_key if signing_key else None
        if auth_token is not None and _is_placeholder_secret(str(auth_token)):
            raise ValueError("auth_token must not be a placeholder value")
        if auth_token is None and _is_placeholder_secret(
            os.environ.get("TEAMWORK_CONTROLPLANE_TOKEN", "")
        ):
            raise ValueError("TEAMWORK_CONTROLPLANE_TOKEN must not be a placeholder value")
        if bus is None and self.team_root is not None:
            bus = events.EventBus(
                log_path=self.team_root / "Runtime" / "Events.jsonl",
                secret=secret,
            )
            if secret is not None:
                bus.replay()
        self.bus = bus if bus is not None else events.EventBus(secret=secret)
        self.signing_key = signing_key
        self._auth_token = auth_token
        self._allow_unauthenticated_readyz = allow_unauthenticated_readyz
        self._trusted_proxies = trusted_proxies
        self._max_seen_events = max(1, int(max_seen_events))
        self._max_rate_clients = max(1, int(max_rate_clients))
        self._max_webhook_labels = max(1, int(max_webhook_labels))
        self.stopped = threading.Event()
        self._in_flight = 0
        self._in_flight_lock = threading.Lock()
        self._idle = threading.Event()
        self._idle.set()
        self._seen_events: dict[str, float] = {}
        self._rate_counts: dict[str, tuple[float, int]] = {}
        self._webhook_labels: set[str] = set()
        self._guard_lock = threading.Lock()
        self._ready_lock = threading.Lock()
        self._ready_cond = threading.Condition(self._ready_lock)
        self._ready_inflight = False
        self._ready_cache: dict | None = None
        self._ready_cache_at = 0.0

    @property
    def allow_unauthenticated_readyz(self) -> bool:
        """Return True when /readyz may bypass Bearer auth (never applies to /metrics)."""
        if self._allow_unauthenticated_readyz is not None:
            return bool(self._allow_unauthenticated_readyz)
        return os.environ.get("TEAMWORK_READYZ_UNAUTHENTICATED", "").strip() == "1"

    def auth_token(self) -> str:
        """Return configured Bearer token for /metrics and /readyz, or empty when open."""
        raw = (
            self._auth_token
            if self._auth_token is not None
            else os.environ.get("TEAMWORK_CONTROLPLANE_TOKEN", "")
        )
        token = str(raw).strip()
        if token and _is_placeholder_secret(token):
            raise ValueError("auth_token must not be a placeholder value")
        return token

    def trusted_proxy_networks(
        self,
    ) -> tuple[ipaddress.IPv4Network | ipaddress.IPv6Network, ...]:
        raw = (
            self._trusted_proxies
            if self._trusted_proxies is not None
            else os.environ.get("TEAMWORK_TRUSTED_PROXIES", "")
        )
        return _parse_trusted_proxies(raw)

    def effective_client_ip(self, peer_ip: str, forwarded_for: str = "") -> str:
        """Resolve client IP from X-Forwarded-For only when peer is a trusted proxy."""
        peer = str(peer_ip or "").strip() or "local"
        try:
            peer_addr = _unwrap_ip(ipaddress.ip_address(peer))
        except ValueError:
            return peer
        canonical_peer = str(peer_addr)
        networks = self.trusted_proxy_networks()
        if not networks or not forwarded_for.strip():
            return canonical_peer
        if not _ip_in_networks(peer_addr, networks):
            return canonical_peer
        hops = [part.strip() for part in forwarded_for.split(",") if part.strip()]
        if not hops:
            return canonical_peer
        last_valid: str | None = None
        for hop in reversed(hops):
            try:
                hop_addr = _unwrap_ip(ipaddress.ip_address(hop))
            except ValueError:
                return canonical_peer
            last_valid = str(hop_addr)
            if not _ip_in_networks(hop_addr, networks):
                return last_valid
        return last_valid or canonical_peer

    def remember_event_id(self, event_id: str) -> bool:
        """Return True only for a valid-length delivery not seen inside the dedupe window."""
        if not event_id or len(event_id) > MAX_EVENT_ID_LENGTH:
            return False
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
            while len(self._seen_events) >= self._max_seen_events:
                oldest = next(iter(self._seen_events))
                self._seen_events.pop(oldest, None)
            self._seen_events[event_id] = now
            return True

    def allow_request(self, client_ip: str) -> bool:
        """Bound requests per client inside a fixed window with bounded client state."""
        now = time.monotonic()
        with self._guard_lock:
            expired = [
                key
                for key, (win_start, _cnt) in self._rate_counts.items()
                if now - win_start >= RATE_WINDOW_SECONDS
            ]
            for key in expired:
                self._rate_counts.pop(key, None)
            existing = self._rate_counts.pop(client_ip, None)
            window_start, count = existing if existing is not None else (now, 0)
            if now - window_start >= RATE_WINDOW_SECONDS:
                window_start, count = now, 0
            if count >= RATE_MAX_REQUESTS:
                self._rate_counts[client_ip] = (window_start, count)
                return False
            while len(self._rate_counts) >= self._max_rate_clients:
                oldest = next(iter(self._rate_counts))
                self._rate_counts.pop(oldest, None)
            self._rate_counts[client_ip] = (window_start, count + 1)
            return True

    def webhook_metric_label(self, event_type: str) -> str:
        """Sanitize and bound webhook event label cardinality for Prometheus."""
        candidate = _sanitize_event_label(event_type)
        with self._guard_lock:
            if candidate in self._webhook_labels:
                return candidate
            if len(self._webhook_labels) >= self._max_webhook_labels:
                return "other"
            self._webhook_labels.add(candidate)
            return candidate

    def readyz(self, probe):
        """Cache a dependency probe with single-flight execution outside the lock."""
        now = time.monotonic()
        with self._ready_cond:
            while True:
                if (
                    self._ready_cache is not None
                    and now - self._ready_cache_at < READYZ_CACHE_SECONDS
                ):
                    return self._ready_cache
                if not self._ready_inflight:
                    self._ready_inflight = True
                    break
                self._ready_cond.wait()
                now = time.monotonic()
        try:
            value = probe()
        except BaseException:
            with self._ready_cond:
                self._ready_inflight = False
                self._ready_cond.notify_all()
            raise
        with self._ready_cond:
            self._ready_cache = value
            self._ready_cache_at = time.monotonic()
            self._ready_inflight = False
            self._ready_cond.notify_all()
            return value

    def request_stop(self) -> None:
        """Mark the control plane stopped so new work is no longer accepted."""
        self.stopped.set()

    def record_request(self, path: str) -> None:
        """Count a request with a bounded label set so /metrics is live."""
        name = urlsplit(str(path or "")).path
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


class _ControlPlaneHTTPServer(ThreadingHTTPServer):
    """Hardened ThreadingHTTPServer with daemon threads, pre-spawned shutdown watcher, and bounded handlers."""

    daemon_threads = True
    block_on_close = False
    allow_reuse_address = os.name != "nt"

    def __init__(
        self,
        server_address: tuple[str, int],
        request_handler_class: type[BaseHTTPRequestHandler],
        state: ControlPlaneState,
        max_handlers: int = MAX_ACTIVE_HANDLERS,
    ) -> None:
        self._state = state
        host = str(server_address[0] or "")
        self._is_ipv6 = ":" in host
        self.address_family = socket.AF_INET6 if self._is_ipv6 else socket.AF_INET
        self._handler_slots = threading.BoundedSemaphore(max(1, max_handlers))
        self._handlers_lock = threading.Lock()
        self._active_handlers: set[threading.Thread] = set()
        self._shutdown_requested = threading.Event()
        self._serving = threading.Event()
        self._watcher_done = threading.Event()
        super().__init__(server_address, request_handler_class)
        self._watcher = threading.Thread(target=self._watch_shutdown, daemon=True)
        self._watcher.start()

    def _watch_shutdown(self) -> None:
        self._shutdown_requested.wait()
        if self._serving.is_set() and not self._watcher_done.is_set():
            self.shutdown()

    def serve_forever(self, poll_interval: float = SERVE_POLL_INTERVAL) -> None:
        if self._state.stopped.is_set() or self._shutdown_requested.is_set():
            self._watcher_done.set()
            self._shutdown_requested.set()
            return
        self._serving.set()
        try:
            super().serve_forever(poll_interval=poll_interval)
        finally:
            self._watcher_done.set()
            self._shutdown_requested.set()

    def server_close(self) -> None:
        self._watcher_done.set()
        self._shutdown_requested.set()
        super().server_close()

    def server_bind(self) -> None:
        exclusive = getattr(socket, "SO_EXCLUSIVEADDRUSE", None)
        if os.name == "nt" and exclusive is not None:
            self.socket.setsockopt(socket.SOL_SOCKET, exclusive, 1)
        if self._is_ipv6 and str(self.server_address[0]) == "::" and hasattr(socket, "IPV6_V6ONLY"):
            with suppress(OSError):
                self.socket.setsockopt(socket.IPPROTO_IPV6, socket.IPV6_V6ONLY, 0)
        socketserver.TCPServer.server_bind(self)
        host, port = self.server_address[:2]
        self.server_name = str(host)
        self.server_port = int(port)

    def process_request(self, request: Any, client_address: Any) -> None:
        if self._state.stopped.is_set():
            self.shutdown_request(request)
            return
        if not self._handler_slots.acquire(blocking=False):
            self.shutdown_request(request)
            return
        thread = threading.Thread(
            target=self.process_request_thread,
            args=(request, client_address),
            daemon=True,
        )
        with self._handlers_lock:
            self._active_handlers.add(thread)
        try:
            thread.start()
        except BaseException:
            with self._handlers_lock:
                self._active_handlers.discard(thread)
            self._handler_slots.release()
            self.shutdown_request(request)

    def process_request_thread(self, request: Any, client_address: Any) -> None:
        current = threading.current_thread()
        try:
            super().process_request_thread(request, client_address)
        finally:
            with self._handlers_lock:
                self._active_handlers.discard(current)
            self._handler_slots.release()

    def active_handler_count(self) -> int:
        with self._handlers_lock:
            return len(self._active_handlers)


def begin_shutdown(server: ThreadingHTTPServer, state: ControlPlaneState) -> None:
    """Signal the pre-spawned shutdown watcher without spawning threads in a signal handler."""
    state.request_stop()
    event = getattr(server, "_shutdown_requested", None)
    if isinstance(event, threading.Event):
        event.set()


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
    if not cleaned or not cleaned.isascii():
        return False
    expected = hmac.new(secret, body, hashlib.sha256).hexdigest()
    return hmac.compare_digest(cleaned, expected)


def _read_exact_with_deadline(
    rfile: Any,
    length: int,
    connection: Any,
    timeout: float = REQUEST_TIMEOUT_SECONDS,
) -> bytes:
    if length == 0:
        return b""
    deadline = time.monotonic() + max(0.0, timeout)
    chunks: list[bytes] = []
    remaining = length
    while remaining > 0:
        left = deadline - time.monotonic()
        if left <= 0:
            raise TimeoutError("request body read timed out")
        if connection is not None:
            connection.settimeout(left)
        chunk = rfile.read(min(65536, remaining))
        if not chunk:
            break
        chunks.append(chunk)
        remaining -= len(chunk)
    return b"".join(chunks)


def _is_authorized(handler: Any, state: ControlPlaneState) -> bool:
    expected = state.auth_token()
    if not expected:
        return True
    headers = getattr(handler, "headers", None)
    raw = str(headers.get("Authorization") or "") if headers is not None else ""
    parts = raw.strip().split(None, 1)
    if len(parts) != 2 or parts[0].lower() != "bearer":
        return False
    return hmac.compare_digest(parts[1].encode("utf-8"), expected.encode("utf-8"))


def _header_values(headers: Any, name: str) -> list[str]:
    if headers is None:
        return []
    get_all = getattr(headers, "get_all", None)
    if callable(get_all):
        values = get_all(name)
        return [str(v) for v in values] if values else []
    if isinstance(headers, Mapping):
        target = name.lower()
        out: list[str] = []
        for key, value in headers.items():
            if str(key).lower() != target or value is None:
                continue
            if isinstance(value, (list, tuple)):
                out.extend(str(item) for item in value)
            else:
                out.append(str(value))
        return out
    value = headers.get(name)
    if value is None:
        return []
    if isinstance(value, (list, tuple)):
        return [str(item) for item in value]
    return [str(value)]


def _resolve_client_ip(handler: Any, state: ControlPlaneState) -> str:
    peer = str(getattr(handler, "client_address", ("local", 0))[0])
    raw_values = _header_values(getattr(handler, "headers", None), "X-Forwarded-For")
    forwarded = ", ".join(v for v in raw_values if v)
    return state.effective_client_ip(peer, forwarded)


def _parse_content_length(headers: Any) -> tuple[int | None, str | None]:
    raw_values = _header_values(headers, "Content-Length")
    if not raw_values:
        return 0, None
    if len(raw_values) > 1:
        return None, "multiple_content_length"
    text = raw_values[0].strip()
    if not _DECIMAL_RE.fullmatch(text):
        return None, "invalid_content_length"
    try:
        length = int(text)
    except ValueError:
        return None, "invalid_content_length"
    if length < 0:
        return None, "invalid_content_length"
    return length, None


def make_handler(state: ControlPlaneState) -> type[BaseHTTPRequestHandler]:
    """Bind ``state`` to an HTTP request handler class for ThreadingHTTPServer."""

    class ControlPlaneHandler(BaseHTTPRequestHandler):
        timeout = REQUEST_TIMEOUT_SECONDS
        server_version = "teamwork"
        sys_version = ""

        def version_string(self) -> str:
            return self.server_version

        def log_message(self, format: str, *args: Any) -> None:
            return None

        def _send(self, code: int, content_type: str, body: bytes) -> None:
            try:
                self.send_response(code)
                self.send_header("Content-Type", content_type)
                self.send_header("Content-Length", str(len(body)))
                self.send_header("Cache-Control", "no-store")
                self.send_header("X-Content-Type-Options", "nosniff")
                if getattr(self, "close_connection", False):
                    self.send_header("Connection", "close")
                self.end_headers()
                self.wfile.write(body)
            except (BrokenPipeError, ConnectionResetError):
                self.close_connection = True

        def do_GET(self) -> None:
            if state.stopped.is_set():
                self._send(
                    int(HTTPStatus.SERVICE_UNAVAILABLE), "application/json", b'{"error":"stopping"}'
                )
                return
            raw_path = str(getattr(self, "path", ""))
            route = urlsplit(raw_path).path
            state.record_request(raw_path)
            with state.track_request():
                client = _resolve_client_ip(self, state)
                if not state.allow_request(client):
                    self._send(
                        int(HTTPStatus.TOO_MANY_REQUESTS),
                        "application/json",
                        b'{"error":"rate_limited"}',
                    )
                    return
                if route == "/healthz":
                    self._send(int(HTTPStatus.OK), "application/json", b'{"status":"ok"}')
                    return
                if route == "/readyz":
                    if not state.allow_unauthenticated_readyz and not _is_authorized(self, state):
                        self._send(
                            int(HTTPStatus.UNAUTHORIZED),
                            "application/json",
                            b'{"error":"unauthorized"}',
                        )
                        return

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
                if route == "/metrics":
                    if not _is_authorized(self, state):
                        self._send(
                            int(HTTPStatus.UNAUTHORIZED),
                            "application/json",
                            b'{"error":"unauthorized"}',
                        )
                        return
                    body = state.sink.render_prometheus().encode("utf-8")
                    self._send(int(HTTPStatus.OK), "text/plain; version=0.0.4; charset=utf-8", body)
                    return
                self._send(int(HTTPStatus.NOT_FOUND), "application/json", b'{"error":"not_found"}')

        def do_POST(self) -> None:
            if state.stopped.is_set():
                self._send(
                    int(HTTPStatus.SERVICE_UNAVAILABLE), "application/json", b'{"error":"stopping"}'
                )
                return
            raw_path = str(getattr(self, "path", ""))
            route = urlsplit(raw_path).path
            state.record_request(raw_path)
            with state.track_request():
                if route != "/webhook":
                    self._send(
                        int(HTTPStatus.NOT_FOUND), "application/json", b'{"error":"not_found"}'
                    )
                    return
                client = _resolve_client_ip(self, state)
                if not state.allow_request(client):
                    self._send(
                        int(HTTPStatus.TOO_MANY_REQUESTS),
                        "application/json",
                        b'{"error":"rate_limited"}',
                    )
                    return
                if _header_values(self.headers, "Transfer-Encoding"):
                    self.close_connection = True
                    self._send(
                        int(HTTPStatus.NOT_IMPLEMENTED),
                        "application/json",
                        b'{"error":"transfer_encoding_unsupported"}',
                    )
                    return
                length, length_error = _parse_content_length(self.headers)
                if length_error is not None or length is None:
                    self.close_connection = True
                    self._send(
                        int(HTTPStatus.BAD_REQUEST),
                        "application/json",
                        json.dumps({"error": length_error or "invalid_content_length"}).encode(
                            "utf-8"
                        ),
                    )
                    return
                if length > MAX_BODY_BYTES:
                    self.close_connection = True
                    self._send(
                        int(HTTPStatus.REQUEST_ENTITY_TOO_LARGE),
                        "application/json",
                        b'{"error":"body_too_large"}',
                    )
                    rfile = getattr(self, "rfile", None)
                    if rfile is not None:
                        conn = getattr(self, "connection", None)
                        remaining = min(length, MAX_BODY_BYTES + 65536)
                        deadline = time.monotonic() + 0.5
                        while remaining > 0:
                            left = deadline - time.monotonic()
                            if left <= 0:
                                break
                            if conn is not None and hasattr(conn, "settimeout"):
                                try:
                                    conn.settimeout(left)
                                except OSError:
                                    pass
                            try:
                                chunk = rfile.read(min(remaining, 65536))
                            except (TimeoutError, OSError):
                                break
                            if not chunk:
                                break
                            remaining -= len(chunk)
                    return
                connection = getattr(self, "connection", None)
                try:
                    raw = _read_exact_with_deadline(
                        self.rfile, length, connection, REQUEST_TIMEOUT_SECONDS
                    )
                except (TimeoutError, OSError):
                    self.close_connection = True
                    self._send(
                        int(HTTPStatus.REQUEST_TIMEOUT),
                        "application/json",
                        b'{"error":"request_timeout"}',
                    )
                    return
                if len(raw) != length:
                    self.close_connection = True
                    self._send(
                        int(HTTPStatus.BAD_REQUEST),
                        "application/json",
                        b'{"error":"incomplete_body"}',
                    )
                    return
                signing_key = state.signing_key
                if not signing_key:
                    self._send(
                        int(HTTPStatus.UNAUTHORIZED),
                        "application/json",
                        b'{"error":"missing_signing_key"}',
                    )
                    return
                raw_ts = self.headers.get("X-Teamwork-Timestamp")
                require_ts = os.environ.get("TEAMWORK_REQUIRE_WEBHOOK_TIMESTAMP") == "1"
                signed_body = raw
                if raw_ts is not None or require_ts:
                    ts_text = str(raw_ts or "").strip()
                    if not ts_text or not _DECIMAL_RE.fullmatch(ts_text):
                        self._send(
                            int(HTTPStatus.UNAUTHORIZED),
                            "application/json",
                            b'{"error":"invalid_timestamp"}',
                        )
                        return
                    ts_val = int(ts_text)
                    if abs(int(time.time()) - ts_val) > WEBHOOK_MAX_SKEW_SECONDS:
                        self._send(
                            int(HTTPStatus.UNAUTHORIZED),
                            "application/json",
                            b'{"error":"timestamp_out_of_window"}',
                        )
                        return
                    signed_body = f"{ts_text}.".encode("ascii") + raw
                sig = self.headers.get("X-Teamwork-Signature") or ""
                if not verify_webhook_signature(signed_body, sig, signing_key):
                    self._send(
                        int(HTTPStatus.UNAUTHORIZED),
                        "application/json",
                        b'{"error":"invalid_signature"}',
                    )
                    return
                try:
                    data = json.loads(raw.decode("utf-8"))
                except (ValueError, RecursionError):
                    self._send(
                        int(HTTPStatus.BAD_REQUEST),
                        "application/json",
                        b'{"error":"invalid_json"}',
                    )
                    return
                if not isinstance(data, dict):
                    self._send(
                        int(HTTPStatus.BAD_REQUEST),
                        "application/json",
                        b'{"error":"invalid_json"}',
                    )
                    return
                event_type = str(data.get("event_type") or "webhook.received")
                raw_payload = data.get("payload")
                payload: dict[str, Any] = raw_payload if isinstance(raw_payload, dict) else data
                raw_id = (
                    data.get("event_id") if data.get("event_id") is not None else data.get("id")
                )
                delivery_id = str(raw_id) if raw_id is not None else ""
                if len(delivery_id) > MAX_EVENT_ID_LENGTH:
                    self._send(
                        int(HTTPStatus.BAD_REQUEST),
                        "application/json",
                        b'{"error":"invalid_event_id"}',
                    )
                    return
                if not delivery_id:
                    delivery_id = hashlib.sha256(raw).hexdigest()
                if not state.remember_event_id(delivery_id):
                    self._send(
                        int(HTTPStatus.ACCEPTED),
                        "application/json",
                        json.dumps({"accepted": True, "duplicate": True}).encode("utf-8"),
                    )
                    return
                emitted = state.bus.emit(event_type, payload)
                metric_label = state.webhook_metric_label(event_type)
                state.sink.record_counter("teamwork_webhooks_total", 1.0, {"event": metric_label})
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
    return _ControlPlaneHTTPServer((host, port), make_handler(state), state)
