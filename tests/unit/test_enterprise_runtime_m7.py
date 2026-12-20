"""Unit: Milestone M7 Wave 1B runtime, config, deploy, daemon, sandbox, CLI, and TS extension tests."""

from __future__ import annotations

import argparse
import http.client
import json
import os
import shutil
import stat
import subprocess
import time
from pathlib import Path
from typing import Any

import pytest

from teamwork import config, daemon, deploy, io, otlp, sandbox
from teamwork.commands import contributecmd, enterprise, sandboxcmd

REPO_ROOT = Path(__file__).resolve().parents[2]
BUS_TS = REPO_ROOT / "extensions" / "teamwork-bus.ts"
STATUS_EXT_TS = REPO_ROOT / "extensions" / "tw-status.ts"
STATUS_PLUGIN_TS = REPO_ROOT / "plugins" / "tw-status" / "index.ts"

requires_node = pytest.mark.skipif(shutil.which("node") is None, reason="node is not installed")


def _run_node(script: str) -> Any:
    res = subprocess.run(
        ["node", "--experimental-strip-types", "--input-type=module", "-e", script],
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
        check=False,
        timeout=30,
    )
    assert res.returncode == 0, res.stderr
    return json.loads(res.stdout.strip())


def test_config_m7_known_env_and_non_provider_settings() -> None:
    for key in (
        "TEAMWORK_ALLOW_EXPENSIVE",
        "TEAMWORK_MAX_EXPENSIVE_RUNS",
        "TEAMWORK_MAX_PLANNER_SHARE",
        "AGY_EXECUTOR_MODEL",
        "AIDER_MODEL",
    ):
        assert key in config.KNOWN_ENV
    for setting in ("AllowExpensive", "MaxExpensiveRuns", "MaxPlannerTokenShare"):
        assert setting in config.SETTINGS_NON_PROVIDER


def test_deploy_sets_require_webhook_timestamp_and_keeps_placeholders() -> None:
    k8s = deploy.render_k8s()
    assert "TEAMWORK_REQUIRE_WEBHOOK_TIMESTAMP" in k8s["deployment.yaml"]
    assert '"<REPLACE_WITH_WEBHOOK_KEY>"' in k8s["secret.yaml"]
    assert '"<REPLACE_WITH_CONTROLPLANE_TOKEN>"' in k8s["secret.yaml"]
    helm = deploy.render_helm()
    assert "TEAMWORK_REQUIRE_WEBHOOK_TIMESTAMP" in helm["templates/deployment.yaml"]


def test_daemon_foreground_owns_and_ledger_bootstrap(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    d = daemon.Daemon(tmp_path, "ops")
    assert daemon.Daemon(tmp_path).team == tmp_path.name
    d._write_meta(pid=99911, host="127.0.0.1", port=4444, token="tok")
    meta = d._read_meta()
    assert meta is not None and meta["repo"] == str(tmp_path)

    monkeypatch.setattr(
        daemon,
        "_cmdline",
        lambda _pid: f"python scripts/teamwork.py --project {tmp_path} daemon start --foreground",
    )
    assert d._owns(99911) is True
    assert d._owns(12345) is False

    other = daemon.Daemon(tmp_path / "other", "ops")
    other.meta_path.parent.mkdir(parents=True, exist_ok=True)
    other.meta_path.write_text(
        json.dumps({"pid": 99911, "repo": str(tmp_path)}), encoding="utf-8", newline="\n"
    )
    assert other._owns(99911) is False
    other.meta_path.unlink()
    assert other._owns(99911) is False

    def stop_immediately(_server: Any, _state: Any) -> None:
        return None

    class FakeServer:
        server_address = ("127.0.0.1", 55555)

        def serve_forever(self, poll_interval: float = 0.1) -> None:
            raise KeyboardInterrupt

        def server_close(self) -> None:
            pass

    monkeypatch.setattr(
        "teamwork.controlplane.create_server",
        lambda *_a, **_k: FakeServer(),
    )
    monkeypatch.setattr("teamwork.controlplane.finish_shutdown", stop_immediately)

    uninit = daemon.Daemon(tmp_path / "uninit", "ops")
    assert not uninit.team_root.exists()
    uninit._serve(host="127.0.0.1", port=0)
    assert not (uninit.team_root / config.F_LEDGER).exists()

    d.team_root.mkdir(parents=True, exist_ok=True)
    d._serve(host="127.0.0.1", port=0)
    ledger = d.team_root / config.F_LEDGER
    assert ledger.is_file()
    assert ledger.read_text(encoding="utf-8") == ""

    ledger.write_text('{"keep":true}\n', encoding="utf-8", newline="\n")
    d._serve(host="127.0.0.1", port=0)
    assert ledger.read_text(encoding="utf-8") == '{"keep":true}\n'


def test_sandbox_mount_validation_and_launcher_state_isolation(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    podman = sandbox.PodmanBackend(
        runner=lambda *_a, **_k: None, which=lambda _x: "/usr/bin/podman"
    )
    _name, argv = podman._create_argv(
        lane="dev1",
        worktree=tmp_path / "wt",
        state=tmp_path / "state",
        team="ops",
        image=sandbox.DEFAULT_IMAGE,
        network="none",
        memory="1g",
        cpus="1",
        pids=64,
        nofile=1024,
        env_allowlist=(),
    )
    assert "--init" not in argv
    with pytest.raises(ValueError, match="invalid mount path for worktree"):
        podman._create_argv(
            lane="dev1",
            worktree=tmp_path / "bad,wt",
            state=tmp_path / "state",
            team="ops",
            image=sandbox.DEFAULT_IMAGE,
            network="none",
            memory="1g",
            cpus="1",
            pids=64,
            nofile=1024,
            env_allowlist=(),
        )
    with pytest.raises(ValueError, match="invalid mount path for state"):
        podman._create_argv(
            lane="dev1",
            worktree=tmp_path / "wt",
            state=tmp_path / "bad\nstate",
            team="ops",
            image=sandbox.DEFAULT_IMAGE,
            network="none",
            memory="1g",
            cpus="1",
            pids=64,
            nofile=1024,
            env_allowlist=(),
        )

    state_dir = tmp_path / "lane-state"
    wt_dir = tmp_path / "wt"
    wt_dir.mkdir()
    launcher = sandbox.SandboxLauncher(backend="docker", worktree=wt_dir, state=state_dir)

    class FakeProc:
        pid = 42
        stdout = None
        stderr = None

        def poll(self) -> int:
            return 0

    monkeypatch.setattr(subprocess, "Popen", lambda *_a, **_k: FakeProc())
    launcher.prepare_command(["echo", "hi"], wt_dir, {})
    assert "__prepared__" not in launcher._plans
    launcher.start("lane-a", ["echo", "hi"], wt_dir, {}, 30.0)
    assert "__prepared__" not in launcher._plans
    assert "lane-a" in launcher._plans
    assert state_dir.is_dir()
    assert (state_dir / "home").is_dir()
    if os.name == "posix":
        assert stat.S_IMODE(state_dir.stat().st_mode) == 0o700
        assert stat.S_IMODE((state_dir / "home").stat().st_mode) == 0o700


def test_otlp_catches_http_exception(monkeypatch: pytest.MonkeyPatch) -> None:
    class BoomOpener:
        def open(self, *_a: Any, **_k: Any) -> Any:
            raise http.client.RemoteDisconnected("peer dropped")

    monkeypatch.setattr(otlp.urllib.request, "build_opener", lambda *_a, **_k: BoomOpener())
    exporter = otlp.OTLPExporter("http://127.0.0.1:4318/v1/metrics", retries=0)
    verdict = exporter.export({"resourceMetrics": []})
    assert verdict["ok"] is False
    assert verdict["status"] == 0
    assert "peer dropped" in verdict["reason"]


def test_contributecmd_uses_atomic_write(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[tuple[Path, str]] = []
    real_atomic_write = io.atomic_write

    def spy_write(path: Path, text: str) -> None:
        calls.append((path, text))
        real_atomic_write(path, text)

    monkeypatch.setattr(io, "atomic_write", spy_write)
    monkeypatch.setattr(
        "teamwork.contribute_gate.evaluate",
        lambda *_a, **_k: {
            "record": {"mechanism_id": "tw-m-0001"},
            "exportable": True,
            "report": ["ok"],
            "path": "Runtime/Contributions/tw-m-0001.yaml",
        },
    )
    monkeypatch.setattr("teamwork.contribute.render", lambda *_a, **_k: "mechanism_id: tw-m-0001\n")
    monkeypatch.setattr("teamwork.engine.project_root", lambda _a: tmp_path)
    monkeypatch.setattr("teamwork.engine.project_of", lambda _r: tmp_path)

    args = argparse.Namespace(
        contribute_command="propose",
        draft="d.json",
        vocab="v.txt",
        upstream_corpus="c.txt",
    )
    assert contributecmd.cmd_contribute(args) == 0
    assert len(calls) == 1
    assert calls[0][0].name == "tw-m-0001.yaml"


def test_enterprise_arbiter_lowercase_and_sarif_route_merge(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("TEAMWORK_MEMORY_ARBITER", "CTO")
    report, errors = enterprise._config_report_with_errors()
    assert "TEAMWORK_MEMORY_ARBITER" not in report["invalid"]
    assert not any("TEAMWORK_MEMORY_ARBITER" in err for err in errors)

    repo = tmp_path / "repo"
    repo.mkdir()
    (repo / "teamwork.config.json").write_text(
        json.dumps({"scan_route": [["custom/**", "security-auditor"]]}),
        encoding="utf-8",
    )
    sarif_file = tmp_path / "scan.sarif"
    sarif_file.write_text(
        json.dumps(
            {
                "version": "2.1.0",
                "runs": [
                    {
                        "tool": {"driver": {"name": "scanner"}},
                        "results": [
                            {
                                "ruleId": "R1",
                                "level": "warning",
                                "message": {"text": "custom hit"},
                                "locations": [
                                    {
                                        "physicalLocation": {
                                            "artifactLocation": {"uri": "custom/mod.py"},
                                            "region": {"startLine": 3},
                                        }
                                    }
                                ],
                            },
                            {
                                "ruleId": "R2",
                                "level": "warning",
                                "message": {"text": "src hit"},
                                "locations": [
                                    {
                                        "physicalLocation": {
                                            "artifactLocation": {"uri": "src/app.py"},
                                            "region": {"startLine": 7},
                                        }
                                    }
                                ],
                            },
                        ],
                    }
                ],
            }
        ),
        encoding="utf-8",
    )
    args = argparse.Namespace(project=str(repo), file=str(sarif_file), as_json=True)
    assert enterprise.cmd_sarif_import(args) == 0
    routed = json.loads(capsys.readouterr().out)["routed"]
    assert "security-auditor" in routed
    assert routed["security-auditor"][0]["path"] == "custom/mod.py"
    assert "developer" in routed
    assert routed["developer"][0]["path"] == "src/app.py"


def test_sandboxcmd_sanitizes_container_name_and_cleans_up_on_timeout(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    wt = tmp_path / "feat bad@name"
    wt.mkdir()
    monkeypatch.setattr(
        sandbox,
        "select_backend",
        lambda _pref: sandbox.BackendInfo(
            name="docker", isolation="container", available=True, executable="docker"
        ),
    )
    args = argparse.Namespace(
        backend="docker",
        worktree=str(wt),
        state=str(tmp_path / "st"),
        command=["echo", "ok"],
        dry_run=False,
        as_json=False,
    )
    plan = sandboxcmd._plan(args)
    name_idx = plan.argv.index("--name") + 1
    assert plan.argv[name_idx] == f"teamwork-feat-bad-name-{os.getpid()}"

    calls: list[list[str]] = []

    def fake_run(cmd: list[str], **_kwargs: Any) -> Any:
        calls.append(cmd)
        if len(calls) == 1:
            raise subprocess.TimeoutExpired(cmd, 1800)
        return subprocess.CompletedProcess(cmd, 0, "", "")

    monkeypatch.setattr(subprocess, "run", fake_run)
    assert sandboxcmd.cmd_run(args) == 124
    assert len(calls) == 2
    assert calls[1] == [plan.argv[0], "rm", "-f", plan.argv[name_idx]]


@requires_node
def test_ts_bus_lock_eviction_and_status_width_and_root_derivation(tmp_path: Path) -> None:
    bus_dir = tmp_path / ".pi" / "Teamwork" / "Bus"
    sess_dir = bus_dir / "session-s1"
    sess_dir.mkdir(parents=True)
    msg_file = sess_dir / "m1.json"
    msg_file.write_text(json.dumps({"id": "m1", "state": "pending"}), encoding="utf-8")
    lock_file = bus_dir / ".lock"
    lock_file.write_text(f"99999999.{time.time()}\n", encoding="utf-8")

    stale_dir = tmp_path / "stale-bus"
    stale_sess = stale_dir / "session-s2"
    stale_sess.mkdir(parents=True)
    stale_msg = stale_sess / "m2.json"
    stale_msg.write_text(json.dumps({"id": "m2", "state": "pending"}), encoding="utf-8")
    (stale_dir / ".lock").write_text(f"{os.getpid()}.{(time.time() - 60):.3f}\n", encoding="utf-8")

    proj = tmp_path / "proj"
    (proj / "scripts").mkdir(parents=True)
    (proj / "scripts" / "teamwork.py").write_text("", encoding="utf-8")
    team_dir = proj / ".pi" / "Teamwork" / "Teams" / "Ops"
    team_dir.mkdir(parents=True)

    bus_res = _run_node(
        f"""
import {{ readFileSync }} from "node:fs";
import {{ take }} from {json.dumps(BUS_TS.as_uri())};
take({json.dumps(str(bus_dir))}, [{{ key: "session:s1", id: "m1" }}], "s1");
take({json.dumps(str(stale_dir))}, [{{ key: "session:s2", id: "m2" }}], "s2");
console.log(JSON.stringify({{
  m1: JSON.parse(readFileSync({json.dumps(str(msg_file))}, "utf-8")).state,
  m2: JSON.parse(readFileSync({json.dumps(str(stale_msg))}, "utf-8")).state,
}}));
"""
    )
    assert bus_res == {"m1": "taken", "m2": "taken"}

    bus_src = BUS_TS.read_text(encoding="utf-8")
    assert "try {\n      take(bus, batch, session);\n    } catch {" in bus_src

    ext_res = _run_node(
        f"""
import {{ render }} from {json.dumps(STATUS_EXT_TS.as_uri())};
const lines = render({{
  instances: [{{
    instance: "dev-1",
    role: "developer",
    state: "busy",
    task: "T-1",
    elapsed_seconds: 10,
    remaining_seconds: 60,
    activity: "中文测试中文测试中文",
    last_seconds: 5,
  }}],
  counts: {{}},
}}, 60);
console.log(JSON.stringify({{ lines }}));
"""
    )
    assert len(ext_res["lines"]) == 2
    assert "· 5s" not in ext_res["lines"][1] or len(ext_res["lines"][1]) <= 60

    plugin_res = _run_node(
        f"""
import {{ discoverEngine }} from {json.dumps(STATUS_PLUGIN_TS.as_uri())};
const found = discoverEngine({{ TEAMWORK_ROOT: {json.dumps(str(team_dir))} }});
console.log(JSON.stringify({{ found }}));
"""
    )
    assert plugin_res["found"] is not None
    assert Path(plugin_res["found"]["engine"]) == proj / "scripts" / "teamwork.py"

    ext_src = STATUS_EXT_TS.read_text(encoding="utf-8")
    assert "if (cells(full) <= room) return full;" in ext_src
    assert "const root = stripTeamSuffix(env);" in ext_src
    plugin_src = STATUS_PLUGIN_TS.read_text(encoding="utf-8")
    assert "project: teamDir(process.cwd())" in plugin_src
