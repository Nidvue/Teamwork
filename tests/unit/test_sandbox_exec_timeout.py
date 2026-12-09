"""Unit: Phase 3 timeout cleanup, the host-only exec lock and no leftovers."""

from __future__ import annotations

import os
import subprocess
import time
from pathlib import Path

import pytest

from teamwork import sandbox
from teamwork.sandbox import (
    ExecResult,
    PodmanBackend,
    SandboxExecError,
    SandboxExecLocked,
    SandboxSession,
    exec_lock,
    exec_lock_path,
)


class TimeoutRuntime:
    def __init__(self, after_stop: str = "absent") -> None:
        self.calls: list[list[str]] = []
        self.after_stop = after_stop
        self.inspections = 0
        self.remove_code = 0
        self.remove_stderr = ""
        self.slow_rm = True

    def __call__(self, argv, capture_output=True, text=True, timeout=None):
        self.calls.append([str(part) for part in argv])
        verb = argv[1]
        if verb == "inspect":
            self.inspections += 1
            state = "running" if self.inspections <= 2 else self.after_stop
            return subprocess.CompletedProcess(argv, 0, f"{state}|0|2026-12-05T10:00:00Z\n", "")
        if verb == "exec":
            raise subprocess.TimeoutExpired(
                argv, float(timeout or 0), output="partial", stderr="slow"
            )
        if verb == "rm":
            if self.slow_rm and "--time" not in argv:
                time.sleep(6)
            return subprocess.CompletedProcess(argv, self.remove_code, "", self.remove_stderr)
        return subprocess.CompletedProcess(argv, 1, "", "unexpected")


def session() -> SandboxSession:
    return SandboxSession(
        backend="podman",
        isolation="container",
        container="teamwork-teamwork-l-0001",
        lane="L-0001",
        worktree="",
        state="",
        image="",
        network="none",
    )


def verbs(runtime: TimeoutRuntime) -> list[str]:
    return [call[1] for call in runtime.calls]


def test_timeout_stops_the_container_and_reports_container_stopped() -> None:
    runtime = TimeoutRuntime()
    backend = PodmanBackend(runner=runtime)
    result = backend.exec(session(), ["sleep", "300"], timeout=1)
    assert result.exit_code == -1
    assert result.timed_out is True
    assert result.cleanup == "container-stopped"
    assert result.stdout == "partial"
    assert verbs(runtime).count("exec") == 1
    assert verbs(runtime)[-2:] == ["rm", "inspect"]
    assert "exec" not in verbs(runtime)[-2:]
    rm_call = next(call for call in runtime.calls if call[1] == "rm")
    assert rm_call == ["podman", "rm", "-f", "--time", "0", session().container]
    assert result.duration_ms < 5000


def test_a_fork_after_the_client_dies_has_no_cleanup_exec() -> None:
    runtime = TimeoutRuntime()
    backend = PodmanBackend(runner=runtime)
    backend.exec(session(), ["sh", "-c", "sleep 300 &"], timeout=1)
    assert verbs(runtime) == ["inspect", "exec", "inspect", "rm", "inspect"]


def test_stop_failure_reports_container_stop_failed_and_raises() -> None:
    runtime = TimeoutRuntime()
    runtime.remove_code = 1
    runtime.remove_stderr = "permission denied"
    backend = PodmanBackend(runner=runtime)
    with pytest.raises(SandboxExecError) as caught:
        backend.exec(session(), ["sleep", "300"], timeout=1)
    assert "cleanup failed" in str(caught.value)
    assert verbs(runtime).count("exec") == 1


def test_a_container_still_running_after_stop_is_an_error() -> None:
    runtime = TimeoutRuntime(after_stop="running")
    backend = PodmanBackend(runner=runtime)
    with pytest.raises(SandboxExecError) as caught:
        backend.exec(session(), ["sleep", "300"], timeout=1)
    assert "still running" in str(caught.value)


def test_a_completed_command_has_cleanup_none() -> None:
    class DoneRuntime(TimeoutRuntime):
        def __call__(self, argv, capture_output=True, text=True, timeout=None):
            self.calls.append([str(part) for part in argv])
            if argv[1] == "inspect":
                return subprocess.CompletedProcess(argv, 0, "running|0|2026-12-05T10:00:00Z\n", "")
            return subprocess.CompletedProcess(argv, 0, "ok\n", "")

    backend = PodmanBackend(runner=DoneRuntime())
    result = backend.exec(session(), ["true"])
    assert isinstance(result, ExecResult)
    assert result.cleanup == "none"
    assert result.to_dict()["cleanup"] == "none"


def test_the_exec_lock_is_outside_every_mount_and_releases(tmp_path: Path) -> None:
    team = tmp_path / "Teamwork"
    path = exec_lock_path(team, "L-0001")
    state = team / "Runtime" / "Lanes" / "L-0001" / "state"
    assert path == team.resolve() / "Runtime" / "Lanes" / "L-0001" / ".exec.lock"
    assert path.parent == state.parent
    assert path != state / ".exec.lock"
    inside = path.parent / "state" / ".exec.lock"
    inside.parent.mkdir(parents=True)
    inside.write_text("container file", encoding="utf-8")
    inside.unlink()
    with exec_lock(team, "L-0001", wait=0.1) as held:
        assert held == path
        assert path.exists()
        with pytest.raises(SandboxExecLocked):
            with exec_lock(team, "L-0001", wait=0.1):
                pass
    with exec_lock(team, "L-0001", wait=0.1):
        assert path.exists()


def test_second_stop_after_timeout_cleanup_is_idempotent() -> None:
    runtime = TimeoutRuntime()
    backend = PodmanBackend(runner=runtime)
    backend.exec(session(), ["sleep", "300"], timeout=1)
    before = len(runtime.calls)
    assert backend.stop(session()) is False
    assert len(runtime.calls) == before + 1
    assert runtime.calls[-1][1] == "inspect"


def test_normal_stop_keeps_the_graceful_argv() -> None:
    runtime = TimeoutRuntime()
    runtime.slow_rm = False
    backend = PodmanBackend(runner=runtime)
    assert backend.stop(session()) is True
    assert runtime.calls[-1] == ["podman", "rm", "-f", session().container]


def test_docker_force_stop_uses_immediate_rm_without_a_time_flag() -> None:
    from teamwork.sandbox import DockerBackend

    runtime = TimeoutRuntime()
    runtime.slow_rm = False
    backend = DockerBackend(runner=runtime)
    backend.exec(session(), ["sleep", "300"], timeout=1)
    rm_call = next(call for call in runtime.calls if call[1] == "rm")
    assert rm_call == ["docker", "rm", "-f", session().container]
    assert "--time" not in rm_call


def test_the_host_lock_module_follows_the_host_os(monkeypatch: pytest.MonkeyPatch) -> None:
    chosen: list[str] = []
    fake = object()

    def record(name: str, package: str | None = None):
        chosen.append(name)
        return fake

    monkeypatch.setattr(sandbox.importlib, "import_module", record)
    monkeypatch.setattr(os, "name", "nt")
    assert sandbox._host_lock_module() is fake
    monkeypatch.setattr(os, "name", "posix")
    assert sandbox._host_lock_module() is fake
    assert chosen == ["msvcrt", "fcntl"]
