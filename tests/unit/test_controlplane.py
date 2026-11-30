"""Unit: live localhost HTTP Control Plane probes (/healthz, /readyz, /metrics, /webhook)."""

from __future__ import annotations

import hashlib
import hmac
import json
import threading
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

from teamwork.controlplane import ControlPlaneState, create_server
from teamwork.events import EventBus
from teamwork.telemetry import TelemetryCollector


def test_control_plane_endpoints_and_signed_webhook(tmp_path: Path) -> None:
    secret = b"webhook-secret"
    bus = EventBus()
    received: list[dict[str, Any]] = []
    bus.subscribe("ci.completed", lambda ev: received.append(ev))
    sink = TelemetryCollector()
    sink.record_gauge("teamwork_open_tasks", 3.0)

    state = ControlPlaneState(
        repo=tmp_path,
        sink=sink,
        bus=bus,
        signing_key=secret,
    )
    server = create_server(state, host="127.0.0.1", port=0)
    port = server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        base = f"http://127.0.0.1:{port}"
        with urllib.request.urlopen(f"{base}/healthz", timeout=5) as resp:
            assert resp.status == 200
            body = json.loads(resp.read().decode("utf-8"))
            assert body["status"] in ("ok", "degraded")

        with urllib.request.urlopen(f"{base}/readyz", timeout=5) as resp:
            assert resp.status == 200
            assert json.loads(resp.read().decode("utf-8"))["ready"] is True

        with urllib.request.urlopen(f"{base}/metrics", timeout=5) as resp:
            assert resp.status == 200
            assert "teamwork_open_tasks 3" in resp.read().decode("utf-8")

        payload = json.dumps({"event_type": "ci.completed", "payload": {"run": 42}}).encode("utf-8")
        bad_req = urllib.request.Request(
            f"{base}/webhook",
            data=payload,
            headers={"Content-Type": "application/json", "X-Teamwork-Signature": "sha256=bad"},
            method="POST",
        )
        try:
            urllib.request.urlopen(bad_req, timeout=5)
            raise AssertionError("expected 401 on invalid webhook signature")
        except urllib.error.HTTPError as exc:
            assert exc.code == 401
            exc.close()

        sig = "sha256=" + hmac.new(secret, payload, hashlib.sha256).hexdigest()
        good_req = urllib.request.Request(
            f"{base}/webhook",
            data=payload,
            headers={"Content-Type": "application/json", "X-Teamwork-Signature": sig},
            method="POST",
        )
        with urllib.request.urlopen(good_req, timeout=5) as resp:
            assert resp.status == 202
            assert json.loads(resp.read().decode("utf-8"))["accepted"] is True
        assert len(received) == 1
        assert received[0]["payload"] == {"run": 42}
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)
