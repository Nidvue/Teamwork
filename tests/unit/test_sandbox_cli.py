"""Unit: the sandbox CLI probe, dry-run plan and fail-closed execution."""

from __future__ import annotations

import json
import os
import stat
from pathlib import Path

import pytest

from teamwork import engine, sandbox


def _info(name: str = "podman", available: bool = True) -> sandbox.BackendInfo:
    return sandbox.BackendInfo(
        name=name,
        isolation="container" if name != "bwrap" else "process",
        available=available,
        executable=f"/usr/bin/{name}" if available else "",
        version="1.0" if available else "",
        rootless=name != "docker",
        reason="" if available else f"{name} is not on PATH",
    )


def test_probe_json_reports_best_and_every_candidate(
    monkeypatch: pytest.MonkeyPatch, capsys
) -> None:
    infos = [_info("podman"), _info("bwrap"), _info("docker", False)]
    monkeypatch.setattr(sandbox, "probe_backends", lambda *a, **k: infos)
    monkeypatch.setattr(sandbox, "select_backend", lambda *a, **k: infos[0])

    assert engine.main(["sandbox", "probe", "--json"]) == 0
    payload = json.loads(capsys.readouterr().out)

    assert payload["best"] == "podman"
    assert [row["name"] for row in payload["backends"]] == ["podman", "bwrap", "docker"]


def test_probe_fails_closed_when_no_backend_exists(monkeypatch: pytest.MonkeyPatch, capsys) -> None:
    infos = [_info("podman", False)]
    monkeypatch.setattr(sandbox, "probe_backends", lambda *a, **k: infos)
    monkeypatch.setattr(
        sandbox,
        "select_backend",
        lambda *a, **k: (_ for _ in ()).throw(sandbox.SandboxUnavailable("none")),
    )

    assert engine.main(["sandbox", "probe", "--json"]) == 2
    assert json.loads(capsys.readouterr().out)["best"] == ""


def test_run_dry_run_prints_the_hardened_plan(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys
) -> None:
    worktree = tmp_path / "tree"
    state = tmp_path / "state"
    worktree.mkdir()
    monkeypatch.setattr(sandbox, "select_backend", lambda *a, **k: _info("podman"))

    code = engine.main(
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
            "--json",
            "--",
            "echo",
            "hi",
        ]
    )

    assert code == 0
    plan = json.loads(capsys.readouterr().out)
    assert plan["backend"] == "podman"
    assert "target=/workspace" in " ".join(plan["argv"])
    assert "target=/state" in " ".join(plan["argv"])


@pytest.mark.skipif(os.name == "nt", reason="the fake runtime is a POSIX shell script")
def test_run_executes_the_selected_backend_and_returns_its_exit(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    worktree = tmp_path / "tree"
    state = tmp_path / "state"
    worktree.mkdir()
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    fake = bin_dir / "podman"
    fake.write_text("#!/bin/sh\nexit 7\n", encoding="utf-8")
    fake.chmod(fake.stat().st_mode | stat.S_IXUSR)
    monkeypatch.setenv("PATH", f"{bin_dir}{os.pathsep}{os.environ.get('PATH', '')}")
    monkeypatch.setattr(sandbox, "select_backend", lambda *a, **k: _info("podman"))

    code = engine.main(
        [
            "sandbox",
            "run",
            "--backend",
            "podman",
            "--worktree",
            str(worktree),
            "--state",
            str(state),
            "--",
            "echo",
            "hi",
        ]
    )

    assert code == 7
    assert (state / "home").is_dir()


def test_probe_prints_the_reason_instead_of_the_version_when_unavailable(
    monkeypatch: pytest.MonkeyPatch, capsys
) -> None:
    podman = _info("podman")
    docker = sandbox.BackendInfo(
        name="docker",
        isolation="container",
        available=False,
        executable="/usr/bin/docker",
        version="Docker version 29.5.3",
        reason="docker is installed but not ready: cannot connect to the daemon",
    )
    monkeypatch.setattr(sandbox, "probe_backends", lambda *a, **k: [podman, docker])
    monkeypatch.setattr(sandbox, "select_backend", lambda *a, **k: podman)

    assert engine.main(["sandbox", "probe"]) == 0
    out = capsys.readouterr().out

    assert "docker is installed but not ready" in out
    assert "Docker version 29.5.3" not in out
