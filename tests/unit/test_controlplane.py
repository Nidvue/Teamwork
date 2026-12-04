"""Unit: live localhost HTTP Control Plane probes and serve hardening."""

from __future__ import annotations

import hashlib
import hmac
import json
import threading
import urllib.error
import urllib.request
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

import pytest

from teamwork import health
from teamwork.controlplane import ControlPlaneState, create_server
from teamwork.events import EventBus
from teamwork.telemetry import TelemetryCollector


@contextmanager
def _running_server(state: ControlPlaneState) -> Iterator[str]:
    server = create_server(state, host="127.0.0.1", port=0)
    port = server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{port}"
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)


def _send(req: urllib.request.Request) -> tuple[int, bytes]:
    try:
        with urllib.request.urlopen(req, timeout=5) as resp:
            return resp.status, resp.read()
    except urllib.error.HTTPError as exc:
        try:
            return exc.code, exc.read()
        finally:
            exc.close()


def _get(base: str, path: str) -> tuple[int, bytes]:
    return _send(urllib.request.Request(f"{base}{path}", method="GET"))


def _post(base: str, path: str, data: bytes, headers: dict[str, str]) -> tuple[int, bytes]:
    req = urllib.request.Request(f"{base}{path}", data=data, headers=headers, method="POST")
    return _send(req)


def test_healthz_is_process_only_liveness(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    def forbidden(*args: Any, **kwargs: Any) -> health.HealthReport:
        raise AssertionError("healthz must not call run_health_check")

    monkeypatch.setattr(health, "run_health_check", forbidden)
    state = ControlPlaneState(repo=tmp_path)
    with _running_server(state) as base:
        code, body = _get(base, "/healthz")
    assert code == 200
    assert json.loads(body) == {"status": "ok"}


@pytest.mark.parametrize(
    ("status", "expected_code", "expected_ready"),
    [
        (health.STATUS_OK, 200, True),
        (health.STATUS_DEGRADED, 503, False),
        (health.STATUS_FAIL, 503, False),
    ],
)
def test_readyz_is_dependency_aware(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    status: str,
    expected_code: int,
    expected_ready: bool,
) -> None:
    def stub(*args: Any, **kwargs: Any) -> health.HealthReport:
        return health.HealthReport(status=status, checks=())

    monkeypatch.setattr(health, "run_health_check", stub)
    state = ControlPlaneState(repo=tmp_path)
    with _running_server(state) as base:
        code, body = _get(base, "/readyz")
    assert code == expected_code
    assert json.loads(body) == {"ready": expected_ready, "status": status}


@pytest.mark.parametrize("signing_key", [None, b""])
def test_webhook_rejects_missing_signing_key(tmp_path: Path, signing_key: bytes | None) -> None:
    state = ControlPlaneState(repo=tmp_path, signing_key=signing_key)
    payload = b'{"event_type":"ci.completed","payload":{}}'
    with _running_server(state) as base:
        code, body = _post(
            base,
            "/webhook",
            payload,
            {"Content-Type": "application/json", "X-Teamwork-Signature": "sha256=deadbeef"},
        )
    assert code == 401
    assert json.loads(body) == {"error": "missing_signing_key"}


def test_webhook_rejects_bad_signature(tmp_path: Path) -> None:
    state = ControlPlaneState(repo=tmp_path, signing_key=b"secret")
    payload = b'{"event_type":"ci.completed","payload":{}}'
    with _running_server(state) as base:
        code, body = _post(
            base,
            "/webhook",
            payload,
            {"Content-Type": "application/json", "X-Teamwork-Signature": "sha256=bad"},
        )
    assert code == 401
    assert json.loads(body) == {"error": "invalid_signature"}


def test_webhook_accepts_valid_signature(tmp_path: Path) -> None:
    secret = b"secret"
    bus = EventBus()
    received: list[dict[str, Any]] = []
    bus.subscribe("ci.completed", lambda ev: received.append(ev))
    state = ControlPlaneState(repo=tmp_path, bus=bus, signing_key=secret)
    payload = json.dumps({"event_type": "ci.completed", "payload": {"run": 42}}).encode("utf-8")
    sig = "sha256=" + hmac.new(secret, payload, hashlib.sha256).hexdigest()
    with _running_server(state) as base:
        code, body = _post(
            base,
            "/webhook",
            payload,
            {"Content-Type": "application/json", "X-Teamwork-Signature": sig},
        )
    assert code == 202
    assert json.loads(body)["accepted"] is True
    assert len(received) == 1
    assert received[0]["payload"] == {"run": 42}


def test_a_signed_webhook_is_persisted_for_replay(tmp_path: Path) -> None:
    """An accepted event must survive the process that accepted it (T-0061)."""
    secret = b"secret"
    team = tmp_path / "team"
    state = ControlPlaneState(repo=tmp_path, team_root=team, signing_key=secret)
    payload = json.dumps({"event_type": "ci.completed", "payload": {"run": 43}}).encode("utf-8")
    sig = "sha256=" + hmac.new(secret, payload, hashlib.sha256).hexdigest()
    with _running_server(state) as base:
        code, _body = _post(
            base,
            "/webhook",
            payload,
            {"Content-Type": "application/json", "X-Teamwork-Signature": sig},
        )
    assert code == 202
    log = team / "Runtime" / "Events.jsonl"
    assert log.is_file()
    replayed = EventBus(log_path=log).replay()
    assert [event["payload"] for event in replayed] == [{"run": 43}]


def test_metrics_returns_200(tmp_path: Path) -> None:
    sink = TelemetryCollector()
    sink.record_gauge("teamwork_open_tasks", 3.0)
    state = ControlPlaneState(repo=tmp_path, sink=sink)
    with _running_server(state) as base:
        code, body = _get(base, "/metrics")
    assert code == 200
    assert "teamwork_open_tasks 3" in body.decode("utf-8")


def test_unknown_path_returns_404(tmp_path: Path) -> None:
    state = ControlPlaneState(repo=tmp_path, signing_key=b"secret")
    with _running_server(state) as base:
        get_code, get_body = _get(base, "/does-not-exist")
        post_code, post_body = _post(base, "/does-not-exist", b"{}", {})
    assert get_code == 404
    assert json.loads(get_body) == {"error": "not_found"}
    assert post_code == 404
    assert json.loads(post_body) == {"error": "not_found"}
