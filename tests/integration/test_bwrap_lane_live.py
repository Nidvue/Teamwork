"""Integration: the bwrap agent-plane jail against the real bubblewrap."""

from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path

import pytest

from teamwork.sandbox import SandboxLauncher

ROOT = Path(__file__).resolve().parents[2]
LIVE = os.environ.get("TEAMWORK_LIVE") == "1"

pytestmark = [
    pytest.mark.skipif(not LIVE, reason="live bwrap proof; set TEAMWORK_LIVE=1"),
    pytest.mark.skipif(shutil.which("bwrap") is None, reason="bwrap is not installed"),
    pytest.mark.skipif(os.name == "nt", reason="the live proof assumes a POSIX host"),
]


def test_bwrap_jail_hides_the_host_and_runs_in_the_worktree(tmp_path: Path) -> None:
    worktree = tmp_path / "work"
    worktree.mkdir()
    (worktree / "only.txt").write_text("worktree-only\n", encoding="utf-8")
    state = tmp_path / "state"
    state.mkdir()
    runs = tmp_path / "runs"
    runs.mkdir()
    config = tmp_path / "config"
    config.mkdir()
    host_secret = tmp_path / "host-secret.txt"
    host_secret.write_text("HOST-SECRET\n", encoding="utf-8")
    host_home = tmp_path / "host-home"
    host_home.mkdir()
    launcher = SandboxLauncher(
        sandbox_mode="bwrap",
        backend="bwrap",
        network="host",
        worktree=worktree,
        state=state,
        ro_binds=[(str(config), "/state/home/.config/opencode")],
        rw_binds=[(str(runs), str(runs))],
    )
    script = (
        "pwd; "
        "echo HOME=$HOME; "
        "tr '\\0' ' ' < /proc/1/cmdline; echo; "
        "cat /proc/1/status | grep -E '^(Name|NSpid)'; "
        "ls -A /home; "
        "cat /workspace/only.txt; "
        f"cat {host_secret} 2>&1; "
        f"cat {ROOT / 'README.md'} 2>&1; "
        "echo done"
    )
    argv, env = launcher.prepare_command(
        ["sh", "-c", script],
        worktree,
        {"PATH": os.environ.get("PATH", ""), "HOME": str(host_home)},
    )
    done = subprocess.run(
        argv,
        cwd=tmp_path,
        env={},
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )
    out = done.stdout + done.stderr
    assert "/workspace" in out
    assert "HOME=/state/home" in out
    assert "worktree-only" in out
    assert "HOST-SECRET" not in out
    assert str(host_secret) in out
    assert "No such file or directory" in out
    assert "bwrap" in out
    assert "NSpid:\t1" in out
    assert env["HOME"] == "/state/home"
    assert env["TEAMWORK_SANDBOX"] == "1"
