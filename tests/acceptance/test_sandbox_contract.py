"""Acceptance: an operator can probe the host and preview the sandbox command."""

from __future__ import annotations

import json
import os
import stat
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
CLI = ROOT / "scripts" / "teamwork.py"


def _env_with_fake_podman(tmp_path: Path) -> dict[str, str]:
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
            "exit /b 0\r\n",
            encoding="utf-8",
        )
    else:
        podman = bin_dir / "podman"
        podman.write_text(
            "#!/bin/sh\n"
            'if [ "$1" = "--version" ]; then echo \'podman version 5.0\'; exit 0; fi\n'
            "exit 0\n",
            encoding="utf-8",
        )
        podman.chmod(podman.stat().st_mode | stat.S_IXUSR)
    return {**os.environ, "PATH": f"{bin_dir}{os.pathsep}{os.environ.get('PATH', '')}"}


def test_an_operator_can_probe_and_preview_without_a_runtime(tmp_path: Path) -> None:
    env = _env_with_fake_podman(tmp_path)
    probe = subprocess.run(
        [sys.executable, str(CLI), "sandbox", "probe", "--json"],
        capture_output=True,
        text=True,
        env=env,
        timeout=60,
        check=False,
    )
    assert probe.returncode == 0, probe.stderr
    assert json.loads(probe.stdout)["best"] == "podman"

    worktree = tmp_path / "tree"
    worktree.mkdir()
    plan = subprocess.run(
        [
            sys.executable,
            str(CLI),
            "sandbox",
            "run",
            "--worktree",
            str(worktree),
            "--state",
            str(tmp_path / "state"),
            "--dry-run",
            "--",
            "echo",
            "hi",
        ],
        capture_output=True,
        text=True,
        env=env,
        timeout=60,
        check=False,
    )
    assert plan.returncode == 0, plan.stderr
    assert "podman run" in plan.stdout
    assert "--read-only" in plan.stdout
    assert "target=/workspace" in plan.stdout
