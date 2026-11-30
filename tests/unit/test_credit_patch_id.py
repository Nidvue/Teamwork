"""Unit: creditable_tests survives a clean rebase via patch-id and refuses changed patches."""

from __future__ import annotations

import subprocess
from pathlib import Path

from teamwork import engine


def _git(repo: Path, *args: str) -> str:
    res = subprocess.run(
        ["git", "-C", str(repo), *args],
        capture_output=True,
        text=True,
        check=True,
    )
    return res.stdout.strip()


def _init_repo(repo: Path) -> None:
    _git(repo, "init", "-b", "main")
    _git(repo, "config", "user.name", "Tester")
    _git(repo, "config", "user.email", "tester@agents.nidvue.com")
    (repo / "app.py").write_text("VALUE = 1\n", encoding="utf-8")
    _git(repo, "add", "app.py")
    _git(repo, "commit", "-m", "chore: initial")


def _record_passing_test(root: Path, rev: str) -> None:
    engine.write_tests(
        engine.tests_path(root),
        [
            {
                "id": "TS-0001",
                "layer": "integration",
                "area": "review",
                "owner": "Tester",
                "by": "Tester",
                "status": "passing",
                "rev": rev,
                "command": "pytest -q",
                "evidence": f"pytest -q @{rev} -> 1 passed in 0.10s",
            }
        ],
    )


def test_creditable_tests_accepts_same_patch_after_rebase(tmp_path: Path) -> None:
    repo = tmp_path / "proj"
    repo.mkdir()
    _init_repo(repo)
    root = repo / ".pi" / "Teamwork" / "Teams" / "proj"
    root.mkdir(parents=True)

    _git(repo, "checkout", "-b", "developer/t-0001-feature")
    (repo / "feature.py").write_text("FEATURE = 42\n", encoding="utf-8")
    _git(repo, "add", "feature.py")
    _git(repo, "commit", "-m", "feat: add feature")
    tested_rev = _git(repo, "rev-parse", "--short", "HEAD")

    _git(repo, "checkout", "main")
    (repo / "other.py").write_text("OTHER = 1\n", encoding="utf-8")
    _git(repo, "add", "other.py")
    _git(repo, "commit", "-m", "chore: advance main")

    _git(repo, "checkout", "developer/t-0001-feature")
    _git(repo, "rebase", "main")
    rebased_rev = _git(repo, "rev-parse", "--short", "HEAD")
    assert rebased_rev != tested_rev

    _record_passing_test(root, tested_rev)
    task = {
        "id": "T-0001",
        "branch": "developer/t-0001-feature",
        "base": "main",
        "claimed_by": "Developer",
    }
    credits, stale, context_stale = engine.creditable_tests(root, "developer", task)
    assert len(credits) == 1
    assert credits[0]["id"] == "TS-0001"
    assert stale == 0
    assert context_stale == 0


def test_creditable_tests_refuses_different_patch_after_edit(tmp_path: Path) -> None:
    repo = tmp_path / "proj"
    repo.mkdir()
    _init_repo(repo)
    root = repo / ".pi" / "Teamwork" / "Teams" / "proj"
    root.mkdir(parents=True)

    _git(repo, "checkout", "-b", "developer/t-0002-feature")
    (repo / "feature.py").write_text("FEATURE = 1\n", encoding="utf-8")
    _git(repo, "add", "feature.py")
    _git(repo, "commit", "-m", "feat: add feature")
    tested_rev = _git(repo, "rev-parse", "--short", "HEAD")

    (repo / "feature.py").write_text("FEATURE = 2\n", encoding="utf-8")
    _git(repo, "add", "feature.py")
    _git(repo, "commit", "-m", "feat: mutate feature")

    _record_passing_test(root, tested_rev)
    task = {
        "id": "T-0002",
        "branch": "developer/t-0002-feature",
        "base": "main",
        "claimed_by": "Developer",
    }
    credits, stale, context_stale = engine.creditable_tests(root, "developer", task)
    assert credits == []
    assert stale == 1
    assert context_stale == 0
