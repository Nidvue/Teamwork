from __future__ import annotations

import argparse
import re
import subprocess
import sys
from pathlib import Path

import pytest
from tests.gitenv import child_env

from teamwork import engine
from teamwork.commands import skill as extracted
from teamwork.engine import cmd_skill

REPO_ROOT = Path(__file__).resolve().parents[2]
CLI_SHIM = REPO_ROOT / "scripts" / "teamwork.py"

COMMON_FLAGS = ("--project", "--team")
SKILL_FLAGS = {"--project", "--team"}
CREATE_FLAGS = {
    "--allow-main",
    "--body",
    "--body-file",
    "--by",
    "--for",
    "--force",
    "--from-lesson",
    "--kind",
    "--name",
    "--project",
    "--role",
    "--team",
}
SHARE_FLAGS = {"--by", "--project", "--team", "--to"}
CANDIDATES_FLAGS = {"--min-tasks", "--project", "--team"}
RM_FLAGS = {"--by", "--project", "--team"}
LIST_FLAGS = {"--project", "--team"}
SKILL_SUBCOMMANDS = {"candidates", "create", "list", "rm", "share"}
NO_SKILLS = "- none yet. Create one when a flow is repetitive"
NO_CANDIDATES = "- none yet: repetition shows up after a few tasks"
CRITERION_RE = re.compile(r"AC-[A-Za-z0-9]+-\d+")
EARLIER_PREFIXES = (
    "AC-P0-",
    "AC-M33-",
    "AC-M34-",
    "AC-M35-",
    "AC-M36-",
    "AC-M37-",
    "AC-M38-",
    "AC-M39-",
    "AC-M40-",
)


def skill_subparser() -> argparse.ArgumentParser:
    parser = engine.build_parser()
    for action in parser._actions:
        if not isinstance(action, argparse._SubParsersAction):
            continue
        chosen = action.choices.get("skill")
        if chosen is not None:
            return chosen
    raise AssertionError("skill subparser not found")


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


def earlier_ids(text: str) -> set[str]:
    found = set()
    for line in text.splitlines():
        match = CRITERION_RE.search(line)
        if match and match.group(0).startswith(EARLIER_PREFIXES):
            found.add(match.group(0))
    return found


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


def test_engine_reexports_the_skill_command_family() -> None:
    assert cmd_skill is extracted.cmd_skill


def test_skill_subcommands_keep_their_original_flags() -> None:
    skill = skill_subparser()
    assert flags_of(skill) == SKILL_FLAGS
    assert positions_of(skill) == ("skill_cmd",)
    nested = [a for a in skill._actions if isinstance(a, argparse._SubParsersAction)]
    assert len(nested) == 1
    assert nested[0].dest == "skill_cmd"
    assert set(nested[0].choices) == SKILL_SUBCOMMANDS
    expected: dict[str, set[str]] = {
        "create": CREATE_FLAGS,
        "share": SHARE_FLAGS,
        "candidates": CANDIDATES_FLAGS,
        "rm": RM_FLAGS,
        "list": LIST_FLAGS,
    }
    for name, flags in expected.items():
        sub = nested[0].choices[name]
        assert flags_of(sub) == flags
        assert set(COMMON_FLAGS) <= flags
    for name in ("create", "candidates", "list"):
        assert positions_of(nested[0].choices[name]) == ()
    for name in ("share", "rm"):
        assert positions_of(nested[0].choices[name]) == ("name",)


def test_skill_family_cli_is_unchanged(tmp_path: Path) -> None:
    project = fresh_project(tmp_path, "SkillFamily")
    listing = run_cli(project, "skill", "list")
    assert listing.returncode == 0, (listing.stdout, listing.stderr)
    assert listing.stdout.startswith("# Team skills ("), listing.stdout
    assert NO_SKILLS in listing.stdout
    assert listing.stderr == ""
    assert "Traceback" not in listing.stderr

    candidates = run_cli(project, "skill", "candidates")
    assert candidates.returncode == 0, (candidates.stdout, candidates.stderr)
    assert candidates.stdout.startswith("# Skill candidates ("), candidates.stdout
    assert NO_CANDIDATES in candidates.stdout
    assert candidates.stderr == ""
    assert "Traceback" not in candidates.stderr

    help_run = run_cli(project, "skill", "--help")
    assert help_run.returncode == 0, (help_run.stdout, help_run.stderr)
    assert help_run.stdout.startswith("usage: teamwork.py skill"), help_run.stdout
    assert "{create,share,candidates,rm,list}" in help_run.stdout
    assert "--project PROJECT" in help_run.stdout
    assert "--team TEAM" in help_run.stdout
    assert "Traceback" not in help_run.stderr


def test_earlier_criteria_remain_verified(repo_root: Path) -> None:
    criteria = repo_root / ".pi" / "Teamwork" / "Teams" / "Teamwork" / "Criteria.md"
    if not criteria.is_file():
        pytest.skip("no local team tree in CI")
    proc = run_cli(repo_root, "criteria", "list")
    assert proc.stdout.startswith("# Criteria"), (proc.stdout, proc.stderr)
    assert proc.stderr == ""
    expected = earlier_ids(criteria.read_text(encoding="utf-8"))
    assert expected, "no earlier criteria found in the current criteria list"
    listed = earlier_ids(proc.stdout)
    assert expected <= listed, expected - listed
    count = sum(
        1
        for line in proc.stdout.splitlines()
        if (match := CRITERION_RE.search(line)) and match.group(0) in expected
    )
    assert count == len(expected)
