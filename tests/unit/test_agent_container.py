"""The agent-container plane: mounts, paths and portable worktree git files."""

from __future__ import annotations

import sys
from pathlib import Path

from teamwork import gitutil, lanes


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


def test_agent_container_plan_mounts_project_state_and_auth(tmp_path: Path) -> None:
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
    )
    argv, env = adapter.prepare_command(
        ["python", "-m", "teamwork.lanerun"],
        worktree,
        {"TEAMWORK_ROOT": str(root)},
        name="teamwork-teamwork-l-0001",
    )
    joined = " ".join(argv)

    assert adapter.mode() == "docker"
    assert "--network=bridge" in joined
    assert "--name teamwork-teamwork-l-0001" in joined
    assert f"source={project},target=/project" in joined
    assert f"source={state},target=/state" in joined
    assert "target=/state/home/.local/share/opencode/auth.json,readonly" in joined
    assert "-w /project/.pi/Runtime/Worktrees/Developer/T-0001" in joined
    assert env["TEAMWORK_ROOT"] == "/project/.pi/Teamwork/Teams/Teamwork"
    assert env["TEAMWORK_TEAM"] == "Teamwork"
