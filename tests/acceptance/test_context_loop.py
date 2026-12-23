"""Acceptance: the ``ctx://`` loop end to end through the shipped entrypoint.

One scenario, driven only through ``python -m teamwork`` as a subprocess (the
acceptance harness never imports the engine), covering the user-visible contract
of ``docs/Team/Architecture.md`` section 16: initialise a team, record a fact, an
experience and a lesson, find a node by a phrase an operator would type, read it
at L0/L1/L2, digest a task (a neutral one and an unknown one), and read the
stats. Every command succeeds offline - the child environment points every proxy
at a closed port, so an accidental network call fails instead of hanging - each
command stays under an eight-second offline bound, and the whole file stays
under ten seconds on an uncontended Linux run (thirty seconds under parallel
xdist contention or non-Linux subprocess hosts).

The two ``digest`` templates need a task a review already failed or a merge
already closed; only those gates may write that state, so the template half is
proven in ``tests/integration/test_context_cli.py`` and cited from the test
record. This file proves the shipped command's exit-code contract.

Owner: tester. Layer: acceptance. Area: context.
"""

from __future__ import annotations

import os
import sys
import time
from pathlib import Path

from cli_harness import Result, assert_ok, build_env, cli

ROSTER = "ceo,developer-1,tester-1,reviewer-1"

OFFLINE_ENV = build_env(
    {
        "HTTP_PROXY": "http://127.0.0.1:9",
        "HTTPS_PROXY": "http://127.0.0.1:9",
        "ALL_PROXY": "http://127.0.0.1:9",
        "NO_PROXY": "",
    }
)

URI = "ctx://project/knowledge/K-0001"
PER_COMMAND_BUDGET_SECONDS = 8.0
SERIAL_LOOP_BUDGET_SECONDS = 10.0
CONTENDED_LOOP_BUDGET_SECONDS = 30.0


def _loop_budget_seconds() -> float:
    if os.environ.get("PYTEST_XDIST_WORKER") or sys.platform != "linux":
        return CONTENDED_LOOP_BUDGET_SECONDS
    return SERIAL_LOOP_BUDGET_SECONDS


def _run_cli(project: Path, args: list[str]) -> Result:
    call_started = time.monotonic()
    result = cli(project, args, env=OFFLINE_ENV)
    call_elapsed = time.monotonic() - call_started
    assert call_elapsed < PER_COMMAND_BUDGET_SECONDS, (
        f"offline command {args!r} took {call_elapsed:.1f}s; "
        f"per-command budget is {PER_COMMAND_BUDGET_SECONDS:.0f}s"
    )
    return result


def test_the_context_tree_loop_end_to_end(project: Path) -> None:
    started = time.monotonic()

    init = assert_ok(_run_cli(project, ["init", "--agents", ROSTER, "--no-git"]))
    assert "workspace ready" in init.output

    fact = assert_ok(
        _run_cli(
            project,
            [
                "knowledge",
                "add",
                "--by",
                "Developer-1",
                "--topic",
                "Context tree",
                "--statement",
                "The tree is a read-only view over the stores.",
                "--evidence",
                "pytest @abc -> 1 passed",
                "--kind",
                "fact",
                "--tags",
                "context,tree",
            ],
        )
    )
    assert "# K-0001 recorded: Context tree" in fact.stdout

    experience = assert_ok(
        _run_cli(
            project,
            [
                "knowledge",
                "add",
                "--by",
                "Developer-1",
                "--kind",
                "experience",
                "--topic",
                "Ranking",
                "--statement",
                "Importance then uses ranks the load rows.",
                "--evidence",
                "pytest @abc -> 1 passed",
            ],
        )
    )
    assert "# K-0002 recorded: Ranking" in experience.stdout

    lesson = assert_ok(
        _run_cli(
            project,
            [
                "lesson",
                "add",
                "--by",
                "Developer-1",
                "--mistake",
                "shipped without reading the tree",
                "--cause",
                "the navigation surface was never exercised",
                "--rule",
                "read the node before changing it",
                "--evidence",
                "pytest @abc -> failed",
            ],
        )
    )
    assert "# L-0001 recorded for developer: shipped without reading the tree" in lesson.stdout

    task = assert_ok(
        _run_cli(
            project,
            ["task", "add", "developer", "Acceptance digest", "--priority", "P1"],
        )
    )
    assert "T-0001" in task.output

    found = assert_ok(_run_cli(project, ["context", "find", "read-only view"]))
    first = found.stdout.splitlines()[0]
    assert first.split(" ", 3)[1].isdigit(), first
    assert first.split(" ", 3)[2] == URI, first
    assert "[knowledge] [fact] Context tree:" in first

    level0 = assert_ok(_run_cli(project, ["context", "read", URI, "--level", "0"]))
    assert (
        level0.stdout.strip()
        == "[fact] Context tree: The tree is a read-only view over the stores."
    )

    level1 = assert_ok(_run_cli(project, ["context", "read", URI]))
    assert level1.stdout.splitlines()[0] == (
        "- statement: The tree is a read-only view over the stores."
    )

    level2 = assert_ok(_run_cli(project, ["context", "read", URI, "--level", "2"]))
    assert level2.stdout.startswith("## K-0001 - Context tree")
    assert "- kind: fact" in level2.stdout

    neutral = assert_ok(_run_cli(project, ["context", "digest", "T-0001"]))
    assert neutral.stdout.strip() == "# T-0001: nothing to digest"

    unknown_task = _run_cli(project, ["context", "digest", "T-9999"])
    assert unknown_task.returncode == 2, unknown_task
    assert "no task 'T-9999' in any role queue" in unknown_task.stderr

    unknown_uri = _run_cli(project, ["context", "read", "ctx://project/nope"])
    assert unknown_uri.returncode == 2, unknown_uri
    assert "unknown context URI 'ctx://project/nope'" in unknown_uri.stderr

    stats = assert_ok(_run_cli(project, ["context", "stats"]))
    assert stats.stdout.splitlines()[:3] == [
        "- memory: 0 entries (roles 0, global 0)",
        "- lessons: 1 (1 open, 0 fixed)",
        "- knowledge: 2 active, 0 superseded",
    ]

    elapsed = time.monotonic() - started
    budget = _loop_budget_seconds()
    assert elapsed < budget, f"the context loop took {elapsed:.1f}s; the budget is {budget:.0f}s"
