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


ROSTER = "ceo,developer-1,tester-1,reviewer-1"


def team_root(project: Path) -> Path:
    return (
        project / engine.TEAM_ROOT_DIR / engine.TEAMS_SUBDIR / engine.team_slug(project)
    ).resolve()


def init(cli, project: Path) -> Path:
    assert cli("--project", str(project), "init", "--agents", ROSTER, "--no-git") == 0
    return team_root(project)


def write_lane(root: Path, lane: str = "L-0001", **extra) -> Path:
    record = {
        "id": lane,
        "agent": "Developer-1",
        "role": "developer",
        "task": "T-0075",
        "state": "running",
        "sandbox_backend": "podman",
        "sandbox_container": "teamwork-teamwork-l-0001",
        "sandbox_state": str(root / "Runtime" / "Lanes" / lane / "state"),
    }
    record.update(extra)
    path = root / "Runtime" / "Lanes" / f"{lane}.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(record), encoding="utf-8")
    return path


class CliBackend:
    name = "podman"
    isolation = "container"

    def __init__(self, stopped: bool = True, error: Exception | None = None) -> None:
        self.stopped = stopped
        self.error = error
        self.stops = 0

    def status(self, session: sandbox.SandboxSession) -> sandbox.SessionStatus:
        return sandbox.SessionStatus(
            backend="podman",
            container=session.container,
            lane=session.lane,
            state=sandbox.SESSION_STATE_RUNNING,
            exit_code=None,
            started_at="2026-12-04T10:00:00Z",
        )

    def stop(self, session: sandbox.SandboxSession) -> bool:
        self.stops += 1
        if self.error is not None:
            raise self.error
        return self.stopped


def test_sandbox_status_json_has_the_seven_frozen_keys(
    cli, project: Path, monkeypatch: pytest.MonkeyPatch, capsys
) -> None:
    root = init(cli, project)
    capsys.readouterr()
    write_lane(root)
    monkeypatch.setattr(sandbox, "backend_for", lambda *a, **k: CliBackend())

    assert (
        engine.main(["--project", str(project), "sandbox", "status", "--lane", "L-0001", "--json"])
        == 0
    )
    out = capsys.readouterr().out
    payload = json.loads(out)
    assert set(payload) == {"ok", "lane", "backend", "container", "state", "exit_code", "state_dir"}
    assert payload["ok"] is True
    assert payload["lane"] == "L-0001"
    assert payload["backend"] == "podman"
    assert payload["container"] == "teamwork-teamwork-l-0001"
    assert payload["state"] == "running"
    assert payload["exit_code"] is None
    assert payload["state_dir"] == str(root / "Runtime" / "Lanes" / "L-0001" / "state")
    assert len(out.strip().splitlines()) == 1


def test_sandbox_status_text_is_one_line(
    cli, project: Path, monkeypatch: pytest.MonkeyPatch, capsys
) -> None:
    root = init(cli, project)
    capsys.readouterr()
    write_lane(root)
    monkeypatch.setattr(sandbox, "backend_for", lambda *a, **k: CliBackend())
    assert engine.main(["--project", str(project), "sandbox", "status", "--lane", "L-0001"]) == 0
    assert capsys.readouterr().out == "L-0001 podman teamwork-teamwork-l-0001 running\n"


@pytest.mark.parametrize("as_json", [True, False])
def test_sandbox_status_unknown_lane_is_exit_2(cli, project: Path, as_json: bool, capsys) -> None:
    init(cli, project)
    capsys.readouterr()
    argv = ["--project", str(project), "sandbox", "status", "--lane", "L-9999"]
    if as_json:
        argv.append("--json")
    assert engine.main(argv) == 2
    captured = capsys.readouterr()
    if as_json:
        payload = json.loads(captured.out)
        assert set(payload) == {"ok", "lane", "error"}
        assert payload == {"ok": False, "lane": "L-9999", "error": "unknown lane L-9999"}
        assert captured.err == ""
    else:
        assert captured.out == ""
        assert "unknown lane" in captured.err
        assert "Traceback" not in captured.err


def test_sandbox_status_lane_without_a_session_is_exit_2(cli, project: Path, capsys) -> None:
    root = init(cli, project)
    capsys.readouterr()
    write_lane(root, sandbox_backend="", sandbox_container="")
    assert engine.main(["--project", str(project), "sandbox", "status", "--lane", "L-0001"]) == 2
    assert capsys.readouterr().err.strip() == "lane has no sandbox session"


def test_sandbox_stop_json_reports_removed_then_absent(
    cli, project: Path, monkeypatch: pytest.MonkeyPatch, capsys
) -> None:
    root = init(cli, project)
    capsys.readouterr()
    write_lane(root)
    backend = CliBackend(stopped=True)
    monkeypatch.setattr(sandbox, "backend_for", lambda *a, **k: backend)
    assert (
        engine.main(["--project", str(project), "sandbox", "stop", "--lane", "L-0001", "--json"])
        == 0
    )
    payload = json.loads(capsys.readouterr().out)
    assert payload == {
        "ok": True,
        "lane": "L-0001",
        "container": "teamwork-teamwork-l-0001",
        "stopped": True,
    }

    backend.stopped = False
    assert engine.main(["--project", str(project), "sandbox", "stop", "--lane", "L-0001"]) == 0
    assert capsys.readouterr().out == "L-0001 teamwork-teamwork-l-0001 absent\n"
    assert backend.stops == 2


def test_sandbox_stop_teardown_failure_is_exit_2_and_leaves_the_record(
    cli, project: Path, monkeypatch: pytest.MonkeyPatch, capsys
) -> None:
    root = init(cli, project)
    capsys.readouterr()
    path = write_lane(root)
    before = path.read_bytes()
    error = sandbox.SandboxExecError("podman stop failed", container="teamwork-teamwork-l-0001")
    monkeypatch.setattr(sandbox, "backend_for", lambda *a, **k: CliBackend(error=error))

    assert (
        engine.main(["--project", str(project), "sandbox", "stop", "--lane", "L-0001", "--json"])
        == 2
    )
    payload = json.loads(capsys.readouterr().out)
    assert payload["ok"] is False
    assert payload["lane"] == "L-0001"
    assert "podman stop failed" in payload["error"]
    assert path.read_bytes() == before


class CliExecBackend:
    name = "podman"
    isolation = "container"

    def __init__(self, result: sandbox.ExecResult | None = None) -> None:
        self.result = result or sandbox.ExecResult(0, "out\n", "", 5, False, "none")
        self.calls: list[tuple] = []

    def exec(self, session, argv, *, timeout=60.0, env=None, allowlist=()):
        self.calls.append((session, list(argv), timeout, dict(env or {}), tuple(allowlist)))
        return self.result


def exec_backend(monkeypatch: pytest.MonkeyPatch, result=None) -> CliExecBackend:
    backend = CliExecBackend(result)
    monkeypatch.setattr(sandbox, "backend_for", lambda *a, **k: backend)
    monkeypatch.delenv("TEAMWORK_SANDBOX_EXEC_ENV_ALLOWLIST", raising=False)
    return backend


def run_exec(cli, project: Path, *extra: str):
    return engine.main(["--project", str(project), "sandbox", "exec", "--lane", "L-0001", *extra])


def test_sandbox_exec_json_has_the_frozen_keys(
    cli, project: Path, monkeypatch: pytest.MonkeyPatch, capsys
) -> None:
    root = init(cli, project)
    capsys.readouterr()
    write_lane(root)
    backend = exec_backend(monkeypatch)
    code = run_exec(cli, project, "--env", "CI=1", "--json", "--", "echo", "hi")
    assert code == 0
    payload = json.loads(capsys.readouterr().out)
    assert set(payload) == {
        "ok",
        "lane",
        "exit_code",
        "timed_out",
        "stdout",
        "stderr",
        "duration_ms",
        "cleanup",
    }
    assert payload["ok"] is True
    assert payload["lane"] == "L-0001"
    assert payload["exit_code"] == 0
    assert payload["cleanup"] == "none"
    assert backend.calls[0][1] == ["echo", "hi"]
    assert backend.calls[0][3] == {"CI": "1"}


def test_sandbox_exec_text_streams_and_returns_the_command_exit(
    cli, project: Path, monkeypatch: pytest.MonkeyPatch, capsys
) -> None:
    root = init(cli, project)
    capsys.readouterr()
    write_lane(root)
    exec_backend(monkeypatch, sandbox.ExecResult(7, "out\n", "err\n", 5, False, "none"))
    assert run_exec(cli, project, "--", "false") == 7
    captured = capsys.readouterr()
    assert captured.out == "out\n"
    assert captured.err == "err\n"


def test_sandbox_exec_timeout_is_124_with_container_stopped(
    cli, project: Path, monkeypatch: pytest.MonkeyPatch, capsys
) -> None:
    root = init(cli, project)
    capsys.readouterr()
    write_lane(root)
    exec_backend(
        monkeypatch,
        sandbox.ExecResult(-1, "", "", 1002, True, "container-stopped"),
    )
    assert run_exec(cli, project, "--timeout", "2", "--json", "--", "sleep", "300") == 124
    payload = json.loads(capsys.readouterr().out)
    assert payload["ok"] is False
    assert payload["exit_code"] == -1
    assert payload["timed_out"] is True
    assert payload["cleanup"] == "container-stopped"

    assert run_exec(cli, project, "--timeout", "2", "--", "sleep", "300") == 124
    assert "exec timed out after 2s" in capsys.readouterr().err


def test_sandbox_exec_denied_env_fails_before_the_backend(
    cli, project: Path, monkeypatch: pytest.MonkeyPatch, capsys
) -> None:
    root = init(cli, project)
    capsys.readouterr()
    write_lane(root)
    backend = exec_backend(monkeypatch)
    code = run_exec(cli, project, "--env", "HOME=/root", "--json", "--", "true")
    assert code == 2
    payload = json.loads(capsys.readouterr().out)
    assert set(payload) == {"ok", "lane", "error"}
    assert payload["ok"] is False
    assert "HOME" in payload["error"]
    assert backend.calls == []


def test_sandbox_exec_unknown_lane_and_bad_inputs_are_exit_2(
    cli, project: Path, monkeypatch: pytest.MonkeyPatch, capsys
) -> None:
    init(cli, project)
    capsys.readouterr()
    backend = exec_backend(monkeypatch)
    assert run_exec(cli, project, "--json", "--", "true") == 2
    assert json.loads(capsys.readouterr().out)["error"] == "unknown lane L-0001"
    assert run_exec(cli, project, "--", "true") == 2
    assert "unknown lane" in capsys.readouterr().err
    assert backend.calls == []


def test_sandbox_exec_rejects_missing_separator_empty_command_and_bad_timeout(
    cli, project: Path, monkeypatch: pytest.MonkeyPatch, capsys
) -> None:
    root = init(cli, project)
    capsys.readouterr()
    write_lane(root)
    backend = exec_backend(monkeypatch)
    assert (
        engine.main(["--project", str(project), "sandbox", "exec", "--lane", "L-0001", "true"]) == 2
    )
    assert "needs `--`" in capsys.readouterr().err
    assert (
        run_exec(
            cli,
            project,
            "--",
        )
        == 2
    )
    assert "needs a command" in capsys.readouterr().err
    assert run_exec(cli, project, "--timeout", "0", "--", "true") == 2
    assert "timeout" in capsys.readouterr().err
    assert run_exec(cli, project, "--timeout", "3601", "--", "true") == 2
    assert backend.calls == []


def test_sandbox_exec_holds_the_host_lock(
    cli, project: Path, monkeypatch: pytest.MonkeyPatch, capsys
) -> None:
    root = init(cli, project)
    capsys.readouterr()
    write_lane(root)
    backend = exec_backend(monkeypatch)
    monkeypatch.setattr(sandbox, "EXEC_LOCK_WAIT", 0.05)
    with sandbox.exec_lock(root, "L-0001", wait=0.1):
        assert run_exec(cli, project, "--json", "--", "true") == 2
        payload = json.loads(capsys.readouterr().out)
        assert payload["error"] == "another exec is running"
    assert backend.calls == []


@pytest.mark.parametrize("cleanup", ["container-stop-failed", "none", "unexpected"])
def test_sandbox_exec_unproven_cleanup_fails_closed(
    cli, project: Path, monkeypatch: pytest.MonkeyPatch, capsys, cleanup: str
) -> None:
    root = init(cli, project)
    capsys.readouterr()
    write_lane(root)
    exec_backend(monkeypatch, sandbox.ExecResult(-1, "", "", 1, True, cleanup))
    code = run_exec(cli, project, "--json", "--", "sleep", "300")
    assert code == 2
    out = capsys.readouterr().out
    payload = json.loads(out)
    assert set(payload) == {"ok", "lane", "error"}
    assert payload["ok"] is False
    assert payload["lane"] == "L-0001"
    assert cleanup in payload["error"]
    assert '"ok": true' not in out


def test_sandbox_exec_unproven_cleanup_text_has_no_success_envelope(
    cli, project: Path, monkeypatch: pytest.MonkeyPatch, capsys
) -> None:
    root = init(cli, project)
    capsys.readouterr()
    write_lane(root)
    exec_backend(
        monkeypatch,
        sandbox.ExecResult(-1, "partial", "slow", 1, True, "container-stop-failed"),
    )
    assert run_exec(cli, project, "--", "sleep", "300") == 2
    captured = capsys.readouterr()
    assert captured.out == ""
    assert "container-stop-failed" in captured.err
    assert "timed out after" in captured.err
