"""Unit: Milestone M6 Wave 1B runtime, deploy, events, forge, bus, and config tests."""

from __future__ import annotations

import http.client
import json
import os
import shutil
import socket
import subprocess
import threading
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

import pytest

from teamwork import config, controlplane, daemon, deploy, events, forge, health, messages
from teamwork.protocols import ForgeAdapter

REPO_ROOT = Path(__file__).resolve().parents[2]
BUS_TS = REPO_ROOT / "extensions" / "teamwork-bus.ts"


@contextmanager
def _serve(state: controlplane.ControlPlaneState) -> Iterator[int]:
    server = controlplane.create_server(state, host="127.0.0.1", port=0)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield int(server.server_address[1])
    finally:
        controlplane.begin_shutdown(server, state)
        thread.join(timeout=3.0)
        controlplane.finish_shutdown(server, state, timeout=3.0)


def _get_status(port: int, path: str, headers: dict[str, str] | None = None) -> int:
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=3.0)
    try:
        conn.request("GET", path, headers=headers or {})
        resp = conn.getresponse()
        resp.read()
        return resp.status
    finally:
        conn.close()


def test_readyz_auth_default_vs_opt_in_and_metrics_always_protected(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("TEAMWORK_READYZ_UNAUTHENTICATED", raising=False)
    monkeypatch.setattr(
        health,
        "run_health_check",
        lambda **_kwargs: health.HealthReport(status=health.STATUS_OK, checks=()),
    )
    tok = "cp-" + "t" * 20

    default_state = controlplane.ControlPlaneState(repo=tmp_path, auth_token=tok)
    with _serve(default_state) as port:
        assert _get_status(port, "/readyz") == 401
        assert _get_status(port, "/metrics") == 401
        assert _get_status(port, "/readyz", {"Authorization": f"Bearer {tok}"}) == 200
        assert _get_status(port, "/metrics", {"Authorization": f"Bearer {tok}"}) == 200

    open_readyz = controlplane.ControlPlaneState(
        repo=tmp_path, auth_token=tok, allow_unauthenticated_readyz=True
    )
    with _serve(open_readyz) as port:
        assert _get_status(port, "/readyz") == 200
        assert _get_status(port, "/metrics") == 401

    monkeypatch.setenv("TEAMWORK_READYZ_UNAUTHENTICATED", "1")
    env_state = controlplane.ControlPlaneState(repo=tmp_path, auth_token=tok)
    with _serve(env_state) as port:
        assert _get_status(port, "/readyz") == 200
        assert _get_status(port, "/metrics") == 401

    forced_closed = controlplane.ControlPlaneState(
        repo=tmp_path, auth_token=tok, allow_unauthenticated_readyz=False
    )
    with _serve(forced_closed) as port:
        assert _get_status(port, "/readyz") == 401
        assert _get_status(port, "/metrics") == 401


def test_controlplane_ipv6_family_and_daemon_probe_tcp(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    state = controlplane.ControlPlaneState(repo=tmp_path)
    server_v4 = controlplane.create_server(state, host="127.0.0.1", port=0)
    try:
        assert server_v4.address_family == socket.AF_INET
    finally:
        server_v4.server_close()

    try:
        server_v6 = controlplane.create_server(state, host="::1", port=0)
    except OSError:
        pass
    else:
        try:
            assert server_v6.address_family == socket.AF_INET6
        finally:
            server_v6.server_close()

    probed: list[tuple[str, int]] = []

    class DummySocket:
        def __enter__(self) -> DummySocket:
            return self

        def __exit__(self, *_args: Any) -> None:
            return None

    def fake_connect(address: tuple[str, int], timeout: float = 0.2) -> DummySocket:
        probed.append(address)
        return DummySocket()

    monkeypatch.setattr(socket, "create_connection", fake_connect)
    assert daemon._probe_tcp("", 8080) is True
    assert daemon._probe_tcp("0.0.0.0", 8080) is True
    assert daemon._probe_tcp("::", 8080) is True
    assert daemon._probe_tcp("::1", 8080) is True
    assert daemon._probe_tcp("fe80::1", 8080) is True
    assert daemon._probe_tcp("127.0.0.2", 8080) is True
    assert probed == [
        ("127.0.0.1", 8080),
        ("127.0.0.1", 8080),
        ("::1", 8080),
        ("::1", 8080),
        ("::1", 8080),
        ("127.0.0.2", 8080),
    ]


def test_deploy_k8s_and_helm_readyz_servicemonitor_and_access_mode(tmp_path: Path) -> None:
    k8s = deploy.render_k8s()
    assert "TEAMWORK_READYZ_UNAUTHENTICATED" in k8s["deployment.yaml"]
    assert 'value: "1"' in k8s["deployment.yaml"]
    assert "    - ReadWriteOnce" in k8s["pvc.yaml"]

    k8s_rwx = deploy.render_k8s(access_mode="ReadWriteMany")
    assert "    - ReadWriteMany" in k8s_rwx["pvc.yaml"]

    helm = deploy.render_helm()
    assert "TEAMWORK_READYZ_UNAUTHENTICATED" in helm["templates/deployment.yaml"]
    assert "accessModes:\n    - ReadWriteOnce" in helm["values.yaml"]
    assert ".Values.persistence.accessModes" in helm["templates/pvc.yaml"]
    sm = helm["templates/servicemonitor.yaml"]
    assert "authorization:" in sm
    assert "type: Bearer" in sm
    assert "key: TEAMWORK_CONTROLPLANE_TOKEN" in sm
    assert "optional: true" in sm
    assert ".Values.secret.existingSecret" in sm

    helm_rwx = deploy.render_helm(access_mode="ReadWriteMany")
    assert "accessModes:\n    - ReadWriteMany" in helm_rwx["values.yaml"]

    with pytest.raises(ValueError, match="access_mode"):
        deploy.render_k8s(access_mode="InvalidMode")
    with pytest.raises(ValueError, match="access_mode"):
        deploy.render_helm(access_mode="InvalidMode")

    k8s_dir = tmp_path / "k8s"
    helm_dir = tmp_path / "helm"
    deploy.write_k8s(k8s_dir, access_mode="ReadWriteMany")
    deploy.write_helm(helm_dir, access_mode="ReadWriteMany")
    assert "ReadWriteMany" in (k8s_dir / "pvc.yaml").read_text(encoding="utf-8")
    assert "ReadWriteMany" in (helm_dir / "values.yaml").read_text(encoding="utf-8")


def test_events_tail_seek_handles_large_log_partial_tail_and_oversized_event(
    tmp_path: Path,
) -> None:
    log = tmp_path / "Events.jsonl"
    secret = b"tail-seek-secret"
    filler = "not-json-prefix " * 6000 + "\n"
    r1 = events.sign_record({"event_type": "e1", "payload": {"pad": "x" * 1024}}, secret)
    r2 = events.sign_record({"event_type": "e2", "payload": {"n": 2}}, secret, prev_hash=r1["sig"])
    with log.open("w", encoding="utf-8", newline="\n") as handle:
        handle.write(filler)
        handle.write(json.dumps(r1, sort_keys=True) + "\n")
        handle.write(json.dumps(r2, sort_keys=True) + "\n")
        handle.write('{"partial": ')
    assert log.stat().st_size > 65536
    assert events._read_tail_sig(log) == r2["sig"]

    big_log = tmp_path / "BigEvent.jsonl"
    big = events.sign_record({"event_type": "big", "payload": {"pad": "y" * 70000}}, secret)
    big_log.write_text(json.dumps(big, sort_keys=True) + "\n", encoding="utf-8", newline="\n")
    assert big_log.stat().st_size > 65536
    assert events._read_tail_sig(big_log) == big["sig"]


def test_forge_adapters_declare_capabilities_and_is_stub() -> None:
    gh = forge.GitHubForgeAdapter()
    gl = forge.GitLabForgeAdapter()
    gt = forge.GiteaForgeAdapter()
    bb = forge.BitbucketForgeAdapter()
    az = forge.AzureDevOpsForgeAdapter()

    for adapter in (gh, gl, gt, bb, az):
        assert isinstance(adapter, ForgeAdapter)
        assert isinstance(adapter.capabilities, dict)
        assert isinstance(adapter.is_stub, bool)

    assert gh.is_stub is False
    assert all(v == "real" for v in gh.capabilities.values())
    assert gl.is_stub is False
    assert all(v == "real" for v in gl.capabilities.values())
    assert gt.is_stub is True
    assert gt.capabilities["check_status"] == "stub"
    assert gt.capabilities["default_branch"] == "real"
    assert gt.capabilities["list_open_prs"] == "real"
    assert bb.is_stub is True
    assert all(v == "stub" for v in bb.capabilities.values())
    assert az.is_stub is True
    assert az.capabilities["list_open_prs"] == "real"
    assert az.capabilities["default_branch"] == "stub"
    assert az.capabilities["check_status"] == "stub"


def test_messages_packet_lines_only_marks_displayed_batch_seen(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv(messages.BUS_ENV, raising=False)
    root = tmp_path / "repo"
    for i in range(10):
        messages.send(
            root,
            sender="CEO",
            recipient="session:s1",
            subject=f"msg-{i:02d}",
            priority="normal",
        )
    keys = messages.bus_keys_for("s1")
    first = messages.packet_lines(root, "Developer-1", bus_keys=keys, session="s1", mark=True)
    assert first[0].startswith("## Messages for you (10 pending")
    assert "+2 more" in "\n".join(first)
    seen_after_first = messages.read_watermark(root, "s1")
    assert len(seen_after_first) == messages.INBOX_LINES

    second = messages.packet_lines(root, "Developer-1", bus_keys=keys, session="s1", mark=True)
    assert second[0].startswith("## Messages for you (2 pending")
    second_text = "\n".join(second)
    assert "msg-08" in second_text
    assert "msg-09" in second_text
    assert len(messages.read_watermark(root, "s1")) == 10
    assert messages.packet_lines(root, "Developer-1", bus_keys=keys, session="s1", mark=True) == []


def test_ts_bus_batches_delivery_and_releases_lock(tmp_path: Path) -> None:
    if shutil.which("node") is None:
        pytest.skip("node is not installed")
    project = tmp_path / "proj"
    bus = project / ".pi" / "Teamwork" / "Bus"
    sess_dir = bus / "session-s99"
    sess_dir.mkdir(parents=True)
    for i in range(1, 11):
        mid = f"M-{i:04d}"
        (sess_dir / f"{mid}.json").write_text(
            json.dumps(
                {
                    "id": mid,
                    "from": "CEO",
                    "to": "session:s99",
                    "subject": f"subj-{i:02d}",
                    "priority": "normal",
                    "created": f"2026-12-20T10:{i:02d}:00",
                    "state": "pending",
                }
            ),
            encoding="utf-8",
            newline="\n",
        )
    script = f"""
import assert from "node:assert/strict";
import {{ existsSync, readFileSync }} from "node:fs";
const mod = await import({json.dumps(BUS_TS.as_uri())});
const sampleRows = Array.from({{ length: 10 }}, (_, i) => ({{ id: `M-${{String(i + 1).padStart(4, "0")}}`, subject: `s${{i}}` }}));
const rendered = mod.mailText(sampleRows.slice(0, 8), 10);
assert.ok(rendered.includes("10 pending message(s)"));
assert.ok(rendered.includes("+2 more"));

process.env.TEAMWORK_AGENT_HOST = "pi";
process.env.PI_SESSION_ID = "s99";
process.env.TEAMWORK_ROOT = {json.dumps(str(project))};
delete process.env.TEAMWORK_TEAM;
delete process.env.TEAMWORK_BUS;

const handlers = new Map();
const sent = [];
mod.default({{
  on: (name, fn) => handlers.set(name, fn),
  sendMessage: (msg) => sent.push(msg.content),
}});
const beforeStart = handlers.get("before_agent_start");
await beforeStart({{}}, {{ cwd: {json.dumps(str(project))} }});
assert.equal(sent.length, 1);
assert.ok(sent[0].includes("10 pending message(s)"));
assert.ok(sent[0].includes("+2 more"));
assert.equal(JSON.parse(readFileSync({json.dumps(str(sess_dir / "M-0008.json"))}, "utf-8")).state, "taken");
assert.equal(JSON.parse(readFileSync({json.dumps(str(sess_dir / "M-0009.json"))}, "utf-8")).state, "pending");
assert.equal(JSON.parse(readFileSync({json.dumps(str(sess_dir / "M-0010.json"))}, "utf-8")).state, "pending");
assert.equal(existsSync({json.dumps(str(bus / ".lock"))}), false);

await beforeStart({{}}, {{ cwd: {json.dumps(str(project))} }});
assert.equal(sent.length, 2);
assert.ok(sent[1].includes("2 pending message(s)"));
assert.ok(sent[1].includes("subj-09"));
assert.ok(sent[1].includes("subj-10"));
assert.equal(JSON.parse(readFileSync({json.dumps(str(sess_dir / "M-0009.json"))}, "utf-8")).state, "taken");
assert.equal(JSON.parse(readFileSync({json.dumps(str(sess_dir / "M-0010.json"))}, "utf-8")).state, "taken");
assert.equal(existsSync({json.dumps(str(bus / ".lock"))}), false);
console.log(JSON.stringify({{ ok: true }}));
"""
    env = os.environ.copy()
    env.pop("NODE_OPTIONS", None)
    done = subprocess.run(
        ["node", "--input-type=module", "-e", script],
        capture_output=True,
        text=True,
        env=env,
        timeout=30,
        check=False,
    )
    assert done.returncode == 0, done.stderr
    assert json.loads(done.stdout.strip().splitlines()[-1]) == {"ok": True}


def test_config_m6_known_env_and_non_provider_keys() -> None:
    expected_env = {
        "TEAMWORK_READYZ_UNAUTHENTICATED",
        "TEAMWORK_ORCHESTRATOR",
        "TEAMWORK_MODEL_PLANNER",
        "TEAMWORK_MODEL_EXECUTOR",
        "TEAMWORK_PLAN_MINUTES",
        "TEAMWORK_PLAN_TOOL_BUDGET",
        "TEAMWORK_MAX_REPLANS",
        "TEAMWORK_LANE_ENV_ALLOWLIST",
    }
    assert expected_env <= config.KNOWN_ENV
    expected_settings = {
        "MemoryStallMinutes",
        "Models",
        "SignCommits",
        "TeamId",
        "Orchestrator",
        "OrchestratorMode",
        "PlanMinutes",
        "PlanToolBudget",
        "MaxReplans",
        "LaneEnvAllowlist",
    }
    assert expected_settings <= set(config.SETTINGS_NON_PROVIDER)
