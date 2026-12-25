"""Clean-room unit tests for M9 harness, loop, and graph enhancements (M1-M4)."""

from __future__ import annotations

import json
import os
import subprocess
from contextlib import contextmanager
from pathlib import Path

import pytest

from teamwork import engine, lanes, orchestrator
from teamwork.names import role_identity

AGENTS = ("ceo", "developer-1", "tester-1", "reviewer-1", "reviewer-2")

VALID_PLAN = """# Plan Handoff

## 1. Objective & Non-Goals
Implement widget parsing without modifying unrelated modules.

## 2. Owned Files & Symbol Targets
- `./src/parser.py` (`parse_widget`)
- `tests/unit/test_parser.py`
- `.env.example`

## 3. Atomic Execution Steps
1. Implement `parse_widget` in `src/parser.py`.
2. Add unit tests covering valid and empty inputs.

## 4. Verification Commands
- `pytest -q tests/unit/test_parser.py`

## 5. Re-plan if:
- `src/parser.py` changes on `main`.
"""


def _git(project: Path, *argv: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["git", "-C", str(project), *argv],
        capture_output=True,
        text=True,
        check=False,
    )


def _git_as(project: Path, role: str, *argv: str) -> subprocess.CompletedProcess[str]:
    name, email = role_identity(role)
    return _git(project, "-c", f"user.name={name}", "-c", f"user.email={email}", *argv)


def _team_root(project: Path) -> Path:
    return (
        project / engine.TEAM_ROOT_DIR / engine.TEAMS_SUBDIR / engine.team_slug(project)
    ).resolve()


def _init_git_team(cli, project: Path) -> Path:
    assert cli("--project", project, "init", "--agents", ",".join(AGENTS)) == 0
    return _team_root(project)


def _seed_main_files(project: Path, files: dict[str, str]) -> None:
    assert _git(project, "checkout", "-q", "main").returncode == 0
    for rel, content in files.items():
        target = project / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content, encoding="utf-8")
    assert _git(project, "add", "-A").returncode == 0
    done = _git_as(project, "ceo", "commit", "-q", "-m", "chore(tests): seed baseline tests")
    assert done.returncode == 0, done.stderr


def _lane_tree(project: Path, role: str, task_id: str) -> Path:
    root = _team_root(project)
    for item in engine.parse_tasks(engine.task_file(root, role)):
        if item["id"] == task_id and item.get("worktree"):
            return engine.task_worktree(root, item)
    raise AssertionError(f"no worktree recorded for {role}/{task_id}")


@contextmanager
def _in_tree(path: Path):
    previous = Path.cwd()
    os.chdir(path)
    try:
        yield
    finally:
        os.chdir(previous)


def _start_task_branch(cli, project: Path, role: str, agent: str, task_id: str = "T-0001") -> Path:
    assert cli("--project", project, "task", "add", role, "m9 test task", "--priority", "P0") == 0
    assert cli("--project", project, "task", "next", agent) == 0
    assert cli("--project", project, "branch", "start", "--agent", agent, "--task", task_id) == 0
    return _lane_tree(project, role, task_id)


def _commit_rel(
    cli,
    project: Path,
    role: str,
    tree: Path,
    rel: str,
    content: str,
    task_id: str = "T-0001",
) -> None:
    target = tree / rel
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(content, encoding="utf-8")
    with _in_tree(tree):
        assert (
            cli(
                "--project",
                project,
                "commit",
                "--role",
                role,
                "--task",
                task_id,
                "--type",
                "test",
                "--goal",
                "update test file",
                "--deliverable",
                rel,
                "--why",
                "verify M1 baseline guard",
                "--status",
                "implemented",
                "--result",
                "pytest -q -> 1 passed",
                "--paths",
                rel,
            )
            == 0
        )


def _run_preflight(
    cli, capsys, project: Path, role: str, tree: Path, task_id: str = "T-0001"
) -> tuple[int, str]:
    capsys.readouterr()
    with _in_tree(tree):
        code = cli("--project", project, "preflight", role, task_id)
    return code, capsys.readouterr().out


def _base_tests() -> dict[str, str]:
    return {
        "tests/unit/test_existing.py": (
            "def test_alpha() -> None:\n"
            "    assert 1 == 1\n"
            "\n"
            "def test_beta() -> None:\n"
            "    assert 2 == 2\n"
        ),
        "tests/integration/test_base.py": "def test_flow() -> None:\n    assert True\n",
        "tests/acceptance/test_base.py": "def test_accept() -> None:\n    assert True\n",
    }


@pytest.mark.parametrize(
    "rel,content",
    [
        ("tests/unit/test_new_mod.py", "def test_new() -> None:\n    assert 1 == 1\n"),
        ("tests/integration/test_new_flow.py", "def test_new_flow() -> None:\n    assert True\n"),
        (
            "tests/unit/test_existing.py",
            (
                "def test_alpha() -> None:\n"
                "    assert 1 == 1\n"
                "    assert 3 == 3\n"
                "\n"
                "def test_beta() -> None:\n"
                "    assert 2 == 2\n"
            ),
        ),
        (
            "tests/unit/test_existing.py",
            (
                "def test_alpha_renamed() -> None:\n"
                "    assert 1 == 1\n"
                "\n"
                "def test_beta() -> None:\n"
                "    assert 2 == 2\n"
            ),
        ),
    ],
)
def test_m1_allowed_test_changes_stay_open(cli, project, capsys, rel: str, content: str) -> None:
    """New test files, extra assertions, and 1-to-1 renames stay in the revert lane."""
    _init_git_team(cli, project)
    _seed_main_files(project, _base_tests())
    tree = _start_task_branch(cli, project, "developer", "developer-1")
    _commit_rel(cli, project, "developer", tree, rel, content)
    code, out = _run_preflight(cli, capsys, project, "developer", tree)
    assert code == 0, out
    assert "PREFLIGHT pass @" in out and "10 checks, 0 failed" in out, out
    assert "baseline test tampering" not in out


@pytest.mark.parametrize(
    "rel,content",
    [
        (
            "tests/integration/test_base.py",
            "def test_flow() -> None:\n    assert True\n    assert 1 == 1\n",
        ),
        (
            "tests/acceptance/test_base.py",
            "def test_accept() -> None:\n    assert True\n    assert 2 == 2\n",
        ),
        (
            "tests/unit/test_existing.py",
            (
                "import pytest\n"
                "\n"
                "@pytest.mark.skip(reason='bypass')\n"
                "def test_alpha() -> None:\n"
                "    assert 1 == 1\n"
                "\n"
                "def test_beta() -> None:\n"
                "    assert 2 == 2\n"
            ),
        ),
        (
            "tests/unit/test_existing.py",
            (
                "import pytest\n"
                "\n"
                "@pytest.mark.xfail(reason='hide')\n"
                "def test_alpha() -> None:\n"
                "    assert 1 == 1\n"
                "\n"
                "def test_beta() -> None:\n"
                "    assert 2 == 2\n"
            ),
        ),
        (
            "tests/unit/test_existing.py",
            (
                "import pytest\n"
                "\n"
                "def test_alpha() -> None:\n"
                "    pytest.skip('later')\n"
                "\n"
                "def test_beta() -> None:\n"
                "    assert 2 == 2\n"
            ),
        ),
        (
            "tests/unit/test_existing.py",
            "def test_beta() -> None:\n    assert 2 == 2\n",
        ),
    ],
)
def test_m1_tampering_closes_lane_until_ceo_authorizes(
    cli, project, capsys, monkeypatch, rel: str, content: str
) -> None:
    """Evaluator-suite edits by developer, skip/xfail injections, and test removals close the lane."""
    _init_git_team(cli, project)
    _seed_main_files(project, _base_tests())
    tree = _start_task_branch(cli, project, "developer", "developer-1")
    _commit_rel(cli, project, "developer", tree, rel, content)
    code, out = _run_preflight(cli, capsys, project, "developer", tree)
    assert code != 0, out
    assert "closed" in out and "baseline test tampering" in out, out

    monkeypatch.setenv("TEAMWORK_AGENT", "ceo")
    assert (
        cli(
            "--project",
            project,
            "authorize",
            "developer",
            "T-0001",
            "--reason",
            "CEO approved baseline test adjustment after review",
            "--by",
            "ceo",
        )
        == 0
    )
    code_after, out_after = _run_preflight(cli, capsys, project, "developer", tree)
    assert code_after == 0, out_after
    assert "authorized:" in out_after and "1 failed" not in out_after, out_after


def test_m1_tester_can_edit_preexisting_integration_test(cli, project, capsys) -> None:
    """Tester owns integration tests and can strengthen them without closing the lane."""
    _init_git_team(cli, project)
    _seed_main_files(project, _base_tests())
    tree = _start_task_branch(cli, project, "tester", "tester-1")
    _commit_rel(
        cli,
        project,
        "tester",
        tree,
        "tests/integration/test_base.py",
        "def test_flow() -> None:\n    assert True\n    assert 1 + 1 == 2\n",
    )
    code, out = _run_preflight(cli, capsys, project, "tester", tree)
    assert code == 0, out
    assert "baseline test tampering" not in out and "closed" not in out, out


def test_m2_plan_path_containment_and_packet_isolation(cli, project) -> None:
    """Plan validation blocks escape/secret/ledger paths and isolates task_body to planners."""
    ok, problems, owned = orchestrator.validate_plan_packet(VALID_PLAN)
    assert ok, problems
    assert "src/parser.py" in owned
    assert "tests/unit/test_parser.py" in owned
    assert ".env.example" in owned

    forbidden_paths = (
        "../../etc/passwd",
        "src/../../.env",
        "/etc/passwd",
        ".git/hooks/pre-commit",
        ".env",
        ".env.production",
        "Ledger.jsonl",
        ".tw/Teams/X/Ledger.jsonl.sig",
        ".pi/Teamwork/Teams/X/Ledger.jsonl.sig",
    )
    for bad in forbidden_paths:
        for bullet in (f"- `{bad}`", f"- {bad}"):
            plan = VALID_PLAN.replace("- `./src/parser.py` (`parse_widget`)", bullet)
            ok_bad, bad_problems, bad_owned = orchestrator.validate_plan_packet(plan)
            assert not ok_bad, (bullet, bad_problems, bad_owned)
            assert any(p.startswith("section 2 path ") for p in bad_problems), bad_problems
            assert bad not in bad_owned

    assert cli("--project", project, "init", "--agents", ",".join(AGENTS), "--no-git") == 0
    root = _team_root(project)
    brief_text = "RAW_TASK_BRIEF_SENTINEL " + ("x" * 1600)
    assert (
        cli(
            "--project",
            project,
            "task",
            "add",
            "developer",
            "isolation test",
            "--priority",
            "P0",
            "--body",
            brief_text,
        )
        == 0
    )
    assignment = lanes.Assignment(
        instance="developer-1",
        role="developer",
        task="T-0001",
        title="isolation test",
    )
    planner_pkt = lanes.build_packet(
        root,
        [assignment],
        "L-0001",
        1,
        2,
        10,
        10,
        "opencode",
        "balanced-m",
        "prov",
        phase="plan",
    )
    assert "## Task brief" in planner_pkt
    assert "RAW_TASK_BRIEF_SENTINEL" in planner_pkt
    assert len(brief_text) > orchestrator.TASK_BODY_CLIP_BYTES
    assert brief_text not in planner_pkt

    exec_pkt = lanes.build_packet(
        root,
        [assignment],
        "L-0002",
        1,
        2,
        10,
        10,
        "opencode",
        "economy-m",
        "prov",
        phase="execute",
        plan_text=VALID_PLAN,
    )
    assert "RAW_TASK_BRIEF_SENTINEL" not in exec_pkt
    assert "## Task brief" not in exec_pkt

    delta_pkt = lanes.build_packet(
        root,
        [assignment],
        "L-0003",
        2,
        3,
        10,
        10,
        "opencode",
        "economy-m",
        "prov",
        phase="execute",
        plan_text="",
    )
    assert "RAW_TASK_BRIEF_SENTINEL" not in delta_pkt
    assert "## Task brief" not in delta_pkt


def test_m3_stagnation_detection_and_plan_version_isolation() -> None:
    """Non-shrinking counts (3+) or matching signatures (2+) trigger stagnation inside one plan."""
    stalled, why = orchestrator.check_execution_stagnation(
        [
            {"plan_version": 1, "failure_count": n, "signature": f"s{i}"}
            for i, n in enumerate((12, 7, 4, 4, 4))
        ],
        plan_version=1,
    )
    assert stalled and "4 -> 4 -> 4" in why

    stalled_up, why_up = orchestrator.check_execution_stagnation(
        [
            {"plan_version": 1, "failure_count": n, "signature": f"s{i}"}
            for i, n in enumerate((3, 3, 5))
        ],
        plan_version=1,
    )
    assert stalled_up and "3 -> 3 -> 5" in why_up

    stalled_sig, why_sig = orchestrator.check_execution_stagnation(
        [
            {"plan_version": 1, "failure_count": None, "signature": "failed|boom|abc"},
            {"plan_version": 1, "failure_count": None, "signature": "failed|boom|abc"},
        ],
        plan_version=1,
    )
    assert stalled_sig and "identical failure signature" in why_sig

    assert not orchestrator.check_execution_stagnation(
        [
            {"plan_version": 1, "failure_count": n, "signature": f"s{i}"}
            for i, n in enumerate((12, 7, 4))
        ],
        plan_version=1,
    )[0]
    assert not orchestrator.check_execution_stagnation(
        [
            {"plan_version": 1, "failure_count": 4, "signature": "s1"},
            {"plan_version": 1, "failure_count": 4, "signature": "s2"},
        ],
        plan_version=1,
    )[0]
    assert not orchestrator.check_execution_stagnation(
        [
            {"plan_version": 1, "failure_count": None, "signature": "same"},
            {"plan_version": 2, "failure_count": None, "signature": "same"},
        ],
        plan_version=2,
    )[0]


def test_m3_refresh_stagnation_replans_escalates_and_renders_rejected(cli, project) -> None:
    """Two spinning execute lanes transition to replan, escalate at cap, and render rejected notes."""
    assert cli("--project", project, "init", "--agents", ",".join(AGENTS), "--no-git") == 0
    root = _team_root(project)
    assert (
        cli("--project", project, "task", "add", "developer", "stagnation task", "--priority", "P0")
        == 0
    )
    task_row = engine.parse_tasks(engine.task_file(root, "developer"))[0]
    orchestrator.ensure_state(root, "developer", task_row, "standard", base_rev="aaa")
    ok, probs, _state = orchestrator.record_plan(
        root, "developer", "T-0001", "developer-1", VALID_PLAN, base_rev="aaa"
    )
    assert ok, probs
    state = orchestrator.load_state(root, "developer", "T-0001")
    state["max_replans"] = 2
    orchestrator.save_state(root, "developer", "T-0001", state)

    def finish_execute_lane(run_id: str, note: str, plan_version: int) -> dict:
        log_path = lanes.lanes_dir(root) / f"{run_id}.log"
        log_path.parent.mkdir(parents=True, exist_ok=True)
        log_path.write_text(f"LANE-RESULT: failed {note}\n", encoding="utf-8")
        run = {
            "id": run_id,
            "state": lanes.RUNNING,
            "agent": "developer-1",
            "role": "developer",
            "task": "T-0001",
            "phase": "execute",
            "tier": "executor",
            "plan_version": plan_version,
            "pid": 0,
            "log": str(log_path),
            "provider": "prov",
        }
        lanes.write_run(root, run)
        outcome_path = lanes.run_path(root, run_id).with_suffix(".outcome.json")
        outcome_path.write_text(
            json.dumps({"state": "exited", "exit": 1, "at": "2026-12-25T10:00:00"}),
            encoding="utf-8",
        )
        return lanes.refresh(root, run)

    r1 = finish_execute_lane("L-0001", "4 failed in parser", 1)
    assert not r1.get("exec_stall_replanned")
    assert orchestrator.load_state(root, "developer", "T-0001")["phase"] == "execute"

    r2 = finish_execute_lane("L-0002", "4 failed in parser", 1)
    assert r2.get("exec_stall_replanned") is True
    assert r2.get("next_phase") == "replan"
    replan_state = orchestrator.load_state(root, "developer", "T-0001")
    assert replan_state["phase"] == "replan"
    assert replan_state["rejected"]
    assert "execution stalled:" in replan_state["rejected"][-1]

    for idx in range(10):
        orchestrator.record_rejection(root, "developer", "T-0001", f"dead end {idx} " + ("z" * 260))
    deduped = orchestrator.record_rejection(root, "developer", "T-0001", "repeat note")
    deduped_again = orchestrator.record_rejection(root, "developer", "T-0001", "repeat note")
    assert deduped == deduped_again
    assert len(deduped_again) == orchestrator.MAX_REJECTED_ITEMS
    assert all(len(entry) <= orchestrator.MAX_REJECTED_CHARS for entry in deduped_again)

    planner_pkt = orchestrator.build_planner_packet(
        run_id="L-0003",
        instance="developer-1",
        role="developer",
        task_id="T-0001",
        title="stagnation task",
        cli="teamwork",
        minutes=8,
        tool_budget=10,
        host="opencode",
        model="m",
        provider="prov",
        phase="replan",
        rejected=deduped_again,
    )
    exec_pkt = orchestrator.build_executor_packet(
        run_id="L-0004",
        instance="developer-1",
        role="developer",
        task_id="T-0001",
        title="stagnation task",
        cli="teamwork",
        minutes=8,
        tool_budget=10,
        host="opencode",
        model="m",
        provider="prov",
        plan_text=VALID_PLAN,
        rejected=deduped_again,
    )
    delta_pkt = lanes.build_packet(
        root,
        [
            lanes.Assignment(
                instance="developer-1", role="developer", task="T-0001", title="stagnation task"
            )
        ],
        "L-0005",
        2,
        3,
        10,
        10,
        "opencode",
        "m",
        "prov",
        phase="execute",
        plan_text="",
    )
    for pkt in (planner_pkt, exec_pkt, delta_pkt):
        assert "## Rejected approaches (do not repeat)" in pkt
        assert "repeat note" in pkt

    ok2, probs2, _state2 = orchestrator.record_plan(
        root, "developer", "T-0001", "developer-1", VALID_PLAN, base_rev="aaa"
    )
    assert ok2, probs2
    r3 = finish_execute_lane("L-0006", "5 failed in parser", 2)
    assert not r3.get("exec_stall_replanned")
    r4 = finish_execute_lane("L-0007", "5 failed in parser", 2)
    assert r4.get("exec_stall_replanned") is True
    assert r4.get("next_phase") == "escalated"
    assert orchestrator.load_state(root, "developer", "T-0001")["phase"] == "escalated"


def test_m4_verified_task_efficiency_metrics_and_status(cli, project, capsys) -> None:
    """aggregate_lane_spend tracks spend per verified (role, task) pair and renders in status."""
    assert cli("--project", project, "init", "--agents", ",".join(AGENTS), "--no-git") == 0
    root = _team_root(project)
    assert (
        cli("--project", project, "task", "add", "developer", "dev verified", "--priority", "P0")
        == 0
    )
    assert (
        cli("--project", project, "task", "add", "developer", "dev failed", "--priority", "P0") == 0
    )
    assert (
        cli("--project", project, "task", "add", "tester", "tester verified", "--priority", "P0")
        == 0
    )

    def write_lane(
        run_id: str,
        *,
        role: str,
        task_id: str,
        phase: str,
        tier: str,
        total_tokens: int,
        est_usd: float,
    ) -> None:
        lanes.write_run(
            root,
            {
                "id": run_id,
                "state": lanes.EXITED,
                "role": role,
                "task": task_id,
                "phase": phase,
                "tier": tier,
                "input_tokens": total_tokens,
                "output_tokens": 0,
                "total_tokens": total_tokens,
                "cost_usd": 0.0,
                "estimated_cost_usd": est_usd,
                "cost_tier": "balanced" if tier == "planner" else "economy",
            },
        )

    write_lane(
        "L-0001",
        role="developer",
        task_id="T-0001",
        phase="plan",
        tier="planner",
        total_tokens=200,
        est_usd=0.002,
    )
    write_lane(
        "L-0002",
        role="developer",
        task_id="T-0001",
        phase="execute",
        tier="executor",
        total_tokens=800,
        est_usd=0.001,
    )
    write_lane(
        "L-0003",
        role="developer",
        task_id="T-0002",
        phase="execute",
        tier="executor",
        total_tokens=500,
        est_usd=0.001,
    )
    write_lane(
        "L-0004",
        role="tester",
        task_id="T-0001",
        phase="execute",
        tier="executor",
        total_tokens=500,
        est_usd=0.001,
    )

    empty = orchestrator.aggregate_lane_spend(root)
    assert empty["verified_tasks"] == 0
    assert empty["tokens_per_verified_task"] is None
    assert empty["estimated_cost_per_verified_task"] is None
    assert empty["executor_token_share"] == 0.9

    capsys.readouterr()
    assert cli("--project", project, "orchestrator", "status") == 0
    text_out = capsys.readouterr().out
    assert "tokens_per_verified=n/a" in text_out
    assert "estimated_cost_per_verified_usd=n/a" in text_out
    assert "executor_token_share=0.9" in text_out

    dev_path = engine.task_file(root, "developer")
    dev_rows = engine.parse_tasks(dev_path)
    dev_rows[0]["status"] = "done"
    dev_rows[0]["review"] = "required"
    dev_rows[0]["review_status"] = "passed"
    engine.write_tasks(dev_path, dev_rows, "developer")

    one_verified = orchestrator.aggregate_lane_spend(root)
    assert one_verified["verified_tasks"] == 1
    assert one_verified["tokens_per_verified_task"] == 2000
    assert one_verified["estimated_cost_per_verified_task"] == 0.005

    tester_path = engine.task_file(root, "tester")
    tester_rows = engine.parse_tasks(tester_path)
    tester_rows[0]["status"] = "done"
    tester_rows[0]["review"] = "na"
    engine.write_tasks(tester_path, tester_rows, "tester")

    two_verified = orchestrator.aggregate_lane_spend(root)
    assert two_verified["verified_tasks"] == 2
    assert two_verified["tokens_per_verified_task"] == 1000
    assert two_verified["estimated_cost_per_verified_task"] == 0.0025

    capsys.readouterr()
    assert cli("--project", project, "orchestrator", "status", "--json") == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["spend"]["verified_tasks"] == 2
    assert payload["spend"]["tokens_per_verified_task"] == 1000
    assert payload["spend"]["estimated_cost_per_verified_task"] == 0.0025
    assert payload["spend"]["executor_token_share"] == 0.9
