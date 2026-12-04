"""Integration: the sandbox CLI through a real subprocess and a fake runtime."""

from __future__ import annotations

import json
import os
import stat
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
CLI = ROOT / "scripts" / "teamwork.py"


def _fake_podman(tmp_path: Path, marker: Path) -> dict[str, str]:
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    podman = bin_dir / "podman"
    podman.write_text(
        "#!/bin/sh\n"
        'if [ "$1" = "--version" ]; then echo \'podman version 5.0\'; exit 0; fi\n'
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
