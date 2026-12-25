"""Unit tests for the M6 opt-in orchestrator, model splitting, env allowlist, and slot/cost guards."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path
from types import SimpleNamespace

from tests.gitenv import child_env

from teamwork import analytics, config, engine, lanes, orchestrator

VALID_PLAN = """# Plan Handoff

## 1. Objective & Non-Goals
Implement the widget validator without touching CLI flags.

## 2. Owned Files & Symbol Targets
- `src/widget.py` (`validate_widget`)
- `tests/unit/test_widget.py`

## 3. Atomic Execution Steps
1. Add `validate_widget` returning a typed error list.
2. Add unit tests for empty and valid inputs.

## 4. Verification Commands
- `pytest -q tests/unit/test_widget.py`

## 5. Re-plan if:
- `src/widget.py` changes on `main` before execution completes.
- A public caller requires an undocumented argument.
"""


def _team_root(project: Path) -> Path:
    return (
        project / engine.TEAM_ROOT_DIR / engine.TEAMS_SUBDIR / engine.team_slug(project)
    ).resolve()


def _init(cli, project: Path, agents: str = "ceo,developer-1,reviewer-1,reviewer-2") -> Path:
    assert cli("--project", project, "init", "--agents", agents, "--no-git") == 0
    return _team_root(project)


def _git(project: Path, *args: str) -> str:
    env = child_env(
        GIT_AUTHOR_NAME="Developer",
        GIT_AUTHOR_EMAIL="developer@agents.nidvue.com",
        GIT_COMMITTER_NAME="Developer",
        GIT_COMMITTER_EMAIL="developer@agents.nidvue.com",
    )
    proc = subprocess.run(
        ["git", "-C", str(project), *args],
        capture_output=True,
        text=True,
        env=env,
        check=False,
    )
    assert proc.returncode == 0, proc.stderr
    return proc.stdout.strip()


def test_orchestrator_defaults_on_and_honors_explicit_off(cli, project: Path, monkeypatch) -> None:
    """Without settings or env override, orchestrator defaults to two-phase and honors off."""
    for key in ("TEAMWORK_ORCHESTRATOR", "TEAMWORK_MODEL_PLANNER", "TEAMWORK_MODEL_EXECUTOR"):
        monkeypatch.delenv(key, raising=False)
    root = _init(cli, project)
    cfg = orchestrator.load_orchestrator_config(root)
    assert cfg["enabled"] is True
    assert cfg["mode"] == "two-phase"
    assert cfg["source"] == "default"
    assert orchestrator.orchestrator_enabled(root) is True
    assert orchestrator.is_two_phase(root) is True

    monkeypatch.setenv("TEAMWORK_ORCHESTRATOR", "off")
    off_cfg = orchestrator.load_orchestrator_config(root)
    assert off_cfg["enabled"] is False
    assert off_cfg["mode"] == "off"
    assert off_cfg["source"] == "env"
    assert orchestrator.orchestrator_enabled(root) is False
    assert orchestrator.is_two_phase(root) is False


def test_enable_requires_allow_switch_and_reason_and_stamps_allow_premium(
    cli, project: Path, capsys
) -> None:
    """Enabling orchestrator enforces explicit demand, stamps allow_premium, and diversifies reviewers."""
    root = _init(cli, project)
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
        )
        == 2
    )
    capsys.readouterr()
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
            "--allow-switch",
        )
        == 2
    )
    capsys.readouterr()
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
            "--allow-switch",
            "--reason",
            "operator requested M6 two-phase routing",
        )
        == 0
    )
    assert orchestrator.is_two_phase(root) is True
    models = engine.load_model_config(root)
    assert engine.LANE_TIER["team-leader"] == "strong"
    assert models["roles"]["ceo"]["allow_premium"] is True
    assert models["roles"]["ceo"]["allow_reason"] == "operator requested M6 two-phase routing"
    assert models["roles"]["team-leader"]["allow_premium"] is True
    assert models["roles"]["developer"]["provider"] == "deepinfra"
    assert models["roles"]["developer"]["model"] == "deepseek-v4"
    assert models["agents"]["Reviewer-1"]["model"] != models["agents"]["Reviewer-2"]["model"]
    assert models["agents"]["Reviewer-2"]["allow_premium"] is True
    assert engine.premium_lane_violations(root) == []
    report = engine.coordination_report(root)
    assert "C-DIV-MODEL" not in [f["code"] for f in report["findings"]]
    ledger = engine.ledger_path(root).read_text(encoding="utf-8")
    assert "orchestrator.enable" in ledger

    assert (
        cli(
            "--project",
            project,
            "orchestrator",
            "disable",
            "--by",
            "ceo",
            "--reason",
            "pause routing",
        )
        == 0
    )
    assert orchestrator.orchestrator_enabled(root) is False
    assert "orchestrator.disable" in engine.ledger_path(root).read_text(encoding="utf-8")


def test_split_model_spec_handles_pi_opencode_and_antigravity() -> None:
    """opencode preserves provider/model while other hosts split provider and model."""
    assert orchestrator.split_model_spec("anthropic/claude-opus-4", host="pi") == (
        "anthropic",
        "claude-opus-4",
    )
    assert orchestrator.split_model_spec("anthropic/claude-opus-4", host="opencode") == (
        "anthropic",
        "anthropic/claude-opus-4",
    )
    assert orchestrator.split_model_spec("google/gemini-3", host="antigravity") == (
        "google",
        "gemini-3",
    )
    assert orchestrator.split_model_spec("local-model", default_provider="ollama", host="pi") == (
        "ollama",
        "local-model",
    )


def test_validate_plan_packet_accepts_complete_and_rejects_incomplete() -> None:
    """All five required headings and concrete items must be present."""
    ok, problems, owned = orchestrator.validate_plan_packet(VALID_PLAN)
    assert ok is True, problems
    assert owned == ["src/widget.py", "tests/unit/test_widget.py"]

    bad_missing = VALID_PLAN.replace("## 5. Re-plan if:", "## Notes")
    ok_bad, problems_bad, _ = orchestrator.validate_plan_packet(bad_missing)
    assert ok_bad is False
    assert any("Re-plan if:" in p for p in problems_bad)

    bad_files = VALID_PLAN.replace(
        "`src/widget.py` (`validate_widget`)", "no concrete path here"
    ).replace("`tests/unit/test_widget.py`", "also none")
    ok_files, problems_files, _ = orchestrator.validate_plan_packet(bad_files)
    assert ok_files is False
    assert any("file path" in p for p in problems_files)

    bad_steps = VALID_PLAN.replace(
        "1. Add `validate_widget` returning a typed error list.\n2. Add unit tests for empty and valid inputs.",
        "- unnumbered",
    )
    ok_steps, problems_steps, _ = orchestrator.validate_plan_packet(bad_steps)
    assert ok_steps is False
    assert any("numbered step" in p for p in problems_steps)


def test_fast_prose_skips_plan_and_state_machine_escalates(
    cli, project: Path, tmp_path: Path
) -> None:
    """Fast prose runs single-phase; plan -> execute -> replan -> escalated respects max_replans=2."""
    root = _init(cli, project)
    orchestrator.save_orchestrator_config(
        root,
        {
            "enabled": True,
            "mode": "two-phase",
            "planner": "anthropic/claude-opus-4",
            "executor": "deepinfra/deepseek-v4",
            "max_replans": 2,
            "allow_reason": "test",
        },
    )
    fast_task = {
        "id": "T-0099",
        "title": "fix typo in README prose",
        "tags": "prose",
        "area": "docs",
    }
    fast_state = orchestrator.ensure_state(root, "developer", fast_task, "fast")
    assert fast_state["phase"] == "execute"
    assert fast_state["tier"] == "executor"

    assert cli("--project", project, "task", "add", "developer", "implement validator") == 0
    std_task = engine.parse_tasks(engine.task_file(root, "developer"))[0]
    std_state = orchestrator.ensure_state(root, "developer", std_task, "standard")
    assert std_state["phase"] == "plan"
    assert std_state["tier"] == "planner"

    ok, problems, frozen = orchestrator.record_plan(
        root, "developer", std_task["id"], "Developer-1", VALID_PLAN
    )
    assert ok is True, problems
    assert frozen["phase"] == "execute"
    assert frozen["plan_version"] == 1
    assert Path(frozen["plan_path"]).is_file()
    reloaded = engine.parse_tasks(engine.task_file(root, "developer"))[0]
    assert reloaded["files"] == "src/widget.py,tests/unit/test_widget.py"

    replan_1 = orchestrator.transition_handoff(
        root, "developer", std_task["id"], "replan", reason="boundary changed"
    )
    assert replan_1["phase"] == "replan"
    assert replan_1["tier"] == "planner"

    ok2, _, frozen2 = orchestrator.record_plan(
        root, "developer", std_task["id"], "Developer-1", VALID_PLAN
    )
    assert ok2 is True
    assert frozen2["plan_version"] == 2

    escalated = orchestrator.transition_handoff(
        root, "developer", std_task["id"], "replan", reason="second failure"
    )
    assert escalated["phase"] == "escalated"
    assert escalated["tier"] == "planner"

    plan_file = tmp_path / "plan.md"
    plan_file.write_text(VALID_PLAN, encoding="utf-8", newline="\n")
    assert (
        cli(
            "--project",
            project,
            "orchestrator",
            "plan",
            "developer",
            std_task["id"],
            "--file",
            str(plan_file),
            "--validate",
        )
        == 0
    )


def test_replan_triggers_on_owned_file_drift_review_fails_and_lane_result(
    cli, project: Path
) -> None:
    """Base drift, review_fails >= 2, and LANE-RESULT: replan all trigger replan without crashing."""
    _git(project, "init", "-q", "-b", "main")
    (project / ".gitignore").write_text(".tw/\n.pi/\n", encoding="utf-8", newline="\n")
    (project / "src").mkdir(parents=True, exist_ok=True)
    (project / "src" / "widget.py").write_text("x = 1\n", encoding="utf-8", newline="\n")
    _git(project, "add", ".")
    _git(project, "commit", "-qm", "initial")
    base_rev = _git(project, "rev-parse", "HEAD")

    root = _init(cli, project)
    orchestrator.save_orchestrator_config(
        root,
        {
            "enabled": True,
            "mode": "two-phase",
            "planner": "anthropic/claude-opus-4",
            "executor": "deepinfra/deepseek-v4",
            "max_replans": 2,
            "allow_reason": "test",
        },
    )
    ok, _, state = orchestrator.record_plan(
        root, "developer", "T-0001", "Developer-1", VALID_PLAN, base_rev=base_rev
    )
    assert ok is True
    assert orchestrator.should_trigger_replan(root, {"review_fails": 1}, state) == (False, "")
    assert orchestrator.should_trigger_replan(root, {"review_fails": 2}, state)[0] is True
    assert orchestrator.should_trigger_replan(root, {}, state, verdict="replan")[0] is True

    (project / "src" / "widget.py").write_text("x = 2\n", encoding="utf-8", newline="\n")
    _git(project, "add", "src/widget.py")
    _git(project, "commit", "-qm", "drift on main")
    triggered, reason = orchestrator.should_trigger_replan(root, {}, state)
    assert triggered is True
    assert "src/widget.py" in reason

    run_id = "L-0001"
    log_file = lanes.log_path(root, "Developer-1", run_id)
    log_file.parent.mkdir(parents=True, exist_ok=True)
    log_file.write_text(
        "working\nLANE-RESULT: replan hit section 5 trigger on src/widget.py\n",
        encoding="utf-8",
        newline="\n",
    )
    run_file = lanes.run_path(root, run_id)
    run_file.parent.mkdir(parents=True, exist_ok=True)
    run = {
        "id": run_id,
        "agent": "Developer-1",
        "role": "developer",
        "task": "T-0001",
        "state": lanes.RUNNING,
        "provider": "deepinfra",
        "model": "deepseek-v4",
        "phase": "execute",
        "tier": "executor",
        "log": str(log_file),
        "packet": "",
    }
    lanes.write_run(root, run)
    outcome_file = lanes.lanerun.outcome_path(run_file)
    outcome_file.write_text(
        json.dumps({"state": "exited", "exit": 1, "at": "2026-12-20T12:00:00", "seconds": 2.0})
        + "\n",
        encoding="utf-8",
        newline="\n",
    )
    refreshed = lanes.refresh(root, run)
    assert refreshed["state"] == lanes.EXITED
    assert refreshed["replan_requested"] is True
    assert refreshed["next_phase"] == "replan"
    assert refreshed["result"]["verdict"] == "replan"


def test_host_adapters_antigravity_cursor_and_message_packet(cli, project: Path) -> None:
    """Antigravity is detected, cursor omits --model, and message_packet interpolates instance."""
    assert "antigravity" in engine.AGENT_HOSTS
    assert lanes.HOST_BINARIES["antigravity"] == "agy"
    assert engine.detect_agent_host({"ANTIGRAVITY_CLI": "1"}) == "antigravity"
    assert lanes._builtin_argv("cursor", "cursor-agent", "hi", "some-model", "p", "") == [
        "cursor-agent",
        "-p",
        "hi",
    ]
    root = _init(cli, project)
    pkt = lanes.message_packet(root, "Developer-1", 10)
    assert "{0}" not in pkt
    assert "--agent Developer-1" in pkt


def test_lane_env_allowlist_passes_provider_key_only_in_local_mode_and_blocks_secrets(
    cli, project: Path, monkeypatch
) -> None:
    """TEAMWORK_LANE_ENV_ALLOWLIST passes allowed provider keys in local mode, never hard-denied secrets."""
    root = _init(cli, project)
    monkeypatch.setenv("TEAMWORK_SANDBOX_MODE", "local")
    monkeypatch.setenv("MYPROVIDER_API_KEY", "fixture-provider-val")
    monkeypatch.setenv("AWS_SECRET_ACCESS_KEY", "fixture-aws-val")
    monkeypatch.setenv("TEAMWORK_CAPABILITY_SECRET", "fixture-cap-val")
    monkeypatch.setenv("TEAMWORK_CONTROLPLANE_TOKEN", "fixture-cp-val")
    monkeypatch.setenv("TEAMWORK_WEBHOOK_KEY", "fixture-wh-val")
    monkeypatch.setenv("TEAMWORK_POSTGRES_DSN", "fixture-pg-val")
    monkeypatch.setenv("TEAMWORK_REDIS_URL", "fixture-redis-val")
    monkeypatch.setenv("TEAMWORK_LEDGER_KEY_ENV", "MY_LEDGER_KEY")
    monkeypatch.setenv("MY_LEDGER_KEY", "fixture-ledger-val")
    monkeypatch.setenv(
        "TEAMWORK_LANE_ENV_ALLOWLIST",
        "MYPROVIDER_*,AWS_SECRET_ACCESS_KEY,TEAMWORK_CAPABILITY_SECRET,TEAMWORK_CONTROLPLANE_TOKEN,TEAMWORK_WEBHOOK_KEY,TEAMWORK_POSTGRES_DSN,TEAMWORK_REDIS_URL,TEAMWORK_LEDGER_KEY_ENV,MY_LEDGER_KEY",
    )
    env = lanes.child_env(root, "Developer-1", "L-0001")
    assert env["MYPROVIDER_API_KEY"] == "fixture-provider-val"
    for blocked in (
        "AWS_SECRET_ACCESS_KEY",
        "TEAMWORK_CAPABILITY_SECRET",
        "TEAMWORK_CONTROLPLANE_TOKEN",
        "TEAMWORK_WEBHOOK_KEY",
        "TEAMWORK_POSTGRES_DSN",
        "TEAMWORK_REDIS_URL",
        "TEAMWORK_LEDGER_KEY_ENV",
        "MY_LEDGER_KEY",
    ):
        assert blocked not in env, blocked

    monkeypatch.setenv("TEAMWORK_SANDBOX_MODE", "readonly")
    scrubbed = lanes.child_env(root, "Developer-1", "L-0002")
    assert "MYPROVIDER_API_KEY" not in scrubbed


def test_zero_free_slots_returns_zero_and_cost_gate_refuses_spawn_and_swarm(
    cli, project: Path, monkeypatch, capsys
) -> None:
    """free_slots=0 must never fall back to target; tripped cost gate returns refusal/exit 3."""
    root = _init(cli, project)
    assert cli("--project", project, "task", "add", "developer", "work item") == 0
    zero = SimpleNamespace(lanes=2, lane_max=8, free_slots=0)
    assert lanes._wave_target(zero, retries=1, cap=4, fixed=True) == 0
    assert lanes._wave_target(zero, retries=1, cap=4, fixed=False) == 0
    assert lanes._swarm_dry_run(root, zero, cap=2, fixed=True, attempts=2) == 3
    capsys.readouterr()

    monkeypatch.setattr(engine, "_cost_gate", lambda _root: False)
    result = lanes.spawn(
        root,
        [lanes.Assignment("Developer-1", "developer", "T-0001", "work item")],
    )
    assert result == {}
    assert engine.COST_REFUSAL in capsys.readouterr().out

    code = lanes.cmd_swarm(
        SimpleNamespace(
            project=str(project),
            team=None,
            lanes=0,
            fixed=False,
            waves=0,
            minutes=None,
            lane_minutes=None,
            poll=0.0,
            mode="auto",
            host="",
            by="ceo",
            dry_run=False,
            scale=False,
        )
    )
    assert code == 3
    assert engine.COST_REFUSAL in capsys.readouterr().out


def test_pulse_skips_claiming_when_launcher_unready_and_lane_row_prefers_run_model(
    cli, project: Path, monkeypatch
) -> None:
    """pulse --commit --spawn leaves tasks todo when launcher is unready; _lane_row surfaces run fields."""
    root = _init(cli, project)
    assert cli("--project", project, "task", "add", "developer", "ready task") == 0
    (root / config.F_SETTINGS).write_text(
        json.dumps({"PulseMode": "auto"}), encoding="utf-8", newline="\n"
    )
    monkeypatch.setattr(lanes, "launcher_ready", lambda _r, _h="": (False, "no cli"))
    assert cli("--project", project, "pulse", "--commit", "--spawn") == 0
    task = engine.parse_tasks(engine.task_file(root, "developer"))[0]
    assert task["status"] == "todo"

    row = analytics._lane_row(
        {
            "id": "L-0009",
            "agent": "Developer-1",
            "role": "developer",
            "task": "T-0001",
            "state": "running",
            "model": "deepseek-v4",
            "provider": "deepinfra",
            "phase": "execute",
            "tier": "executor",
            "attempt": 1,
            "attempts": 2,
        },
        now=100.0,
        config={"roles": {"developer": {"model": "other", "provider": "other"}}, "agents": {}},
    )
    assert row["model"] == "deepseek-v4"
    assert row["provider"] == "deepinfra"
    assert set(row) == {
        "id",
        "instance",
        "role",
        "task",
        "state",
        "elapsed_text",
        "model",
        "provider",
        "attempt",
    }
    lanes.write_run(
        root,
        {
            "id": "L-0009",
            "agent": "Developer-1",
            "role": "developer",
            "task": "T-0001",
            "state": "running",
            "model": "deepseek-v4",
            "provider": "deepinfra",
            "phase": "execute",
            "tier": "executor",
            "attempt": 1,
            "attempts": 2,
            "created": 100.0,
            "deadline": 200.0,
        },
    )
    payload = lanes.lane_status_payload(root, live_only=False)
    hit = next(item for item in payload if item["id"] == "L-0009")
    assert hit["model"] == "deepseek-v4"
    assert hit["provider"] == "deepinfra"
    assert hit["phase"] == "execute"
    assert hit["tier"] == "executor"


def test_model_auto_stamps_allow_premium_on_strong_entries(cli, project: Path, monkeypatch) -> None:
    """model auto --apply --allow-switch stamps allow_premium and allow_reason on strong roles."""
    root = _init(cli, project)
    monkeypatch.setenv("TEAMWORK_MODEL_STRONG", "anthropic/claude-sonnet-4")
    monkeypatch.setenv("TEAMWORK_MODEL_ECONOMY", "deepinfra/deepseek-v4")
    assert (
        cli(
            "--project",
            project,
            "model",
            "auto",
            "--apply",
            "--allow-switch",
            "--reason",
            "explicit operator demand",
        )
        == 0
    )
    cfg = engine.load_model_config(root)
    assert cfg["roles"]["ceo"]["allow_premium"] is True
    assert cfg["roles"]["ceo"]["allow_reason"] == "explicit operator demand"
    assert "allow_premium" not in cfg["roles"]["developer"]
