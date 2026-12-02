from __future__ import annotations

import argparse
import subprocess
import sys
from pathlib import Path

import pytest
from tests.gitenv import child_env

from teamwork import engine, records
from teamwork.commands.merge import _pr_merge as extracted_merge
from teamwork.commands.merge import _pr_open as extracted_open
from teamwork.commands.merge import cmd_pr as extracted_pr
from teamwork.engine import _pr_merge, _pr_open, cmd_pr

REPO_ROOT = Path(__file__).resolve().parents[2]
CLI_SHIM = REPO_ROOT / "scripts" / "teamwork.py"

PR_FLAGS = {"--project", "--team"}
OPEN_FLAGS = {
    "--agent",
    "--base",
    "--project",
    "--push",
    "--summary",
    "--task",
    "--team",
    "--title",
}
LIST_FLAGS = {"--open", "--project", "--team"}
SET_FLAGS = {"--by", "--force", "--merge-commit", "--pr", "--project", "--status", "--team"}
MERGE_FLAGS = {
    "--base",
    "--by",
    "--delete-branch",
    "--force",
    "--keep-branch",
    "--pr",
    "--project",
    "--squash",
    "--team",
}
PR_SUBCOMMANDS = {"list", "merge", "open", "set"}
COMMON_FLAGS = ("--project", "--team")
NO_PRS = "# no PRs"
MERGER_REFUSAL = "only the Reviewer may merge"


def pr_subparser() -> argparse.ArgumentParser:
    parser = engine.build_parser()
    for action in parser._actions:
        if not isinstance(action, argparse._SubParsersAction):
            continue
        pr = action.choices.get("pr")
        if pr is not None:
            return pr
    raise AssertionError("pr subparser not found")


def flags_of(parser: argparse.ArgumentParser) -> set[str]:
    return {
        option
        for action in parser._actions
        for option in action.option_strings
        if option not in ("-h", "--help")
    }


def positions_of(parser: argparse.ArgumentParser) -> tuple[str, ...]:
    return tuple(
        action.dest
        for action in parser._actions
        if not action.option_strings and action.dest != "help"
    )


def run_cli(project: Path, *argv: str) -> subprocess.CompletedProcess[str]:
    env = child_env(
        PYTHONPATH=str(REPO_ROOT / "src"),
        TEAMWORK_SKILL_DIR=str(REPO_ROOT),
        TEAMWORK_STAR_ONCE="0",
        TEAMWORK_UI="off",
        PYTHONIOENCODING="utf-8",
        PYTHONUTF8="1",
    )
    env.pop("TEAMWORK_ROOT", None)
    env.pop("TEAMWORK_TEAM", None)
    return subprocess.run(
        [sys.executable, str(CLI_SHIM), *argv],
        cwd=str(project),
        env=env,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        shell=False,
        check=False,
        timeout=120,
    )


def fresh_project(tmp_path: Path, name: str) -> Path:
    project = tmp_path / name
    project.mkdir()
    init = run_cli(project, "init", "--agents", "ceo,developer-1,reviewer-1", "--no-git")
    assert init.returncode == 0, (init.stdout, init.stderr)
    return project


def seed_approved_pr(project: Path) -> None:
    root = project / engine.TEAM_ROOT_DIR / engine.TEAMS_SUBDIR / engine.team_slug(project)
    pr = records.new_pr(
        "a deliverable",
        id="P-0001",
        task="T-0001",
        role="developer",
        author="Developer-1",
        branch="developer-1/t-0001",
        base="main",
        reviewer="Reviewer-1",
        status="approved",
    )
    records.write_reviews(engine.reviews_path(root), [pr])


def test_engine_reexports_the_pr_merge_command_family() -> None:
    assert cmd_pr is extracted_pr
    assert _pr_merge is extracted_merge
    assert _pr_open is extracted_open


def test_pr_subcommands_keep_their_original_flags() -> None:
    pr = pr_subparser()
    assert flags_of(pr) == PR_FLAGS
    assert positions_of(pr) == ("pr_cmd",)
    nested = [a for a in pr._actions if isinstance(a, argparse._SubParsersAction)]
    assert len(nested) == 1
    assert nested[0].dest == "pr_cmd"
    assert set(nested[0].choices) == PR_SUBCOMMANDS
    expected: dict[str, set[str]] = {
        "open": OPEN_FLAGS,
        "list": LIST_FLAGS,
        "set": SET_FLAGS,
        "merge": MERGE_FLAGS,
    }
    for name, flags in expected.items():
        sub = nested[0].choices[name]
        assert flags_of(sub) == flags
        assert positions_of(sub) == ()
        assert set(COMMON_FLAGS) <= flags


def test_pr_family_cli_is_unchanged(tmp_path: Path) -> None:
    project = fresh_project(tmp_path, "PrFamily")
    listing = run_cli(project, "pr", "list")
    assert listing.returncode == 0, (listing.stdout, listing.stderr)
    assert listing.stdout.strip() == NO_PRS
    assert listing.stderr == ""
    assert "Traceback" not in listing.stderr

    opened = run_cli(project, "pr", "open", "--help")
    assert opened.returncode == 0, (opened.stdout, opened.stderr)
    assert opened.stdout.startswith("usage: teamwork.py pr open")
    assert "--agent AGENT" in opened.stdout
    assert "--task TASK" in opened.stdout
    assert "--push" in opened.stdout
    assert "Traceback" not in opened.stderr

    seed_approved_pr(project)
    merged = run_cli(project, "pr", "merge", "--pr", "P-0001", "--by", "ceo")
    assert merged.returncode != 0
    assert MERGER_REFUSAL in merged.stderr
    assert "Traceback" not in merged.stderr


def test_earlier_criteria_remain_verified(repo_root: Path) -> None:
    criteria = repo_root / ".pi" / "Teamwork" / "Teams" / "Teamwork" / "Criteria.md"
    if not criteria.is_file():
        pytest.skip("no local team tree in CI")
    proc = run_cli(repo_root, "criteria", "list")
    assert proc.stdout.startswith("# Criteria"), (proc.stdout, proc.stderr)
    assert proc.stderr == ""
    count = sum(
        1
        for line in proc.stdout.splitlines()
        if "AC-P0-" in line
        or "AC-M33-" in line
        or "AC-M34-" in line
        or "AC-M35-" in line
        or "AC-M36-" in line
        or "AC-M37-" in line
        or "AC-M38-" in line
    )
    assert count == 33
