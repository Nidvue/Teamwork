"""Unit tests for M7 Wave 2A cost-aware orchestrator, discovery, guards, and lifecycle fixes."""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace

from teamwork import (
    audit_checks,
    config,
    costguard,
    engine,
    lanes,
    orchestrator,
)
from teamwork.commands import engine_commands

VALID_PLAN = """# Plan Handoff

## 1. Objective & Non-Goals
Implement widget parser cleanly without changing unrelated CLI flags.

## 2. Owned Files & Symbol Targets
- `src/parser.py` (`parse_widget`)
- `tests/unit/test_parser.py`

## 3. Atomic Execution Steps
1. Add `parse_widget` returning typed records.
2. Add unit tests for empty and valid inputs.

## 4. Verification Commands
- `pytest -q tests/unit/test_parser.py`

## 5. Re-plan if:
- `src/parser.py` changes on `main`.
"""


def _team_root(project: Path) -> Path:
    return (
        project / engine.TEAM_ROOT_DIR / engine.TEAMS_SUBDIR / engine.team_slug(project)
    ).resolve()


def _init(
    cli,
    project: Path,
    agents: str = "ceo,developer-1,developer-2,developer-3,reviewer-1,reviewer-2",
) -> Path:
    assert (
        cli("--project", project, "init", "--agents", agents, "--no-git", "--no-ui", "--no-star")
        == 0
    )
    return _team_root(project)


def test_cost_classification_and_rates() -> None:
    """Three-tier model classifier handles expensive, balanced, economy, and edge cases."""
    for spec in (
        "anthropic/claude-opus-4",
        "opus",
        "openai/o3-pro",
        "openai/o1-pro",
        "openai/gpt-5-pro",
        "openai/gpt-4.5",
        "google/gemini-neon",
        "google/gemini-ultra",
    ):
        assert orchestrator.classify_model_cost(spec) == "expensive", spec
    for spec in (
        "anthropic/claude-haiku-4-5",
        "google/gemini-2.5-flash",
        "openai/gpt-4.1-mini",
        "google/gemini-hydrogen",
        "deepseek/deepseek-chat",
        "deepseek/deepseek-v3",
        "deepinfra/deepseek-ai/deepseek-v4.1-flash",
        "ollama/qwen2.5-coder",
        "local/model",
    ):
        assert orchestrator.classify_model_cost(spec) == "economy", spec
    for spec in (
        "anthropic/claude-sonnet-4-6",
        "google/gemini-carbon",
        "openai/gpt-4.1",
        "openai/gpt-5",
        "google/gemini-2.5-pro",
        "deepseek/deepseek-reasoner",
        "openai/o3-mini",
        "openai/o4-mini",
        "custom/unknown-planner",
    ):
        assert orchestrator.classify_model_cost(spec) == "balanced", spec
    assert (
        orchestrator.estimated_rate_per_1m("economy")[0]
        < orchestrator.estimated_rate_per_1m("balanced")[0]
    )
    assert (
        orchestrator.estimated_rate_per_1m("balanced")[0]
        < orchestrator.estimated_rate_per_1m("expensive")[0]
    )


def test_offline_discovery_across_hosts_and_no_expensive_autoselect(
    cli, project: Path, tmp_path: Path, monkeypatch
) -> None:
    """Offline discovery covers all hosts, auth files, TEAMWORK_OFFLINE=1, and blocks expensive defaults."""
    root = _init(cli, project)
    fake_home = tmp_path / "home"
    fake_home.mkdir()
    monkeypatch.setenv("HOME", str(fake_home))
    monkeypatch.setenv("TEAMWORK_OFFLINE", "1")
    for var in (
        "TEAMWORK_MODEL_PLANNER",
        "TEAMWORK_MODEL_EXECUTOR",
        "TEAMWORK_MODEL_STRONG",
        "TEAMWORK_MODEL_ECONOMY",
        "TEAMWORK_LANE_CMD",
        "AGY_MODEL",
        "AGY_EXECUTOR_MODEL",
        "ANTHROPIC_MODEL",
        "OPENAI_MODEL",
        "CODEX_MODEL",
        "GEMINI_MODEL",
        "OPENCODE_MODEL",
        "PI_MODEL",
        "AIDER_MODEL",
        "CURSOR_MODEL",
        "DEEPSEEK_API_KEY",
        "ANTHROPIC_API_KEY",
        "OPENAI_API_KEY",
        "GEMINI_API_KEY",
        "GOOGLE_API_KEY",
        "OLLAMA_HOST",
    ):
        monkeypatch.delenv(var, raising=False)

    unk = orchestrator.discover_available_models(root, host="unknown")
    assert (unk["planner"], unk["executor"]) == ("", "")

    monkeypatch.setenv("TEAMWORK_LANE_CMD", "python fake.py {packet}")
    blind = orchestrator.discover_available_models(root, host="claude")
    assert (blind["planner"], blind["executor"]) == ("", "")
    assert blind["source"] == "model-blind-launcher"
    monkeypatch.delenv("TEAMWORK_LANE_CMD")

    monkeypatch.setattr(orchestrator.shutil, "which", lambda _name: "/usr/bin/fake")
    for host_name, exp_p, exp_e in (
        ("antigravity", "google/gemini-carbon", "google/gemini-hydrogen"),
        ("agy", "google/gemini-carbon", "google/gemini-hydrogen"),
        ("claude", "anthropic/claude-sonnet-4-6", "anthropic/claude-haiku-4-5"),
        ("codex", "openai/gpt-4.1", "openai/gpt-4.1-mini"),
        ("gemini", "google/gemini-2.5-pro", "google/gemini-2.5-flash"),
    ):
        found = orchestrator.discover_available_models(root, host=host_name)
        assert found["planner"] == exp_p, host_name
        assert found["executor"] == exp_e, host_name
        assert found["offline"] is True

    monkeypatch.setenv("ANTHROPIC_MODEL", "anthropic/claude-opus-4")
    no_exp = orchestrator.discover_available_models(root, host="claude", allow_expensive=False)
    assert "opus" not in no_exp["planner"]
    assert no_exp["planner"] == "anthropic/claude-sonnet-4-6"
    with_exp = orchestrator.discover_available_models(root, host="claude", allow_expensive=True)
    assert with_exp["planner"] == "anthropic/claude-opus-4"
    monkeypatch.delenv("ANTHROPIC_MODEL")

    auth_file = (
        root / config.DIR_RUNTIME / "AgentAuth" / ".local" / "share" / "opencode" / "auth.json"
    )
    auth_file.parent.mkdir(parents=True, exist_ok=True)
    auth_file.write_text(json.dumps({"deepseek": {"type": "api"}}), encoding="utf-8", newline="\n")
    oc = orchestrator.discover_available_models(root, host="opencode")
    assert oc["planner"] == "deepseek/deepseek-reasoner"
    assert oc["executor"] == "deepseek/deepseek-chat"
    monkeypatch.setenv("OLLAMA_HOST", "http://127.0.0.1:11434")
    pi_found = orchestrator.discover_available_models(root, host="pi")
    assert "ollama/qwen2.5-coder" in pi_found["candidates"]


def test_top_level_settings_keys_and_env_enum_casing(cli, project: Path, monkeypatch) -> None:
    """Top-level Settings.json keys apply cleanly and config._env_enum accepts uppercase CTO."""
    root = _init(cli, project)
    for key in (
        "TEAMWORK_ORCHESTRATOR",
        "TEAMWORK_PLAN_MINUTES",
        "TEAMWORK_PLAN_TOOL_BUDGET",
        "TEAMWORK_MAX_REPLANS",
        "TEAMWORK_ALLOW_EXPENSIVE",
        "TEAMWORK_MAX_EXPENSIVE_RUNS",
        "TEAMWORK_MAX_PLANNER_SHARE",
    ):
        monkeypatch.delenv(key, raising=False)
    (root / config.F_SETTINGS).write_text(
        json.dumps(
            {
                "OrchestratorMode": "two-phase",
                "PlanMinutes": 12,
                "PlanToolBudget": 14,
                "MaxReplans": 3,
                "AllowExpensive": True,
                "MaxExpensiveRuns": 2,
                "MaxPlannerTokenShare": 0.4,
            }
        ),
        encoding="utf-8",
        newline="\n",
    )
    cfg = orchestrator.load_orchestrator_config(root)
    assert cfg["mode"] == "two-phase"
    assert cfg["plan_minutes"] == 12
    assert cfg["plan_tool_budget"] == 14
    assert cfg["max_replans"] == 3
    assert cfg["allow_expensive"] is True
    assert cfg["max_expensive_runs"] == 2
    assert cfg["max_planner_share"] == 0.4

    monkeypatch.setenv("TEAMWORK_MEMORY_ARBITER", "CTO")
    assert config._env_enum("TEAMWORK_MEMORY_ARBITER", "ceo", config.TRIBUNAL) == "cto"


def test_tier_guard_per_task_spend_and_audit_expensive_executor(
    cli, project: Path, monkeypatch, capsys
) -> None:
    """aggregate_lane_spend tracks per-task/tier stats; evaluate_tier_guard downgrades; audit flags expensive executor."""
    root = _init(cli, project)
    lanes.write_run(
        root,
        {
            "id": "L-0001",
            "agent": "Developer-1",
            "role": "developer",
            "task": "T-0001",
            "phase": "plan",
            "tier": "planner",
            "model": "claude-opus-4",
            "provider": "anthropic",
            "input_tokens": 1000,
            "output_tokens": 500,
            "total_tokens": 1500,
            "cost_usd": 0.0,
            "state": lanes.EXITED,
        },
    )
    lanes.write_run(
        root,
        {
            "id": "L-0002",
            "agent": "Developer-2",
            "role": "developer",
            "task": "T-0002",
            "phase": "execute",
            "tier": "executor",
            "model": "deepseek-chat",
            "provider": "deepseek",
            "input_tokens": 400,
            "output_tokens": 100,
            "total_tokens": 500,
            "cost_usd": 0.0,
            "state": lanes.EXITED,
        },
    )
    totals = orchestrator.aggregate_lane_spend(root)
    assert totals["planner_runs"] == 1
    assert totals["expensive_runs"] == 1
    assert totals["planner_tokens"] == 1500
    assert totals["expensive_tokens"] == 1500
    assert totals["estimated_cost_usd"] > 0.0
    assert totals["by_task"]["T-0001"]["total_tokens"] == 1500
    assert totals["by_task"]["T-0002"]["total_tokens"] == 500

    tok_t2, usd_ms = costguard.effective_spend(root, task_id="T-0002")
    assert tok_t2 == 500
    assert usd_ms == totals["estimated_cost_usd"]

    exp_guard = costguard.evaluate_tier_guard(
        root, "planner", "anthropic/claude-opus-4", max_expensive_runs=1
    )
    assert exp_guard.action == "downgrade"
    assert exp_guard.downgrade_tier == "balanced"

    share_guard = costguard.evaluate_tier_guard(
        root, "planner", "anthropic/claude-sonnet-4-6", max_planner_share=0.5
    )
    assert share_guard.action == "downgrade"
    assert share_guard.downgrade_tier == "economy"

    monkeypatch.setenv("TEAMWORK_MODEL_EXECUTOR", "anthropic/claude-opus-4")
    monkeypatch.delenv("TEAMWORK_ALLOW_EXPENSIVE", raising=False)
    assert audit_checks._audit_premium_lane_without_explicit_allow(root, [], None) >= 1
    assert "expensive-executor-without-allow" in capsys.readouterr().out

    monkeypatch.setenv("TEAMWORK_ALLOW_EXPENSIVE", "1")
    assert audit_checks._audit_premium_lane_without_explicit_allow(root, [], None) == 0


def test_enable_refuses_expensive_executor_disable_preserves_pins_and_plan_validate(
    cli, project: Path, tmp_path: Path, capsys
) -> None:
    """enable refuses expensive executor without --allow-expensive; disable only reverts managed entries; bare --validate preserves plan_version."""
    root = _init(cli, project, agents="ceo,developer-1,technical-writer,reviewer-1,reviewer-2")
    assert (
        cli(
            "--project",
            project,
            "model",
            "set",
            "developer-1",
            "--provider",
            "deepseek",
            "--model",
            "deepseek-chat",
        )
        == 0
    )
    assert (
        cli(
            "--project",
            project,
            "orchestrator",
            "enable",
            "--planner",
            "anthropic/claude-sonnet-4-6",
            "--executor",
            "anthropic/claude-opus-4",
            "--allow-switch",
            "--reason",
            "bad test",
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
            "anthropic/claude-sonnet-4-6",
            "--executor",
            "deepseek/deepseek-chat",
            "--allow-switch",
            "--reason",
            "m7 test",
        )
        == 0
    )
    capsys.readouterr()
    assert cli("--project", project, "orchestrator", "status", "--json") == 0
    status_data = json.loads(capsys.readouterr().out)
    assert status_data["cost_tier"]["planner"] == "balanced"
    assert status_data["cost_tier"]["executor"] == "economy"
    assert "discovery_source" in status_data
    assert "spend" in status_data

    assert cli("--project", project, "orchestrator", "disable", "--reason", "rollback test") == 0
    models = engine.load_model_config(root)
    assert "developer" not in models["roles"]
    assert models["agents"]["Developer-1"]["model"] == "deepseek-chat"

    plan_file = tmp_path / "plan.md"
    plan_file.write_text(VALID_PLAN, encoding="utf-8", newline="\n")
    assert (
        cli(
            "--project",
            project,
            "orchestrator",
            "plan",
            "technical-writer",
            "T-0001",
            "--file",
            str(plan_file),
            "--validate",
        )
        == 0
    )
    state_v1 = orchestrator.load_state(root, "technical-writer", "T-0001")
    assert state_v1["plan_version"] == 1
    assert "TechnicalWriter" in state_v1["plan_path"]
    assert (
        cli(
            "--project",
            project,
            "orchestrator",
            "plan",
            "technical-writer",
            "T-0001",
            "--validate",
        )
        == 0
    )
    assert orchestrator.load_state(root, "technical-writer", "T-0001")["plan_version"] == 1

    oversized = VALID_PLAN + ("x" * orchestrator.MAX_PLAN_PACKET_BYTES)
    ok_big, probs_big, _ = orchestrator.validate_plan_packet(oversized)
    assert ok_big is False
    assert any(str(orchestrator.MAX_PLAN_PACKET_BYTES) in p for p in probs_big)


def test_replan_baseline_skip_plan_and_packet_enrichment(cli, project: Path) -> None:
    """plan_review_fails avoids skipping plan v2; unbranched docs skip planning; packets are enriched."""
    root = _init(cli, project)
    assert cli("--project", project, "task", "add", "developer", "implement parser") == 0
    tasks = engine.parse_tasks(engine.task_file(root, "developer"))
    tasks[0]["review_fails"] = 2
    engine.write_tasks(engine.task_file(root, "developer"), tasks, "developer")
    ok, _, v2 = orchestrator.record_plan(root, "developer", "T-0001", "Developer-1", VALID_PLAN)
    assert ok is True
    assert v2["plan_review_fails"] == 2
    assert orchestrator.should_trigger_replan(root, {"review_fails": 2}, v2) == (False, "")
    assert orchestrator.should_trigger_replan(root, {"review_fails": 3}, v2)[0] is True

    assert (
        orchestrator.should_skip_plan("standard", {"title": "update guide", "area": "docs"}) is True
    )
    assert (
        orchestrator.should_skip_plan("standard", {"title": "update guide", "tags": "prose"})
        is True
    )
    assert (
        orchestrator.should_skip_plan(
            "standard", {"title": "document CLI"}, role="technical-writer"
        )
        is True
    )
    assert (
        orchestrator.should_skip_plan(
            "deep", {"title": "security docs", "area": "docs", "tags": "security"}
        )
        is False
    )

    planner_pkt = orchestrator.build_planner_packet(
        run_id="L-0001",
        instance="Developer-1",
        role="developer",
        task_id="T-0001",
        title="implement parser",
        cli="teamwork",
        minutes=8,
        tool_budget=10,
        host="pi",
        model="claude-sonnet-4-6",
        provider="anthropic",
        workspace="/ws",
        project="/proj",
        engine_note="branch engine active",
        sandbox_lines=["Sandbox: bwrap"],
        task_body="A" * 2000,
        owned_files=["src/parser.py"],
        open_lessons=["## Open lessons", "L-0001: check empty"],
        message_lines=["## Messages", "- M-0001"],
    )
    assert "Workspace: `/ws`." in planner_pkt
    assert "branch engine active" in planner_pkt
    assert "Sandbox: bwrap" in planner_pkt
    assert "A" * 1200 in planner_pkt and "A" * 1201 not in planner_pkt
    assert "L-0001: check empty" in planner_pkt
    assert "- M-0001" in planner_pkt

    exec_pkt = orchestrator.build_executor_packet(
        run_id="L-0002",
        instance="Developer-1",
        role="developer",
        task_id="T-0001",
        title="implement parser",
        cli="teamwork",
        minutes=25,
        tool_budget=16,
        host="pi",
        model="deepseek-chat",
        provider="deepseek",
        plan_text=VALID_PLAN,
        owned_files=["src/parser.py"],
        workspace="/ws",
        project="/proj",
    )
    assert "## Files you own" not in exec_pkt
    assert "teamwork preflight developer T-0001 --run" in exec_pkt


def test_attempts_scoping_escalated_cap_planner_stall_single_unit_and_full_log_scan(
    cli, project: Path, tmp_path: Path, monkeypatch
) -> None:
    """Verify D1 HIGH-1, HIGH-5, HIGH-6, MEDIUM-7, MEDIUM-11, MEDIUM-13, and D3 L-4."""
    root = _init(cli, project)
    assert cli("--project", project, "task", "add", "developer", "code unit one") == 0
    assert cli("--project", project, "task", "add", "developer", "code unit two") == 0
    tasks = engine.parse_tasks(engine.task_file(root, "developer"))
    tasks[0]["status"] = "doing"
    tasks[0]["claimed_by"] = "Developer-1"
    engine.write_tasks(engine.task_file(root, "developer"), tasks, "developer")

    orchestrator.save_orchestrator_config(
        root,
        {
            "enabled": True,
            "mode": "two-phase",
            "planner": "anthropic/claude-sonnet-4-6",
            "executor": "deepseek/deepseek-chat",
            "allow_reason": "lifecycle test",
        },
    )
    orchestrator.record_plan(root, "developer", "T-0001", "Developer-1", VALID_PLAN)
    lanes.write_run(
        root,
        {
            "id": "L-0001",
            "agent": "Developer-1",
            "role": "developer",
            "task": "T-0001",
            "phase": "plan",
            "tier": "planner",
            "plan_version": 0,
            "attempt": 2,
            "attempts": 2,
            "state": lanes.EXITED,
        },
    )
    assert lanes.reconcile_stalled(root, attempts=2) == []

    orchestrator.transition_handoff(root, "developer", "T-0001", "escalated", reason="cap")
    esc_pkt = lanes.build_packet(
        root,
        [lanes.Assignment("Developer-1", "developer", "T-0001", "code unit one")],
        "L-0002",
        1,
        2,
        25,
        16,
        "pi",
        "claude-sonnet-4-6",
        "anthropic",
        phase="escalated",
        plan_text=VALID_PLAN,
        touch_by="",
    )
    assert "## Frozen plan" in esc_pkt
    for idx in (2, 3):
        lanes.write_run(
            root,
            {
                "id": f"L-000{idx}",
                "agent": "Developer-1",
                "role": "developer",
                "task": "T-0001",
                "phase": "escalated",
                "tier": "planner",
                "plan_version": 1,
                "attempt": 1,
                "state": lanes.EXITED,
            },
        )
    assert (
        lanes.spawn(
            root,
            [lanes.Assignment("Developer-1", "developer", "T-0001", "code unit one")],
        )
        == {}
    )

    grouped = lanes.group_launches(
        [
            lanes.Assignment("Developer-1", "developer", "T-0001", "code unit one"),
            lanes.Assignment("Developer-1", "developer", "T-0002", "code unit two"),
        ],
        root=root,
    )
    assert len(grouped) == 1 and len(grouped[0]) == 1

    orchestrator.ensure_state(
        root, "developer", {"id": "T-0002", "title": "code unit two"}, "standard"
    )
    for idx, run_id in enumerate(("L-0010", "L-0011"), start=1):
        log_file = lanes.log_path(root, "Developer-2", run_id)
        log_file.parent.mkdir(parents=True, exist_ok=True)
        log_file.write_text("no freeze\nLANE-RESULT: ok done\n", encoding="utf-8", newline="\n")
        run_file = lanes.run_path(root, run_id)
        run = {
            "id": run_id,
            "agent": "Developer-2",
            "role": "developer",
            "task": "T-0002",
            "phase": "plan",
            "tier": "planner",
            "plan_version": 0,
            "attempt": idx,
            "state": lanes.RUNNING,
            "log": str(log_file),
            "packet": "",
        }
        lanes.write_run(root, run)
        lanes.lanerun.outcome_path(run_file).write_text(
            json.dumps({"state": "exited", "exit": 0, "at": "2026-12-20T12:00:00", "seconds": 1.0}),
            encoding="utf-8",
            newline="\n",
        )
        lanes.refresh(root, run)
    assert orchestrator.load_state(root, "developer", "T-0002")["phase"] == "escalated"

    big_log = tmp_path / "big.log"
    early = json.dumps({"input_tokens": 111, "output_tokens": 22}) + "\n"
    pad = "x" * 70000 + "\n"
    late = json.dumps({"input_tokens": 333, "output_tokens": 44, "cost_usd": 0.05}) + "\n"
    big_log.write_text(early + pad + late, encoding="utf-8", newline="\n")
    usage = orchestrator.estimate_tokens_and_cost_from_file(
        400, big_log, tier="planner", model="claude-sonnet-4-6"
    )
    assert usage["log_bytes"] == big_log.stat().st_size
    assert usage["input_tokens"] == 444
    assert usage["output_tokens"] == 66
    assert usage["tokens_estimated"] is False

    (root / config.F_SETTINGS).write_text(
        json.dumps({"PulseMode": "auto"}), encoding="utf-8", newline="\n"
    )
    assert lanes.measure(root).free_slots == config.DEFAULT_PROVIDER_LIMITS["default"]

    assert lanes.HOST_BINARIES["agy"] == "agy"
    assert lanes.HOST_BINARIES["aider"] == "aider"
    assert "--message" in lanes._builtin_argv(
        "aider", "aider", "hello", "gpt-4.1-mini", "openai", ""
    )
    assert engine.detect_agent_host({"TEAMWORK_AGENT_HOST": "agy"}) == "antigravity"
    assert engine.detect_agent_host({"AIDER_MODEL": "openai/gpt-4.1-mini"}) == "aider"
    assert engine.host_default(
        {"TEAMWORK_AGENT_HOST": "claude", "PI_MODEL": "wrong", "ANTHROPIC_MODEL": "right"}
    ) == (
        "ANTHROPIC_MODEL",
        "right",
    )
    assert "deepseek" in engine.ECONOMY_PROVIDERS
    assert engine._split_command_tokens is not None

    seen_ns: list[SimpleNamespace] = []
    real_init = engine.cmd_init

    def fake_init(ns):
        seen_ns.append(ns)
        return real_init(ns)

    monkeypatch.setattr(engine, "cmd_init", fake_init)
    assert engine_commands.cmd_selftest(SimpleNamespace()) == 0
    assert seen_ns and seen_ns[0].no_ui is True and seen_ns[0].no_star is True
