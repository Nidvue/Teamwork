"""T-0087: one canonical commit shape, enforced over the task's own range.

The pure rule is called directly for the message shapes; the preflight check is
exercised over real repositories so the base boundary and the merge parent count
are measured, not assumed.
"""

from __future__ import annotations

import subprocess
from pathlib import Path

from tests.gitenv import child_env

from teamwork import engine

GOOD = {
    "type": "feat",
    "area": "gates",
    "goal": "enforce the shape",
    "deliverable": "a commit style check",
    "why": "history must read the same way",
    "status": "implemented",
    "result": "pytest -q -> passed",
}


def _full(meta: dict) -> str:
    return engine.build_commit_message("developer", meta)


def _good_subject(meta: dict | None = None) -> str:
    return _full(meta or GOOD).splitlines()[0]


def _good_body(meta: dict | None = None) -> str:
    return _full(meta or GOOD).partition("\n")[2]


def _git(repo: Path, *argv: str) -> str:
    return subprocess.run(
        ["git", "-C", str(repo), *argv],
        check=True,
        capture_output=True,
        text=True,
        env=child_env(),
    ).stdout.strip()


def _init(repo: Path) -> None:
    repo.mkdir()
    _git(repo, "init", "-q", "-b", "main")
    _git(repo, "config", "user.email", "developer@agents.nidvue.com")
    _git(repo, "config", "user.name", "Developer")


def _commit(repo: Path, message: str, name: str = "f.txt") -> str:
    (repo / name).write_text("one\n", encoding="utf-8")
    _git(repo, "add", name)
    _git(repo, "commit", "-q", "-m", message)
    return _git(repo, "rev-parse", "HEAD")


def test_a_good_commit_has_no_problem() -> None:
    assert engine.commit_style_problem(_good_subject(), _good_body(), 0) == ""


def test_a_bad_subject_names_the_expected_shape() -> None:
    problem = engine.commit_style_problem("just a summary", _good_body(), 0)
    assert "subject must be '<type>(<area>): <summary>'" in problem


def test_an_over_long_subject_is_refused() -> None:
    subject = "feat(gates): " + "a" * 70
    problem = engine.commit_style_problem(subject, _good_body(), 0)
    assert "cap is 72" in problem


def test_a_missing_field_is_named() -> None:
    body = "\n".join(line for line in _good_body().splitlines() if not line.startswith("Goal:"))
    problem = engine.commit_style_problem(_good_subject(), body, 0)
    assert "missing field 'Goal:'" in problem


def test_an_empty_field_is_named() -> None:
    body = _good_body().replace("Why: history must read the same way", "Why:")
    problem = engine.commit_style_problem(_good_subject(), body, 0)
    assert "empty field 'Why:'" in problem


def test_a_merge_without_chore_merge_is_refused() -> None:
    problem = engine.commit_style_problem("merge: land side", _good_body(), 2)
    assert "chore(merge)" in problem


def test_a_merge_with_chore_merge_and_fields_is_accepted() -> None:
    meta = dict(GOOD, type="chore", area="merge", deliverable="land the side lane")
    subject = _good_subject(meta)
    assert subject.startswith("chore(merge): ")
    assert engine.commit_style_problem(subject, _good_body(meta), 2) == ""


def test_preflight_names_a_bad_commit_and_its_fix(tmp_path: Path) -> None:
    repo = tmp_path / "Repo"
    _init(repo)
    _commit(repo, _full(GOOD))
    _git(repo, "checkout", "-q", "-b", "bad")
    sha = _commit(repo, "a summary with no shape", "bad.txt")

    check = engine._preflight_commitstyle(repo, "main", "bad")

    assert check.status == engine.PREFLIGHT_FAIL
    assert sha[:12] in check.detail
    assert "subject must be" in check.detail
    assert "COMMIT MESSAGE STYLE" in check.fix


def test_preflight_passes_a_good_commit(tmp_path: Path) -> None:
    repo = tmp_path / "Repo"
    _init(repo)
    _commit(repo, _full(GOOD))
    _git(repo, "checkout", "-q", "-b", "good")
    _commit(repo, _full(GOOD), "good.txt")

    check = engine._preflight_commitstyle(repo, "main", "good")

    assert check.status == engine.PREFLIGHT_OK


def test_preflight_reads_a_merge_without_chore_merge(tmp_path: Path) -> None:
    repo = tmp_path / "Repo"
    _init(repo)
    _commit(repo, _full(GOOD))
    _git(repo, "checkout", "-q", "-b", "good")
    _commit(repo, _full(GOOD), "good.txt")
    _git(repo, "checkout", "-q", "-b", "side")
    _commit(repo, _full(GOOD), "side.txt")
    _git(repo, "checkout", "-q", "good")
    _git(repo, "merge", "--no-ff", "-q", "-m", "merge: land side", "side")

    check = engine._preflight_commitstyle(repo, "main", "good")

    assert check.status == engine.PREFLIGHT_FAIL
    assert "chore(merge)" in check.detail


def test_preflight_accepts_a_merge_with_chore_merge(tmp_path: Path) -> None:
    repo = tmp_path / "Repo"
    _init(repo)
    _commit(repo, _full(GOOD))
    _git(repo, "checkout", "-q", "-b", "good")
    _commit(repo, _full(GOOD), "good.txt")
    _git(repo, "checkout", "-q", "-b", "side")
    _commit(repo, _full(GOOD), "side.txt")
    _git(repo, "checkout", "-q", "good")
    merge = _full(dict(GOOD, type="chore", area="merge", deliverable="land the side lane"))
    _git(repo, "merge", "--no-ff", "-q", "-m", merge, "side")

    check = engine._preflight_commitstyle(repo, "main", "good")

    assert check.status == engine.PREFLIGHT_OK


def test_a_bad_commit_before_the_base_is_out_of_range(tmp_path: Path) -> None:
    repo = tmp_path / "Repo"
    _init(repo)
    base = _commit(repo, "a legacy summary with no shape")
    _git(repo, "checkout", "-q", "-b", "good")
    _commit(repo, _full(GOOD), "good.txt")

    check = engine._preflight_commitstyle(repo, base, "good")

    assert check.status == engine.PREFLIGHT_OK
    assert base[:12] not in check.detail
