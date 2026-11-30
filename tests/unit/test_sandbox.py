"""Unit: SandboxLauncher credential scrubbing, Docker argv construction, and LauncherAdapter conformance."""

from __future__ import annotations

import sys
from pathlib import Path

from teamwork.protocols import LauncherAdapter
from teamwork.sandbox import SandboxLauncher, build_docker_argv, scrub_env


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
