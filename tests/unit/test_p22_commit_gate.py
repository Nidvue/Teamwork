"""Unit: P-0022 commit gate for a dirty primary checkout."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

from teamwork import engine


def _result(text: str) -> SimpleNamespace:
    return SimpleNamespace(stdout=text, returncode=0, stderr="")


def test_helper_returns_paths_from_the_primary_checkout(monkeypatch, tmp_path: Path) -> None:
    primary = tmp_path / "main"
    worktree = tmp_path / "worktree"
    primary.mkdir()
    worktree.mkdir()
    monkeypatch.setattr(engine, "project_of", lambda root: primary)
    monkeypatch.setattr(
        engine, "run_git", lambda repo, *args: _result(" M docs/Team/Plan.md\n?? scratch.txt\n")
    )
    assert engine._primary_checkout_dirty(tmp_path, worktree) == [
        "docs/Team/Plan.md",
        "scratch.txt",
    ]


def test_generated_primary_paths_are_allowed(monkeypatch, tmp_path: Path) -> None:
    worktree = tmp_path / "worktree"
    worktree.mkdir()
    monkeypatch.setattr(engine, "project_of", lambda root: tmp_path / "main")
    monkeypatch.setattr(
        engine, "run_git", lambda repo, *args: _result(" M docs/Team/Board.md\n M widget.py\n")
    )
    assert engine._primary_checkout_dirty(tmp_path, worktree) == ["widget.py"]


def test_helper_is_quiet_on_the_primary_checkout(monkeypatch, tmp_path: Path) -> None:
    monkeypatch.setattr(engine, "project_of", lambda root: tmp_path)
    monkeypatch.setattr(
        engine, "run_git", lambda repo, *args: (_ for _ in ()).throw(AssertionError("no git call"))
    )
    assert engine._primary_checkout_dirty(tmp_path, tmp_path) == []


def test_helper_ignores_blank_status_lines(monkeypatch, tmp_path: Path) -> None:
    worktree = tmp_path / "wt"
    worktree.mkdir()
    monkeypatch.setattr(engine, "project_of", lambda root: tmp_path / "main")
    monkeypatch.setattr(engine, "run_git", lambda repo, *args: _result("\n M one.py\n\n"))
    assert engine._primary_checkout_dirty(tmp_path, worktree) == ["one.py"]
