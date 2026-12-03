"""A live lane is not a leftover, and a waiting review is not a red gate.

Two audit defects were measured on `main` while a sibling lane was working:

1. `branch start` creates the branch at `main`'s tip, so until the first commit
   `merge-base --is-ancestor` answers "merged" and the leftovers section told
   every lane to delete a branch that was still in use - the branch and its
   worktree both. A task in `doing`, `selfcheck` or `review` is live; the section
   must skip it and keep flagging the real leftover (`done`/`dropped` with the
   branch still there).
2. A peer's deliverable in review was charged to the problem count, so one open
   review made every other lane's `make ci-fast` red. It is informational, like
   the forced-drop section: printed, not counted.
"""

from __future__ import annotations

import argparse
from pathlib import Path

from support import team_root
from teamwork import engine

AGENTS = "ceo,developer-1,reviewer-1"

LEFT_HEADER = "## git leftovers: merged branches, worktrees on a dead branch, stale remote refs"
REVIEW_HEADER = "## deliverables awaiting independent review"

EVOLUTION_DOC = "\n".join(
    [
        "# Evolution",
        "",
        "## Metrics",
        "",
        "| metric | command |",
        "| --- | --- |",
        "| RFR | teamwork metrics |",
        "| Rework | teamwork metrics |",
        "| SFR | teamwork metrics |",
        "| TTV | teamwork metrics |",
        "| Verification waste | teamwork metrics |",
        "| Record density | teamwork metrics |",
        "| Freshness debt | teamwork metrics |",
        "| Promotion lag | teamwork metrics |",
        "| Guardrails | teamwork metrics |",
        "",
        "## Known issues",
        "",
        "| id | re-measure by | status |",
        "| --- | --- | --- |",
        "| K-1 | 2099-01-01 | closed |",
        "",
        "## Evolution ledger",
        "",
        "| id | verdict |",
        "| --- | --- |",
        "| D-1 | helped |",
        "",
        "## Promotion backlog",
        "",
        "| record | level now |",
        "| --- | --- |",
        "| K-1 | L1 |",
        "",
    ]
)


def write_evolution(project: Path) -> None:
    """The audit reads this book, so a clean-workspace test must ship it."""
    path = project / "docs" / "Team" / "Evolution.md"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(EVOLUTION_DOC, encoding="utf-8")


def make_root(cli, project: Path) -> Path:
    assert cli("--project", project, "init", "--agents", AGENTS) == 0
    return team_root(project)


def start_live_lane(cli, project: Path) -> None:
    assert cli("--project", project, "task", "add", "developer", "ship it", "--priority", "P0") == 0
    assert cli("--project", project, "task", "next", "developer-1") == 0
    assert (
        cli("--project", project, "branch", "start", "--agent", "developer-1", "--task", "T-0001")
        == 0
    )


def task_record(root: Path, task_id: str = "T-0001") -> dict:
    for role in engine.list_roles(root):
        for task in engine.parse_tasks(engine.task_file(root, role)):
            if task["id"] == task_id:
                return task
    raise AssertionError(f"{task_id} is not on any queue")


def rewrite_task(root: Path, fields: dict) -> None:
    for role in engine.list_roles(root):
        path = engine.task_file(root, role)
        tasks = engine.parse_tasks(path)
        changed = False
        for task in tasks:
            if task["id"] == "T-0001":
                task.update(fields)
                changed = True
        if changed:
            engine.write_tasks(path, tasks, role)
            return
    raise AssertionError("T-0001 is not on any queue")


def section(cli, project: Path, root: Path, func) -> tuple[int, str]:
    import contextlib
    import io

    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        code = func(root, engine.list_roles(root), argparse.Namespace(stale_days=2))
    return code, buf.getvalue()


def test_a_zero_commit_live_lane_is_not_a_leftover(cli, project: Path) -> None:
    root = make_root(cli, project)
    start_live_lane(cli, project)
    assert task_record(root)["branch"]

    code, out = section(
        cli, project, root, engine._audit_git_leftovers_merged_worktrees_and_stale_re
    )

    assert code == 0, out
    assert "is merged into main and still exists" not in out, out
    assert "is on merged branch" not in out, out


def test_a_done_task_with_a_live_branch_is_still_a_leftover(cli, project: Path) -> None:
    root = make_root(cli, project)
    start_live_lane(cli, project)
    rewrite_task(root, {"status": "done", "merge_commit": ""})

    code, out = section(
        cli, project, root, engine._audit_git_leftovers_merged_worktrees_and_stale_re
    )

    assert code >= 1, out
    assert "is merged into main and still exists" in out, out


def test_a_pending_review_is_printed_but_not_counted(cli, project: Path) -> None:
    root = make_root(cli, project)
    start_live_lane(cli, project)
    rewrite_task(root, {"status": "review", "review_status": "pending", "review": "required"})

    code, out = section(cli, project, root, engine._audit_deliverables_awaiting_independent_review)

    assert code == 0, out
    assert "T-0001" in out and "review_status=pending" in out, out
    assert "non-blocking: 1 deliverable(s) await an independent review" in out, out


def test_a_workspace_with_only_a_live_lane_audits_clean(cli, project: Path, capsys) -> None:
    write_evolution(project)
    make_root(cli, project)
    start_live_lane(cli, project)
    capsys.readouterr()

    assert cli("--project", project, "audit", "--no-gates") == 0
    out = capsys.readouterr().out
    leftovers = out.split(LEFT_HEADER, 1)[1].split("\n## ", 1)[0]
    assert "is merged into main and still exists" not in leftovers, leftovers
