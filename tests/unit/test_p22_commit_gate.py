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


def subject(meta: dict) -> str:
    return engine.build_commit_message("developer", meta).splitlines()[0]


def test_the_assembled_subject_never_exceeds_72_characters() -> None:
    """The cap is on the line, not on the summary: the prefix counts too."""
    area = "a" * 80
    deliverable = "d" * 120
    for typ in sorted(engine.COMMIT_TYPES):
        line = subject(
            {"type": typ, "area": area, "goal": "g", "deliverable": deliverable, "why": "w"}
        )
        assert len(line) <= 72, (typ, len(line), line)


def test_a_short_meta_keeps_its_subject_byte_identical() -> None:
    line = subject(
        {
            "type": "fix",
            "area": "gates",
            "goal": "a goal",
            "deliverable": "a short summary",
            "why": "because",
        }
    )
    assert line == "fix(gates): a short summary"


def test_an_over_long_area_never_leaves_a_bare_prefix() -> None:
    """Truncating the whole line cuts into the area, so no empty summary line."""
    area = "a" * 90
    line = subject({"type": "chore", "area": area, "goal": "g", "deliverable": "d", "why": "w"})
    assert len(line) <= 72
    assert not line.endswith(": ")
    assert line.startswith("chore(")
