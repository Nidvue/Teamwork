"""Integration test driving the end-to-end two-phase orchestrator lifecycle with a fake launcher."""

from __future__ import annotations

import json
import sys
import time
from pathlib import Path

from teamwork import engine, lanes, orchestrator

PLAN_TEXT = """# Plan Handoff

## 1. Objective & Non-Goals
Deliver widget parser.

## 2. Owned Files & Symbol Targets
- `src/parser.py` (`parse_widget`)

## 3. Atomic Execution Steps
1. Implement `parse_widget`.

## 4. Verification Commands
- `pytest -q tests/unit/test_parser.py`

## 5. Re-plan if:
- `src/parser.py` changes on `main`.
"""


def _wait_terminal(root: Path, run_id: str, timeout: float = 15.0) -> dict:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        run = lanes.find_run(root, run_id)
        refreshed = lanes.refresh(root, run)
        if refreshed.get("state") in lanes.TERMINAL:
            return refreshed
        time.sleep(0.1)
    raise AssertionError(f"lane {run_id} did not terminate in time")


def test_two_phase_orchestrator_handoff_plan_execute_replan_escalated(
    cli, project: Path, tmp_path: Path, monkeypatch
) -> None:
    """Drive plan -> execute -> replan -> execute -> escalated through the CLI and a fake launcher."""
    assert (
        cli(
            "--project",
            project,
            "init",
            "--agents",
            "ceo,developer-1,reviewer-1,reviewer-2",
            "--no-git",
        )
        == 0
    )
    root = (
        project / engine.TEAM_ROOT_DIR / engine.TEAMS_SUBDIR / engine.team_slug(project)
    ).resolve()
    assert (
        cli(
            "--project",
            project,
            "orchestrator",
            "enable",
            "--planner",
            "anthropic/claude-opus-4",
            "--executor",
            "deepinfra/deepseek-v4",
            "--reviewer-alt",
            "openai/gpt-5",
            "--mode",
            "two-phase",
            "--allow-switch",
            "--reason",
            "integration test",
        )
        == 0
    )
    assert cli("--project", project, "task", "add", "developer", "implement parser") == 0

    fake = tmp_path / "fake_lane.py"
    fake.write_text(
        "import json, sys\n"
        "from pathlib import Path\n"
        "pkt = Path(sys.argv[1]).read_text(encoding='utf-8')\n"
        "mode = Path(sys.argv[2]).read_text(encoding='utf-8').strip()\n"
        "print(json.dumps({'input_tokens': 50, 'output_tokens': 25, 'cost_usd': 0.002}))\n"
        "if 'Replan trigger' in mode:\n"
        "    print('LANE-RESULT: replan section 5 trigger hit on src/parser.py')\n"
        "else:\n"
        "    print('LANE-RESULT: ok completed ' + ('plan' if 'Plan Packet' in pkt else 'exec'))\n",
        encoding="utf-8",
        newline="\n",
    )
    mode_file = tmp_path / "mode.txt"
    mode_file.write_text("ok\n", encoding="utf-8", newline="\n")
    monkeypatch.setenv("TEAMWORK_LANE_CMD", f"{sys.executable} {fake} {{packet}} {mode_file}")

    assert (
        cli("--project", project, "lane", "start", "--agent", "developer-1", "--task", "T-0001")
        == 0
    )
    plan_run = _wait_terminal(root, "L-0001")
    assert plan_run["phase"] == "plan"
    assert plan_run["tier"] == "planner"
    assert plan_run["model"] == "claude-opus-4"
    assert plan_run["total_tokens"] == 75
    assert plan_run["tokens_estimated"] is False

    plan_file = tmp_path / "plan-v1.md"
    plan_file.write_text(PLAN_TEXT, encoding="utf-8", newline="\n")
    assert (
        cli(
            "--project",
            project,
            "orchestrator",
            "plan",
            "developer",
            "T-0001",
            "--file",
            str(plan_file),
            "--validate",
        )
        == 0
    )

    mode_file.write_text("Replan trigger\n", encoding="utf-8", newline="\n")
    assert (
        cli("--project", project, "lane", "start", "--agent", "developer-1", "--task", "T-0001")
        == 0
    )
    exec_run = _wait_terminal(root, "L-0002")
    assert exec_run["phase"] == "execute"
    assert exec_run["tier"] == "executor"
    assert exec_run["model"] == "deepseek-v4"
    assert exec_run["state"] == lanes.EXITED
    assert exec_run["replan_requested"] is True
    assert orchestrator.load_state(root, "developer", "T-0001")["phase"] == "replan"

    assert (
        cli(
            "--project",
            project,
            "orchestrator",
            "plan",
            "developer",
            "T-0001",
            "--file",
            str(plan_file),
            "--validate",
        )
        == 0
    )
    assert (
        cli(
            "--project",
            project,
            "orchestrator",
            "handoff",
            "developer",
            "T-0001",
            "--to",
            "replan",
            "--reason",
            "second drift",
        )
        == 0
    )
    final_state = orchestrator.load_state(root, "developer", "T-0001")
    assert final_state["phase"] == "escalated"
    assert final_state["tier"] == "planner"

    assert (
        cli("--project", project, "lane", "start", "--agent", "developer-1", "--task", "T-0001")
        == 0
    )
    esc_run = _wait_terminal(root, "L-0003")
    assert esc_run["phase"] == "escalated"
    assert esc_run["tier"] == "planner"
    assert esc_run["model"] == "claude-opus-4"
    totals = orchestrator.aggregate_lane_spend(root)
    assert totals["total_tokens"] == 225
    assert totals["runs"] == 3
    status_out = json.loads(json.dumps(lanes.lane_status_payload(root)))
    assert any(item["phase"] == "escalated" for item in status_out)


def test_default_on_gracefully_degrades_on_model_blind_launcher_and_routes_model_template(
    cli, project: Path, tmp_path: Path, monkeypatch
) -> None:
    """Default-on two-phase falls back to single-phase on model-blind TEAMWORK_LANE_CMD, routes when {model} present."""
    for key in (
        "TEAMWORK_ORCHESTRATOR",
        "TEAMWORK_MODEL_PLANNER",
        "TEAMWORK_MODEL_EXECUTOR",
        "TEAMWORK_MODEL_STRONG",
        "TEAMWORK_MODEL_ECONOMY",
    ):
        monkeypatch.delenv(key, raising=False)
    assert (
        cli("--project", project, "init", "--agents", "ceo,developer-1,reviewer-1", "--no-git") == 0
    )
    root = (
        project / engine.TEAM_ROOT_DIR / engine.TEAMS_SUBDIR / engine.team_slug(project)
    ).resolve()
    assert cli("--project", project, "task", "add", "developer", "implement validator") == 0

    blind = tmp_path / "blind.py"
    blind.write_text("print('LANE-RESULT: ok done')\n", encoding="utf-8", newline="\n")
    monkeypatch.setenv("TEAMWORK_LANE_CMD", f"{sys.executable} {blind} {{packet}}")
    cfg = orchestrator.load_orchestrator_config(root)
    assert cfg["enabled"] is True and cfg["mode"] == "two-phase"
    assert orchestrator.can_route_two_tier(root, cfg, "unknown") is False
    assert (
        cli("--project", project, "lane", "start", "--agent", "developer-1", "--task", "T-0001")
        == 0
    )
    blind_run = _wait_terminal(root, "L-0001")
    assert blind_run["phase"] == ""
    assert not orchestrator.load_state(root, "developer", "T-0001")

    monkeypatch.setenv("TEAMWORK_LANE_CMD", f"{sys.executable} {blind} {{packet}} {{model}}")
    assert orchestrator.can_route_two_tier(root, cfg, "unknown") is True
    assert (
        cli("--project", project, "lane", "start", "--agent", "developer-1", "--task", "T-0001")
        == 0
    )
    routed_run = _wait_terminal(root, "L-0002")
    assert routed_run["phase"] == "plan"
    assert routed_run["tier"] == "planner"
