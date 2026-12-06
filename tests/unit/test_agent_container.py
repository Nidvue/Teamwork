"""The agent-container plane: mounts, paths, runtime selection and portable worktree git files."""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path

import pytest

from teamwork import engine, gitutil, lanes, sandbox


def _team_root(project: Path) -> Path:
    root = project / ".pi" / "Teamwork" / "Teams" / "Teamwork"
    root.mkdir(parents=True)
    return root


def test_relative_gitfile_makes_worktree_and_registration_portable(tmp_path: Path) -> None:
    project = tmp_path / "project"
    worktree = project / ".pi" / "Runtime" / "Worktrees" / "Developer" / "T-0001"
    registration = project / ".git" / "worktrees" / "T-0001"
    worktree.mkdir(parents=True)
    registration.mkdir(parents=True)
    (worktree / ".git").write_text(f"gitdir: {registration}\n", encoding="utf-8")
    (registration / "gitdir").write_text(f"{worktree}/.git\n", encoding="utf-8")

    gitutil.relative_gitfile(worktree)

    pointer = (worktree / ".git").read_text(encoding="utf-8").strip()
    back = (registration / "gitdir").read_text(encoding="utf-8").strip()
    assert pointer.startswith("gitdir: ")
    assert not Path(pointer[len("gitdir: ") :]).is_absolute()
    assert not Path(back).is_absolute()
    assert (worktree / pointer[len("gitdir: ") :]).resolve() == registration.resolve()
    assert (registration / back).resolve() == (worktree / ".git").resolve()


def test_relative_gitfile_resolves_registration_when_dot_git_is_already_relative(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    project = tmp_path / "project"
    worktree = project / ".pi" / "Runtime" / "Worktrees" / "Developer" / "T-0002"
    registration = project / ".git" / "worktrees" / "T-0002"
    worktree.mkdir(parents=True)
    registration.mkdir(parents=True)
    rel = os.path.relpath(registration, worktree).replace("\\", "/")
    (worktree / ".git").write_text(f"gitdir: {rel}\n", encoding="utf-8")
    (registration / "gitdir").write_text(f"{worktree}/.git\n", encoding="utf-8")
    monkeypatch.chdir(tmp_path)

    gitutil.relative_gitfile(worktree)

    back = (registration / "gitdir").read_text(encoding="utf-8").strip()
    assert not Path(back).is_absolute()
    assert (registration / back).resolve() == (worktree / ".git").resolve()


def test_containerize_packet_rewrites_project_and_cli(tmp_path: Path) -> None:
    project = tmp_path / "project"
    root = _team_root(project)
    host = project.as_posix()
    text = (
        f"Workspace: `{host}/.pi/Teamwork/Teams/Teamwork`. Project: `{host}`.\n"
        f"- `{host}/.pi/Teamwork/Teams/Teamwork/Roles/Developer/Role.md` - charter.\n"
        f'The CLI for every command is `"{sys.executable}" "{host}/scripts/teamwork.py"`; '
        "this packet calls it `tw`.\n"
    )

    out = lanes.containerize_packet(text, root)

    assert f"`{host}" not in out
    assert "Workspace: `/project/.pi/Teamwork/Teams/Teamwork`" in out
    assert "Project: `/project`" in out
    assert "`/project/.pi/Teamwork/Teams/Teamwork/Roles/Developer/Role.md`" in out
    assert "The CLI for every command is `python /project/scripts/teamwork.py`;" in out


@pytest.mark.parametrize("backend", ["podman", "docker"])
def test_agent_container_plan_mounts_project_state_and_auth(tmp_path: Path, backend: str) -> None:
    project = tmp_path / "project"
    root = _team_root(project)
    worktree = project / ".pi" / "Runtime" / "Worktrees" / "Developer" / "T-0001"
    worktree.mkdir(parents=True)
    state = root / "Runtime" / "Lanes" / "L-0001" / "state"
    state.mkdir(parents=True)
    auth = lanes.agent_auth_file(root)
    auth.write_text("{}", encoding="utf-8")

    adapter = lanes.sandbox_adapter(
        root,
        mode="agent-container",
        worktree=worktree,
        state=state,
        backend=backend,
    )
    argv, env = adapter.prepare_command(
        ["python", "-m", "teamwork.lanerun"],
        worktree,
        {"TEAMWORK_ROOT": str(root)},
        name="teamwork-teamwork-l-0001",
    )
    joined = " ".join(argv)

    assert adapter.mode() == backend
    assert "--network=bridge" in joined
    assert "--name teamwork-teamwork-l-0001" in joined
    assert "--ulimit nofile=1024:1024" in joined
    assert f"source={project},target=/project" in joined
    assert f"source={state},target=/state" in joined
    assert "target=/state/home/.local/share/opencode/auth.json,readonly" in joined
    assert "-w /project/.pi/Runtime/Worktrees/Developer/T-0001" in joined
    assert env["TEAMWORK_ROOT"] == "/project/.pi/Teamwork/Teams/Teamwork"
    assert env["TEAMWORK_TEAM"] == "Teamwork"
    if backend == "podman":
        assert "--userns=keep-id" in argv
    else:
        assert "--init" in argv


def test_agent_container_spawn_uses_host_env_precreates_home_and_skips_silence_cpu(
    cli, project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    assert (
        cli(
            "--project",
            project,
            "init",
            "--agents",
            "ceo,developer-1,tester-1,reviewer-1",
            "--no-git",
        )
        == 0
    )
    root = (
        project / engine.TEAM_ROOT_DIR / engine.TEAMS_SUBDIR / engine.team_slug(project)
    ).resolve()
    assert cli("--project", project, "task", "add", "developer", "a task", "--priority", "P1") == 0
    (root / "Settings.json").write_text(
        json.dumps({"SandboxMode": "agent-container"}), encoding="utf-8"
    )
    monkeypatch.setenv("XDG_RUNTIME_DIR", "/run/user/1000")
    monkeypatch.setattr(sandbox, "backend_for", lambda *a, **k: sandbox.PodmanBackend())
    calls: list[tuple[list[str], dict[str, str], str]] = []

    def fake_detach(argv: list[str], stdout, env: dict[str, str], cwd: str) -> int:
        calls.append((list(argv), dict(env), cwd))
        return 5150

    monkeypatch.setattr(lanes.lanerun, "detach", fake_detach)
    assignment = lanes.Assignment("Developer-1", "developer", "T-0001", "a task")
    run = lanes.spawn(root, [assignment], minutes=10, prompt="do it")

    assert run["sandbox_mode"] == "agent-container"
    assert run["sandbox_backend"] == "podman"
    assert (Path(run["sandbox_state"]) / "home" / ".local" / "share" / "opencode").is_dir()
    assert calls and calls[0][1].get("XDG_RUNTIME_DIR") == "/run/user/1000"
    assert calls[0][1].get("HOME") != "/state/home"
    assert "HOME=/state/home" in calls[0][0]
    assert lanes.activity(run, 1234.5) == (1234.5, None)


def test_agent_container_spawn_fails_closed_when_no_runtime_ready(
    cli, project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    assert (
        cli(
            "--project",
            project,
            "init",
            "--agents",
            "ceo,developer-1,tester-1,reviewer-1",
            "--no-git",
        )
        == 0
    )
    root = (
        project / engine.TEAM_ROOT_DIR / engine.TEAMS_SUBDIR / engine.team_slug(project)
    ).resolve()
    assert cli("--project", project, "task", "add", "developer", "a task", "--priority", "P1") == 0
    (root / "Settings.json").write_text(
        json.dumps({"SandboxMode": "agent-container"}), encoding="utf-8"
    )
    monkeypatch.setattr(
        sandbox,
        "backend_for",
        lambda *a, **k: (_ for _ in ()).throw(sandbox.SandboxUnavailable("no runtime")),
    )
    started: list = []
    monkeypatch.setattr(lanes.lanerun, "detach", lambda *a, **k: started.append(a) or 1)
    assignment = lanes.Assignment("Developer-1", "developer", "T-0001", "a task")

    with pytest.raises(SystemExit) as caught:
        lanes.spawn(root, [assignment], minutes=10, prompt="do it")

    assert caught.value.code == 2
    assert started == []
    record = json.loads(lanes.run_path(root, "L-0001").read_text(encoding="utf-8"))
    assert record["state"] == lanes.FAILED
    assert "no runtime" in record["error"]
