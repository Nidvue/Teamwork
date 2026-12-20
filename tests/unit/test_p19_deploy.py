"""Unit: P-0019 container hardening and bounded graceful shutdown.

Owner: release-engineer. Task: T-0004. Docker is not installed on the authoring
host, so image properties are asserted statically and the real build is gated in
CI; the shutdown path is executed here against a loopback-only server.
"""

from __future__ import annotations

import os
import socket
import sys
import threading
import time
from pathlib import Path

import pytest

from teamwork import controlplane

ROOT = Path(__file__).resolve().parents[2]


def test_dockerignore_excludes_every_secret_shape() -> None:
    patterns = (ROOT / ".dockerignore").read_text(encoding="utf-8").splitlines()
    for pattern in (
        ".env",
        ".env.*",
        "*.pem",
        "*.key",
        "*.p12",
        "Runtime/",
        "*.db",
        "*.sqlite*",
    ):
        assert pattern in patterns


def test_dockerfile_declares_healthcheck_and_oci_labels() -> None:
    dockerfile = (ROOT / "Dockerfile").read_text(encoding="utf-8")
    assert "HEALTHCHECK" in dockerfile
    assert "teamwork health --skip-git-check" in dockerfile
    for label in (
        "org.opencontainers.image.title",
        "org.opencontainers.image.description",
        "org.opencontainers.image.license",
        "org.opencontainers.image.source",
    ):
        assert label in dockerfile
    assert "USER tw" in dockerfile


def test_compose_declares_volumes_limits_and_hardening() -> None:
    compose = (ROOT / "docker-compose.yml").read_text(encoding="utf-8")
    for fragment in (
        "teamwork-pi:/srv/teamwork/.pi",
        "/srv/teamwork/project:ro",
        "mem_limit:",
        "cpus:",
        "pids_limit:",
        "no-new-privileges:true",
        "cap_drop:",
        "read_only: true",
        "tmpfs:",
        "127.0.0.1:8765:8765",
    ):
        assert fragment in compose


def test_ci_container_gate_and_inert_registry_workflow() -> None:
    ci = (ROOT / ".github/workflows/ci.yml").read_text(encoding="utf-8")
    for fragment in (
        "docker build",
        "hadolint",
        "trivy",
        "/healthz",
        "/readyz",
        "docker compose down",
    ):
        assert fragment in ci
    ghcr = (ROOT / ".github/workflows/ghcr.yml").read_text(encoding="utf-8")
    assert '- "v*"' in ghcr
    assert "workflow_dispatch" not in ghcr
    assert "platforms: linux/amd64,linux/arm64" in ghcr


def test_begin_shutdown_stops_a_live_server_within_a_bound(tmp_path: Path) -> None:
    state = controlplane.ControlPlaneState(repo=tmp_path, signing_key=b"test-key")
    server = controlplane.create_server(state, host="127.0.0.1", port=0)
    worker = threading.Thread(
        target=server.serve_forever,
        kwargs={"poll_interval": controlplane.SERVE_POLL_INTERVAL},
        daemon=True,
    )
    worker.start()
    deadline = time.monotonic() + 2.0
    while time.monotonic() < deadline:
        try:
            with socket.create_connection(server.server_address, timeout=0.1):
                break
        except OSError:
            time.sleep(0.02)
    controlplane.begin_shutdown(server, state)
    worker.join(timeout=3.0)
    assert not worker.is_alive()
    assert state.stopped.is_set()
    assert controlplane.finish_shutdown(server, state)


def test_drain_respects_the_bound_when_a_request_is_in_flight(tmp_path: Path) -> None:
    state = controlplane.ControlPlaneState(repo=tmp_path)
    with state.track_request():
        assert state.drain(0.05) is False
    assert state.drain(0.05) is True


def test_sigterm_handler_is_installed_before_the_listener_binds(monkeypatch) -> None:
    import argparse
    import signal as signal_module

    from teamwork.commands import enterprise

    order: list[str] = []
    handlers: list = []

    class FakeServer:
        server_address = ("127.0.0.1", 8765)
        timeout = 0.1

        def handle_request(self) -> None:
            order.append("serve")
            handlers[0](signal_module.SIGTERM, None)

    def fake_create_server(state, host, port):
        order.append("bind")
        return FakeServer()

    def fake_signal(sig, handler):
        order.append("handler")
        handlers.append(handler)
        return signal_module.SIG_DFL

    monkeypatch.setattr(controlplane, "create_server", fake_create_server)
    monkeypatch.setattr(signal_module, "signal", fake_signal)
    monkeypatch.setattr(controlplane, "begin_shutdown", lambda *a, **k: None)
    monkeypatch.setattr(controlplane, "finish_shutdown", lambda *a, **k: None)
    monkeypatch.setenv("TEAMWORK_WEBHOOK_KEY", "p19-order-key")
    args = argparse.Namespace(
        signing_key_env="TEAMWORK_WEBHOOK_KEY", host="127.0.0.1", port=8765, db=None
    )

    assert enterprise.cmd_serve(args) == 0
    assert order == ["handler", "bind", "serve", "handler"]


@pytest.mark.skipif(
    os.name == "nt",
    reason="Windows SIGTERM is an uncatchable TerminateProcess",
)
def test_serve_cli_exits_cleanly_on_sigterm(tmp_path: Path) -> None:
    import signal
    import subprocess
    import urllib.request

    team_root = tmp_path / ".pi" / "Teamwork" / "Teams" / "Teamwork"
    team_root.mkdir(parents=True)
    (team_root / "Ledger.jsonl").write_text("", encoding="utf-8")
    env = dict(
        os.environ,
        TEAMWORK_WEBHOOK_KEY="p19-sigterm-key",
        TEAMWORK_SKIP_GIT_CHECK="1",
        PYTHONPATH=str(ROOT / "src"),
    )
    process = subprocess.Popen(
        [
            sys.executable,
            str(ROOT / "scripts" / "teamwork.py"),
            "--project",
            str(tmp_path),
            "--team",
            "Teamwork",
            "serve",
            "--host",
            "127.0.0.1",
            "--port",
            "0",
            "--signing-key-env",
            "TEAMWORK_WEBHOOK_KEY",
        ],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        env=env,
    )
    try:
        line_box: list[str] = []

        def _read_serving_line() -> None:
            if process.stdout is not None:
                line_box.append(process.stdout.readline().strip())

        reader = threading.Thread(target=_read_serving_line, daemon=True)
        reader.start()
        reader.join(timeout=10.0)
        assert line_box and line_box[0].startswith("serving=http://"), (
            f"serve did not announce address: {line_box!r}"
        )
        base = line_box[0].split("serving=", 1)[1]
        deadline = time.monotonic() + 10.0
        healthy = False
        while time.monotonic() < deadline:
            if process.poll() is not None:
                raise AssertionError(f"serve exited early: {process.communicate()}")
            try:
                with urllib.request.urlopen(f"{base}/healthz", timeout=2) as response:
                    if response.status == 200:
                        healthy = True
                        break
            except OSError:
                time.sleep(0.05)
        assert healthy, f"{base}/healthz never returned 200"
        process.send_signal(signal.SIGTERM)
        out, err = process.communicate(timeout=30)
        assert process.returncode == 0, (out, err)
    finally:
        if process.poll() is None:
            process.kill()
            process.communicate(timeout=5)
