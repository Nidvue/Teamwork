"""Comprehensive unit tests for Wave 1A enterprise runtime, control plane, MCP, and storage hardening."""

from __future__ import annotations

import datetime
import hashlib
import hmac
import http.client
import io
import json
import os
import socket
import sqlite3
import subprocess
import sys
import threading
import time
import urllib.error
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from teamwork import (
    backends,
    cli,
    controlplane,
    daemon,
    database,
    decisions_shard,
    events,
    federation,
    health,
    locks,
    mcp,
    otlp,
    sarif,
    slo,
    store,
    telemetry,
)
from teamwork import io as io_util
from teamwork.commands import enterprise
from teamwork.version import __version__


def _sign(body: bytes, secret: bytes) -> str:
    return "sha256=" + hmac.new(secret, body, hashlib.sha256).hexdigest()


def _init_team_layout(repo: Path, team: str = "ops") -> Path:
    team_root = repo / ".pi" / "Teamwork" / "Teams" / team
    (team_root / "Roles" / "developer").mkdir(parents=True, exist_ok=True)
    (team_root / "Runtime").mkdir(parents=True, exist_ok=True)
    (team_root / "Ledger.jsonl").write_text("", encoding="utf-8")
    (team_root / "Roles" / "developer" / "TaskQueue.md").write_text("", encoding="utf-8")
    (repo / "docs" / "Team").mkdir(parents=True, exist_ok=True)
    (repo / "docs" / "Team" / "Board.md").write_text("# Board\n", encoding="utf-8")
    return team_root


def test_controlplane_server_hardening_auth_queries_and_trusted_proxies(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """HTTP control plane strips query strings, enforces Bearer auth, and trusts configured proxies."""
    monkeypatch.setenv("TEAMWORK_SKIP_GIT_CHECK", "1")
    team_root = _init_team_layout(tmp_path)
    secret = b"wh-secret"
    state = controlplane.ControlPlaneState(
        repo=tmp_path,
        team_root=team_root,
        signing_key=secret,
        auth_token="placeholder",
        trusted_proxies="127.0.0.1/32",
        max_seen_events=2,
        max_rate_clients=2,
        max_webhook_labels=2,
    )
    server = controlplane.create_server(state, "127.0.0.1", 0)
    assert isinstance(server, controlplane._ControlPlaneHTTPServer)
    assert server.daemon_threads is True
    assert server.block_on_close is False
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        port = server.server_address[1]

        conn = http.client.HTTPConnection("127.0.0.1", port, timeout=3.0)
        try:
            conn.request("GET", "/healthz?probe=1")
            resp = conn.getresponse()
            assert resp.status == 200
            assert resp.read() == b'{"status":"ok"}'

            conn.request("GET", "/metrics")
            unauth = conn.getresponse()
            unauth.read()
            assert unauth.status == 401

            conn.request("GET", "/readyz?full=true")
            unauth_ready = conn.getresponse()
            unauth_ready.read()
            assert unauth_ready.status == 401

            conn.request("GET", "/readyz", headers={"Authorization": "Bearer placeholder"})
            auth_ready = conn.getresponse()
            ready_body = json.loads(auth_ready.read().decode("utf-8"))
            assert auth_ready.status == 200
            assert ready_body["ready"] is True

            payload = json.dumps({"event_type": "task update!@#", "id": "ev-1"}).encode("utf-8")
            conn.request(
                "POST",
                "/webhook?source=ci",
                body=payload,
                headers={
                    "Content-Length": str(len(payload)),
                    "X-Teamwork-Signature": _sign(payload, secret),
                    "X-Event-Id": "ev-1",
                    "X-Forwarded-For": "198.51.100.7, 127.0.0.1",
                },
            )
            wh_resp = conn.getresponse()
            assert wh_resp.status == 202
            wh_resp.read()

            assert (
                state.effective_client_ip("127.0.0.1", "198.51.100.7, 127.0.0.1") == "198.51.100.7"
            )
            assert state.effective_client_ip("203.0.113.9", "198.51.100.7") == "203.0.113.9"

            conn.request("GET", "/metrics", headers={"Authorization": "Bearer placeholder"})
            metrics_resp = conn.getresponse()
            metrics_text = metrics_resp.read().decode("utf-8")
            assert metrics_resp.status == 200
            assert 'path="healthz"' in metrics_text
            assert 'path="webhook"' in metrics_text
            assert 'event="task_update"' in metrics_text
        finally:
            conn.close()
    finally:
        controlplane.begin_shutdown(server, state)
        thread.join(timeout=2.0)
        assert controlplane.finish_shutdown(server, state, timeout=2.0) is True
        assert server.active_handler_count() == 0

    bus_records = [
        json.loads(line)
        for line in (team_root / "Runtime" / "Events.jsonl")
        .read_text(encoding="utf-8")
        .splitlines()
        if line.strip()
    ]
    assert len(bus_records) == 1
    assert events.verify_chain(bus_records, secret) == (True, "ok")

    resumed_state = controlplane.ControlPlaneState(
        repo=tmp_path,
        team_root=team_root,
        signing_key=secret,
    )
    resumed_state.bus.emit("follow.up", {"n": 2})
    bus_records_2 = [
        json.loads(line)
        for line in (team_root / "Runtime" / "Events.jsonl")
        .read_text(encoding="utf-8")
        .splitlines()
        if line.strip()
    ]
    assert events.verify_chain(bus_records_2, secret) == (True, "ok")


def test_controlplane_server_bind_skips_getfqdn_and_daemon_ps_wide(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """_ControlPlaneHTTPServer binds without socket.getfqdn and daemon._cmdline uses wide BSD-compatible ps."""

    def _forbid_getfqdn(*_args: Any, **_kwargs: Any) -> str:
        raise AssertionError("socket.getfqdn must not be called during server_bind")

    monkeypatch.setattr(socket, "getfqdn", _forbid_getfqdn)
    state = controlplane.ControlPlaneState(repo=tmp_path)
    server = controlplane.create_server(state, "127.0.0.1", 0)
    try:
        assert isinstance(server, controlplane._ControlPlaneHTTPServer)
        assert server.server_name == "127.0.0.1"
        assert server.server_port == server.server_address[1] > 0
    finally:
        server.server_close()

    seen_cmd: list[list[str]] = []

    class _MissingProcPath:
        def __init__(self, *_parts: str) -> None:
            pass

        def __truediv__(self, _other: str) -> _MissingProcPath:
            return self

        def open(self, *_args: Any, **_kwargs: Any) -> Any:
            raise OSError("no /proc")

    def _fake_ps(argv: list[str], **_kwargs: Any) -> subprocess.CompletedProcess[bytes]:
        seen_cmd.append(list(argv))
        return subprocess.CompletedProcess(argv, 0, b"python -m teamwork.daemon --team ops\n", b"")

    with monkeypatch.context() as mp:
        mp.setattr(daemon, "os", SimpleNamespace(name="posix"))
        mp.setattr(daemon, "Path", _MissingProcPath)
        mp.setattr(daemon.subprocess, "run", _fake_ps)
        out = daemon._cmdline(4321)
    assert out.strip() == "python -m teamwork.daemon --team ops"
    assert seen_cmd == [["ps", "-ww", "-p", "4321", "-o", "command="]]


def test_controlplane_bounded_caches_label_cardinality_and_send_suppression(
    tmp_path: Path,
) -> None:
    """State caps _seen_events, _rate_counts, webhook label cardinality, and event_id length."""
    state = controlplane.ControlPlaneState(
        repo=tmp_path,
        max_seen_events=2,
        max_rate_clients=2,
        max_webhook_labels=2,
    )
    assert state.remember_event_id("a" * (controlplane.MAX_EVENT_ID_LENGTH + 1)) is False
    assert state.remember_event_id("e1") is True
    assert state.remember_event_id("e1") is False
    assert state.remember_event_id("e2") is True
    assert state.remember_event_id("e3") is True
    assert len(state._seen_events) == 2

    for ip in ("10.0.0.1", "10.0.0.2", "10.0.0.3"):
        assert state.allow_request(ip) is True
    assert len(state._rate_counts) == 2

    for raw_event in ("alpha", "beta", "gamma"):
        label = state.webhook_metric_label(raw_event)
        state.sink.record_counter("teamwork_webhooks_total", 1.0, {"event": label})
    prom = state.sink.render_prometheus()
    assert 'event="alpha"' in prom
    assert 'event="beta"' in prom
    assert 'event="other"' in prom
    assert 'event="gamma"' not in prom

    handler_cls = controlplane.make_handler(state)
    fake_handler = handler_cls.__new__(handler_cls)
    fake_handler.close_connection = False
    fake_handler.send_response = lambda _code: None
    fake_handler.send_header = lambda _k, _v: None
    fake_handler.end_headers = lambda: None

    class _BrokenWriter:
        def write(self, _data: bytes) -> int:
            raise BrokenPipeError("client closed")

    fake_handler.wfile = _BrokenWriter()
    fake_handler._send(200, "application/json", b"{}")
    assert fake_handler.close_connection is True


def test_telemetry_prometheus_histogram_bounds_special_floats_and_threads() -> None:
    """Prometheus 0.0.4 histogram uses cumulative buckets, handles Inf/NaN, and stays thread-safe."""
    sink = telemetry.TelemetryCollector(histogram_buckets=(0.5, 1.0, 5.0))

    def worker(offset: int) -> None:
        for i in range(20):
            sink.record_counter("jobs_total", 1.0, {"worker": str(offset % 2)})
            sink.observe_histogram("job_duration_seconds", 0.2 if i % 2 == 0 else 2.0)

    threads = [threading.Thread(target=worker, args=(idx,)) for idx in range(4)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    sink.observe_histogram("job_duration_seconds", float("nan"))
    sink.record_gauge("queue_depth", float("inf"))
    sink.record_gauge("drift_val", float("-inf"))
    sink.record_gauge("unknown_val", float("nan"))

    prom = sink.render_prometheus()
    assert "# TYPE job_duration_seconds histogram" in prom
    assert 'job_duration_seconds_bucket{le="0.5"} 40' in prom
    assert 'job_duration_seconds_bucket{le="1"} 40' in prom
    assert 'job_duration_seconds_bucket{le="5"} 80' in prom
    assert 'job_duration_seconds_bucket{le="+Inf"} 80' in prom
    assert "job_duration_seconds_count 80" in prom
    assert "queue_depth +Inf" in prom
    assert "drift_val -Inf" in prom
    assert "unknown_val NaN" in prom

    otel = json.loads(sink.render_otel_json())
    metrics = {m["name"]: m for m in otel["resourceMetrics"][0]["scopeMetrics"][0]["metrics"]}
    hist_dp = metrics["job_duration_seconds"]["histogram"]["dataPoints"][0]
    assert hist_dp["explicitBounds"] == [0.5, 1.0, 5.0]
    assert hist_dp["bucketCounts"] == ["40", "0", "40", "0"]
    assert hist_dp["count"] == "80"


def test_enterprise_health_db_paths_serve_wiring_and_deprecated_key(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """Health check auto-discovers policy & escapes SQLite URIs; db --path works anywhere; deprecated key warns."""
    repo = tmp_path / "repo"
    team_root = _init_team_layout(repo, "Ops")
    (repo / "policy.toml").write_text("[security]\nsandbox_mode = [\n", encoding="utf-8")
    report_bad_pol = health.run_health_check(repo=repo, team_root=team_root, skip_git_check=True)
    checks_map = {c.name: c for c in report_bad_pol.checks}
    assert checks_map["policy"].status == health.STATUS_FAIL

    (repo / "policy.toml").write_text('[security]\nsandbox_mode = "local"\n', encoding="utf-8")
    org_policy = tmp_path / "org-policy.toml"
    org_policy.write_text(
        'policy_version = 2\n[security]\nsandbox_mode = "readonly"\n', encoding="utf-8"
    )
    monkeypatch.setenv("TEAMWORK_POLICY_ORG", str(org_policy))
    db_special = tmp_path / "team#1 check%25db.sqlite"
    store.SQLiteStore(db_special)
    report_ok = health.run_health_check(
        repo=repo,
        team_root=team_root,
        db_path=db_special,
        skip_git_check=True,
    )
    assert report_ok.status == health.STATUS_OK
    ok_checks = {c.name: c for c in report_ok.checks}
    assert "v2" in ok_checks["policy"].detail
    assert "sandbox=readonly" in ok_checks["policy"].detail

    db_query = tmp_path / "team#1?check%db.sqlite"
    seen_uris: list[tuple[str, bool]] = []

    class _FakeQueryConn:
        def execute(self, sql: str) -> Any:
            if "schema_migrations" in sql:
                return SimpleNamespace(fetchone=lambda: (1,))
            return SimpleNamespace(fetchone=lambda: ("wal",))

        def close(self) -> None:
            return None

    def _spy_connect(target: str, **kwargs: Any) -> _FakeQueryConn:
        seen_uris.append((target, bool(kwargs.get("uri"))))
        return _FakeQueryConn()

    with monkeypatch.context() as mp:
        mp.setattr(Path, "is_file", lambda p: p == db_query)
        mp.setattr(health.sqlite3, "connect", _spy_connect)
        q_res = health._check_store(db_query)
    assert q_res.status == health.STATUS_OK
    assert len(seen_uris) == 1 and seen_uris[0][1] is True
    assert seen_uris[0][0].startswith("file:")
    assert seen_uris[0][0].endswith("/team%231%3Fcheck%25db.sqlite?mode=ro")

    if os.name != "nt":
        store.SQLiteStore(db_query)
        report_query = health.run_health_check(
            repo=repo,
            team_root=team_root,
            db_path=db_query,
            skip_git_check=True,
        )
        assert report_query.status == health.STATUS_OK

    org_policy.write_text(
        'policy_version = 2\n[security]\nsandbox_mode = "local"\n', encoding="utf-8"
    )
    (repo / "policy.toml").write_text('[security]\nsandbox_mode = "readonly"\n', encoding="utf-8")
    report_tightened = health.run_health_check(
        repo=repo,
        team_root=team_root,
        db_path=db_special,
        skip_git_check=True,
    )
    assert report_tightened.status == health.STATUS_OK
    tightened_checks = {c.name: c for c in report_tightened.checks}
    assert "v2" in tightened_checks["policy"].detail
    assert "sandbox=readonly" in tightened_checks["policy"].detail

    captured_state: dict[str, Any] = {}

    class _DummyServer:
        server_address = ("127.0.0.1", 8799)
        timeout = 0.1

        def handle_request(self) -> None:
            captured_state["state"].request_stop()

        def server_close(self) -> None:
            return None

    def _fake_create_server(state: Any, _host: str, _port: int) -> _DummyServer:
        captured_state["state"] = state
        return _DummyServer()

    monkeypatch.setenv("TEST_SERVE_SIGNING", "secret-val")
    monkeypatch.setattr(controlplane, "create_server", _fake_create_server)
    rc_serve = cli.main(
        [
            "serve",
            "--project",
            str(repo),
            "--team",
            "Ops",
            "--signing-key-env",
            "TEST_SERVE_SIGNING",
        ]
    )
    assert rc_serve == 0
    assert captured_state["state"].repo == repo.resolve()
    assert captured_state["state"].team_root == team_root.resolve()
    capsys.readouterr()

    db_cli = tmp_path / "cli.sqlite"
    assert cli.main(["db", "migrate", "--path", str(db_cli)]) == 0
    assert cli.main(["db", "--path", str(db_cli), "verify"]) == 0
    assert cli.main(["db", "verify", "--path", str(db_cli)]) == 0
    assert cli.main(["db", "verify"]) == 2
    capsys.readouterr()

    monkeypatch.delenv("TEAMWORK_CAPABILITY_SECRET", raising=False)
    monkeypatch.setenv("TEAMWORK_CAPABILITY_KEY", "legacy-cap-secret")
    monkeypatch.setenv("TEAMWORK_SKIP_GIT_CHECK", "1")
    rc_doc = cli.main(["doctor", "--project", str(repo), "--team", "ops", "--json"])
    assert rc_doc == 0
    doc_out = capsys.readouterr()
    assert "deprecated" in doc_out.err
    assert json.loads(doc_out.out)["capability_secret"] == "<set>"

    monkeypatch.setattr(enterprise, "_config_report", enterprise._config_report)
    from teamwork import capabilities

    tok = capabilities.issue_token("legacy-cap-secret", ["read"], "agent-1")
    rc_cap = cli.main(["capability", "verify", "--token", tok, "--scope", "read"])
    assert rc_cap == 0
    cap_out = capsys.readouterr()
    assert "deprecated" in cap_out.err
    assert "ok=true" in cap_out.out


def test_daemon_real_spawn_meta_sigterm_and_recycled_pid_cleanup(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Real daemon spawn verifies bind readiness, writes Daemon.json, stops on SIGTERM, and cleans stale PID."""
    repo = tmp_path / "proj"
    _init_team_layout(repo)
    monkeypatch.setenv("TEAMWORK_SKIP_GIT_CHECK", "1")
    monkeypatch.setenv("TEAMWORK_DAEMON_TEST_KEY", "daemon-secret")
    d = daemon.Daemon(repo, "ops")
    started = d.start(
        host="127.0.0.1",
        port=0,
        signing_key_env="TEAMWORK_DAEMON_TEST_KEY",
    )
    assert started["ok"] is True
    pid = int(started["pid"])
    port = int(started["port"])
    try:
        assert port > 0
        assert d.meta_path.is_file()
        meta = json.loads(d.meta_path.read_text(encoding="utf-8"))
        assert meta["pid"] == pid
        assert meta["port"] == port
        assert isinstance(meta["token"], str) and len(meta["token"]) >= 16

        conn = http.client.HTTPConnection("127.0.0.1", port, timeout=2.0)
        try:
            conn.request("GET", "/healthz")
            resp = conn.getresponse()
            assert resp.status == 200
            resp.read()
        finally:
            conn.close()

        assert d.status() == {"running": True, "pid": pid}
    finally:
        stopped = d.stop()
    assert stopped["ok"] is True
    assert not d.pid_path.exists()
    assert not d.meta_path.exists()
    assert d.status() == {"running": False, "pid": None}

    foreign = subprocess.Popen(
        [sys.executable, "-c", "import time; time.sleep(30)"],
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    try:
        d._write_pid(foreign.pid)
        d._write_meta(pid=foreign.pid, host="127.0.0.1", port=9999, token="stale")
        assert d.status() == {"running": False, "pid": None}
        assert not d.pid_path.exists()
        assert not d.meta_path.exists()
        assert foreign.poll() is None
    finally:
        foreign.terminate()
        foreign.wait(timeout=3.0)


def test_daemon_cli_forwards_signing_key_env_and_db(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """CLI daemon start forwards --signing-key-env and --db when provided."""
    recorded: dict[str, Any] = {}

    def _fake_start(self: daemon.Daemon, **kwargs: Any) -> dict[str, Any]:
        recorded.update(kwargs)
        return {"ok": True, "pid": 4321, "host": kwargs["host"], "port": 9123}

    monkeypatch.setattr(daemon.Daemon, "start", _fake_start)
    db_file = tmp_path / "d.sqlite"
    rc = cli.main(
        [
            "daemon",
            "--project",
            str(tmp_path),
            "--team",
            "ops",
            "start",
            "--signing-key-env",
            "CUSTOM_KEY",
            "--db",
            str(db_file),
        ]
    )
    assert rc == 0
    assert recorded["signing_key_env"] == "CUSTOM_KEY"
    assert recorded["db"] == str(db_file)
    capsys.readouterr()


def test_otlp_scheme_redirect_read_cap_and_retry_matrix(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """OTLPExporter permits only http/https, refuses redirects, caps reads, and skips permanent 4xx."""
    bad_scheme = otlp.OTLPExporter("file:///tmp/out.json").export({"ok": True})
    assert bad_scheme["ok"] is False
    assert bad_scheme["attempts"] == 0

    monkeypatch.setattr(
        otlp.socket,
        "getaddrinfo",
        lambda host, port, **_kw: [
            (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", port))
        ],
    )

    calls = 0

    class _MockOpener:
        def open(self, req: Any, timeout: float = 5.0) -> Any:
            nonlocal calls
            calls += 1
            raise urllib.error.HTTPError(req.full_url, 400, "bad request", {}, None)

    monkeypatch.setattr(otlp.urllib.request, "build_opener", lambda *_a: _MockOpener())
    perm = otlp.OTLPExporter("https://collector.example/v1/metrics", retries=3, backoff=0.0).export(
        {"m": 1}
    )
    assert perm["ok"] is False
    assert perm["status"] == 400
    assert perm["attempts"] == 1
    assert calls == 1

    handler = otlp._NoRedirectHandler()
    with pytest.raises(urllib.error.HTTPError, match="redirect refused"):
        handler.redirect_request(
            otlp.urllib.request.Request("https://collector.example/v1/metrics"),
            None,
            302,
            "Found",
            {},
            "https://evil.example/",
        )

    read_sizes: list[int] = []

    class _OkResponse:
        status = 202

        def __enter__(self) -> _OkResponse:
            return self

        def __exit__(self, *_a: object) -> None:
            return None

        def read(self, n: int = -1) -> bytes:
            read_sizes.append(n)
            return b"accepted"

    class _RetryThenOkOpener:
        def __init__(self) -> None:
            self.n = 0

        def open(self, req: Any, timeout: float = 5.0) -> Any:
            self.n += 1
            if self.n == 1:
                raise urllib.error.HTTPError(req.full_url, 429, "rate limit", {}, None)
            return _OkResponse()

    monkeypatch.setattr(otlp.urllib.request, "build_opener", lambda *_a: _RetryThenOkOpener())
    ok = otlp.OTLPExporter("https://collector.example/v1/metrics", retries=2, backoff=0.0).export(
        {"m": 1}
    )
    assert ok == {"ok": True, "status": 202, "reason": "ok", "attempts": 2}
    assert read_sizes == [otlp.MAX_RESPONSE_BYTES + 1]


def test_otlp_ssrf_blocks_metadata_private_loopback_spoofs_and_oversized_response(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """OTLPExporter enforces SSRF protections, DNS resolution checks, and bounded max_bytes reads."""
    for meta_url in (
        "http://metadata.google.internal/computeMetadata/v1/",
        "http://metadata/v1/metrics",
        "http://169.254.169.254/latest/meta-data/",
        "http://[fd00:ec2::254]/latest/meta-data/",
        "http://[::ffff:169.254.169.254]/latest/meta-data/",
        "http://0.0.0.0/v1/metrics",
        "http://[fe80::1]/v1/metrics",
        "http://224.0.0.1/v1/metrics",
        "http://240.0.0.1/v1/metrics",
    ):
        res_default = otlp.OTLPExporter(meta_url).export({"ok": True})
        assert res_default["ok"] is False and res_default["attempts"] == 0
        res_priv = otlp.OTLPExporter(meta_url, allow_private=True).export({"ok": True})
        assert res_priv["ok"] is False and res_priv["attempts"] == 0

    for bad_limit in (0, -10):
        lim_res = otlp.OTLPExporter("http://127.0.0.1:4318/v1/metrics", max_bytes=bad_limit).export(
            {"m": 1}
        )
        assert lim_res["ok"] is False and lim_res["attempts"] == 0

    class _SmallOkResponse:
        status = 200

        def __enter__(self) -> _SmallOkResponse:
            return self

        def __exit__(self, *_a: object) -> None:
            return None

        def read(self, _n: int = -1) -> bytes:
            return b"ok"

    class _SmallOkOpener:
        def open(self, _req: Any, timeout: float = 5.0) -> Any:
            return _SmallOkResponse()

    monkeypatch.setattr(otlp.urllib.request, "build_opener", lambda *_a: _SmallOkOpener())

    assert otlp.OTLPExporter("http://10.0.0.5/v1/metrics").export({"m": 1})["ok"] is False
    assert (
        otlp.OTLPExporter("http://[::ffff:192.168.1.5]/v1/metrics").export({"m": 1})["ok"] is False
    )
    assert (
        otlp.OTLPExporter("http://10.0.0.5/v1/metrics", allow_private=True).export({"m": 1})["ok"]
        is True
    )

    assert (
        otlp.OTLPExporter("http://127.0.0.1:4318/v1/metrics", allow_loopback=False).export(
            {"m": 1}
        )["ok"]
        is False
    )
    assert (
        otlp.OTLPExporter("http://[::1]:4318/v1/metrics", allow_loopback=False).export({"m": 1})[
            "ok"
        ]
        is False
    )
    assert otlp.OTLPExporter("http://[::1]:4318/v1/metrics").export({"m": 1})["ok"] is True

    def _spoof_getaddrinfo(host: str, port: int, **_kw: Any) -> list[Any]:
        if host == "spoof.example":
            return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("127.0.0.1", port))]
        if host == "priv.example":
            return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("172.16.0.5", port))]
        if host == "localhost":
            return [(socket.AF_INET6, socket.SOCK_STREAM, 6, "", ("::1", port, 0, 0))]
        raise socket.gaierror("name not known")

    monkeypatch.setattr(otlp.socket, "getaddrinfo", _spoof_getaddrinfo)
    assert otlp.OTLPExporter("http://localhost:4318/v1/metrics").export({"m": 1})["ok"] is True
    assert otlp.OTLPExporter("http://spoof.example/v1/metrics").export({"m": 1})["ok"] is False
    assert otlp.OTLPExporter("http://priv.example/v1/metrics").export({"m": 1})["ok"] is False
    assert (
        otlp.OTLPExporter("http://spoof.example/v1/metrics", allow_private=True).export({"m": 1})[
            "ok"
        ]
        is True
    )
    assert (
        otlp.OTLPExporter("http://priv.example/v1/metrics", allow_private=True).export({"m": 1})[
            "ok"
        ]
        is True
    )
    dns_fail = otlp.OTLPExporter("http://missing.example/v1/metrics").export({"m": 1})
    assert dns_fail["ok"] is False and dns_fail["attempts"] == 0

    class _OversizedResponse:
        status = 202

        def __enter__(self) -> _OversizedResponse:
            return self

        def __exit__(self, *_a: object) -> None:
            return None

        def read(self, n: int = -1) -> bytes:
            return b"x" * (n if n > 0 else 64)

    class _OversizedOpener:
        def open(self, _req: Any, timeout: float = 5.0) -> Any:
            return _OversizedResponse()

    monkeypatch.setattr(otlp.urllib.request, "build_opener", lambda *_a: _OversizedOpener())
    oversized = otlp.OTLPExporter(
        "http://127.0.0.1:4318/v1/metrics",
        max_bytes=16,
        retries=3,
        backoff=0.0,
    ).export({"m": 1})
    assert oversized == {
        "ok": False,
        "status": 202,
        "reason": "response exceeded max_bytes (16)",
        "attempts": 1,
    }


def test_mcp_version_notifications_framing_cap_and_task_list_schema(tmp_path: Path) -> None:
    """MCPServer reports __version__, stays silent on notifications, supports Content-Length, and validates task_list."""
    _init_team_layout(tmp_path)
    server = mcp.MCPServer(tmp_path, team="ops")

    init_resp = server.handle({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}})
    assert init_resp is not None
    assert init_resp["result"]["serverInfo"]["version"] == __version__

    assert server.handle({"jsonrpc": "2.0", "method": "notifications/initialized"}) is None

    assert server.handle("not-an-object")["error"]["code"] == mcp.INVALID_REQUEST
    assert (
        server.handle({"jsonrpc": "1.0", "id": 2, "method": "ping"})["error"]["code"]
        == mcp.INVALID_REQUEST
    )
    assert (
        server.handle({"jsonrpc": "2.0", "id": True, "method": "ping"})["error"]["code"]
        == mcp.INVALID_REQUEST
    )

    bad_extra = server.handle(
        {
            "jsonrpc": "2.0",
            "id": 3,
            "method": "tools/call",
            "params": {"name": "task_list", "arguments": {"bogus": 1}},
        }
    )
    assert bad_extra["error"]["code"] == mcp.INVALID_PARAMS

    bad_all = server.handle(
        {
            "jsonrpc": "2.0",
            "id": 4,
            "method": "tools/call",
            "params": {"name": "task_list", "arguments": {"all": False}},
        }
    )
    assert bad_all["error"]["code"] == mcp.INVALID_PARAMS

    good_all = server.handle(
        {
            "jsonrpc": "2.0",
            "id": 5,
            "method": "tools/call",
            "params": {"name": "task_list", "arguments": {"all": False, "agent": "developer"}},
        }
    )
    assert "error" not in good_all
    assert "isError" not in good_all["result"]

    notif = json.dumps({"jsonrpc": "2.0", "method": "notifications/initialized"}).encode("utf-8")
    ping = json.dumps({"jsonrpc": "2.0", "id": 9, "method": "ping"}).encode("utf-8")
    framed = (
        f"Content-Length: {len(notif)}\r\n\r\n".encode("ascii")
        + notif
        + f"Content-Length: {len(ping)}\r\n\r\n".encode("ascii")
        + ping
        + f"Content-Length: {mcp.MAX_MESSAGE_BYTES + 1}\r\n\r\n".encode("ascii")
    )
    raw_in = io.TextIOWrapper(io.BytesIO(framed), encoding="utf-8")
    raw_out_bytes = io.BytesIO()
    raw_out = io.TextIOWrapper(raw_out_bytes, encoding="utf-8")
    server.serve(raw_in, raw_out)
    raw_out.flush()
    written = raw_out_bytes.getvalue().decode("utf-8")
    assert '"id": 9' in written
    assert "notifications/initialized" not in written
    assert f'"code": {mcp.INVALID_REQUEST}' in written


def test_locks_redis_postgres_database_store_and_io_hardening(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Locks persist monotonic epochs, Postgres/Redis backends fence & close, DB restore/migrations are atomic, and io closes fds."""
    fake_now = [1_700_000_000.0]
    monkeypatch.setattr(
        locks,
        "time",
        SimpleNamespace(time=lambda: fake_now[0], monotonic=time.monotonic),
    )
    lock_db = tmp_path / "locks.sqlite"
    lb = locks.SQLiteLockBackend(lock_db)
    assert lb.acquire("res", "owner-a", 5.0) is True
    ep1 = lb.fence("res", "owner-a")
    assert ep1 == 1
    assert lb.release("res", "owner-a") is True
    lb2 = locks.SQLiteLockBackend(lock_db)
    assert lb2.acquire("res", "owner-b", 0.2) is True
    ep2 = lb2.fence("res", "owner-b")
    assert ep2 == 2
    assert lb2.verify_fence("res", "owner-a", ep1) is False
    fake_now[0] += 1.0
    assert lb2.acquire("res", "owner-a", 5.0) is True
    ep3 = lb2.fence("res", "owner-a")
    assert ep3 is not None and ep3 > ep2

    class _FakeRedis:
        def __init__(self) -> None:
            self.kv: dict[str, str] = {}
            self.counters: dict[str, int] = {}

        def eval(self, script: str, numkeys: int, *args: Any) -> int:
            assert numkeys == 3
            lock_key, fence_key, active_key = (str(args[i]) for i in range(3))
            argv = args[3:]
            holder = str(argv[0])
            lowered = script.lower()
            if "pexpire" in lowered:
                return 1 if self.kv.get(lock_key) == holder else 0
            if '"del"' in lowered or "'del'" in lowered:
                if self.kv.get(lock_key) == holder:
                    del self.kv[lock_key]
                    self.kv.pop(active_key, None)
                    return 1
                return 0
            if lock_key not in self.kv or self.kv[lock_key] == holder:
                self.kv[lock_key] = holder
                epoch = self.counters.get(fence_key, 0) + 1
                self.counters[fence_key] = epoch
                self.kv[active_key] = f"{epoch}\n{holder}"
                return epoch
            return 0

        def incr(self, key: str) -> int:
            self.counters[key] = self.counters.get(key, 0) + 1
            return self.counters[key]

        def set(self, key: str, val: str, px: int | None = None) -> None:
            self.kv[key] = val

        def pexpire(self, key: str, ms: int) -> None:
            return None

        def delete(self, key: str) -> None:
            self.kv.pop(key, None)

        def get(self, key: str) -> str | None:
            if key in self.counters:
                return str(self.counters[key])
            return self.kv.get(key)

    fake_redis = _FakeRedis()
    fake_redis_mod = SimpleNamespace(from_url=lambda *_a, **_kw: fake_redis)
    monkeypatch.setitem(sys.modules, "redis", fake_redis_mod)
    monkeypatch.setenv("TEAMWORK_REDIS_URL", "redis://localhost:6379/0")
    rlock = backends.RedisLockBackend(ttl_seconds=10.0)
    assert rlock.acquire("slot-1", "a", 10.0) is True
    f1 = rlock.fence("slot-1", "a")
    assert f1 == 1 and rlock.verify_fence("slot-1", "a", 1) is True
    assert rlock.release("slot-1", "a") is True
    assert rlock.verify_fence("slot-1", "a", 1) is False
    assert rlock.acquire("slot-1", "b", 10.0) is True
    f2 = rlock.fence("slot-1", "b")
    assert f2 == 2 and f2 > f1

    executed_sql: list[str] = []

    class _FakeCursor:
        def __init__(self, rows: list[tuple[Any, ...]]) -> None:
            self._rows = rows

        def fetchone(self) -> tuple[Any, ...] | None:
            return self._rows[0] if self._rows else None

        def fetchall(self) -> list[tuple[Any, ...]]:
            return list(self._rows)

    class _FakePgConn:
        def __init__(self) -> None:
            self.closed = False

        def execute(self, sql: str, params: Any = None) -> _FakeCursor:
            executed_sql.append(sql)
            if "MAX(version)" in sql:
                return _FakeCursor([(1,)])
            if "FROM teamwork_events" in sql:
                return _FakeCursor([(2, "task.done", '{"id": "T-1"}', "2026-12-18T00:00:00+00:00")])
            return _FakeCursor([])

        def commit(self) -> None:
            return None

        def rollback(self) -> None:
            return None

        def close(self) -> None:
            self.closed = True

    pg_conns: list[_FakePgConn] = []

    def _connect_pg(*_a: Any, **_kw: Any) -> _FakePgConn:
        c = _FakePgConn()
        pg_conns.append(c)
        return c

    monkeypatch.setitem(sys.modules, "psycopg", SimpleNamespace(connect=_connect_pg))
    monkeypatch.setenv("TEAMWORK_POSTGRES_DSN", "postgresql://user:pass@localhost/tw")
    with backends.PostgresStore(statement_timeout=1.5, reuse_connection=True) as pg:
        evts = pg.list_events(event_type="task.done", since_seq=1)
        assert evts == [
            {
                "seq": 2,
                "event_type": "task.done",
                "payload": {"id": "T-1"},
                "created_at": "2026-12-18T00:00:00+00:00",
            }
        ]
    assert len(pg_conns) == 1
    assert pg_conns[0].closed is True
    assert any("SET LOCAL statement_timeout = 1500" in s for s in executed_sql)

    src_db = tmp_path / "src.sqlite"
    dst_db = tmp_path / "dst.sqlite"
    s = store.SQLiteStore(src_db)
    s.put_record("task", "T-1", {"status": "done"})
    Path(f"{dst_db}-wal").write_text("stale-wal", encoding="utf-8")
    Path(f"{dst_db}-shm").write_text("stale-shm", encoding="utf-8")
    res = database.restore(dst_db, src_db, force=True)
    assert res["ok"] is True
    assert res["rows"] == 1
    assert not Path(f"{dst_db}-wal").exists()
    assert not Path(f"{dst_db}-shm").exists()

    rollback_db = tmp_path / "rollback.sqlite"
    bad_ddl = (
        "CREATE TABLE tmp_should_rollback (id INTEGER PRIMARY KEY);\nTHIS IS INVALID SQL SYNTAX;\n"
    )
    monkeypatch.setattr(store, "_MIGRATIONS", ((1, bad_ddl),))
    with pytest.raises(sqlite3.OperationalError):
        store.SQLiteStore(rollback_db)
    check_conn = sqlite3.connect(str(rollback_db))
    try:
        tables = {
            r[0]
            for r in check_conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table'"
            ).fetchall()
        }
        assert "tmp_should_rollback" not in tables
    finally:
        check_conn.close()

    monkeypatch.setenv("TW_BAD_FLOAT", "nan")
    assert io_util._env_float("TW_BAD_FLOAT", 12.5) == 12.5
    monkeypatch.setenv("TW_NEG_FLOAT", "-5")
    assert io_util._env_float("TW_NEG_FLOAT", 12.5) == 12.5

    closed_fds: list[int] = []
    real_close = os.close

    def _spy_close(fd: int) -> None:
        closed_fds.append(fd)
        real_close(fd)

    def _fail_write(_fd: int, _data: bytes) -> int:
        raise OSError("disk full")

    monkeypatch.setattr(os, "write", _fail_write)
    monkeypatch.setattr(os, "close", _spy_close)
    with pytest.raises(OSError, match="disk full"):
        with io_util.lock(tmp_path / "fail.lock"):
            pass
    assert len(closed_fds) == 1


def test_slo_sarif_federation_and_decisions_shard_hardening(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """SLO pops claims, SARIF normalizes URIs, federation rejects bad inputs, and shards escape pipes."""
    ledger = tmp_path / "Ledger.jsonl"
    records = [
        {"action": "review.claim", "target": "T-1", "ts": "2026-12-18T10:00:00+00:00"},
        {"action": "review.pass", "target": "T-1", "ts": "2026-12-18T10:10:00+00:00"},
        {"action": "review.pass", "target": "T-1", "ts": "2026-12-18T11:10:00+00:00"},
    ]
    ledger.write_text("\n".join(json.dumps(r) for r in records) + "\n", encoding="utf-8")
    metrics = slo.measure_from_ledger(
        ledger,
        now=datetime.datetime(2026, 12, 18, 12, 0, tzinfo=datetime.UTC),
    )
    assert metrics.review_p90_minutes == pytest.approx(10.0)

    sarif_doc = json.dumps(
        {
            "runs": [
                {
                    "tool": {"driver": {"rules": [{"id": "R1"}]}},
                    "results": [
                        {
                            "ruleId": "R1",
                            "ruleIndex": True,
                            "level": "warning",
                            "message": {"text": "check me"},
                            "locations": [
                                {
                                    "physicalLocation": {
                                        "artifactLocation": {
                                            "uri": "file://localhost/./src/teamwork/cli.py"
                                        },
                                        "region": {"startLine": 42},
                                    }
                                }
                            ],
                        },
                        {
                            "ruleId": "R2",
                            "ruleIndex": 999,
                            "level": "error",
                            "message": {"text": "bad idx"},
                            "locations": [
                                {
                                    "physicalLocation": {
                                        "artifactLocation": {"uri": "file:///./src/mod.py"},
                                        "region": {"startLine": 7},
                                    }
                                }
                            ],
                        },
                    ],
                }
            ]
        }
    )
    findings = sarif.parse_sarif(sarif_doc)
    assert len(findings) == 2
    assert findings[0].path == "src/teamwork/cli.py"
    assert sarif.map_level(findings[0].level) == "medium"
    assert findings[1].path == "src/mod.py"
    assert findings[1].rule_id == "R2"

    dup_manifest = tmp_path / "dup.toml"
    dup_manifest.write_text(
        '[[tasks]]\nrepo = "a"\nid = "T-1"\n[[tasks]]\nrepo = "a"\nid = "T-1"\n',
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match="duplicate federation node"):
        federation.load_manifest(dup_manifest)
    assert cli.main(["federate", "--manifest", str(dup_manifest)]) == 2
    assert "duplicate federation node" in capsys.readouterr().err

    trav_manifest = tmp_path / "trav.toml"
    trav_manifest.write_text(
        '[[tasks]]\nrepo = "../bad"\nid = "T-1"\n',
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match="invalid federation repo"):
        federation.load_manifest(trav_manifest)

    entries = [
        decisions_shard.DecisionEntry(
            decision_id="D-20261218-a",
            month="2026-12",
            title=r"Use A | B and \| kept",
            body="## D-20261218-a\nBody\n",
        )
    ]
    index_path = tmp_path / "Decisions.md"
    decisions_shard.write_decision_shards(entries, tmp_path / "shards", index_path)
    index_text = index_path.read_text(encoding="utf-8")
    assert r"Use A \| B and \| kept" in index_text
    assert r"\\|" not in index_text
