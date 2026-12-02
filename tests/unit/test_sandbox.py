"""Unit: SandboxLauncher credential scrubbing, Docker argv construction, mode selection and lane wiring."""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

import pytest

from teamwork import engine, lanes, policy
from teamwork.protocols import LauncherAdapter
from teamwork.sandbox import (
    READONLY_ENV,
    VALID_MODES,
    SandboxLauncher,
    build_docker_argv,
    launcher_for_mode,
    scrub_env,
)

ROSTER = "ceo,developer-1,developer-2,tester-1,reviewer-1,reviewer-2"

MODE_ROWS = (
    ("local", "local", False),
    ("docker", "docker", False),
    ("container", "docker", False),
    ("readonly", "local", True),
)


class RecordingLauncher:
    """A launcher that records ``start`` without touching a process."""

    def __init__(self) -> None:
        self.starts: list[tuple] = []

    def mode(self) -> str:
        return "fake"

    def start(
        self,
        lane_id: str,
        command: Any,
        cwd: Path,
        env: Any,
        timeout_seconds: float,
    ) -> dict:
        self.starts.append((lane_id, list(command), cwd, dict(env), timeout_seconds))
        return {"lane_id": lane_id, "pid": 9090, "state": "running"}

    def status(self, lane_id: str) -> dict:
        return {"lane_id": lane_id, "state": "unknown"}

    def stop(self, lane_id: str) -> bool:
        return False


def team_root(project: Path) -> Path:
    return (
        project / engine.TEAM_ROOT_DIR / engine.TEAMS_SUBDIR / engine.team_slug(project)
    ).resolve()


def init(cli, project: Path) -> Path:
    assert cli("--project", project, "init", "--agents", ROSTER, "--no-git") == 0
    return team_root(project)


def prepared(cli, project: Path) -> tuple[Path, lanes.Assignment]:
    root = init(cli, project)
    assert cli("--project", project, "task", "add", "developer", "a task", "--priority", "P1") == 0
    return root, lanes.Assignment("Developer-1", "developer", "T-0001", "a task")


def test_scrub_env_strips_secrets_and_honors_allowlist() -> None:
    raw = {
        "PATH": "/usr/bin",
        "AWS_SECRET_ACCESS_KEY": "secret",
        "GITHUB_TOKEN": "ghp_123",
        "MY_CUSTOM_API_KEY": "sk-123",
        "SSH_AUTH_SOCK": "/tmp/agent",
        "SAFE_VAR": "ok",
    }
    cleaned = scrub_env(raw, allowlist=("GITHUB_TOKEN",))
    assert cleaned == {"PATH": "/usr/bin", "GITHUB_TOKEN": "ghp_123", "SAFE_VAR": "ok"}


def test_docker_sandbox_builds_hardened_argv(tmp_path: Path) -> None:
    launcher = SandboxLauncher(sandbox_mode="docker", docker_image="python:3.13-slim")
    assert isinstance(launcher, LauncherAdapter)
    assert launcher.mode() == "docker"
    argv = build_docker_argv(
        image="python:3.13-slim",
        command=["pytest", "-q"],
        cwd=tmp_path,
        env={"PYTHONUTF8": "1"},
    )
    assert "--network=none" in argv
    assert "--read-only" in argv
    assert "--cap-drop=ALL" in argv
    assert argv[-3:] == ["python:3.13-slim", "pytest", "-q"]


def test_local_sandbox_starts_and_stops_process(tmp_path: Path) -> None:
    launcher = SandboxLauncher(sandbox_mode="local")
    assert isinstance(launcher, LauncherAdapter)
    info = launcher.start(
        lane_id="lane-1",
        command=[sys.executable, "-c", "print('ok')"],
        cwd=tmp_path,
        env={"AWS_SECRET_ACCESS_KEY": "must-not-leak"},
        timeout_seconds=10.0,
    )
    assert info["state"] == "running"
    proc = launcher._procs["lane-1"]
    proc.wait(timeout=5)
    st = launcher.status("lane-1")
    assert st["state"] == "exited"
    assert st["exit_code"] == 0
    assert launcher.stop("lane-1") is True


def test_valid_modes_match_the_policy_mode_names() -> None:
    assert VALID_MODES == ("local", "docker", "container", "readonly")
    assert set(policy.VALID_SANDBOX_MODES).issubset(VALID_MODES)


@pytest.mark.parametrize(("mode", "expected_mode", "expected_readonly"), MODE_ROWS)
def test_launcher_for_mode_maps_every_mode(
    mode: str, expected_mode: str, expected_readonly: bool, tmp_path: Path
) -> None:
    launcher = launcher_for_mode(mode)
    assert isinstance(launcher, LauncherAdapter)
    assert launcher.mode() == expected_mode
    assert launcher.readonly is expected_readonly
    argv, env = launcher.prepare_command(["pytest"], tmp_path, {"GITHUB_TOKEN": "secret"})
    assert "GITHUB_TOKEN" not in env
    if expected_readonly:
        assert all(env[key] == value for key, value in READONLY_ENV.items())
    if expected_mode == "docker":
        assert argv[:2] == ["docker", "run"]
        assert "--read-only" in argv
    else:
        assert argv == ["pytest"]


@pytest.mark.parametrize("mode", ["", "bogus", "LOCALHOST"])
def test_launcher_for_mode_rejects_unknown(mode: str) -> None:
    with pytest.raises(ValueError, match="unknown sandbox mode"):
        launcher_for_mode(mode)


def test_launcher_for_mode_returns_injected_launcher_unchanged() -> None:
    fake = RecordingLauncher()
    for mode in (*VALID_MODES, "bogus"):
        assert launcher_for_mode(mode, launcher=fake) is fake


def test_mode_mapping_starts_no_process(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    def forbidden(*args, **kwargs):
        raise AssertionError("mode mapping must not spawn a process")

    monkeypatch.setattr("teamwork.sandbox.subprocess.Popen", forbidden)
    for mode in VALID_MODES:
        launcher_for_mode(mode)
    launcher_for_mode("container").prepare_command(["pytest"], tmp_path, {})


def test_sandbox_adapter_is_none_by_default(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.delenv("TEAMWORK_SANDBOX_MODE", raising=False)
    assert lanes.sandbox_adapter(tmp_path) is None
    assert lanes.sandbox_adapter(tmp_path, mode="local") is None


@pytest.mark.parametrize(
    ("mode", "expected_mode"), (("container", "docker"), ("readonly", "local"))
)
def test_sandbox_adapter_selects_the_launcher(
    tmp_path: Path, mode: str, expected_mode: str
) -> None:
    adapter = lanes.sandbox_adapter(tmp_path, mode=mode)
    assert isinstance(adapter, SandboxLauncher)
    assert adapter.mode() == expected_mode


def test_sandbox_adapter_uses_injected_launcher(tmp_path: Path) -> None:
    fake = RecordingLauncher()
    assert lanes.sandbox_adapter(tmp_path, mode="container", launcher=fake) is fake
    assert lanes.sandbox_adapter(tmp_path, mode="local", launcher=fake) is fake


def test_sandbox_adapter_reads_the_configured_mode(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    (tmp_path / "Settings.json").write_text(
        json.dumps({"SandboxMode": "container"}), encoding="utf-8"
    )
    assert lanes.sandbox_adapter(tmp_path).mode() == "docker"
    monkeypatch.setenv("TEAMWORK_SANDBOX_MODE", "readonly")
    adapter = lanes.sandbox_adapter(tmp_path)
    assert adapter.mode() == "local"
    assert adapter.readonly is True


def test_spawn_keeps_the_existing_local_argv(
    cli, project: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root, assignment = prepared(cli, project)
    monkeypatch.delenv("TEAMWORK_SANDBOX_MODE", raising=False)
    calls: list[tuple] = []

    def fake_detach(argv: list, stdout, env: dict, cwd: str) -> int:
        calls.append((list(argv), dict(env), cwd))
        return 4242

    monkeypatch.setattr(lanes.lanerun, "detach", fake_detach)
    monkeypatch.setattr(lanes, "launcher_argv", lambda *args, **kwargs: ["fake-host", "run", "p"])
    run = lanes.spawn(root, [assignment], minutes=7, prompt="do it")

    assert calls[0][0] == [
        sys.executable,
        "-m",
        "teamwork.lanerun",
        "--run",
        str(lanes.run_path(root, "L-0001")),
        "--timeout",
        "420",
        "--",
        "fake-host",
        "run",
        "p",
    ]
    assert calls[0][1]["TEAMWORK_LANE"] == "L-0001"
    assert calls[0][2] == str(lanes.project_of(root))
    assert run["pid"] == 4242


def test_spawn_routes_a_configured_container_through_the_launcher(
    cli, project: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root, assignment = prepared(cli, project)
    (root / "Settings.json").write_text(json.dumps({"SandboxMode": "container"}), encoding="utf-8")
    starts: list[tuple] = []

    def fake_start(self, lane_id, command, cwd, env, timeout_seconds):
        starts.append((lane_id, list(command), cwd, dict(env), timeout_seconds))
        return {"lane_id": lane_id, "pid": 9090, "mode": self.mode(), "state": "running"}

    def forbidden(*args, **kwargs):
        raise AssertionError("a configured container must not use the direct path")

    def no_process(*args, **kwargs):
        raise AssertionError("no real docker process may be started")

    monkeypatch.setattr(SandboxLauncher, "start", fake_start)
    monkeypatch.setattr(lanes.lanerun, "detach", forbidden)
    monkeypatch.setattr("teamwork.sandbox.subprocess.Popen", no_process)
    monkeypatch.setattr(lanes, "launcher_argv", lambda *args, **kwargs: ["fake-host", "run", "p"])
    run = lanes.spawn(root, [assignment], minutes=7, prompt="do it")

    assert starts[0][0] == "L-0001"
    assert starts[0][1] == [
        sys.executable,
        "-m",
        "teamwork.lanerun",
        "--run",
        str(lanes.run_path(root, "L-0001")),
        "--timeout",
        "420",
        "--",
        "fake-host",
        "run",
        "p",
    ]
    assert starts[0][2] == lanes.project_of(root)
    assert "GITHUB_TOKEN" not in starts[0][3]
    assert starts[0][4] == 420.0
    assert run["pid"] == 9090
