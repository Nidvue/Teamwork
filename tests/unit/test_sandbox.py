"""Unit: SandboxLauncher credential scrubbing, Docker argv construction, mode selection and lane wiring."""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

import pytest

from teamwork import engine, lanes, policy, sandbox
from teamwork.protocols import LauncherAdapter
from teamwork.sandbox import (
    READONLY_ENV,
    VALID_MODES,
    DockerBackend,
    ExecResult,
    PodmanBackend,
    SandboxCreateError,
    SandboxExecError,
    SandboxLauncher,
    SandboxSession,
    SandboxUnavailable,
    SessionStatus,
    backend_for,
    build_docker_argv,
    container_name,
    lane_state_dir,
    launcher_for_mode,
    scrub_env,
)

ROSTER = "ceo,developer-1,developer-2,tester-1,reviewer-1,reviewer-2"

MODE_ROWS = (
    ("local", "local", False),
    ("docker", "docker", False),
    ("container", "docker", False),
    ("agent-container", "docker", False),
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


def test_scrub_env_strips_every_credential_name() -> None:
    raw = {
        "PATH": "/usr/bin",
        "AWS_SECRET_ACCESS_KEY": "secret",
        "GITHUB_TOKEN": "your-token-here",
        "MY_CUSTOM_API_KEY": "your-key-here",
        "SSH_AUTH_SOCK": "/tmp/agent",
        "SAFE_VAR": "ok",
    }
    cleaned = scrub_env(raw)
    assert cleaned == {"PATH": "/usr/bin", "SAFE_VAR": "ok"}


def test_scrub_env_keeps_a_non_credential_name() -> None:
    cleaned = scrub_env({"PROJECT_REGISTRY": "registry.example"})
    assert cleaned == {"PROJECT_REGISTRY": "registry.example"}


@pytest.mark.parametrize("backend", ["podman", "docker", "apple-container", "bwrap"])
def test_plan_denies_a_credential_allow_env_name(backend: str, tmp_path: Path) -> None:
    worktree = tmp_path / "tree"
    state = tmp_path / "state"
    worktree.mkdir()
    state.mkdir()

    plan = sandbox.plan_for(
        backend,
        worktree,
        state,
        ["true"],
        env={"GITHUB_TOKEN": "your-token-here", "PROJECT_REGISTRY": "registry.example"},
        allow_env=["GITHUB_TOKEN", "PROJECT_REGISTRY"],
    )

    joined = " ".join(plan.argv)
    assert "GITHUB_TOKEN" not in joined
    assert "your-token-here" not in joined
    assert "GITHUB_TOKEN" not in plan.env
    assert plan.env["PROJECT_REGISTRY"] == "registry.example"


def test_session_env_denies_a_credential_name(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("GITHUB_TOKEN", "your-token-here")
    monkeypatch.setenv("PROJECT_REGISTRY", "registry.example")

    env = sandbox._session_env(["GITHUB_TOKEN", "PROJECT_REGISTRY"])

    assert "GITHUB_TOKEN" not in env
    assert env["PROJECT_REGISTRY"] == "registry.example"


def test_sandbox_run_dry_run_never_forwards_a_credential_allow_env(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys
) -> None:
    monkeypatch.setenv("GITHUB_TOKEN", "your-token-here")
    worktree = tmp_path / "tree"
    worktree.mkdir()
    monkeypatch.setattr(
        sandbox,
        "select_backend",
        lambda *a, **k: sandbox.BackendInfo(
            name="podman", isolation="container", available=True, executable="/usr/bin/podman"
        ),
    )

    code = engine.main(
        [
            "sandbox",
            "run",
            "--backend",
            "podman",
            "--worktree",
            str(worktree),
            "--state",
            str(tmp_path / "state"),
            "--dry-run",
            "--allow-env",
            "GITHUB_TOKEN",
            "--",
            "true",
        ]
    )

    assert code == 0
    printed = capsys.readouterr().out
    assert "GITHUB_TOKEN" not in printed
    assert "your-token-here" not in printed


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
    assert VALID_MODES == (
        "local",
        "docker",
        "container",
        "agent-container",
        "readonly",
        "bwrap",
    )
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


def test_spawn_keeps_the_local_record_byte_identical(
    cli, project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root, assignment = prepared(cli, project)
    monkeypatch.delenv("TEAMWORK_SANDBOX_MODE", raising=False)
    monkeypatch.setattr(lanes.lanerun, "detach", lambda *args, **kwargs: 4242)
    monkeypatch.setattr(lanes, "launcher_argv", lambda *args, **kwargs: ["fake-host", "run", "p"])
    run = lanes.spawn(root, [assignment], minutes=7, prompt="do it")
    assert not {
        "sandbox_backend",
        "sandbox_container",
        "sandbox_state",
    } & set(run)


def session_paths(tmp_path: Path) -> tuple[Path, Path, Path]:
    team = tmp_path / "Teamwork"
    worktree = team / "Runtime" / "Worktrees" / "Developer-1" / "T-0075"
    worktree.mkdir(parents=True)
    state = lane_state_dir(team, "L-0171")
    return team, worktree, state


class FakeRuntime:
    def __init__(self) -> None:
        self.calls: list[list[str]] = []
        self.statuses: list[str] = ["running"]
        self.exec_code = 0
        self.exec_stdout = "out"
        self.exec_stderr = "err"
        self.remove_code = 0
        self.remove_stderr = ""
        self.exec_timeout = False

    def __call__(self, argv, capture_output=True, text=True, timeout=None):
        self.calls.append([str(part) for part in argv])
        verb = argv[1]
        if verb == "run":
            return subprocess.CompletedProcess(argv, 0, "", "")
        if verb == "inspect":
            state = self.statuses[0] if len(self.statuses) == 1 else self.statuses.pop(0)
            return subprocess.CompletedProcess(argv, 0, f"{state}|7|2026-12-04T10:00:00Z\n", "")
        if verb == "exec":
            if self.exec_timeout:
                raise subprocess.TimeoutExpired(
                    argv, float(timeout or 0), output="partial", stderr="slow"
                )
            return subprocess.CompletedProcess(
                argv, self.exec_code, self.exec_stdout, self.exec_stderr
            )
        if verb == "rm":
            return subprocess.CompletedProcess(argv, self.remove_code, "", self.remove_stderr)
        return subprocess.CompletedProcess(argv, 1, "", "unexpected")


def test_container_name_is_deterministic_bounded_and_valid() -> None:
    assert container_name("Teamwork", "L-0171") == "teamwork-teamwork-l-0171"
    long_name = container_name("A team / with spaces", "L-" + "9" * 120)
    assert len(long_name) <= 63
    assert re.fullmatch(r"[a-z0-9][a-z0-9-]*[a-z0-9]", long_name)
    assert container_name("A team / with spaces", "L-0171") == (
        "teamwork-a-team-with-spaces-l-0171"
    )


def test_lane_state_dir_is_private_and_below_the_team(tmp_path: Path) -> None:
    team = tmp_path / "Teamwork"
    state = lane_state_dir(team, "L-0171")
    assert state == (team / "Runtime" / "Lanes" / "L-0171" / "state").resolve()
    assert state.is_dir()
    with pytest.raises(ValueError):
        lane_state_dir(team, "../escape")
    if os.name == "nt":
        pytest.skip("Windows does not expose POSIX directory mode bits")
    assert oct(state.stat().st_mode & 0o777) == "0o700"


def _info(name: str, available: bool, reason: str = "") -> sandbox.BackendInfo:
    return sandbox.BackendInfo(
        name=name,
        isolation="container",
        available=available,
        executable=f"/usr/bin/{name}" if available else "",
        version="1.0" if available else "",
        reason=reason,
    )


def test_backend_for_auto_probes_podman_then_docker(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        sandbox,
        "probe_backends",
        lambda *a, **k: [_info("podman", False, "podman is not ready"), _info("docker", True)],
    )
    assert isinstance(backend_for("auto"), DockerBackend)

    monkeypatch.setattr(
        sandbox,
        "probe_backends",
        lambda *a, **k: [_info("podman", True), _info("docker", True)],
    )
    assert isinstance(backend_for("auto"), PodmanBackend)


def test_backend_for_auto_names_both_reasons_when_none_is_ready(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        sandbox,
        "probe_backends",
        lambda *a, **k: [
            _info("podman", False, "podman is not on PATH"),
            _info("docker", False, "docker is installed but not ready"),
        ],
    )
    with pytest.raises(SandboxUnavailable) as caught:
        backend_for("auto")
    message = str(caught.value)
    assert "podman is not on PATH" in message
    assert "docker is installed but not ready" in message


@pytest.mark.parametrize("name", ["bwrap", "apple-container", "unknown"])
def test_backend_for_rejects_non_phase2_names(monkeypatch: pytest.MonkeyPatch, name: str) -> None:
    monkeypatch.setattr(
        sandbox,
        "probe_backends",
        lambda *a, **k: [_info("podman", True), _info("docker", True)],
    )
    with pytest.raises(SandboxUnavailable, match="not one of podman, docker"):
        backend_for(name)


@pytest.mark.parametrize("backend_cls", [PodmanBackend, DockerBackend])
def test_create_passes_the_frozen_hardening_and_two_mounts(
    tmp_path: Path, backend_cls, monkeypatch: pytest.MonkeyPatch
) -> None:
    team, worktree, state = session_paths(tmp_path)
    monkeypatch.setenv("SAFE_VAR", "kept")
    runtime = FakeRuntime()
    backend = backend_cls(runner=runtime)
    session = backend.create(
        lane="L-0171",
        worktree=worktree,
        state=state,
        team="Teamwork",
        env_allowlist=("SAFE_VAR",),
        memory="3g",
        cpus="4",
        pids=99,
        nofile=2048,
    )

    argv = runtime.calls[0]
    joined = " ".join(argv)
    assert argv[:4] == [backend.name, "run", "-d", "--name"]
    assert "--read-only" in argv
    assert ["--tmpfs", "/tmp"] == argv[argv.index("--tmpfs") : argv.index("--tmpfs") + 2]
    assert argv.count("--tmpfs") == 2
    assert "--cap-drop=ALL" in argv
    assert "--security-opt=no-new-privileges" in argv
    assert "--network=none" in argv
    assert ["--cpus", "4"] == argv[argv.index("--cpus") : argv.index("--cpus") + 2]
    assert ["--memory", "3g"] == argv[argv.index("--memory") : argv.index("--memory") + 2]
    assert ["--pids-limit", "99"] == argv[
        argv.index("--pids-limit") : argv.index("--pids-limit") + 2
    ]
    assert ["--ulimit", "nofile=2048:2048"] == argv[
        argv.index("--ulimit") : argv.index("--ulimit") + 2
    ]
    assert argv.count("--mount") == 2
    assert f"type=bind,source={worktree.resolve()},target=/workspace" in argv
    assert f"type=bind,source={state},target=/state" in argv
    assert session.container == "teamwork-teamwork-l-0171"
    assert session.worktree == str(worktree.resolve())
    assert session.state == str(state)
    if backend_cls is PodmanBackend:
        assert "--userns=keep-id" in argv
    else:
        assert "--init" in argv
        if os.name == "nt":
            assert "--user" not in argv
        else:
            assert ["--user", f"{os.getuid()}:{os.getgid()}"] == argv[
                argv.index("--user") : argv.index("--user") + 2
            ]
    assert "SAFE_VAR=kept" in argv
    assert "HOME=/state/home" in argv
    assert "TEAMWORK_SANDBOX=1" in argv
    assert "GITHUB_TOKEN" not in joined
    assert argv[-2:] == ["sleep", "infinity"]


def test_create_rejects_a_worktree_outside_runtime_worktrees(tmp_path: Path) -> None:
    team, _worktree, state = session_paths(tmp_path)
    runtime = FakeRuntime()
    backend = PodmanBackend(runner=runtime)
    outside = tmp_path / "outside"
    outside.mkdir()
    with pytest.raises(ValueError, match="outside"):
        backend.create(lane="L-0171", worktree=outside, state=state, team="Teamwork")
    assert runtime.calls == []


def test_create_wraps_a_runtime_failure_and_keeps_the_name(tmp_path: Path) -> None:
    _team, worktree, state = session_paths(tmp_path)
    runtime = FakeRuntime()
    runtime.statuses = ["absent"]

    class Failing(FakeRuntime):
        def __call__(self, argv, capture_output=True, text=True, timeout=None):
            self.calls.append([str(part) for part in argv])
            return subprocess.CompletedProcess(argv, 125, "", "image not found")

    failing = Failing()
    backend = PodmanBackend(runner=failing)
    with pytest.raises(SandboxCreateError) as caught:
        backend.create(lane="L-0171", worktree=worktree, state=state, team="Teamwork")
    assert caught.value.backend == "podman"
    assert caught.value.container == "teamwork-teamwork-l-0171"
    assert "image not found" in caught.value.stderr


def test_exec_returns_nonzero_and_timeout_without_raising(tmp_path: Path) -> None:
    _team, worktree, state = session_paths(tmp_path)
    runtime = FakeRuntime()
    backend = PodmanBackend(runner=runtime)
    session = backend.create(lane="L-0171", worktree=worktree, state=state, team="Teamwork")
    runtime.exec_code = 3
    result = backend.exec(session, ["false"], env={"CI": "b"})
    assert result.exit_code == 3
    assert result.timed_out is False
    exec_argv = runtime.calls[-1]
    assert exec_argv[:4] == ["podman", "exec", "-w", "/workspace"]
    assert ["-e", "CI=b"] == exec_argv[4:6]

    def timeout(argv, capture_output=True, text=True, timeout=None):
        raise subprocess.TimeoutExpired(argv, timeout, output="partial", stderr="slow")

    runtime.statuses = ["running", "running", "absent"]
    runtime.exec_timeout = True
    timed = backend.exec(session, ["sleep", "9"])
    assert isinstance(timed, ExecResult)
    assert timed.exit_code == -1
    assert timed.timed_out is True
    assert timed.stdout == "partial"
    assert timed.stderr == "slow"
    assert timed.cleanup == "container-stopped"


def test_exec_raises_only_for_a_transport_failure(tmp_path: Path) -> None:
    _team, worktree, state = session_paths(tmp_path)
    runtime = FakeRuntime()
    backend = PodmanBackend(runner=runtime)
    session = backend.create(lane="L-0171", worktree=worktree, state=state, team="Teamwork")
    runtime.statuses = ["absent"]
    with pytest.raises(SandboxExecError):
        backend.exec(session, ["true"])


def test_status_absent_and_stop_is_idempotent(tmp_path: Path) -> None:
    _team, worktree, state = session_paths(tmp_path)
    runtime = FakeRuntime()
    backend = DockerBackend(runner=runtime)
    session = backend.create(lane="L-0171", worktree=worktree, state=state, team="Teamwork")
    runtime.statuses = ["exited"]
    status = backend.status(session)
    assert status.state == sandbox.SESSION_STATE_EXITED
    assert status.exit_code == 7
    assert status.started_at == "2026-12-04T10:00:00Z"

    runtime.statuses = ["absent"]
    absent = backend.status(session)
    assert absent.state == sandbox.SESSION_STATE_ABSENT
    assert absent.exit_code is None
    assert absent.started_at == ""

    runtime.statuses = ["running"]
    assert backend.stop(session) is True
    runtime.statuses = ["absent"]
    assert backend.stop(session) is False


def test_stop_checks_existence_before_rm_on_podman_5_7(tmp_path: Path) -> None:
    _team, worktree, state = session_paths(tmp_path)
    runtime = FakeRuntime()
    backend = PodmanBackend(runner=runtime)
    session = backend.create(lane="L-0171", worktree=worktree, state=state, team="Teamwork")

    runtime.statuses = ["absent"]
    runtime.remove_code = 0
    before = len(runtime.calls)
    assert backend.stop(session) is False
    assert not any(call[1] == "rm" for call in runtime.calls[before:])

    runtime.statuses = ["running"]
    assert backend.stop(session) is True
    assert runtime.calls[-1][:4] == ["podman", "rm", "-f", session.container]

    runtime.statuses = ["absent"]
    assert backend.stop(session) is False

    runtime.statuses = ["running"]
    runtime.remove_code = 1
    runtime.remove_stderr = "Error: no such container: " + session.container
    assert backend.stop(session) is False


def test_to_dict_keys_are_frozen(tmp_path: Path) -> None:
    _team, worktree, state = session_paths(tmp_path)
    session = SandboxSession(
        backend="podman",
        isolation="container",
        container="c",
        lane="L-1",
        worktree=str(worktree),
        state=str(state),
        image="img",
        network="none",
    )
    assert set(session.to_dict()) == {
        "backend",
        "isolation",
        "container",
        "lane",
        "worktree",
        "state",
        "image",
        "network",
    }
    assert set(ExecResult(0, "", "", 0, False).to_dict()) == {
        "exit_code",
        "stdout",
        "stderr",
        "duration_ms",
        "timed_out",
        "cleanup",
    }
    assert set(SessionStatus("podman", "c", "L-1", "running", None, "").to_dict()) == {
        "backend",
        "container",
        "lane",
        "state",
        "exit_code",
        "started_at",
    }


class FakeSessionBackend:
    name = "podman"
    isolation = "container"

    def __init__(self, root: Path, fail: Exception | None = None) -> None:
        self.root = root
        self.fail = fail
        self.created: list[dict] = []
        self.stopped: list[str] = []
        self.record_at_create: dict = {}

    def create(self, **kwargs) -> SandboxSession:
        run = json.loads(lanes.run_path(self.root, "L-0001").read_text(encoding="utf-8"))
        self.record_at_create = run
        if self.fail is not None:
            raise self.fail
        self.created.append(kwargs)
        return SandboxSession(
            backend=self.name,
            isolation=self.isolation,
            container=container_name(self.root.name, "L-0001"),
            lane="L-0001",
            worktree=str(kwargs["worktree"]),
            state=str(kwargs["state"]),
            image=sandbox.DEFAULT_IMAGE,
            network="none",
        )

    def stop(self, session: SandboxSession) -> bool:
        self.stopped.append(session.container)
        return True


def test_spawn_in_container_mode_creates_the_session_before_the_host_wrapper(
    cli, project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = init(cli, project)
    assert cli("--project", project, "task", "add", "developer", "a task", "--priority", "P1") == 0
    assignment = lanes.Assignment("Developer-1", "developer", "T-0001", "a task")
    engine.lane_worktree(root, "Developer-1", "T-0001").mkdir(parents=True)
    (root / "Settings.json").write_text(json.dumps({"SandboxMode": "container"}), encoding="utf-8")
    backend = FakeSessionBackend(root)
    monkeypatch.setattr(sandbox, "backend_for", lambda *a, **k: backend)
    calls: list[tuple] = []
    monkeypatch.setattr(
        lanes.lanerun,
        "detach",
        lambda argv, stdout, env, cwd: calls.append((list(argv), dict(env), cwd)) or 4242,
    )
    monkeypatch.setattr(lanes, "launcher_argv", lambda *args, **kwargs: ["fake-host", "run", "p"])

    run = lanes.spawn(root, [assignment], minutes=7, prompt="do it")

    assert backend.record_at_create["sandbox_backend"] == "podman"
    assert backend.record_at_create["sandbox_container"] == container_name(root.name, "L-0001")
    state_parts = Path(backend.record_at_create["sandbox_state"]).parts[-4:]
    assert state_parts == ("Runtime", "Lanes", "L-0001", "state")
    assert calls and calls[0][0] == [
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
    assert run["state"] == lanes.RUNNING
    assert run["sandbox_backend"] == "podman"
    assert run["sandbox_container"] == container_name(root.name, "L-0001")


def test_spawn_in_container_mode_ensures_the_worktree_before_create(
    cli, project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = init(cli, project)
    assert cli("--project", project, "task", "add", "developer", "a task", "--priority", "P1") == 0
    assignment = lanes.Assignment("Developer-1", "developer", "T-0001", "a task")
    (root / "Settings.json").write_text(json.dumps({"SandboxMode": "container"}), encoding="utf-8")
    tree = engine.lane_worktree(root, "Developer-1", "T-0001")
    started: list[tuple[str, str]] = []

    def branch_start(root_arg: Path, agent: str, task: str):
        started.append((agent, task))
        tree.mkdir(parents=True)
        return subprocess.CompletedProcess(["branch", "start"], 0, "", "")

    backend = FakeSessionBackend(root)
    monkeypatch.setattr(lanes, "_start_task_worktree", branch_start)
    monkeypatch.setattr(sandbox, "backend_for", lambda *a, **k: backend)
    monkeypatch.setattr(lanes.lanerun, "detach", lambda *a, **k: 4242)
    monkeypatch.setattr(lanes, "launcher_argv", lambda *args, **kwargs: ["fake-host", "run", "p"])

    run = lanes.spawn(root, [assignment], minutes=7, prompt="do it")

    assert started == [("Developer-1", "T-0001")]
    assert backend.created and backend.created[0]["worktree"] == tree
    assert tree.is_dir()
    assert run["state"] == lanes.RUNNING


def test_spawn_in_container_mode_fails_closed_when_branch_start_fails(
    cli, project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = init(cli, project)
    assert cli("--project", project, "task", "add", "developer", "a task", "--priority", "P1") == 0
    assignment = lanes.Assignment("Developer-1", "developer", "T-0001", "a task")
    (root / "Settings.json").write_text(json.dumps({"SandboxMode": "container"}), encoding="utf-8")
    backend = FakeSessionBackend(root)
    started: list = []

    def branch_start(*args, **kwargs):
        return subprocess.CompletedProcess(["branch", "start"], 1, "", "fatal: worktree add failed")

    monkeypatch.setattr(lanes, "_start_task_worktree", branch_start)
    monkeypatch.setattr(sandbox, "backend_for", lambda *a, **k: backend)
    monkeypatch.setattr(lanes.lanerun, "detach", lambda *a, **k: started.append(a) or 1)

    with pytest.raises(SystemExit) as caught:
        lanes.spawn(root, [assignment], minutes=7, prompt="do it")

    assert caught.value.code == 2
    assert backend.created == []
    assert backend.stopped == []
    assert started == []
    record = json.loads(lanes.run_path(root, "L-0001").read_text(encoding="utf-8"))
    assert record["state"] == lanes.FAILED
    assert "branch start failed" in record["error"]
    assert "worktree add failed" in record["error"]


def test_spawn_in_container_mode_fails_closed_and_removes_a_partial_container(
    cli, project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = init(cli, project)
    assert cli("--project", project, "task", "add", "developer", "a task", "--priority", "P1") == 0
    assignment = lanes.Assignment("Developer-1", "developer", "T-0001", "a task")
    engine.lane_worktree(root, "Developer-1", "T-0001").mkdir(parents=True)
    (root / "Settings.json").write_text(json.dumps({"SandboxMode": "container"}), encoding="utf-8")
    error = SandboxCreateError(
        "podman create failed", backend="podman", container="teamwork-teamwork-l-0001", stderr="bad"
    )
    backend = FakeSessionBackend(root, fail=error)
    monkeypatch.setattr(sandbox, "backend_for", lambda *a, **k: backend)
    ledger: list[tuple] = []
    monkeypatch.setattr(engine, "ledger_append", lambda *a, **k: ledger.append(a))
    started: list = []
    monkeypatch.setattr(lanes.lanerun, "detach", lambda *a, **k: started.append(a) or 1)

    with pytest.raises(SystemExit) as caught:
        lanes.spawn(root, [assignment], minutes=7, prompt="do it")

    assert caught.value.code == 2
    assert started == []
    record = json.loads(lanes.run_path(root, "L-0001").read_text(encoding="utf-8"))
    assert record["state"] == lanes.FAILED
    assert record["sandbox_container"] == container_name(root.name, "L-0001")
    assert record["sandbox_backend"] == "podman"
    assert backend.stopped == [container_name(root.name, "L-0001")]
    assert any(call[1] == "lane.sandbox.create-failed" for call in ledger)


def test_spawn_in_container_mode_fails_closed_with_no_backend(
    cli, project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = init(cli, project)
    assert cli("--project", project, "task", "add", "developer", "a task", "--priority", "P1") == 0
    assignment = lanes.Assignment("Developer-1", "developer", "T-0001", "a task")
    (root / "Settings.json").write_text(json.dumps({"SandboxMode": "container"}), encoding="utf-8")

    def unavailable(*args, **kwargs):
        raise SandboxUnavailable("no Phase 2 backend is ready: podman: missing; docker: missing")

    monkeypatch.setattr(sandbox, "backend_for", unavailable)
    with pytest.raises(SystemExit) as caught:
        lanes.spawn(root, [assignment], minutes=7, prompt="do it")
    assert caught.value.code == 2
    record = json.loads(lanes.run_path(root, "L-0001").read_text(encoding="utf-8"))
    assert record["state"] == lanes.FAILED
    assert "no Phase 2 backend is ready" in record["error"]


class StopOnlyBackend:
    name = "podman"
    isolation = "container"

    def __init__(self, result: bool = True) -> None:
        self.stopped: list[str] = []
        self.sessions: list[SandboxSession] = []
        self.result = result

    def stop(self, session: SandboxSession) -> bool:
        self.sessions.append(session)
        self.stopped.append(session.container)
        return self.result


def _container_run(root: Path, **extra) -> dict:
    run = {
        "id": "L-0001",
        "agent": "Developer-1",
        "role": "developer",
        "task": "T-0001",
        "state": lanes.RUNNING,
        "pid": 999999,
        "created": time.time(),
        "deadline": time.time() + 600,
        "minutes": 25,
        "log": str(root / "Runtime" / "Lanes" / "L-0001.log"),
        "sandbox_backend": "podman",
        "sandbox_container": "teamwork-teamwork-l-0001",
        "sandbox_state": str(root / "Runtime" / "Lanes" / "L-0001" / "state"),
    }
    run.update(extra)
    lanes.write_run(root, run)
    return run


def test_refresh_tears_down_a_dead_lane_container(
    cli, project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = init(cli, project)
    _container_run(root)
    backend = StopOnlyBackend()
    monkeypatch.setattr(sandbox, "backend_for", lambda *a, **k: backend)
    monkeypatch.setattr(lanes, "pid_alive", lambda pid: False)
    refreshed = lanes.refresh(root, lanes.load_runs(root)[0])
    assert refreshed["state"] == lanes.LOST
    assert backend.stopped == ["teamwork-teamwork-l-0001"]


def test_refresh_tears_down_on_timeout(cli, project: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    root = init(cli, project)
    _container_run(root, deadline=time.time() - 1, cause_opened=True)
    backend = StopOnlyBackend()
    monkeypatch.setattr(sandbox, "backend_for", lambda *a, **k: backend)
    monkeypatch.setattr(lanes, "pid_alive", lambda pid: True)
    monkeypatch.setattr(lanes, "activity", lambda run, now: (now - 1, 0.5))
    monkeypatch.setattr(lanes, "terminate", lambda pid: True)
    refreshed = lanes.refresh(root, lanes.load_runs(root)[0])
    assert refreshed["state"] == lanes.TIMEOUT
    assert backend.stopped == ["teamwork-teamwork-l-0001"]


def test_refresh_derives_a_name_for_an_empty_container_key(
    cli, project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = init(cli, project)
    _container_run(root, sandbox_container="")
    backend = StopOnlyBackend()
    monkeypatch.setattr(sandbox, "backend_for", lambda *a, **k: backend)
    monkeypatch.setattr(lanes, "pid_alive", lambda pid: False)
    refreshed = lanes.refresh(root, lanes.load_runs(root)[0])
    assert refreshed["state"] == lanes.LOST
    assert backend.stopped == [container_name(root.name, "L-0001")]


def test_stop_lane_sandbox_derives_the_name_and_leaves_local_records(
    cli, project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = init(cli, project)
    backend = StopOnlyBackend(result=True)
    monkeypatch.setattr(sandbox, "backend_for", lambda *a, **k: backend)
    run = {
        "id": "L-0001",
        "sandbox_backend": "podman",
        "sandbox_container": "",
        "sandbox_state": str(root / "Runtime" / "Lanes" / "L-0001" / "state"),
    }
    assert lanes._stop_lane_sandbox(root, run) is True
    assert backend.sessions[0].container == container_name(root.name, "L-0001")
    assert backend.sessions[0].lane == "L-0001"
    assert backend.sessions[0].backend == "podman"

    backend.result = False
    assert lanes._stop_lane_sandbox(root, run) is False
    assert len(backend.sessions) == 2

    calls = len(backend.sessions)
    assert lanes._stop_lane_sandbox(root, {"id": "L-0002"}) is False
    assert len(backend.sessions) == calls


def test_lane_stop_tears_down_a_terminal_container(
    cli, project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = init(cli, project)
    _container_run(root, state=lanes.STOPPED)
    backend = StopOnlyBackend()
    monkeypatch.setattr(sandbox, "backend_for", lambda *a, **k: backend)
    assert cli("--project", project, "lane", "stop", "L-0001") == 0
    assert backend.stopped == ["teamwork-teamwork-l-0001"]
    record = json.loads(lanes.run_path(root, "L-0001").read_text(encoding="utf-8"))
    assert record["state"] == lanes.STOPPED
    assert record["sandbox_container"] == "teamwork-teamwork-l-0001"


def test_lane_reap_tears_down_container_and_empty_key_records(
    cli, project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = init(cli, project)
    first = _container_run(root, state=lanes.FAILED)
    second = dict(first)
    second["id"] = "L-0002"
    second["sandbox_container"] = ""
    second["sandbox_state"] = str(root / "Runtime" / "Lanes" / "L-0002" / "state")
    lanes.write_run(root, second)
    backend = StopOnlyBackend()
    monkeypatch.setattr(sandbox, "backend_for", lambda *a, **k: backend)
    assert cli("--project", project, "lane", "reap", "--keep") == 0
    assert set(backend.stopped) == {
        "teamwork-teamwork-l-0001",
        container_name(root.name, "L-0002"),
    }
    first_record = json.loads(lanes.run_path(root, "L-0001").read_text(encoding="utf-8"))
    second_record = json.loads(lanes.run_path(root, "L-0002").read_text(encoding="utf-8"))
    assert first_record["state"] == lanes.FAILED
    assert second_record["state"] == lanes.FAILED
    assert second_record["sandbox_container"] == ""


def test_lane_preempt_tears_down_the_container(
    cli, project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = init(cli, project)
    _container_run(root)
    backend = StopOnlyBackend()
    monkeypatch.setattr(sandbox, "backend_for", lambda *a, **k: backend)
    monkeypatch.setattr(lanes, "terminate", lambda pid: True)
    calls: list[int] = []

    def alive(pid: int) -> bool:
        calls.append(pid)
        return len(calls) == 1

    monkeypatch.setattr(lanes, "pid_alive", alive)
    assert cli("--project", project, "lane", "preempt", "L-0001", "--by", "CEO") == 0
    assert backend.stopped == ["teamwork-teamwork-l-0001"]
    record = json.loads(lanes.run_path(root, "L-0001").read_text(encoding="utf-8"))
    assert record["state"] == lanes.STOPPED
    assert record["sandbox_container"] == "teamwork-teamwork-l-0001"


def test_bwrap_mode_is_selectable_and_shares_only_the_model_network() -> None:
    launcher = launcher_for_mode("bwrap")
    assert isinstance(launcher, SandboxLauncher)
    assert launcher.mode() == "bwrap"
    assert launcher.network == "host"


def test_bwrap_agent_launcher_unshares_and_binds_only_the_task_tree(
    tmp_path: Path,
) -> None:
    worktree = tmp_path / "work"
    worktree.mkdir()
    state = tmp_path / "state"
    state.mkdir()
    config = tmp_path / "config"
    config.mkdir()
    host_home = tmp_path / "host-home"
    host_home.mkdir()
    launcher = SandboxLauncher(
        sandbox_mode="bwrap",
        backend="bwrap",
        network="host",
        worktree=worktree,
        state=state,
        ro_binds=[(str(config), "/state/home/.config/opencode")],
        rw_binds=[(str(tmp_path), str(tmp_path))],
        extra_env={"PYTHONPATH": "/workspace/src"},
    )
    argv, env = launcher.prepare_command(
        ["echo", "hi"],
        worktree,
        {"PATH": os.environ.get("PATH", ""), "HOME": str(host_home)},
    )
    assert launcher.mode() == "bwrap"
    assert argv[0].endswith("bwrap")
    assert "--unshare-all" in argv
    assert "--share-net" in argv
    assert str(worktree) in argv and "/workspace" in argv
    assert str(state) in argv and "/state" in argv
    assert str(config) in argv and "/state/home/.config/opencode" in argv
    assert "echo" in argv and "hi" in argv
    assert env["HOME"] == "/state/home"
    assert env["PYTHONPATH"].startswith("/workspace/src")
    assert env["TEAMWORK_SANDBOX"] == "1"
    assert str(host_home) not in argv


def test_spawn_container_mode_updates_host_cwd_to_created_worktree(
    cli, project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = init(cli, project)
    assert cli("--project", project, "task", "add", "developer", "a task", "--priority", "P1") == 0
    assignment = lanes.Assignment("Developer-1", "developer", "T-0001", "a task")
    (root / "Settings.json").write_text(json.dumps({"SandboxMode": "container"}), encoding="utf-8")
    tree = engine.lane_worktree(root, "Developer-1", "T-0001")

    def branch_start(root_arg: Path, agent: str, task: str):
        tree.mkdir(parents=True)
        return subprocess.CompletedProcess(["branch", "start"], 0, "", "")

    backend = FakeSessionBackend(root)
    monkeypatch.setattr(lanes, "_start_task_worktree", branch_start)
    monkeypatch.setattr(sandbox, "backend_for", lambda *a, **k: backend)
    observed: list[str] = []
    monkeypatch.setattr(
        lanes.lanerun,
        "detach",
        lambda argv, stdout, env, cwd: observed.append(cwd) or 4242,
    )
    monkeypatch.setattr(lanes, "launcher_argv", lambda *args, **kwargs: ["fake-host", "run", "p"])

    run = lanes.spawn(root, [assignment], minutes=7, prompt="do it")

    assert observed == [str(tree)]
    assert run["cwd"] == str(tree)


def test_spawn_readonly_mode_detaches_to_log_with_scrubbed_env(
    cli, project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root, assignment = prepared(cli, project)
    (root / "Settings.json").write_text(json.dumps({"SandboxMode": "readonly"}), encoding="utf-8")
    monkeypatch.setenv("GITHUB_TOKEN", "must-not-leak")
    calls: list[tuple[list[str], dict[str, str], str]] = []

    def fake_detach(argv: list[str], stdout, env: dict[str, str], cwd: str) -> int:
        calls.append((list(argv), dict(env), cwd))
        return 6161

    monkeypatch.setattr(lanes.lanerun, "detach", fake_detach)
    monkeypatch.setattr(lanes, "launcher_argv", lambda *args, **kwargs: ["fake-host", "run", "p"])

    run = lanes.spawn(root, [assignment], minutes=7, prompt="do it")

    assert run["pid"] == 6161
    assert len(calls) == 1
    assert "GITHUB_TOKEN" not in calls[0][1]
    assert calls[0][1]["PYTHONDONTWRITEBYTECODE"] == "1"
    assert calls[0][1]["GIT_OPTIONAL_LOCKS"] == "0"


def test_stop_lane_sandbox_skips_bwrap_without_probing_oci(
    cli, project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = init(cli, project)

    def forbidden(*args, **kwargs):
        raise AssertionError("bwrap teardown must not probe podman/docker")

    monkeypatch.setattr(sandbox, "backend_for", forbidden)
    run = {
        "id": "L-0001",
        "sandbox_backend": "bwrap",
        "sandbox_state": str(root / "Runtime" / "Lanes" / "L-0001" / "state"),
    }
    assert lanes._stop_lane_sandbox(root, run) is False
