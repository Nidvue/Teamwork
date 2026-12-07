"""The prose gate: strong tells fail, code and records pass, and facts survive a rewrite."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "check_prose.py"

STRONG = (
    ("As an AI, I cannot browse.", "chatbot-residue"),
    ("I hope this helps you.", "chatbot-residue"),
    ("Let me know if you need more.", "chatbot-residue"),
    ("In today's market, speed wins.", "staged-opener"),
    ("When it comes to tests, run them.", "staged-opener"),
    ("It is important to note that the gate fails.", "staged-opener"),
    ("Here is what the gate checks.", "staged-opener"),
    ("Here is this result.", "staged-opener"),
    ("Let's dive into the code.", "staged-opener"),
    ("We delve into the code.", "ai-word"),
    ("The tapestry of tests.", "ai-word"),
    ("A pivotal change.", "ai-word"),
    ("A robust check.", "ai-word"),
    ("A seamless flow.", "ai-word"),
    ("We leverage the gate.", "ai-word"),
    ("The landscape is wide.", "ai-word"),
    ("The gate is not just fast but correct.", "not-x-but-y"),
    ("It is not a script. It is a gate.", "not-x-but-y"),
    ("The reality is: the gate fails.", "conclusion-colon"),
    ("This stands as a testament to the work.", "inflated-significance"),
    ("The gate saves time, highlighting the value of tests.", "shallow-ing"),
    (
        "The gate reports each check, showcasing how the parser works.",
        "shallow-ing",
    ),
    ("This release is a game-changer.", "sales-language"),
    ("Experts say the gate works.", "borrowed-authority"),
    ("As of my knowledge, the gate is new.", "knowledge-cutoff"),
    ("Great question! The gate checks prose.", "chatbot-residue"),
    ("The showcase includes every check.", "ai-word"),
)

CLEAN = (
    ("The release adds one command and keeps the existing flags.", "inflated-significance"),
    ("The parser reads the file and returns a list of records.", "shallow-ing"),
    ("The list is sorted, reflecting the input order.", "shallow-ing"),
    ("The cache expires, contributing to stale reads.", "shallow-ing"),
    ("The set is closed, encompassing all points.", "shallow-ing"),
    ("The command prints the version and exits.", "sales-language"),
    ("The suite runs 45 checks in 12 seconds.", "borrowed-authority"),
    ("The guide documents the flags for version 3.", "knowledge-cutoff"),
    ("The report lists each failed check and its owner.", "chatbot-residue"),
    ("The build writes a log to the project directory.", "ai-word"),
    ("The reality is that the gate fails.", "conclusion-colon"),
)


def git(repo: Path, *args: str) -> None:
    subprocess.run(["git", "-C", str(repo), *args], check=True, capture_output=True, text=True)


def run(*args: str, cwd: Path | None = None) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, str(SCRIPT), *args], cwd=cwd, capture_output=True, text=True
    )


def changed_repo(tmp_path: Path, text: str) -> Path:
    repo = tmp_path / "repo"
    repo.mkdir(parents=True)
    git(repo, "init", "-q", "-b", "main")
    git(repo, "config", "user.name", "Developer")
    git(repo, "config", "user.email", "developer@agents.nidvue.com")
    git(repo, "config", "commit.gpgsign", "false")
    page = repo / "page.md"
    page.write_text("# page\n", encoding="utf-8")
    git(repo, "add", "page.md")
    git(repo, "commit", "-q", "-m", "base")
    page.write_text(f"# page\n\n{text}\n", encoding="utf-8")
    git(repo, "add", "page.md")
    git(repo, "commit", "-q", "-m", "change")
    return repo


@pytest.mark.parametrize(("text", "tell"), STRONG)
def test_a_strong_tell_fails(tmp_path: Path, text: str, tell: str) -> None:
    repo = changed_repo(tmp_path, text)
    done = run("--diff", "HEAD~1", cwd=repo)
    assert done.returncode == 1, done.stderr
    assert tell in done.stdout


@pytest.mark.parametrize(("text", "family"), CLEAN)
def test_a_clean_sentence_for_each_new_family_passes(
    tmp_path: Path, text: str, family: str
) -> None:
    repo = changed_repo(tmp_path, text)
    done = run("--diff", "HEAD~1", cwd=repo)
    assert done.returncode == 0, done.stdout
    assert family not in done.stdout


def test_code_tables_headings_and_urls_are_not_prose(tmp_path: Path) -> None:
    text = (
        "## Delve\n\n"
        "```python\nx = 'delve'\n```\n\n"
        "Run `delve` here.\n\n"
        "| column | delve |\n|---|---|\n\n"
        "See https://example.com/delve and https://example.com/robust."
    )
    repo = changed_repo(tmp_path, text)
    done = run("--diff", "HEAD~1", cwd=repo)
    assert done.returncode == 0, done.stdout


def test_an_inline_code_span_wrapped_across_lines_is_exempt(tmp_path: Path) -> None:
    text = "The note says no `underscores the\nimportance` here."
    repo = changed_repo(tmp_path, text)
    done = run("--diff", "HEAD~1", cwd=repo)
    assert done.returncode == 0, done.stdout


def test_a_tell_after_a_wrapped_inline_code_span_still_fails(tmp_path: Path) -> None:
    text = "The note says no `underscores the\nimportance` here.\nThis release is a game-changer."
    repo = changed_repo(tmp_path, text)
    done = run("--diff", "HEAD~1", cwd=repo)
    assert done.returncode == 1, done.stdout
    assert "sales-language" in done.stdout
    assert "inflated-significance" not in done.stdout


def test_a_clean_paragraph_passes(tmp_path: Path) -> None:
    repo = changed_repo(tmp_path, "The build ran in 12 seconds and all 45 tests passed.")
    done = run("--diff", "HEAD~1", cwd=repo)
    assert done.returncode == 0, done.stdout


def test_a_lone_weak_tell_passes(tmp_path: Path) -> None:
    repo = changed_repo(tmp_path, "Moreover, the build ran in 12 seconds.")
    done = run("--diff", "HEAD~1", cwd=repo)
    assert done.returncode == 0, done.stdout


def test_two_weak_tells_in_one_paragraph_fail(tmp_path: Path) -> None:
    text = "Moreover, the build ran in 12 seconds. Furthermore, all tests passed."
    repo = changed_repo(tmp_path, text)
    done = run("--diff", "HEAD~1", cwd=repo)
    assert done.returncode == 1, done.stderr
    assert "weak-tell-corroboration" in done.stdout


def test_a_punchy_sentence_needs_corroboration(tmp_path: Path) -> None:
    text = (
        "The build ran quickly and the tests were green. The team shipped the change and "
        "closed the task. The gate passed after a long and careful review. It all works."
    )
    lone = changed_repo(tmp_path / "one", text)
    assert run("--diff", "HEAD~1", cwd=lone).returncode == 0
    paired = changed_repo(tmp_path / "two", f"Moreover, {text}")
    assert run("--diff", "HEAD~1", cwd=paired).returncode == 1


def test_preservation_catches_a_dropped_number(tmp_path: Path) -> None:
    before = tmp_path / "before.md"
    after = tmp_path / "after.md"
    before.write_text("The gate covers 122 files.\n", encoding="utf-8")
    after.write_text("The gate covers files.\n", encoding="utf-8")
    done = run("--before", str(before), "--after", str(after))
    assert done.returncode == 1, done.stderr
    assert "missing number: 122" in done.stdout


def test_preservation_catches_a_changed_identifier(tmp_path: Path) -> None:
    before = tmp_path / "before.md"
    after = tmp_path / "after.md"
    before.write_text("Run `make prose` now.\n", encoding="utf-8")
    after.write_text("Run `make lint` now.\n", encoding="utf-8")
    done = run("--before", str(before), "--after", str(after))
    assert done.returncode == 1, done.stderr
    assert "missing identifier: `make prose`" in done.stdout


def test_preservation_accepts_a_rewrite_that_keeps_every_token(tmp_path: Path) -> None:
    before = tmp_path / "before.md"
    after = tmp_path / "after.md"
    before.write_text(
        'The gate covers 122 files.\n\nRun `make prose` at https://example.com/gate and read "the rule".\n',
        encoding="utf-8",
    )
    after.write_text(
        '"the rule" is at https://example.com/gate, and `make prose` covers 122 files.\n',
        encoding="utf-8",
    )
    done = run("--before", str(before), "--after", str(after))
    assert done.returncode == 0, done.stdout
