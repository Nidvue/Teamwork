"""Unit tests covering Wave 1B runtime, control plane, daemon, MCP, deploy, observability, and CLI hardening."""

from __future__ import annotations

import argparse
import datetime
import hashlib
import hmac
import http.client
import io
import json
import os
import shlex
import signal
import socket
import subprocess
import sys
import threading
import time
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

import teamwork
from teamwork import (
    capabilities,
    cli,
    controlplane,
    daemon,
    deploy,
    events,
    federation,
    health,
    mcp,
    otlp,
    sarif,
    slo,
    store,
    telemetry,
)
from teamwork import logging as event_log
from teamwork.commands import audit, enterprise

REPO_ROOT = Path(__file__).resolve().parents[2]
CLI_SCRIPT = REPO_ROOT / "scripts" / "teamwork.py"
SRC_DIR = REPO_ROOT / "src"

needs_symlinks = pytest.mark.skipif(
    os.name == "nt", reason="symlinks require privileges on Windows"
)


def _sign(body: bytes, secret: bytes, timestamp: str | None = None) -> str:
    payload = body if timestamp is None else f"{timestamp}.".encode("ascii") + body
    return "sha256=" + hmac.new(secret, payload, hashlib.sha256).hexdigest()


def _init_team(repo: Path, team: str = "Ops") -> Path:
    team_root = repo / ".pi" / "Teamwork" / "Teams" / team
    (team_root / "Roles" / "Developer").mkdir(parents=True, exist_ok=True)
    (team_root / "Runtime").mkdir(parents=True, exist_ok=True)
    (team_root / "Ledger.jsonl").write_text("", encoding="utf-8")
    (team_root / "Roles" / "Developer" / "TaskQueue.md").write_text(
        "## T-0001 alpha\n- priority: P0\n- status: todo\n",
        encoding="utf-8",
    )
    (team_root / "Criteria.md").write_text(
        "# Criteria\n\n## AC-1 ok\n- status: verified\n",
        encoding="utf-8",
    )
    (repo / "docs" / "Team").mkdir(parents=True, exist_ok=True)
    (repo / "docs" / "Team" / "Board.md").write_text("# Board\n", encoding="utf-8")
    return team_root


def _run_cli(args: list[str], overrides: dict[str, str]) -> subprocess.CompletedProcess[str]:
    env = {k: v for k, v in os.environ.items() if not k.startswith("TEAMWORK_")}
    env["PYTHONPATH"] = str(SRC_DIR)
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    env.update(overrides)
    return subprocess.run(
        [sys.executable, str(CLI_SCRIPT), *args],
        capture_output=True,
        text=True,
        cwd=REPO_ROOT,
        env=env,
        timeout=60,
        check=False,
    )


def test_config_check_and_doctor_emit_json_on_invalid_env(tmp_path: Path) -> None:
    _init_team(tmp_path, "ops")
    bad_rate = _run_cli(
        ["--project", str(tmp_path), "--team", "ops", "config", "check", "--json"],
        {
            "TEAMWORK_SLO_REWORK_RATE": "1.5",
            "TEAMWORK_MEMORY_ARBITER": "developer",
            "TEAMWORK_SLO_REVIEW_P90_MINUTES": "0",
        },
    )
    assert bad_rate.returncode == 2
    parsed = json.loads(bad_rate.stdout)
    assert parsed["status"] == "invalid"
    assert set(parsed["invalid"]) == {
        "TEAMWORK_SLO_REWORK_RATE",
        "TEAMWORK_MEMORY_ARBITER",
        "TEAMWORK_SLO_REVIEW_P90_MINUTES",
    }
    assert "TEAMWORK_SLO_REWORK_RATE" in bad_rate.stderr
    assert "TEAMWORK_MEMORY_ARBITER" in bad_rate.stderr
    assert "TEAMWORK_SLO_REVIEW_P90_MINUTES" in bad_rate.stderr

    bad_doc = _run_cli(
        ["--project", str(tmp_path), "--team", "ops", "doctor", "--json"],
        {"TEAMWORK_SLO_REWORK_RATE": "nan", "TEAMWORK_SKIP_GIT_CHECK": "1"},
    )
    assert bad_doc.returncode == 2
    doc_json = json.loads(bad_doc.stdout)
    assert doc_json["config"] == "invalid"
    assert "TEAMWORK_SLO_REWORK_RATE" in bad_doc.stderr

    bad_ver = _run_cli(["version"], {"TEAMWORK_SLO_REWORK_RATE": "1.5"})
    assert bad_ver.returncode == 2
    assert "TEAMWORK_SLO_REWORK_RATE" in bad_ver.stderr
    assert bad_ver.stdout == ""


def test_masked_empty_policy_validation_doctor_db_and_capability_flags(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    assert enterprise._masked("TEAMWORK_WEBHOOK_KEY", "") == "<empty>"
    assert enterprise._masked("TEAMWORK_WEBHOOK_KEY", "   ") == "<empty>"
    assert enterprise._masked("TEAMWORK_WEBHOOK_KEY", "abc") == "<set>"
    assert enterprise._masked("TEAMWORK_CUSTOM", "https://u:p@host/db") == "<set>"

    assert cli.main(["policy", "--tokens", "-1"]) == 2
    capsys.readouterr()
    assert cli.main(["policy", "--usd", "-0.5"]) == 2
    capsys.readouterr()
    assert cli.main(["policy", "--usd", "nan"]) == 2
    capsys.readouterr()
    assert cli.main(["policy", "--usd", "inf"]) == 2
    capsys.readouterr()
    assert cli.main(["policy", "--check-path", "docs/guide/cli.md", "--json"]) == 0
    pol_json = json.loads(capsys.readouterr().out)
    assert pol_json == {"profile": "fast", "protected": []}

    repo = tmp_path / "proj"
    _init_team(repo, "Ops")
    db_file = tmp_path / "state.sqlite"
    store.SQLiteStore(db_file)
    monkeypatch.setenv("TEAMWORK_SKIP_GIT_CHECK", "1")
    monkeypatch.delenv("TEAMWORK_CAPABILITY_SECRET", raising=False)
    monkeypatch.delenv("TEAMWORK_CAPABILITY_KEY", raising=False)
    monkeypatch.delenv("TEAMWORK_ENFORCE_CAPABILITIES", raising=False)

    assert (
        cli.main(
            ["doctor", "--project", str(repo), "--team", "ops", "--db", str(db_file), "--json"]
        )
        == 0
    )
    doc_payload = json.loads(capsys.readouterr().out)
    assert doc_payload["capability_secret"] == "<missing>"
    assert doc_payload["ledger"] == "ok"

    monkeypatch.setenv("TEAMWORK_ENFORCE_CAPABILITIES", "1")
    assert (
        cli.main(
            ["doctor", "--project", str(repo), "--team", "ops", "--db", str(db_file), "--json"]
        )
        == 2
    )
    capsys.readouterr()

    assert cli.main(["db", "verify", "--path", str(db_file), "--json"]) == 0
    assert json.loads(capsys.readouterr().out)["ok"] is True

    monkeypatch.setenv("ALT_CAP_KEY", "alt-secret-val")
    tok = capabilities.issue_token("alt-secret-val", ["read"], "svc")
    monkeypatch.setenv("ALT_CAP_TOK", tok)
    assert (
        cli.main(
            [
                "capability",
                "verify",
                "--token-env",
                "ALT_CAP_TOK",
                "--secret-env",
                "ALT_CAP_KEY",
                "--scope",
                "read",
                "--json",
            ]
        )
        == 0
    )
    cap_res = json.loads(capsys.readouterr().out)
    assert cap_res["ok"] is True
    assert cap_res["subject"] == "svc"

    assert (
        cli.main(
            [
                "capability",
                "verify",
                "--token",
                tok,
                "--token-env",
                "ALT_CAP_TOK",
                "--scope",
                "read",
            ]
        )
        == 2
    )
    capsys.readouterr()


def test_cmd_serve_port_zero_bootstrap_ledger_and_signal_restore(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    repo = tmp_path / "srv"
    repo.mkdir()
    monkeypatch.setenv("TEST_SERVE_KEY", "secret-123")
    before = signal.getsignal(signal.SIGTERM)

    assert (
        cli.main(
            [
                "serve",
                "--project",
                str(repo),
                "--team",
                "ops",
                "--port",
                "70000",
                "--signing-key-env",
                "TEST_SERVE_KEY",
            ]
        )
        == 2
    )
    capsys.readouterr()

    seen_ports: list[int] = []

    def _boom_create_server(_state: Any, _host: str, port: int) -> Any:
        seen_ports.append(port)
        raise OSError("bind boom")

    monkeypatch.setattr(controlplane, "create_server", _boom_create_server)
    with pytest.raises(OSError, match="bind boom"):
        enterprise.cmd_serve(
            argparse.Namespace(
                project=str(repo),
                team="ops",
                host="127.0.0.1",
                port=0,
                signing_key_env="TEST_SERVE_KEY",
                db=None,
            )
        )
    assert seen_ports == [0]
    assert signal.getsignal(signal.SIGTERM) == before
    assert (repo / ".pi" / "Teamwork" / "Teams" / "Ops" / "Ledger.jsonl").is_file()


def test_cmd_audit_supports_json_namespace(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    repo = tmp_path / "aud"
    team_root = _init_team(repo, "ops")
    monkeypatch.setattr(audit, "project_root", lambda _args: team_root)
    monkeypatch.setattr(audit, "list_roles", lambda _root: ["developer"])
    monkeypatch.setattr(audit, "_audit_section", lambda *_a: 0)
    for attr in dir(audit):
        if attr.startswith("_audit_"):
            monkeypatch.setattr(audit, attr, lambda *_a: 0)
    rc = audit.cmd_audit(argparse.Namespace(json=True, no_gates=True))
    assert rc == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["ok"] is True
    assert payload["problems"] == 0


def test_controlplane_timestamp_smuggling_headers_watcher_and_singleflight(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("TEAMWORK_SKIP_GIT_CHECK", "1")
    team_root = _init_team(tmp_path)
    secret = b"wh-secret-m5"
    state = controlplane.ControlPlaneState(
        repo=tmp_path,
        team_root=team_root,
        signing_key=secret,
        trusted_proxies="127.0.0.1/32",
    )

    assert (
        state.effective_client_ip("::ffff:127.0.0.1", "203.0.113.5, ::ffff:127.0.0.1")
        == "203.0.113.5"
    )

    entered = threading.Event()
    release = threading.Event()
    calls = 0

    def slow_probe() -> dict[str, Any]:
        nonlocal calls
        calls += 1
        assert state._ready_lock.locked() is False
        entered.set()
        release.wait(timeout=2.0)
        return {"ready": True, "status": "ok"}

    results: list[dict[str, Any]] = []
    t1 = threading.Thread(target=lambda: results.append(state.readyz(slow_probe)))
    t2 = threading.Thread(target=lambda: results.append(state.readyz(slow_probe)))
    t1.start()
    assert entered.wait(timeout=2.0)
    t2.start()
    time.sleep(0.05)
    release.set()
    t1.join(timeout=2.0)
    t2.join(timeout=2.0)
    assert calls == 1
    assert len(results) == 2 and all(r["ready"] for r in results)

    server = controlplane.create_server(state, "127.0.0.1", 0)
    port = server.server_address[1]
    worker = threading.Thread(target=server.serve_forever, daemon=True)
    worker.start()
    try:
        conn = http.client.HTTPConnection("127.0.0.1", port, timeout=3.0)
        try:
            conn.request("GET", "/healthz")
            r_health = conn.getresponse()
            r_health.read()
            assert r_health.status == 200
            assert r_health.getheader("Cache-Control") == "no-store"
            assert r_health.getheader("X-Content-Type-Options") == "nosniff"
            assert r_health.getheader("Server") == "teamwork"

            conn.request("GET", "/metrics")
            r_metrics = conn.getresponse()
            r_metrics.read()
            assert r_metrics.getheader("Content-Type") == "text/plain; version=0.0.4; charset=utf-8"

            now_ts = str(int(time.time()))
            body = json.dumps({"event_type": "ts.ok"}).encode("utf-8")
            conn.request(
                "POST",
                "/webhook",
                body=body,
                headers={
                    "Content-Length": str(len(body)),
                    "X-Teamwork-Timestamp": now_ts,
                    "X-Teamwork-Signature": _sign(body, secret, now_ts),
                },
            )
            r_ts = conn.getresponse()
            assert r_ts.status == 202
            r_ts.read()

            conn.request(
                "POST",
                "/webhook",
                body=body,
                headers={
                    "Content-Length": str(len(body)),
                    "X-Teamwork-Timestamp": now_ts,
                    "X-Teamwork-Signature": _sign(body, secret, now_ts),
                },
            )
            r_dup = conn.getresponse()
            assert r_dup.status == 202
            assert json.loads(r_dup.read().decode("utf-8"))["duplicate"] is True

            stale_ts = str(int(time.time()) - 900)
            conn.request(
                "POST",
                "/webhook",
                body=body,
                headers={
                    "Content-Length": str(len(body)),
                    "X-Teamwork-Timestamp": stale_ts,
                    "X-Teamwork-Signature": _sign(body, secret, stale_ts),
                },
            )
            r_stale = conn.getresponse()
            assert r_stale.status == 401
            r_stale.read()

            monkeypatch.setenv("TEAMWORK_REQUIRE_WEBHOOK_TIMESTAMP", "1")
            conn.request(
                "POST",
                "/webhook",
                body=body,
                headers={
                    "Content-Length": str(len(body)),
                    "X-Teamwork-Signature": _sign(body, secret),
                },
            )
            r_missing_ts = conn.getresponse()
            assert r_missing_ts.status == 401
            r_missing_ts.read()
        finally:
            conn.close()

        raw_sock = socket.create_connection(("127.0.0.1", port), timeout=3.0)
        try:
            raw_sock.sendall(
                b"POST /webhook HTTP/1.1\r\nHost: x\r\nTransfer-Encoding: chunked\r\n\r\n0\r\n\r\n"
            )
            assert b"501" in raw_sock.recv(1024)
        finally:
            raw_sock.close()

        raw_sock2 = socket.create_connection(("127.0.0.1", port), timeout=3.0)
        try:
            raw_sock2.sendall(
                b"POST /webhook HTTP/1.1\r\nHost: x\r\nContent-Length: 5\r\nContent-Length: 5\r\n\r\nhello"
            )
            assert b"400" in raw_sock2.recv(1024)
        finally:
            raw_sock2.close()

        raw_sock3 = socket.create_connection(("127.0.0.1", port), timeout=3.0)
        try:
            raw_sock3.sendall(b"POST /webhook HTTP/1.1\r\nHost: x\r\nContent-Length: -1\r\n\r\n")
            assert b"400" in raw_sock3.recv(1024)
        finally:
            raw_sock3.close()

        with monkeypatch.context() as mp:
            mp.setattr(
                threading.Thread,
                "start",
                lambda _self: (_ for _ in ()).throw(AssertionError("no Thread.start in signal")),
            )
            controlplane.begin_shutdown(server, state)
        worker.join(timeout=2.0)
        assert not worker.is_alive()
    finally:
        controlplane.begin_shutdown(server, state)
        worker.join(timeout=2.0)
        controlplane.finish_shutdown(server, state)


def test_controlplane_get_rate_limit_and_incomplete_body(tmp_path: Path) -> None:
    state = controlplane.ControlPlaneState(repo=tmp_path, signing_key=b"k")
    handler_cls = controlplane.make_handler(state)
    for _ in range(controlplane.RATE_MAX_REQUESTS):
        assert state.allow_request("192.0.2.1") is True
    assert state.allow_request("192.0.2.1") is False

    h = handler_cls.__new__(handler_cls)
    h.path = "/healthz"
    h.client_address = ("192.0.2.1", 1234)
    h.headers = SimpleNamespace(get_all=lambda _k: None)
    sent: list[int] = []
    h._send = lambda code, _ct, _body: sent.append(code)
    h.do_GET()
    assert sent == [429]

    with pytest.raises(TimeoutError):
        controlplane._read_exact_with_deadline(io.BytesIO(b"ab"), 10, None, timeout=0.0)


def test_health_hardening_git_policy_store_and_ledger(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(
        health.gitutil,
        "run_git",
        lambda *_a, **_kw: (_ for _ in ()).throw(OSError("no git")),
    )
    assert health._check_git(tmp_path).status == health.STATUS_DEGRADED

    sample_dsn = "postgresql://" + "usr" + ":" + "pw" + "@db/tw"
    monkeypatch.setenv("TEAMWORK_POSTGRES_DSN", sample_dsn)
    store_chk = health._check_store(None)
    assert "postgres" in store_chk.detail
    assert "pw" not in store_chk.detail

    bad_policy = tmp_path / "bad.toml"
    bad_policy.write_bytes(b"\xff\xfe")
    assert health._check_policy(bad_policy, None).status == health.STATUS_FAIL

    team_root = tmp_path / "team"
    team_root.mkdir()
    (team_root / "Ledger.jsonl").write_text('["not-an-object"]\n', encoding="utf-8")
    assert health._check_ledger(team_root).status == health.STATUS_FAIL


def test_daemon_exact_ownership_token_wiring_pid_guard_and_flags(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    d = daemon.Daemon(tmp_path, "ops")
    monkeypatch.setattr(
        daemon,
        "_cmdline",
        lambda _pid: "python -m teamwork.daemon --worker /x --team devops",
    )
    assert d._owns(123) is False
    monkeypatch.setattr(
        daemon,
        "_cmdline",
        lambda _pid: "python -m teamwork.daemon --worker /x --team ops",
    )
    assert d._owns(123) is True
    monkeypatch.setattr(
        daemon,
        "_cmdline",
        lambda _pid: "python -m teamwork.daemon --worker /x --team=ops",
    )
    assert d._owns(123) is True

    assert d.start(port=70000)["ok"] is False
    assert d.start(port=-1)["ok"] is False
    assert d.start(port=True)["ok"] is False
    monkeypatch.delenv("CUSTOM_MISSING_KEY", raising=False)
    assert d._serve(host="127.0.0.1", port=0, signing_key_env="CUSTOM_MISSING_KEY")["ok"] is False

    seen_auth: list[str] = []

    class FakeState(SimpleNamespace):
        def __init__(self, **kwargs: Any) -> None:
            super().__init__(**kwargs)
            seen_auth.append(str(kwargs.get("auth_token") or ""))
            self.stopped = threading.Event()

        def request_stop(self) -> None:
            self.stopped.set()

        def drain(self, timeout: float = 5.0) -> bool:
            return True

    def serve_overwrite(poll_interval: float = 0.1) -> None:
        d._write_pid(999999)
        raise KeyboardInterrupt

    fake_server = SimpleNamespace(
        server_address=("127.0.0.1", 43210),
        serve_forever=serve_overwrite,
        server_close=lambda: None,
    )
    fake_cp = SimpleNamespace(
        ControlPlaneState=FakeState,
        create_server=lambda _s, host, port: fake_server,
        begin_shutdown=lambda _srv, st: st.request_stop(),
        finish_shutdown=lambda _srv, _st, timeout=5.0: True,
        SERVE_POLL_INTERVAL=0.1,
    )
    monkeypatch.setattr(teamwork, "controlplane", fake_cp, raising=False)
    monkeypatch.setitem(sys.modules, "teamwork.controlplane", fake_cp)
    sample_tok = "-".join(("fixed", "tok"))
    assert d._serve(host="127.0.0.1", port=0, token=sample_tok)["ok"] is True
    assert seen_auth == [sample_tok]
    assert d._read_pid() == 999999

    with pytest.raises(SystemExit) as exc:
        cli.main(["daemon", "status", "--port", "9000"])
    assert exc.value.code == 2


def test_mcp_layout_symlink_batch_headers_float_id_and_skip_git(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    standalone = tmp_path / "a" / "b" / "c" / "d"
    (standalone / "Roles").mkdir(parents=True)
    standalone_srv = mcp.MCPServer(standalone)
    assert standalone_srv._project_root() == standalone.resolve()

    repo = tmp_path / "proj"
    team_root = _init_team(repo, "ops")
    srv = mcp.MCPServer(repo, "ops")

    assert srv.handle([])["error"]["code"] == mcp.INVALID_REQUEST
    assert srv.handle([{"jsonrpc": "2.0", "method": "notifications/initialized"}]) is None
    batch = srv.handle(
        [
            {"jsonrpc": "2.0", "method": "notifications/initialized"},
            {"jsonrpc": "2.0", "id": 1.0, "method": "ping"},
            {"jsonrpc": "2.0", "id": 1.5, "method": "ping"},
            {"jsonrpc": "2.0", "id": 2, "method": "initialize"},
        ]
    )
    assert len(batch) == 3
    assert batch[0]["id"] == 1.0 and batch[0]["result"] == {}
    assert batch[1]["error"]["code"] == mcp.INVALID_REQUEST
    assert batch[2]["error"]["code"] == mcp.INVALID_PARAMS

    ping_bytes = json.dumps({"jsonrpc": "2.0", "id": 5, "method": "ping"}).encode("utf-8")
    payload = (
        b"X-Huge: "
        + (b"a" * 9000)
        + b"\r\nContent-Length: 5\r\n\r\n"
        + b"Content-Length: 0\r\n\r\n"
        + f"Content-Length: {len(ping_bytes)}\r\n\r\n".encode("ascii")
        + ping_bytes
    )
    in_wrap = io.TextIOWrapper(io.BytesIO(payload), encoding="utf-8")
    out_buf = io.BytesIO()
    out_wrap = io.TextIOWrapper(out_buf, encoding="utf-8")
    assert srv.serve(in_wrap, out_wrap) == 0
    out_wrap.flush()
    out_text = out_buf.getvalue().decode("utf-8")
    assert '"id": 5' in out_text
    assert str(mcp.INVALID_REQUEST) in out_text
    assert str(mcp.PARSE_ERROR) in out_text

    monkeypatch.setenv("TEAMWORK_SKIP_GIT_CHECK", "1")
    hc = srv._health_check()
    assert all(c["name"] != "git" for c in hc["checks"])
    assert team_root.is_dir()


@needs_symlinks
def test_mcp_board_rejects_symlink(tmp_path: Path) -> None:
    repo = tmp_path / "proj"
    _init_team(repo, "ops")
    outside = tmp_path / "secret.md"
    outside.write_text("TOP-SECRET", encoding="utf-8")
    board_path = repo / "docs" / "Team" / "Board.md"
    board_path.unlink()
    board_path.symlink_to(outside)
    srv = mcp.MCPServer(repo, "ops")
    res_board = srv.handle(
        {"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": "team_board"}}
    )
    assert res_board["result"]["isError"] is True
    assert "TOP-SECRET" not in json.dumps(res_board)


def test_deploy_m5_hardening_and_cli_leaf_flags(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert deploy.DEFAULT_K8S_REPLICAS == 1
    darwin_plan = deploy.plan(tmp_path / "repo", "ops", home=tmp_path / "my home", system="Darwin")
    assert shlex.split(darwin_plan["apply_hint"]) == [
        "launchctl",
        "load",
        darwin_plan["service_path"],
    ]
    win_plan = deploy.plan(tmp_path / "repo", "ops", home=tmp_path / "my home", system="Windows")
    assert f'"{win_plan["service_path"]}"' in win_plan["apply_hint"]

    k8s = deploy.render_k8s(ingress_host="wh.example.com", extra_egress_ports=(5432, 6379))
    dep = k8s["deployment.yaml"]
    assert 'command:\n            - "teamwork"' in dep
    assert "type: Recreate" in dep
    assert "TEAMWORK_CONTROLPLANE_TOKEN" in dep
    assert "optional: true" in dep
    assert "mountPath: /home/tw" in dep
    assert "preStop:" in dep and '"sleep 5"' in dep
    assert "port: 5432" in k8s["networkpolicy.yaml"]
    assert "port: 6379" in k8s["networkpolicy.yaml"]
    assert "path: /webhook" in k8s["ingress.yaml"]
    assert "pathType: Exact" in k8s["ingress.yaml"]

    helm = deploy.render_helm(
        image="ghcr.io/nidvue/teamwork@sha256:0123456789abcdef",
        ingress_host="wh.example.com",
        extra_egress_ports=(6379,),
    )
    assert "templates/secret.yaml" in helm
    assert "{{- if .Values.secret.create }}" in helm["templates/secret.yaml"]
    assert 'hasPrefix "@" .Values.image.tag' in helm["templates/deployment.yaml"]
    assert 'command:\n            - "teamwork"' in helm["templates/deployment.yaml"]
    assert "optional: true" in helm["templates/deployment.yaml"]
    assert "mountPath: /home/tw" in helm["templates/deployment.yaml"]
    assert "preStop:" in helm["templates/deployment.yaml"]
    assert "path: /webhook" in helm["templates/ingress.yaml"]
    assert "pathType: Exact" in helm["templates/ingress.yaml"]
    assert "extraEgressPorts" in helm["templates/networkpolicy.yaml"]
    assert "6379" in helm["values.yaml"]

    assert (
        cli.main(
            [
                "deploy",
                "k8s",
                "--name",
                "custom-tw",
                "--storage-size",
                "2Gi",
                "--port",
                "9001",
                "--json",
            ]
        )
        == 0
    )
    payload = json.loads(capsys.readouterr().out)
    assert 'name: "custom-tw"' in payload["files"]["deployment.yaml"]
    assert 'storage: "2Gi"' in payload["files"]["pvc.yaml"]


def test_otlp_pins_validated_ip_and_disables_proxy(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("HTTP_PROXY", "http://127.0.0.1:9")
    seen_connect: list[tuple[str, int]] = []
    seen_hosts: list[str] = []

    class _FakeResp:
        status = 200
        reason = "OK"

        def getcode(self) -> int:
            return 200

        def read(self, _n: int = -1) -> bytes:
            return b"ok"

        def close(self) -> None:
            return None

    def _fake_create_conn(addr: tuple[str, int], *_a: Any, **_kw: Any) -> Any:
        seen_connect.append(addr)
        raise OSError("stop-after-pin-check")

    monkeypatch.setattr(
        otlp.socket,
        "getaddrinfo",
        lambda host, port, **_kw: [
            (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", port))
        ],
    )
    monkeypatch.setattr(otlp.socket, "create_connection", _fake_create_conn)
    res = otlp.OTLPExporter("http://collector.example:4318/v1/metrics", retries=0).export({"a": 1})
    assert res["ok"] is False
    assert seen_connect == [("93.184.216.34", 4318)]
    err, target = otlp._resolve_and_validate_endpoint(
        "http://collector.example:4318/v1/metrics",
        allow_private=False,
        allow_loopback=False,
    )
    assert err is None and target == (
        "93.184.216.34",
        4318,
        "collector.example:4318",
        "collector.example",
    )
    seen_hosts.append(target[2])
    assert seen_hosts == ["collector.example:4318"]


def test_logging_telemetry_events_slo_sarif_and_federation_hardening(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    sink_buf = io.StringIO()
    event_log.configure("WARNING", sink_buf)
    try:
        event_log.emit("low", level="INFO", note="skip")
        assert sink_buf.getvalue() == ""
        rec = event_log.emit(
            "nested",
            level="ERROR",
            meta={"db_dsn": "secret-dsn", "cookie": "c", "list": ["redis://u:p@cache/0"]},
            pair=({"bearer": "tok"}, "https://user:pass@host/x"),
        )
        assert rec["fields"]["meta"]["db_dsn"] == "<redacted>"
        assert rec["fields"]["meta"]["cookie"] == "<redacted>"
        assert "u:p@" not in json.dumps(rec)
        assert rec["fields"]["pair"][0]["bearer"] == "<redacted>"
        assert "user:pass@" not in json.dumps(rec)
        assert len(sink_buf.getvalue().splitlines()) == 1
    finally:
        event_log.configure()

    tc = telemetry.TelemetryCollector(max_series=2)
    with pytest.raises(ValueError, match="metric name"):
        tc.record_counter("bad-name")
    with pytest.raises(ValueError, match="label name"):
        tc.record_gauge("good_name", 1.0, {"bad-label": "x"})
    tc.record_counter("c_ok", -5.0)
    tc.record_counter("c_ok", float("inf"))
    tc.observe_histogram("h_ok", -1.0)
    assert tc.render_prometheus() == ""
    tc.record_counter("c_ok", 2.0)
    tc.record_gauge("g_inf", float("inf"))
    tc.record_gauge("g_extra", 1.0)
    assert tc.dropped_series == 1
    otel_doc = json.loads(tc.render_otel_json())
    metrics = {m["name"]: m for m in otel_doc["resourceMetrics"][0]["scopeMetrics"][0]["metrics"]}
    assert metrics["c_ok"]["sum"]["aggregationTemporality"] == 2
    assert metrics["g_inf"]["gauge"]["dataPoints"][0]["asDouble"] == "Infinity"

    log_path = tmp_path / "Events.jsonl"
    secret = b"ev-secret"
    bus1 = events.EventBus(log_path=log_path, secret=secret)
    bus2 = events.EventBus(log_path=log_path, secret=secret)
    seen: list[str] = []
    bus1.subscribe("e", lambda _ev: (_ for _ in ()).throw(RuntimeError("boom")))
    bus1.subscribe("e", lambda ev: seen.append(str(ev["payload"]["n"])))
    bus1.emit("e", {"n": 1})
    bus2.emit("e", {"n": 2})
    assert seen == ["1"]
    assert events.verify_chain(bus1.replay(), secret) == (True, "ok")
    with log_path.open("a", encoding="utf-8") as handle:
        handle.write('{"partial": ')
    assert len(bus1.replay()) == 2
    assert events.ssh_verify_payload({"a": 1}, "sig", tmp_path / "signers", "-evil") is False
    assert events.ssh_verify_payload({"a": 1}, "sig", tmp_path / "missing", "p@example") is False

    ledger = tmp_path / "slo.jsonl"
    base = datetime.datetime(2026, 12, 20, 10, 0, tzinfo=datetime.UTC)
    rows = [
        {"action": "pr.open", "target": "P-1", "ts": base.isoformat()},
        {
            "action": "pr.merge",
            "target": "P-1",
            "ts": (base + datetime.timedelta(minutes=5)).isoformat(),
        },
        {
            "action": "pr.open",
            "target": "P-1",
            "ts": (base + datetime.timedelta(hours=1)).isoformat(),
        },
        {"action": "pr.open", "target": "P-2", "ts": base.isoformat()},
        {
            "action": "pr.close",
            "target": "P-2",
            "ts": (base + datetime.timedelta(minutes=10)).isoformat(),
        },
        {"action": "review.claim", "target": "T-9", "ts": base.isoformat()},
    ]
    ledger.write_text("\n".join(json.dumps(r) for r in rows) + "\n", encoding="utf-8")
    m = slo.measure_from_ledger(ledger, now=base + datetime.timedelta(hours=3))
    assert m.merge_stall_hours == pytest.approx(3.0)
    assert slo._p90([1.0, 10.0]) == 10.0

    corrupt_repo = tmp_path / "corrupt-slo"
    corrupt_team = _init_team(corrupt_repo, "Ops")
    (corrupt_team / "Ledger.jsonl").write_text("{bad json\n", encoding="utf-8")
    assert cli.main(["slo", "--project", str(corrupt_repo), "--team", "ops", "evaluate"]) == 2
    capsys.readouterr()

    sarif_text = json.dumps(
        {
            "version": "2.1.0",
            "runs": [
                {
                    "results": [
                        {
                            "ruleId": "R1",
                            "kind": "fail",
                            "message": {"text": "line1\tline2\nline3"},
                            "locations": [
                                {
                                    "physicalLocation": {
                                        "artifactLocation": {
                                            "uri": f"file://{tmp_path.as_posix()}/src/../src/a.py"
                                        },
                                        "region": {"startLine": 3},
                                    }
                                }
                            ],
                        }
                    ]
                }
            ],
        }
    )
    findings = sarif.parse_sarif(sarif_text, strict=True, repo_root=tmp_path)
    assert findings[0].level == "warning"
    assert findings[0].path == "src/a.py"
    sarif_file = tmp_path / "ok.sarif"
    sarif_file.write_text(sarif_text, encoding="utf-8")
    assert cli.main(["sarif", "import", "--project", str(tmp_path), "--file", str(sarif_file)]) == 0
    tsv = capsys.readouterr().out
    assert "line1 line2 line3" in tsv

    bad_sarif = tmp_path / "bad.sarif"
    bad_sarif.write_text("{not json", encoding="utf-8")
    assert cli.main(["sarif", "import", "--file", str(bad_sarif)]) == 2
    capsys.readouterr()

    graph = federation.FederationGraph(
        [
            federation.FederatedNode("r", "T-1", status="todo", deps=("r:MISSING",)),
        ]
    )
    with pytest.raises(ValueError, match="missing federation dependencies"):
        graph.topological_waves()
    with pytest.raises(ValueError, match="invalid status"):
        federation.FederatedNode("r", "T-2", status="unknown")
    g_ready = federation.FederationGraph(
        [
            federation.FederatedNode("r", "T-1", status="doing"),
            federation.FederatedNode("r", "T-2", status="todo"),
        ]
    )
    assert [n.key for n in g_ready.ready_nodes()] == ["r:T-2"]

    deep_nodes = [
        federation.FederatedNode(
            "r",
            f"T-{i}",
            deps=((f"r:T-{i - 1}",) if i > 0 else ()),
        )
        for i in range(1500)
    ]
    deep_graph = federation.FederationGraph(deep_nodes)
    assert deep_graph.detect_cycles() == []


def test_windows_sarif_uri_and_mount_path_validation() -> None:
    from teamwork import sandbox

    win_root = SimpleNamespace(
        resolve=lambda: SimpleNamespace(as_posix=lambda: "c:/Users/runner/proj")
    )
    assert (
        sarif._normalize_uri("file://C:/Users/runner/proj/src/../src/a.py", win_root) == "src/a.py"  # type: ignore[arg-type]
    )
    assert sarif._normalize_uri("file:///C:/Users/runner/proj/src/a.py", win_root) == "src/a.py"  # type: ignore[arg-type]
    assert sarif._normalize_uri("/C:/Users/runner/proj/src/a.py", win_root) == "src/a.py"  # type: ignore[arg-type]

    assert (
        sandbox._validated_mount_path("worktree", r"C:\Users\runner\tree", reject_colon=True)
        == r"C:\Users\runner\tree"
    )
    assert (
        sandbox._validated_mount_path("worktree", "C:/Users/runner/tree", reject_colon=True)
        == "C:/Users/runner/tree"
    )
    with pytest.raises(ValueError, match="invalid mount path"):
        sandbox._validated_mount_path("worktree", r"C:\Users\runner\tree:ro", reject_colon=True)
    with pytest.raises(ValueError, match="invalid mount path"):
        sandbox._validated_mount_path("worktree", "/tmp/work:ro,exec", reject_colon=True)
    with pytest.raises(ValueError, match="invalid mount path"):
        sandbox._validated_mount_path("worktree", "rel:inject", reject_colon=True)
