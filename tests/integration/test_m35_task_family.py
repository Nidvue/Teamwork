from __future__ import annotations

import argparse
import os
import re
import subprocess
import sys
from pathlib import Path

import pytest

from teamwork import engine
from teamwork.commands.task import cmd_task_add as extracted_add
from teamwork.commands.task import cmd_task_list as extracted_list
from teamwork.commands.task import cmd_task_set as extracted_set
from teamwork.engine import cmd_task_add, cmd_task_list, cmd_task_set

REPO_ROOT = Path(__file__).resolve().parents[2]
CLI_SHIM = REPO_ROOT / "scripts" / "teamwork.py"

TASK_FLAGS = {
    "add": {
        "--basis",
        "--body",
        "--bug",
        "--claimed-by",
        "--deps",
        "--evidence",
        "--feature",
        "--files",
        "--key",
        "--mandate",
        "--no-review",
        "--priority",
        "--project",
        "--review-profile",
        "--shared",
        "--status",
        "--tags",
        "--team",
    },
    "list": {"--all", "--project", "--status", "--team"},
    "set": {
        "--area",
        "--authorize",
        "--branch",
        "--by",
        "--claimed-by",
        "--deps",
        "--evidence",
        "--files",
        "--force",
        "--priority",
        "--project",
        "--review-status",
        "--status",
        "--team",
        "--title",
    },
    "next": {"--capacity", "--peek", "--project", "--team"},
    "archive": {"--project", "--team", "--rearchive"},
    "check": {"--project", "--team"},
    "reclaim": {"--as", "--force", "--project", "--reason", "--team"},
    "rm": {"--by", "--force", "--project", "--team"},
}

TASK_POSITIONALS = {
    "add": ("agent", "title"),
    "list": ("agent",),
    "set": ("agent", "handle"),
    "next": ("agent",),
    "archive": ("agent",),
    "check": (),
    "reclaim": ("agent", "handle"),
    "rm": ("agent", "handle"),
}


def task_subparsers() -> dict[str, argparse.ArgumentParser]:
    parser = engine.build_parser()
    for action in parser._actions:
        if not isinstance(action, argparse._SubParsersAction):
            continue
        task = action.choices.get("task")
        if task is None:
            continue
        for nested in task._actions:
            if isinstance(nested, argparse._SubParsersAction):
                return nested.choices
    raise AssertionError("task subparsers not found")


def run_cli(project: Path, *argv: str) -> subprocess.CompletedProcess:
    env = os.environ.copy()
    env.pop("TEAMWORK_ROOT", None)
    env.pop("TEAMWORK_TEAM", None)
    env["TEAMWORK_SKILL_DIR"] = str(REPO_ROOT)
    env["TEAMWORK_STAR_ONCE"] = "0"
    env["TEAMWORK_UI"] = "off"
    env["PYTHONIOENCODING"] = "utf-8"
    env["PYTHONUTF8"] = "1"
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


def test_engine_reexports_the_task_command_family() -> None:
    assert cmd_task_add is extracted_add
    assert cmd_task_list is extracted_list
    assert cmd_task_set is extracted_set


def test_task_subcommands_keep_their_original_flags() -> None:
    subparsers = task_subparsers()
    assert set(subparsers) == set(TASK_FLAGS)
    for name, expected in TASK_FLAGS.items():
        sub = subparsers[name]
        actual = {
            option
            for action in sub._actions
            for option in action.option_strings
            if option not in ("-h", "--help")
        }
        assert actual == expected, name
        positions = tuple(
            action.dest
            for action in sub._actions
            if not action.option_strings and action.dest != "help"
        )
        assert positions == TASK_POSITIONALS[name], name


def test_task_next_peek_and_check_keep_their_cli_shape(tmp_path: Path) -> None:
    project = tmp_path / "PeekProject"
    project.mkdir()
    init = run_cli(project, "init", "--agents", "ceo,tester-1", "--no-git")
    assert init.returncode == 0, (init.stdout, init.stderr)
    add = run_cli(project, "task", "add", "ceo", "probe task")
    assert add.returncode == 0, (add.stdout, add.stderr)

    peek = run_cli(project, "task", "next", "--peek", "ceo")
    assert peek.returncode == 0, (peek.stdout, peek.stderr)
    line = next(line for line in peek.stdout.splitlines() if line.startswith("NEXT for ceo ("))
    assert re.match(r"^NEXT for ceo \([^)]*\): T-\d{4} \[P\d\] probe task$", line)
    assert "claimed by" not in peek.stdout

    check = run_cli(project, "task", "check")
    assert check.returncode == 0, (check.stdout, check.stderr)
    assert re.match(r"^# task graph: 0 problems in \d+ role queue\(s\)$", check.stdout.strip())


def test_earlier_criteria_remain_verified() -> None:
    criteria = REPO_ROOT / ".pi" / "Teamwork" / "Teams" / "Teamwork" / "Criteria.md"
    if not criteria.is_file():
        pytest.skip("no local team tree in CI")
    proc = run_cli(REPO_ROOT, "criteria", "list")
    assert proc.stdout.startswith("# Criteria"), (proc.stdout, proc.stderr)
    assert proc.stderr == ""
    count = sum(
        1
        for line in proc.stdout.splitlines()
        if "AC-P0-" in line or "AC-M33-" in line or "AC-M34-" in line
    )
    assert count == 17
