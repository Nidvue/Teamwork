"""Only the CEO's ledger record opens a closed lane, not a free flag.

A Developer lane self-authorized T-0045's Makefile move by passing `--by ceo` to
`task set --authorize`: the only test was the caller-supplied string, so the role
the gate exists to constrain granted itself the permission. `authorize` is now its
own command, the caller is resolved from `TEAMWORK_AGENT` when it is set, and the
`task.authorize` ledger record - never the task file - is what preflight trusts.
"""

from __future__ import annotations

from pathlib import Path

from support import team_root
from teamwork import engine

AGENTS = "ceo,developer-1,reviewer-1"
WHY = "the Makefile move is required for the release gate"


def make_root(cli, project: Path) -> Path:
    assert cli("--project", project, "init", "--agents", AGENTS) == 0
    assert cli("--project", project, "task", "add", "developer", "ship it", "--priority", "P0") == 0
    assert cli("--project", project, "task", "next", "developer-1") == 0
    assert (
        cli("--project", project, "branch", "start", "--agent", "developer-1", "--task", "T-0001")
        == 0
    )
    return team_root(project)


def task_record(root: Path) -> dict:
    return next(
        task
        for role in engine.list_roles(root)
        for task in engine.parse_tasks(engine.task_file(root, role))
        if task["id"] == "T-0001"
    )


def authorizations(root: Path) -> list:
    return [r for r in engine.ledger_read(root) if r["action"] == "task.authorize"]


def force_closed(monkeypatch) -> None:
    """Make the task's diff class `closed` without building a real deletion."""
    monkeypatch.setattr(engine, "_undo_entries", lambda *a, **k: [("A", "Makefile", "closed")])
    monkeypatch.setattr(engine.grades, "undo_class", lambda entries: ("closed", "a deleted file"))


def test_a_developer_cannot_authorize_by_naming_the_ceo(cli, project: Path, monkeypatch) -> None:
    root = make_root(cli, project)
    monkeypatch.setenv("TEAMWORK_AGENT", "developer-1")

    code = cli(
        "--project",
        project,
        "authorize",
        "developer",
        "T-0001",
        "--reason",
        WHY,
        "--by",
        "ceo",
    )

    assert code != 0
    assert not authorizations(root), "a refused call writes no ledger record"
    assert task_record(root)["undo_authorized"] == ""


def test_authorize_takes_the_same_role_lock_as_every_other_writer(
    cli, project: Path, monkeypatch
) -> None:
    """A stale snapshot cannot erase a concurrent task add (T-0064)."""
    from teamwork import io

    root = make_root(cli, project)
    monkeypatch.setenv("TEAMWORK_AGENT", "ceo")
    monkeypatch.setattr(io, "LOCK_TIMEOUT", 0.2)
    lock_path = root / engine.DIR_RUNTIME / engine.DIR_LOCKS / "role-developer.lock"

    with io.lock(lock_path):
        code = cli(
            "--project",
            project,
            "authorize",
            "developer",
            "T-0001",
            "--reason",
            WHY,
            "--by",
            "ceo",
        )

    assert code == 4, "authorize did not wait on the role lock"
    assert not authorizations(root), "a timed-out authorize writes no record"


def test_a_ceo_authorization_is_recorded_and_opens_the_lane(
    cli, project: Path, monkeypatch
) -> None:
    root = make_root(cli, project)
    task = task_record(root)
    force_closed(monkeypatch)
    assert engine._preflight_undo(root, project, "main", task["branch"], task).status == (
        engine.PREFLIGHT_FAIL
    )

    monkeypatch.setenv("TEAMWORK_AGENT", "ceo")
    assert (
        cli(
            "--project",
            project,
            "authorize",
            "developer",
            "T-0001",
            "--reason",
            WHY,
            "--by",
            "ceo",
        )
        == 0
    )

    records = authorizations(root)
    assert len(records) == 1
    assert records[0]["target"] == "T-0001" and WHY in records[0]["detail"]
    task = task_record(root)
    assert task["undo_authorized"].startswith("CEO: ")
    check = engine._preflight_undo(root, project, "main", task["branch"], task)
    assert check.status == engine.PREFLIGHT_OK, check.detail
    assert WHY in check.detail

    import contextlib
    import io

    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        cli("--project", project, "preflight", "developer", "T-0001")
    printed = buf.getvalue()
    assert "undo" in printed and "authorized:" in printed, printed


def test_a_task_field_without_a_ledger_record_still_fails(cli, project: Path, monkeypatch) -> None:
    root = make_root(cli, project)
    path = engine.task_file(root, "developer")
    tasks = engine.parse_tasks(path)
    tasks[0]["undo_authorized"] = "CEO: forged in the writable file"
    engine.write_tasks(path, tasks, "developer")
    task = task_record(root)
    force_closed(monkeypatch)

    undo = engine._preflight_undo(root, project, "main", task["branch"], task)
    assert undo.status == engine.PREFLIGHT_FAIL, undo.detail

    monkeypatch.setattr(engine, "_ledger_gate", lambda root, tid: "PFG-frozen")
    monkeypatch.setattr(engine, "gate_identity", lambda root, tree: ("PFG-moved", "make check"))
    gateid = engine._preflight_gateid(root, project, task)
    assert gateid.status == engine.PREFLIGHT_FAIL, gateid.detail


def test_task_set_authorize_refuses_and_names_the_new_command(cli, project: Path, capsys) -> None:
    root = make_root(cli, project)

    code = cli(
        "--project",
        project,
        "task",
        "set",
        "developer",
        "T-0001",
        "--authorize",
        WHY,
        "--by",
        "ceo",
    )

    assert code != 0
    assert "teamwork.py authorize" in capsys.readouterr().err
    assert task_record(root)["undo_authorized"] == ""
    assert not authorizations(root)


def git(project: Path, *args: str) -> str:
    import subprocess

    return subprocess.run(
        ["git", "-C", str(project), *args], capture_output=True, text=True, check=True
    ).stdout.strip()


def lane_tree(root: Path) -> Path:
    tree = engine.task_worktree(root, task_record(root))
    assert tree is not None
    return tree


class _InTree:
    def __init__(self, path: Path) -> None:
        import os

        self.path, self.previous = path, Path.cwd()
        self._os = os

    def __enter__(self) -> None:
        self._os.chdir(self.path)

    def __exit__(self, *exc) -> None:
        self._os.chdir(self.previous)


def reviewable(cli, project: Path) -> tuple:
    """A committed, self-checked, PR-open task; returns (root, lane, main sha)."""
    root = make_root(cli, project)
    lane = lane_tree(root)
    (lane / "feat.txt").write_text("done\n", encoding="utf-8")
    main_sha = git(project, "rev-parse", "HEAD")
    with _InTree(lane):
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
                "one file",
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
        assert (
            cli(
                "--project",
                project,
                "task",
                "set",
                "developer",
                "T-0001",
                "--status",
                "selfcheck",
                "--by",
                "developer-1",
            )
            == 0
        )
        assert (
            cli(
                "--project",
                project,
                "selfcheck",
                "developer",
                "T-0001",
                "--by",
                "developer-1",
                "--note",
                "re-read the one-file diff",
                "--test",
                "pytest -q -> 1 passed",
            )
            == 0
        )
        assert (
            cli("--project", project, "pr", "open", "--agent", "developer-1", "--task", "T-0001")
            == 0
        )
    return root, lane, main_sha


def forge_field(root: Path) -> None:
    path = engine.task_file(root, "developer")
    tasks = engine.parse_tasks(path)
    tasks[0]["undo_authorized"] = "CEO: forged in the writable file"
    engine.write_tasks(path, tasks, "developer")


def run_review(cli, project: Path, lane: Path, capsys) -> int:
    capsys.readouterr()
    with _InTree(lane):
        code = cli(
            "--project",
            project,
            "review",
            "developer",
            "T-0001",
            "--by",
            "reviewer-1",
            "--result",
            "pass",
            "--evidence",
            "teamwork.py links -> # issues: 0",
        )
    return code


def test_a_review_pass_refuses_a_forged_field_and_merges_nothing(
    cli, project: Path, monkeypatch, capsys
) -> None:
    """The Reviewer's pass is the last gate, and it reads the ledger too."""
    from teamwork.commands import review as reviewcmd

    root, lane, main_sha = reviewable(cli, project)
    forge_field(root)
    monkeypatch.setattr(
        reviewcmd, "_task_undo_class", lambda root, project, task: ("closed", "a deleted file")
    )
    merged = []
    monkeypatch.setattr(reviewcmd, "merge_after_pass", lambda *a, **k: merged.append(1))

    code = run_review(cli, project, lane, capsys)

    assert code != 0
    assert "closed lane" in capsys.readouterr().err
    assert not merged, "a forged field must not reach the merge"
    assert git(project, "rev-parse", "HEAD") == main_sha
    assert task_record(root)["status"] == "review"


def test_a_closed_lane_pass_names_the_missing_key(cli, project: Path, monkeypatch, capsys) -> None:
    from teamwork.commands import review as reviewcmd

    root, lane, _ = reviewable(cli, project)
    monkeypatch.setattr(
        reviewcmd, "_task_undo_class", lambda root, project, task: ("closed", "a deleted file")
    )
    monkeypatch.setattr(reviewcmd, "merge_after_pass", lambda *a, **k: None)
    monkeypatch.delenv("TEAMWORK_LEDGER_KEY_ENV", raising=False)

    code = run_review(cli, project, lane, capsys)

    err = capsys.readouterr().err
    assert code != 0
    assert "TEAMWORK_LEDGER_KEY_ENV is not set" in err
    assert "no authorization is recorded" not in err


def test_a_real_ledger_authorization_passes_the_review_closed_check(
    cli, project: Path, monkeypatch, capsys
) -> None:
    from teamwork.commands import review as reviewcmd

    root, lane, _ = reviewable(cli, project)
    forge_field(root)
    monkeypatch.setattr(
        reviewcmd, "_task_undo_class", lambda root, project, task: ("closed", "a deleted file")
    )
    monkeypatch.setattr(reviewcmd, "merge_after_pass", lambda *a, **k: None)
    monkeypatch.setenv("TEAMWORK_AGENT", "ceo")
    assert (
        cli(
            "--project",
            project,
            "authorize",
            "developer",
            "T-0001",
            "--reason",
            "the user authorized this release change",
            "--by",
            "ceo",
        )
        == 0
    )

    run_review(cli, project, lane, capsys)

    assert "closed lane" not in capsys.readouterr().err
    assert "the user authorized this release change" in engine.authorized_reason(
        root, task_record(root)
    )


def test_the_template_and_docs_name_only_the_new_command() -> None:
    root = Path(__file__).resolve().parents[2]
    for rel in (
        "templates/AGENTS.md",
        "AGENTS.md",
        "SKILL.md",
        "docs/guide/cli-review.md",
        "docs/guide/cli.md",
    ):
        text = (root / rel).read_text(encoding="utf-8")
        for line in text.splitlines():
            if "task set" in line and "--authorize" in line:
                raise AssertionError(f"{rel} still teaches the old command: {line.strip()}")
        assert "teamwork.py authorize" in text, rel
