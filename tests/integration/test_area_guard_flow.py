"""Integration: the area guard refuses the tests directory through the real CLI.

T-0098 stopped ``check_area`` accepting ``tests``, which had opened a phantom
coverage area that every layer was asked to cover and no lane could close. The
unit layer next to this one asks ``check_area`` in-process and the acceptance
layer runs the CLI against an in-memory harness. Neither proves what a lane
meets: the refusal has to reach a person typing ``teamwork.py task set --area
tests`` against a repository, exit non-zero, name the fix, and leave that name
accepted when they follow it. So every assertion below is a ``sys.executable
scripts/teamwork.py`` subprocess against a throwaway git repository.

The four surfaces are the ones that carry an area:

* ``task set <role> <id> --area`` repairs a task record - the surface that
  first created the phantom task area;
* ``tests add --layer <l> --area`` - the record that made ``tests`` an area in
  use and asked every layer for it;
* ``tests require --area`` - how the plan is frozen for an area;
* ``tests plan`` - the coverage matrix a lane reads, which must carry no
  ``tests/`` gap and must carry the real one it was asked for.

Owner: tester. Task: T-0026.
"""

from __future__ import annotations

import os
import re
import subprocess
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
ENGINE = REPO_ROOT / "scripts" / "teamwork.py"
ROSTER = "ceo,developer-1,tester-1,reviewer-1"
TEAM = "Fixture"
GIT_IDENTITY = ("Fixture", "fixture@example.invalid")
REFUSAL = "is the tests directory, not an area"
SUGGESTED = re.compile(r"e\.g\.\s*'([^']+)'")
DIRECTORY_NAMES = ("tests", "test", " Test ", "TESTS")


def _env() -> dict:
    env = dict(os.environ)
    for name in ("TEAMWORK_ROOT", "TEAMWORK_TEAM"):
        env.pop(name, None)
    env["TEAMWORK_SKILL_DIR"] = str(REPO_ROOT)
    env["PYTHONIOENCODING"] = "utf-8"
    return env


def git(project: Path, *args: str) -> str:
    name, email = GIT_IDENTITY
    proc = subprocess.run(
        ["git", "-c", f"user.name={name}", "-c", f"user.email={email}", *args],
        cwd=str(project),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    assert proc.returncode == 0, f"git {' '.join(args)} -> {proc.returncode}: {proc.stderr}"
    return proc.stdout


def engine_cli(project: Path, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, str(ENGINE), "--project", str(project), "--team", TEAM, *args],
        cwd=str(project),
        env=_env(),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=300,
    )


def output(proc: subprocess.CompletedProcess) -> str:
    return proc.stdout + proc.stderr


def ok(project: Path, *args: str) -> subprocess.CompletedProcess:
    proc = engine_cli(project, *args)
    assert proc.returncode == 0, f"{' '.join(args)} -> {proc.returncode}: {output(proc)}"
    return proc


def refused(project: Path, *args: str) -> subprocess.CompletedProcess:
    proc = engine_cli(project, *args)
    assert proc.returncode != 0, f"{' '.join(args)} was accepted: {output(proc)}"
    assert REFUSAL in proc.stderr, output(proc)
    return proc


def suggested_example(proc: subprocess.CompletedProcess) -> str:
    found = SUGGESTED.findall(proc.stderr)
    assert len(found) == 1, proc.stderr
    return found[0]


def plan_output(project: Path) -> str:
    proc = engine_cli(project, "tests", "plan")
    assert proc.returncode in (0, 1), output(proc)
    assert "Test coverage plan" in proc.stdout, output(proc)
    return proc.stdout


def task_area(project: Path, role: str, task: str) -> str:
    queue = project / ".pi" / "Teamwork" / "Teams" / TEAM / "Roles" / role.title() / "TaskQueue.md"
    text = queue.read_text(encoding="utf-8")
    block = re.search(rf"^## {re.escape(task)} .*?(?=^## |\Z)", text, flags=re.M | re.S)
    assert block is not None, f"{task} is not on the {role} queue"
    area = re.search(r"^- area: (.*)$", block.group(0), flags=re.M)
    assert area is not None, block.group(0)
    return area.group(1).strip()


@pytest.fixture
def project(tmp_path: Path) -> Path:
    path = tmp_path / "Portable Space" / "Project"
    path.mkdir(parents=True)
    git(path, "init", "-b", "main", "--quiet")
    (path / "app.txt").write_text("hello\n", encoding="utf-8")
    git(path, "add", "app.txt")
    git(path, "commit", "-qm", "init")
    ok(path, "init", "--agents", ROSTER)
    assert git(path, "status", "--porcelain", "--untracked-files=all") != ""
    return path


def test_the_task_area_refuses_the_tests_directory_and_keeps_the_task_unchanged(
    project: Path,
) -> None:
    ok(project, "task", "add", "developer", "a new subject")
    before = task_area(project, "developer", "T-0001")
    for name in DIRECTORY_NAMES:
        refused(project, "task", "set", "developer", "T-0001", "--area", name)
        assert task_area(project, "developer", "T-0001") == before
    path_refusal = engine_cli(
        project, "task", "set", "developer", "T-0001", "--area", "tests/unit/test_x.py"
    )
    assert path_refusal.returncode != 0
    assert "is a file path, not an area" in path_refusal.stderr
    assert task_area(project, "developer", "T-0001") == before


def test_the_test_record_refuses_the_tests_directory_in_every_layer(project: Path) -> None:
    for layer in ("unit", "integration", "acceptance"):
        refused(project, "tests", "add", "--layer", layer, "--area", "tests")
        refused(project, "tests", "add", "--layer", layer, "--area", "TESTS")
    listed = ok(project, "tests", "list").stdout.lower()
    assert "· tests" not in listed, listed


def test_the_frozen_plan_refuses_the_tests_directory(project: Path) -> None:
    refused(
        project,
        "tests",
        "require",
        "--area",
        "tests",
        "--layers",
        "unit,integration",
        "--by",
        "ceo",
        "--reason",
        "a phantom the guard must refuse",
    )


def test_a_real_area_is_still_accepted_and_carries_only_its_own_gap(project: Path) -> None:
    ok(project, "task", "add", "developer", "a new subject")
    ok(project, "task", "set", "developer", "T-0001", "--area", "ci-matrix")
    assert task_area(project, "developer", "T-0001") == "ci-matrix"
    ok(project, "task", "set", "developer", "T-0001", "--area", " TEsting ")
    assert task_area(project, "developer", "T-0001") == "testing"
    ok(project, "tests", "add", "--layer", "unit", "--area", "ci-matrix")
    ok(project, "tests", "add", "--layer", "unit", "--area", "unit-preview")
    ok(project, "tests", "add", "--layer", "integration", "--area", "unit-preview")
    plan = plan_output(project)
    assert "GAP ci-matrix/integration: missing" in plan, plan
    assert "tests/" not in plan, plan


def test_the_suggested_example_is_accepted_wherever_the_message_offers_it(
    project: Path,
) -> None:
    ok(project, "task", "add", "developer", "a new subject")
    task_example = suggested_example(
        refused(project, "task", "set", "developer", "T-0001", "--area", "tests")
    )
    ok(project, "task", "set", "developer", "T-0001", "--area", task_example)
    assert task_area(project, "developer", "T-0001") == task_example.lower()

    record_example = suggested_example(
        refused(project, "tests", "add", "--layer", "integration", "--area", "tests")
    )
    ok(project, "tests", "add", "--layer", "integration", "--area", record_example)

    plan_example = suggested_example(
        refused(
            project,
            "tests",
            "require",
            "--area",
            "test",
            "--layers",
            "unit,integration",
            "--by",
            "ceo",
            "--reason",
            "a phantom the guard must refuse",
        )
    )
    ok(
        project,
        "tests",
        "require",
        "--area",
        plan_example,
        "--layers",
        "unit,integration",
        "--by",
        "ceo",
        "--reason",
        "the example the refusal named",
    )
    assert "tests/" not in plan_output(project)
