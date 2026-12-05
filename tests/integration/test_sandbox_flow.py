"""Integration: the sandbox CLI through a real subprocess and a fake runtime."""

from __future__ import annotations

import json
import os
import shutil
import stat
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
CLI = ROOT / "scripts" / "teamwork.py"


def _fake_podman(tmp_path: Path, marker: Path) -> dict[str, str]:
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    if os.name == "nt":
        podman = bin_dir / "podman.cmd"
        podman.write_text(
            "@echo off\r\n"
            'if "%~1"=="--version" (\r\n'
            "  echo podman version 5.0\r\n"
            "  exit /b 0\r\n"
            ")\r\n"
            'if "%~1"=="info" exit /b 0\r\n'
            f'echo called>>"{marker}"\r\n'
            "exit /b 0\r\n",
            encoding="utf-8",
        )
    else:
        podman = bin_dir / "podman"
        podman.write_text(
            "#!/bin/sh\n"
            'if [ "$1" = "--version" ] || [ "$1" = "info" ]; then\n'
            "  echo 'podman version 5.0'\n"
            "  exit 0\n"
            "fi\n"
            f"echo called >> {marker}\n"
            "exit 0\n",
            encoding="utf-8",
        )
        podman.chmod(podman.stat().st_mode | stat.S_IXUSR)
    return {**os.environ, "PATH": f"{bin_dir}{os.pathsep}{os.environ.get('PATH', '')}"}


def _run(args: list[str], env: dict[str, str]) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, str(CLI), *args],
        capture_output=True,
        text=True,
        env=env,
        timeout=60,
        check=False,
    )


def test_probe_json_reports_the_fake_podman(tmp_path: Path) -> None:
    marker = tmp_path / "calls"
    env = _fake_podman(tmp_path, marker)
    done = _run(["sandbox", "probe", "--json"], env)

    assert done.returncode == 0, done.stderr
    payload = json.loads(done.stdout)
    assert payload["best"] == "podman"
    assert next(row for row in payload["backends"] if row["name"] == "podman")["available"] is True
    assert not marker.exists(), "probe must read the version without starting a container"


def test_dry_run_prints_the_plan_without_starting_a_container(tmp_path: Path) -> None:
    marker = tmp_path / "calls"
    env = _fake_podman(tmp_path, marker)
    worktree = tmp_path / "tree"
    state = tmp_path / "state"
    worktree.mkdir()

    done = _run(
        [
            "sandbox",
            "run",
            "--backend",
            "podman",
            "--worktree",
            str(worktree),
            "--state",
            str(state),
            "--dry-run",
            "--",
            "echo",
            "hi",
        ],
        env,
    )

    assert done.returncode == 0, done.stderr
    assert "podman run" in done.stdout
    assert "target=/workspace" in done.stdout
    assert not marker.exists(), "dry-run must not start the runtime"


LIVE = os.environ.get("TEAMWORK_LIVE") == "1"


def _live_run(
    args: list[str], env: dict[str, str], timeout: int = 180
) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, str(CLI), *args],
        capture_output=True,
        text=True,
        env=env,
        timeout=timeout,
        check=False,
    )


@pytest.mark.skipif(not LIVE, reason="live sandbox proof; set TEAMWORK_LIVE=1")
@pytest.mark.skipif(shutil.which("podman") is None, reason="podman is not installed")
@pytest.mark.skipif(os.name == "nt", reason="the live probe assumes a POSIX uid")
def test_live_podman_isolates_the_worktree_state_and_network(tmp_path: Path) -> None:
    from teamwork import sandbox

    image = os.environ.get("TEAMWORK_LIVE_IMAGE", sandbox.DEFAULT_IMAGE)
    present = subprocess.run(
        ["podman", "image", "exists", image],
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )
    if present.returncode != 0:
        pytest.skip(f"image {image} is not present; pull it before the live proof")

    worktree = tmp_path / "tree"
    state = tmp_path / "state"
    worktree.mkdir()
    (worktree / "host.txt").write_text("host\n", encoding="utf-8")
    env = {**os.environ, "TEAMWORK_LIVE_SECRET": "x"}
    script = (
        "set -e\n"
        "echo uid=$(id -u)\n"
        "echo pwd=$(pwd)\n"
        "echo home=$HOME\n"
        "echo secret=${TEAMWORK_LIVE_SECRET:-absent}\n"
        f"echo hostroot=$(test -e {ROOT} && echo yes || echo no)\n"
        "test -f host.txt && echo host-mount=yes\n"
        "echo inside > /workspace/inside.txt\n"
        "(echo nope > /rootfile 2>/dev/null && echo root-write=yes "
        "|| echo root-write=no)\n"
        "python -c 'import socket; socket.setdefaulttimeout(2); "
        'socket.create_connection(("1.1.1.1", 53))\' >/dev/null 2>&1 '
        "&& echo network=yes || echo network=no\n"
        "echo cpu=$(cat /sys/fs/cgroup/cpu.max 2>/dev/null)\n"
        "echo mem=$(cat /sys/fs/cgroup/memory.max 2>/dev/null)\n"
        "echo pids=$(cat /sys/fs/cgroup/pids.max 2>/dev/null)\n"
        "echo caps=$(grep CapEff /proc/self/status | awk '{print $2}')\n"
        "exit 42"
    )

    done = _live_run(
        [
            "sandbox",
            "run",
            "--backend",
            "podman",
            "--worktree",
            str(worktree),
            "--state",
            str(state),
            "--image",
            image,
            "--",
            "sh",
            "-c",
            script,
        ],
        env,
    )

    assert done.returncode == 42, done.stderr
    assert f"uid={os.getuid()}" in done.stdout
    assert "pwd=/workspace" in done.stdout
    assert "home=/state/home" in done.stdout
    assert "secret=absent" in done.stdout
    assert "hostroot=no" in done.stdout
    assert "host-mount=yes" in done.stdout
    assert "root-write=no" in done.stdout
    assert "network=no" in done.stdout
    assert "cpu=200000 100000" in done.stdout
    assert "mem=2147483648" in done.stdout
    assert "pids=512" in done.stdout
    assert "caps=0000000000000000" in done.stdout
    assert (worktree / "inside.txt").read_text(encoding="utf-8") == "inside\n"


@pytest.mark.skipif(not LIVE, reason="live sandbox proof; set TEAMWORK_LIVE=1")
@pytest.mark.skipif(shutil.which("bwrap") is None, reason="bubblewrap is not installed")
@pytest.mark.skipif(os.name == "nt", reason="bubblewrap is Linux-only")
def test_live_bwrap_isolates_the_worktree_and_environment(tmp_path: Path) -> None:
    worktree = tmp_path / "tree"
    state = tmp_path / "state"
    worktree.mkdir()
    (worktree / "host.txt").write_text("host\n", encoding="utf-8")
    env = {**os.environ, "TEAMWORK_LIVE_SECRET": "x"}
    script = (
        "set -e\n"
        "echo bwrap=ok\n"
        "echo pwd=$(pwd)\n"
        "echo home=$HOME\n"
        "echo secret=${TEAMWORK_LIVE_SECRET:-absent}\n"
        f"echo hostroot=$(test -e {ROOT} && echo yes || echo no)\n"
        "test -f host.txt && echo host-mount=yes\n"
        "echo inside > /workspace/bwrap.txt\n"
        "(echo nope > /rootfile 2>/dev/null && echo root-write=yes "
        "|| echo root-write=no)\n"
        "echo path=$(command -v sh)"
    )

    done = _live_run(
        [
            "sandbox",
            "run",
            "--backend",
            "bwrap",
            "--worktree",
            str(worktree),
            "--state",
            str(state),
            "--",
            "/bin/sh",
            "-c",
            script,
        ],
        env,
    )

    assert done.returncode == 0, done.stderr
    assert "bwrap=ok" in done.stdout
    assert "pwd=/workspace" in done.stdout
    assert "home=/state/home" in done.stdout
    assert "secret=absent" in done.stdout
    assert "hostroot=no" in done.stdout
    assert "host-mount=yes" in done.stdout
    assert "root-write=no" in done.stdout
    assert (worktree / "bwrap.txt").read_text(encoding="utf-8") == "inside\n"
