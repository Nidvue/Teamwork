from __future__ import annotations

import argparse
import os
import subprocess
import sys
from pathlib import Path

import pytest

from teamwork import engine
from teamwork.commands import memory as extracted
from teamwork.engine import (
    RECALL_LAYERS,
    cmd_forget,
    cmd_global,
    cmd_memory,
    cmd_recall,
    cmd_remember,
    cmd_touch,
)

REPO_ROOT = Path(__file__).resolve().parents[2]
CLI_SHIM = REPO_ROOT / "scripts" / "teamwork.py"

REMEMBER_FLAGS = {
    "--by",
    "--importance",
    "--key",
    "--layer",
    "--pin",
    "--project",
    "--rev",
    "--src",
    "--tags",
    "--team",
}
GLOBAL_FLAGS = {
    "--by",
    "--importance",
    "--key",
    "--pin",
    "--project",
    "--rev",
    "--src",
    "--tags",
    "--team",
}
RECALL_FLAGS = {"--agent", "--all", "--global", "--layer", "--project", "--team", "--transcripts"}
TOUCH_FLAGS = {"--by", "--layer", "--project", "--team"}
FORGET_FLAGS = {"--by", "--layer", "--project", "--team"}
MEMORY_FLAGS = {"--project", "--team"}
MEMORY_SUBCOMMANDS = {
    "claim",
    "contest",
    "dream",
    "extend",
    "pack",
    "release",
    "renew",
    "revoke",
    "search",
    "status",
    "verify",
}
COMMON_FLAGS = ("--project", "--team")


def subparser(name: str) -> argparse.ArgumentParser:
    parser = engine.build_parser()
    for action in parser._actions:
        if not isinstance(action, argparse._SubParsersAction):
            continue
        chosen = action.choices.get(name)
        if chosen is not None:
            return chosen
    raise AssertionError(f"{name} subparser not found")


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


def fresh_project(tmp_path: Path, name: str) -> Path:
    project = tmp_path / name
    project.mkdir()
    init = run_cli(project, "init", "--agents", "ceo,tester-1", "--no-git")
    assert init.returncode == 0, (init.stdout, init.stderr)
    return project


def test_engine_reexports_the_memory_command_family() -> None:
    assert cmd_remember is extracted.cmd_remember
    assert cmd_global is extracted.cmd_global
    assert cmd_recall is extracted.cmd_recall
    assert cmd_touch is extracted.cmd_touch
    assert cmd_forget is extracted.cmd_forget
    assert cmd_memory is extracted.cmd_memory
    assert RECALL_LAYERS is extracted.RECALL_LAYERS


def test_memory_subcommands_keep_their_original_flags() -> None:
    expected = {
        "remember": REMEMBER_FLAGS,
        "global": GLOBAL_FLAGS,
        "recall": RECALL_FLAGS,
        "touch": TOUCH_FLAGS,
        "forget": FORGET_FLAGS,
    }
    for name, flags in expected.items():
        assert flags_of(subparser(name)) == flags
    assert positions_of(subparser("remember")) == ("agent", "text")
    assert positions_of(subparser("global")) == ("text",)
    assert positions_of(subparser("recall")) == ("query",)
    assert positions_of(subparser("touch")) == ("agent", "handle")
    assert positions_of(subparser("forget")) == ("agent", "handle")

    memory = subparser("memory")
    assert flags_of(memory) == MEMORY_FLAGS
    nested = [a for a in memory._actions if isinstance(a, argparse._SubParsersAction)]
    assert len(nested) == 1
    assert set(nested[0].choices) == MEMORY_SUBCOMMANDS
    for sub in nested[0].choices.values():
        assert set(COMMON_FLAGS) <= flags_of(sub)
        assert nested[0].dest == "memory_cmd"


def test_memory_family_cli_is_unchanged(tmp_path: Path) -> None:
    project = fresh_project(tmp_path, "MemoryFamily")
    remembered = run_cli(
        project, "remember", "tester-1", "m38 note", "--key", "m38key", "--layer", "short"
    )
    assert remembered.returncode == 0, (remembered.stdout, remembered.stderr)
    assert "teamwork: remembered" in remembered.stdout
    assert "ShortTermMemory.md" in remembered.stdout
    assert "Traceback" not in remembered.stderr

    recalled = run_cli(project, "recall", "m38", "--agent", "tester-1")
    assert recalled.returncode == 0, (recalled.stdout, recalled.stderr)
    assert "## tester / ShortTermMemory.md" in recalled.stdout
    assert "- [m38key]" in recalled.stdout
    assert "importance=" in recalled.stdout
    assert "Traceback" not in recalled.stderr

    status = run_cli(project, "memory", "status")
    assert status.returncode == 0, (status.stdout, status.stderr)
    assert "# who may revise each role's shared memory now" in status.stdout
    assert "- tester" in status.stdout
    assert "Traceback" not in status.stderr

    forgot = run_cli(project, "forget", "tester-1", "m38key", "--layer", "short")
    assert forgot.returncode == 0, (forgot.stdout, forgot.stderr)
    assert "teamwork: forgot m38key" in forgot.stdout
    assert "Traceback" not in forgot.stderr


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
    )
    assert count == 29
