"""Integration: the merged P-0019 control plane under real HTTP and SIGTERM."""

from __future__ import annotations

import hashlib
import hmac
import json
import os
import signal
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
CLI = ROOT / "scripts" / "teamwork.py"
TEAM_TREE = Path(".pi/Teamwork/Teams/Teamwork")


@pytest.fixture
def project(tmp_path: Path) -> Path:
    team_root = tmp_path / TEAM_TREE
    team_root.mkdir(parents=True)
    (team_root / "Ledger.jsonl").write_text("", encoding="utf-8")
    return tmp_path


SECRET = b"p19-integration-secret"


def _request(
    base: str, path: str, data: bytes | None = None, headers: dict[str, str] | None = None
):
    headers = dict(headers or {})
    if data is not None:
        digest = hmac.new(SECRET, data, hashlib.sha256).hexdigest()
        headers["X-Teamwork-Signature"] = digest
    req = urllib.request.Request(
        f"{base}{path}", data=data, headers=headers, method="POST" if data is not None else "GET"
    )
    try:
        with urllib.request.urlopen(req, timeout=5) as response:
            return response.status, response.read()
    except urllib.error.HTTPError as error:
        try:
            return error.code, error.read()
        finally:
            error.close()


def test_live_control_plane_probe_metrics_webhook_and_sigterm(project: Path) -> None:
    env = dict(os.environ, TEAMWORK_WEBHOOK_KEY=SECRET.decode(), TEAMWORK_SKIP_GIT_CHECK="1")
    env["PYTHONPATH"] = str(ROOT / "src")
    process = subprocess.Popen(
        [
            sys.executable,
            str(CLI),
            "--project",
            str(project),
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
        ready = False
        for _ in range(60):
            if process.poll() is not None:
                raise AssertionError(f"serve exited early: {process.communicate()}")
            try:
                code, _ = _request(base, "/healthz")
                if code == 200:
                    ready = True
                    break
            except OSError:
                time.sleep(0.1)
        assert ready, "the control plane never became healthy"
        assert _request(base, "/readyz")[0] == 200

        body = json.dumps(
            {"event_id": "p19-it-1", "event_type": "p19.integration", "payload": {"n": 1}}
        ).encode()
        assert _request(base, "/webhook", body)[0] == 202
        duplicate = _request(base, "/webhook", body)
        assert duplicate[0] == 202 and json.loads(duplicate[1])["duplicate"] is True

        oversized = b"x" * (1024 * 1024 + 1)
        assert _request(base, "/webhook", oversized)[0] == 413

        metrics = _request(base, "/metrics")[1].decode()
        assert "teamwork_requests_total" in metrics
        assert "teamwork_in_flight" in metrics

        if os.name == "nt":
            process.kill()
            process.communicate(timeout=5)
        else:
            process.send_signal(signal.SIGTERM)
            out, err = process.communicate(timeout=8)
            assert process.returncode == 0, (out, err)
    finally:
        if process.poll() is None:
            process.kill()
            process.communicate(timeout=5)
