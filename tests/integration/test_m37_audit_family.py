from __future__ import annotations

import argparse
import os
import re
import subprocess
import sys
from pathlib import Path

import pytest

from teamwork import engine
from teamwork.commands.audit import cmd_audit as extracted_audit
from teamwork.engine import cmd_audit

REPO_ROOT = Path(__file__).resolve().parents[2]
CLI_SHIM = REPO_ROOT / "scripts" / "teamwork.py"

AUDIT_FLAGS = {"--no-gates", "--project", "--stale-days", "--team"}
GATES_SECTION = "## completion gates"


def audit_subparser() -> argparse.ArgumentParser:
    parser = engine.build_parser()
    for action in parser._actions:
        if not isinstance(action, argparse._SubParsersAction):
            continue
        audit = action.choices.get("audit")
        if audit is not None:
            return audit
    raise AssertionError("audit subparser not found")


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


def structural_markers(text: str) -> tuple[str, ...]:
    markers = []
    for line in text.splitlines():
        if not (line.startswith("# ") or line.startswith("## ")):
            continue
        if line.startswith(GATES_SECTION):
            continue
        line = re.sub(r"\([^)]*\)", "(PATH)", line)
        markers.append(re.sub(r"\d+", "#", line))
    return tuple(markers)


def test_engine_reexports_the_audit_command() -> None:
    assert cmd_audit is extracted_audit


def test_audit_subparser_keeps_its_original_flags() -> None:
    audit = audit_subparser()
    actual = {
        option
        for action in audit._actions
        for option in action.option_strings
        if option not in ("-h", "--help")
    }
    assert actual == AUDIT_FLAGS
    positions = tuple(
        action.dest
        for action in audit._actions
        if not action.option_strings and action.dest != "help"
    )
    assert positions == ()


def test_audit_command_family_cli_is_unchanged(tmp_path: Path) -> None:
    nogates = run_cli(fresh_project(tmp_path, "NoGates"), "audit", "--no-gates")
    plain = run_cli(fresh_project(tmp_path, "Plain"), "audit")
    assert nogates.returncode == plain.returncode
    assert "Traceback" not in nogates.stderr
    assert "Traceback" not in plain.stderr
    assert structural_markers(nogates.stdout)
    assert structural_markers(nogates.stdout) == structural_markers(plain.stdout)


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
        if "AC-P0-" in line
        or "AC-M33-" in line
        or "AC-M34-" in line
        or "AC-M35-" in line
        or "AC-M36-" in line
    )
    assert count == 25
