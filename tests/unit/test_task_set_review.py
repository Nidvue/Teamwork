"""`task set --review` repairs a stale review requirement where it is stored.

A task created with --no-review carries review=na, and every review and self-check
gate reads that field: no command could make it reviewable again, so a stale chore
record could only be fixed by hand-editing the queue under a CEO decision. The flag
is a repair, so it needs a reason, and the ledger names the instance that forced it.
"""

from __future__ import annotations

from pathlib import Path

from support import team_root
from teamwork import engine

AGENTS = "ceo,developer-1,reviewer-1"
WHY = "the chore turned out to ship production code and needs independent review"


def make_root(cli, project: Path, *extra: str) -> Path:
    assert cli("--project", project, "init", "--agents", AGENTS) == 0
    assert cli("--project", project, "task", "add", "developer", "ship it", *extra) == 0
    return team_root(project)


def task_record(root: Path) -> dict:
    return engine.parse_tasks(engine.task_file(root, "developer"))[0]


def status_records(root: Path) -> list:
    return [r for r in engine.ledger_read(root) if r["action"] == "task.status"]


def test_review_repair_needs_a_forced_reason(cli, project: Path) -> None:
    root = make_root(cli, project, "--no-review")
    before = len(status_records(root))

    code = cli(
        "--project",
        project,
        "task",
        "set",
        "developer",
        "T-0001",
        "--review",
        "required",
        "--by",
        "developer-1",
    )

    assert code == 2, "a review repair without --force must be refused"
    assert task_record(root)["review"] == "na"
    assert len(status_records(root)) == before, "a refused repair writes no ledger record"


def test_forced_repair_makes_an_na_task_reviewable_with_ledger_provenance(
    cli, project: Path
) -> None:
    root = make_root(cli, project, "--no-review")
    assert task_record(root)["review"] == "na"

    code = cli(
        "--project",
        project,
        "task",
        "set",
        "developer",
        "T-0001",
        "--review",
        "required",
        "--force",
        WHY,
        "--by",
        "developer-1",
    )

    assert code == 0
    task = task_record(root)
    assert task["review"] == "required"
    assert task["self_check"] == "pending", "the na sentinel must not survive the repair"
    assert task["review_status"] == "pending", "the na sentinel must not survive the repair"
    assert f"set to required by Developer-1: {WHY}" in task["review_evidence"]

    records = status_records(root)
    assert len(records) == 1
    assert records[0]["actor"] == "Developer-1"
    assert "review=required" in records[0]["detail"]
    assert WHY in records[0]["detail"]

    closed = cli(
        "--project",
        project,
        "task",
        "set",
        "developer",
        "T-0001",
        "--status",
        "done",
        "--evidence",
        "pytest @abc1234 -> 1 passed",
        "--by",
        "developer-1",
    )
    assert closed == 2, "the repaired task must now need an independent review"


def test_review_can_be_marked_na_with_a_reason(cli, project: Path) -> None:
    root = make_root(cli, project)

    code = cli(
        "--project",
        project,
        "task",
        "set",
        "developer",
        "T-0001",
        "--review",
        "na",
        "--force",
        "a documentation chore with no behaviour to review",
        "--by",
        "developer-1",
    )

    assert code == 0
    task = task_record(root)
    assert task["review"] == "na"
    assert task["self_check"] == "na"
    assert task["review_status"] == "na"


def test_a_passed_verdict_survives_a_later_na_repair(cli, project: Path) -> None:
    root = make_root(cli, project)
    path = engine.task_file(root, "developer")
    tasks = engine.parse_tasks(path)
    tasks[0]["review_status"] = "passed"
    tasks[0]["self_check"] = "passed"
    engine.write_tasks(path, tasks, "developer")

    code = cli(
        "--project",
        project,
        "task",
        "set",
        "developer",
        "T-0001",
        "--review",
        "na",
        "--force",
        "the deliverable was reviewed before the chore was reclassified",
        "--by",
        "developer-1",
    )

    assert code == 0
    task = task_record(root)
    assert task["review"] == "na"
    assert task["review_status"] == "passed", "a recorded verdict is evidence, not a sentinel"
    assert task["self_check"] == "passed"
