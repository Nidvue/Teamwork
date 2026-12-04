"""The merge path's own commits carry the default-branch override.

The R1 pre-commit hook refuses a commit on the default branch so no lane can land
work there directly. A merge's records, board render and archive rewrite are the
one exception the rule names, and the engine sets the marker itself: a Reviewer
lane has no human to export `TEAMWORK_ALLOW_MAIN` before its pass lands.

The same environment pins the author and committer: the merge passes
`-c user.name`, which loses to an exported `GIT_AUTHOR_NAME` left by a rebase, a
forge runner or a wrapper shell.
"""

from __future__ import annotations

import os
import subprocess
from pathlib import Path

import pytest

from teamwork import engine

HOSTILE_IDENTITY = ("Hostile Operator", "hostile@example.invalid")


def test_the_merge_environment_marks_the_default_branch_commit(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("TEAMWORK_ALLOW_MAIN", raising=False)
    env = engine._merge_commit_env()
    assert env["TEAMWORK_ALLOW_MAIN"] == "1"


def test_the_merge_environment_keeps_the_ambient_environment(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("TEAMWORK_MARKER", "kept")
    env = engine._merge_commit_env()
    assert env["TEAMWORK_MARKER"] == "kept"
    assert os.environ["TEAMWORK_MARKER"] == "kept"


def test_the_merge_environment_never_leaks_into_the_calling_process(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("TEAMWORK_ALLOW_MAIN", raising=False)
    engine._merge_commit_env()
    assert "TEAMWORK_ALLOW_MAIN" not in os.environ


def test_the_merge_environment_pins_the_identity_over_an_exported_pair(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    global_cfg = tmp_path / "empty-gitconfig"
    global_cfg.write_text("", encoding="utf-8")
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(global_cfg))
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
    monkeypatch.delenv("TEAMWORK_COMMIT_IDENTITY", raising=False)
    monkeypatch.setenv("GIT_AUTHOR_NAME", HOSTILE_IDENTITY[0])
    monkeypatch.setenv("GIT_AUTHOR_EMAIL", HOSTILE_IDENTITY[1])
    monkeypatch.setenv("GIT_COMMITTER_NAME", HOSTILE_IDENTITY[0])
    monkeypatch.setenv("GIT_COMMITTER_EMAIL", HOSTILE_IDENTITY[1])
    env = engine._merge_commit_env(tmp_path, "reviewer")
    name, email = engine.role_identity("reviewer")
    assert (env["GIT_AUTHOR_NAME"], env["GIT_AUTHOR_EMAIL"]) == (name, email)
    assert (env["GIT_COMMITTER_NAME"], env["GIT_COMMITTER_EMAIL"]) == (name, email)
    assert env["TEAMWORK_ALLOW_MAIN"] == "1"


def _merge_repo(tmp_path: Path) -> Path:
    repo = tmp_path / "repo"
    repo.mkdir()
    env = {
        **os.environ,
        "HOME": str(tmp_path),
        "GIT_CONFIG_GLOBAL": os.devnull,
        "GIT_CONFIG_SYSTEM": os.devnull,
    }

    def git(*args: str) -> subprocess.CompletedProcess:
        return subprocess.run(
            ["git", "-C", str(repo), *args], env=env, check=True, capture_output=True, text=True
        )

    git("init", "-q", "-b", "main", ".")
    git("config", "user.name", "Operator")
    git("config", "user.email", "operator@example.invalid")
    git("commit", "-q", "--allow-empty", "-m", "feat(x): base")
    git("checkout", "-q", "-b", "pr-branch")
    git("commit", "-q", "--allow-empty", "-m", "feat(x): work")
    git("checkout", "-q", "main")
    return repo


def test_a_merge_commit_lands_as_the_role_pair_despite_an_exported_pair(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """The merge commit uses the producer role mailbox, never an exported or local pair."""
    repo = _merge_repo(tmp_path)
    monkeypatch.setenv("GIT_AUTHOR_NAME", HOSTILE_IDENTITY[0])
    monkeypatch.setenv("GIT_AUTHOR_EMAIL", HOSTILE_IDENTITY[1])
    monkeypatch.setenv("GIT_COMMITTER_NAME", HOSTILE_IDENTITY[0])
    monkeypatch.setenv("GIT_COMMITTER_EMAIL", HOSTILE_IDENTITY[1])
    subprocess.run(
        ["git", "-C", str(repo)]
        + engine.git_identity_args("reviewer", repo)
        + ["merge", "--no-ff", "-m", "chore(merge): integrate P-0001", "pr-branch"],
        env=engine._merge_commit_env(repo),
        check=True,
        capture_output=True,
        text=True,
    )
    landed = subprocess.run(
        ["git", "-C", str(repo), "log", "-1", "--format=%an <%ae>|%cn <%ce>"],
        check=True,
        capture_output=True,
        text=True,
    ).stdout.strip()
    assert landed == "Reviewer <reviewer@agents.nidvue.com>|Reviewer <reviewer@agents.nidvue.com>"
    assert "hostile@example.invalid" not in landed
    assert "operator@example.invalid" not in landed


class _Completed:
    returncode = 0
    stdout = ""
    stderr = ""


def _pin_base_entry_commit(monkeypatch: pytest.MonkeyPatch, tmp_path, seen: list) -> None:
    monkeypatch.setattr(engine, "archive_write_repo", lambda root, t: tmp_path)
    monkeypatch.setattr(engine, "current_branch", lambda repo: engine.DEFAULT_BASE)
    monkeypatch.setattr(engine, "merge_record_paths", lambda: ["docs/Team/Archive.md"])
    monkeypatch.setattr(engine, "_uncommitted_paths", lambda here, *paths: ["docs/Team/Archive.md"])
    monkeypatch.setattr(engine, "run_git", lambda *a, **k: _Completed())

    def fake_run(*args, **kwargs):
        seen.append(kwargs)
        return _Completed()

    monkeypatch.setattr(engine.subprocess, "run", fake_run)


def test_the_accepted_results_entry_commit_carries_the_override(
    monkeypatch: pytest.MonkeyPatch, tmp_path
) -> None:
    monkeypatch.delenv("TEAMWORK_ALLOW_MAIN", raising=False)
    seen: list = []
    _pin_base_entry_commit(monkeypatch, tmp_path, seen)
    line = engine.commit_records_entry(
        tmp_path, {"id": "T-0001", "review_status": "pass"}, "Reviewer-1"
    )
    assert "committed the accepted-results entry" in line
    assert seen and seen[-1]["env"]["TEAMWORK_ALLOW_MAIN"] == "1"


def test_the_accepted_results_entry_commit_keeps_the_ambient_environment(
    monkeypatch: pytest.MonkeyPatch, tmp_path
) -> None:
    monkeypatch.setenv("TEAMWORK_MARKER", "kept")
    seen: list = []
    _pin_base_entry_commit(monkeypatch, tmp_path, seen)
    engine.commit_records_entry(tmp_path, {"id": "T-0002"}, "Reviewer-1")
    assert seen[-1]["env"]["TEAMWORK_MARKER"] == "kept"


def test_the_merge_identity_is_the_producer_role_not_the_reviewer(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    global_cfg = tmp_path / "empty-gitconfig"
    global_cfg.write_text("", encoding="utf-8")
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(global_cfg))
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
    monkeypatch.delenv("TEAMWORK_COMMIT_IDENTITY", raising=False)
    monkeypatch.setenv("GIT_AUTHOR_NAME", HOSTILE_IDENTITY[0])
    monkeypatch.setenv("GIT_AUTHOR_EMAIL", HOSTILE_IDENTITY[1])
    env = engine._merge_commit_env(tmp_path, "developer")
    name, email = engine.role_identity("developer")
    assert (env["GIT_AUTHOR_NAME"], env["GIT_AUTHOR_EMAIL"]) == (name, email)
    assert (env["GIT_COMMITTER_NAME"], env["GIT_COMMITTER_EMAIL"]) == (name, email)
    assert env["GIT_AUTHOR_NAME"] != engine.role_identity("reviewer")[0]
    assert engine._merge_commit_env(tmp_path)["GIT_AUTHOR_NAME"] == "Reviewer", (
        "the default stays the reviewer so a caller with no producer is unchanged"
    )


def test_the_merge_environment_defaults_to_the_role_and_ambient_is_opt_in(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    global_cfg = tmp_path / "global.gitconfig"
    global_cfg.write_text("", encoding="utf-8")
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(global_cfg))
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
    monkeypatch.delenv("TEAMWORK_COMMIT_IDENTITY", raising=False)

    repo = tmp_path / "repo"
    repo.mkdir()
    subprocess.run(["git", "-C", str(repo), "init", "-q", "-b", "main", "."], check=True)

    env_role = engine._merge_commit_env(repo, "ceo")
    assert (env_role["GIT_AUTHOR_NAME"], env_role["GIT_AUTHOR_EMAIL"]) == (
        "CEO",
        f"ceo@{engine.IDENTITY_DOMAIN}",
    )

    subprocess.run(
        ["git", "-C", str(repo), "config", "--global", "user.name", "Global User"], check=True
    )
    subprocess.run(
        ["git", "-C", str(repo), "config", "--global", "user.email", "global@example.com"],
        check=True,
    )
    env_global = engine._merge_commit_env(repo, "ceo")
    assert (env_global["GIT_AUTHOR_NAME"], env_global["GIT_AUTHOR_EMAIL"]) == (
        "CEO",
        f"ceo@{engine.IDENTITY_DOMAIN}",
    )

    subprocess.run(
        ["git", "-C", str(repo), "config", "--local", "user.name", "Local User"], check=True
    )
    subprocess.run(
        ["git", "-C", str(repo), "config", "--local", "user.email", "local@example.com"],
        check=True,
    )
    env_local = engine._merge_commit_env(repo, "ceo")
    assert (env_local["GIT_AUTHOR_NAME"], env_local["GIT_AUTHOR_EMAIL"]) == (
        "CEO",
        f"ceo@{engine.IDENTITY_DOMAIN}",
    )

    monkeypatch.setenv("TEAMWORK_COMMIT_IDENTITY", "ambient")
    env_ambient = engine._merge_commit_env(repo, "ceo")
    assert (env_ambient["GIT_AUTHOR_NAME"], env_ambient["GIT_AUTHOR_EMAIL"]) == (
        "Local User",
        "local@example.com",
    )


@pytest.mark.parametrize(
    ("task", "pr", "expected"),
    [
        ({"role": "tester"}, {"author": "Developer-4"}, "tester"),
        ({"claimed_by": "Tester-2"}, {"author": "Developer-4"}, "tester"),
        ({}, {"author": "Developer-4"}, "developer"),
        ({}, {"author": "developer"}, "developer"),
        ({}, {}, "reviewer"),
        ({"claimed_by": ""}, {"author": ""}, "reviewer"),
    ],
)
def test_the_producer_role_is_resolved_from_the_task_then_the_pr_author(
    task: dict, pr: dict, expected: str
) -> None:
    role, note = engine._producer_commit_identity(task, pr)
    assert role == expected
    assert bool(note) is (expected == "reviewer")


def test_a_merged_developer_task_records_the_developer_as_its_author() -> None:
    task = {"id": "T-0104", "role": "developer", "claimed_by": "Developer-4"}
    pr = {"id": "P-0200", "author": "Developer-4", "task": "T-0104"}
    producer, note = engine._producer_commit_identity(task, pr)
    message = engine.build_commit_message(
        producer,
        {
            "type": "chore",
            "area": "merge",
            "task": task["id"],
            "producers": pr["author"],
            "goal": "integrate P-0200 into main",
            "deliverable": "merge of the branch",
            "why": "review passed",
            "status": "merged into main",
            "result": "review by Reviewer-2 (passed)" + note,
        },
    )
    assert "\nRole: Developer\n" in message
    assert "\nProducers: Developer\n" in message
    assert "Reviewer" not in message.split("\n")[2]
    assert "Result: review by Reviewer-2 (passed)" in message
