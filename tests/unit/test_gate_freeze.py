"""The evaluator a task started under cannot move while the task is scored.

The command and the files that define it are frozen on the task at branch start and
in the ledger. A mid-task move makes every later verdict incomparable, so preflight
fails and prints the CEO's authorization command; a task that started before the
freeze reports UNVERIFIED rather than failing for a rule it never saw.

The tree is built through the CLI (init, task add, branch start, commit) so the
tests fail when the commands stop agreeing with each other, not only when the
check is wrong.

Owner: architect. Layer: system. Area: gates.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
from contextlib import contextmanager
from pathlib import Path

from teamwork import engine

AGENTS = ("ceo", "developer-1", "reviewer-1", "reviewer-2")
COMMAND = "make check"
MOVED = "make test"


def team_root(project: Path) -> Path:
    slug = engine.team_slug(project)
    return (project / engine.TEAM_ROOT_DIR / engine.TEAMS_SUBDIR / slug).resolve()


def git(project: Path, *argv: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        ["git", "-C", str(project), *argv], capture_output=True, text=True, check=False
    )


def write_settings(root: Path, command: str | None) -> None:
    body = {"PreflightCommand": command} if command is not None else {}
    (root / engine.F_SETTINGS).write_text(json.dumps(body) + "\n", encoding="utf-8")


def init_team(cli, project: Path, command: str | None = COMMAND) -> Path:
    assert cli("--project", project, "init", "--agents", ",".join(AGENTS)) == 0
    root = team_root(project)
    assert root.is_dir()
    write_settings(root, command)
    return root


def lane_tree(project: Path) -> Path:
    root = team_root(project)
    for role in engine.list_roles(root):
        for item in engine.parse_tasks(engine.task_file(root, role)):
            if item["id"] == "T-0001" and item.get("worktree"):
                return engine.task_worktree(root, item)
    raise AssertionError("branch start recorded no worktree")


def task_record(root: Path) -> dict:
    return next(
        item
        for role in engine.list_roles(root)
        for item in engine.parse_tasks(engine.task_file(root, role))
        if item["id"] == "T-0001"
    )


@contextmanager
def in_tree(path: Path):
    previous = Path.cwd()
    os.chdir(path)
    try:
        yield
    finally:
        os.chdir(previous)


def start_branch(cli, project: Path) -> Path:
    assert cli("--project", project, "task", "add", "developer", "a frozen evaluator") == 0
    assert cli("--project", project, "task", "next", "developer-1") == 0
    assert (
        cli("--project", project, "branch", "start", "--agent", "developer-1", "--task", "T-0001")
        == 0
    )
    tree = lane_tree(project)
    assert tree.is_dir()
    return tree


def commit_as_author(cli, project: Path) -> str:
    tree = lane_tree(project)
    (tree / "feat.txt").write_text("done\n", encoding="utf-8")
    with in_tree(tree):
        assert (
            cli(
                "--project",
                project,
                "commit",
                "--role",
                "developer",
                "--task",
                "T-0001",
                "--type",
                "feat",
                "--goal",
                "land a clean deliverable",
                "--deliverable",
                "one file and its test",
                "--why",
                "the task asks for it",
                "--status",
                "implemented",
                "--result",
                "pytest -q -> 1 passed",
                "--paths",
                "feat.txt",
            )
            == 0
        )
    return git(tree, "rev-parse", "HEAD").stdout.strip()


def preflight(cli, capsys, project: Path) -> tuple:
    capsys.readouterr()
    with in_tree(lane_tree(project)):
        code = cli("--project", project, "preflight", "developer", "T-0001")
    return code, capsys.readouterr().out


def authorize(cli, project: Path, reason: str) -> int:
    return cli(
        "--project",
        project,
        "task",
        "set",
        "developer",
        "T-0001",
        "--by",
        "ceo",
        "--authorize",
        reason,
    )


def test_branch_start_freezes_the_evaluator_on_the_task(cli, project, capsys):
    root = init_team(cli, project)
    start_branch(cli, project)

    frozen = task_record(root)["gate"]

    assert frozen.startswith("PFG-"), frozen
    ledger = (root / engine.F_LEDGER).read_text(encoding="utf-8")
    assert frozen in ledger


def test_moving_the_evaluator_mid_task_fails_until_the_ceo_authorizes(cli, project, capsys):
    root = init_team(cli, project)
    start_branch(cli, project)
    commit_as_author(cli, project)

    write_settings(root, MOVED)
    code, out = preflight(cli, capsys, project)

    assert code == 1, out
    assert "gateid" in out
    assert "set <role> <T-id> --by ceo --authorize" in out

    assert authorize(cli, project, "the user asked for the wider gate") == 0
    code, out = preflight(cli, capsys, project)

    assert code == 0, out
    assert "authorized:" in out
    assert "the user asked for the wider gate" in out


def test_rewriting_the_task_gate_cannot_hide_a_moved_evaluator(cli, project, capsys):
    root = init_team(cli, project)
    tree = start_branch(cli, project)
    commit_as_author(cli, project)
    original = task_record(root)["gate"]
    assert original.startswith("PFG-")

    write_settings(root, MOVED)
    moved, _ = engine.gate_identity(root, tree)
    assert moved and moved != original
    queue = engine.task_file(root, "developer")
    queue.write_text(
        re.sub(r"(- gate: )PFG-[0-9a-f]{12}", lambda m: m.group(1) + moved, queue.read_text()),
        encoding="utf-8",
    )

    code, out = preflight(cli, capsys, project)

    assert code == 1, out
    assert "gateid" in out
    assert f"{original} -> {moved}" in out

    assert authorize(cli, project, "the user asked for the wider gate") == 0
    code, out = preflight(cli, capsys, project)

    assert code == 0, out
    assert "authorized:" in out


def test_a_task_with_no_frozen_value_is_unverified_not_a_failure(cli, project, capsys):
    root = init_team(cli, project, command=None)
    start_branch(cli, project)
    commit_as_author(cli, project)

    write_settings(root, COMMAND)
    code, out = preflight(cli, capsys, project)

    assert code == 0, out
    assert "branch started before the freeze" in out
    assert "PREFLIGHT pass" in out
