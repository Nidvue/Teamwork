from __future__ import annotations

import argparse
import os
import subprocess
import sys
from pathlib import Path

import pytest

from teamwork import engine
from teamwork.commands.review import _review_queue as extracted_queue
from teamwork.commands.review import cmd_review as extracted_review
from teamwork.engine import _review_queue, cmd_review

REPO_ROOT = Path(__file__).resolve().parents[2]
CLI_SHIM = REPO_ROOT / "scripts" / "teamwork.py"

REVIEW_FLAGS = {
    "--artifact",
    "--baseline",
    "--by",
    "--claim",
    "--credit",
    "--detects",
    "--evidence",
    "--findings",
    "--force",
    "--full",
    "--keep-branch",
    "--next",
    "--no-merge",
    "--packet",
    "--project",
    "--queue",
    "--release",
    "--renew",
    "--replay",
    "--result",
    "--scope",
    "--team",
}


def review_subparser() -> argparse.ArgumentParser:
    parser = engine.build_parser()
    for action in parser._actions:
        if not isinstance(action, argparse._SubParsersAction):
            continue
        review = action.choices.get("review")
        if review is not None:
            return review
    raise AssertionError("review subparser not found")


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


@pytest.fixture
def review_project(tmp_path: Path) -> Path:
    project = tmp_path / "ReviewProject"
    project.mkdir()
    init = run_cli(project, "init", "--agents", "ceo,reviewer-1", "--no-git")
    assert init.returncode == 0, (init.stdout, init.stderr)
    return project


def test_engine_reexports_the_review_command_family() -> None:
    assert cmd_review is extracted_review
    assert _review_queue is extracted_queue


def test_review_subparser_keeps_its_original_flags() -> None:
    review = review_subparser()
    actual = {
        option
        for action in review._actions
        for option in action.option_strings
        if option not in ("-h", "--help")
    }
    assert actual == REVIEW_FLAGS
    positions = tuple(
        action.dest
        for action in review._actions
        if not action.option_strings and action.dest != "help"
    )
    assert positions == ("agent", "handle")


def test_review_queue_and_packet_cli_are_unchanged(review_project: Path) -> None:
    queue = run_cli(review_project, "review", "--queue")
    assert queue.returncode == 0, (queue.stdout, queue.stderr)
    assert queue.stdout.startswith("# Reviewer queue (")
    assert "- nothing awaiting review" in queue.stdout
    assert "Traceback" not in queue.stderr

    handle = "T-9999"
    packet = run_cli(review_project, "review", "ceo", handle, "--packet")
    assert packet.returncode != 0
    assert "Traceback" not in packet.stderr
    assert "no task" in packet.stderr
    assert handle in packet.stderr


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
        if "AC-P0-" in line or "AC-M33-" in line or "AC-M34-" in line or "AC-M35-" in line
    )
    assert count == 21
