"""Unit tests for M6 token economy, delta packets, StartHere trims, preflight cache, credits, and telemetry."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

from tests.gitenv import child_env

from teamwork import config, engine, lanerun, lanes, orchestrator, roster


def _team_root(project: Path) -> Path:
    return (
        project / engine.TEAM_ROOT_DIR / engine.TEAMS_SUBDIR / engine.team_slug(project)
    ).resolve()


def _init(
    cli, project: Path, agents: str = "ceo,developer-1,developer-2,tester-1,reviewer-1"
) -> Path:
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


def test_delta_retry_rework_and_executor_packets_are_compact_and_deduplicated(
    cli, project: Path
) -> None:
    """Attempt-1 omits StartHere.md and deduplicates injected IDs; retry/rework/executor stay compact."""
    root = _init(cli, project)
    assert cli("--project", project, "task", "add", "developer", "validator update") == 0
    assert cli("--project", project, "task", "add", "developer", "second unit") == 0
    assert (
        cli(
            "--project",
            project,
            "lesson",
            "add",
            "--by",
            "Developer-1",
            "--mistake",
            "forgot validator empty check",
            "--cause",
            "skipped boundary test",
            "--rule",
            "always test empty validator input",
            "--evidence",
            "pytest @abc1234 -> 1 failed",
        )
        == 0
    )
    assert (
        cli(
            "--project",
            project,
            "remember",
            "Developer-1",
            "validator checks run before commit",
            "--key",
            "validator-note",
        )
        == 0
    )
    tasks = engine.parse_tasks(engine.task_file(root, "developer"))
    tasks[0]["files"] = "src/a.py"
    tasks[0]["findings"] = "scope: src/a.py | missing empty input check"
    tasks[1]["files"] = "src/b.py"
    engine.write_tasks(engine.task_file(root, "developer"), tasks, "developer")

    full_pkt = lanes.build_packet(
        root,
        [
            lanes.Assignment("Developer-1", "developer", "T-0001", "validator update"),
            lanes.Assignment("Developer-1", "developer", "T-0002", "second unit"),
        ],
        "L-0001",
        1,
        2,
        25,
        16,
        "pi",
        "",
        "default",
        touch_by="",
    )
    assert "StartHere.md" not in full_pkt
    assert "- src/a.py" in full_pkt and "- src/b.py" in full_pkt
    pack_marker = full_pkt.split("## Memory pack for this assignment (injected)", 1)[-1]
    pack_body = (
        pack_marker.split("# memory pack for", 1)[-1]
        if "# memory pack for" in pack_marker
        else pack_marker
    )
    assert "L-0001:" not in pack_body

    log_file = lanes.log_path(root, "Developer-1", "L-0001")
    log_file.parent.mkdir(parents=True, exist_ok=True)
    log_file.write_text("FAILED tests/test_a.py::test_empty\n", encoding="utf-8", newline="\n")
    run_file = lanes.run_path(root, "L-0001")
    run_file.parent.mkdir(parents=True, exist_ok=True)
    run_file.write_text(
        json.dumps({"id": "L-0001", "agent": "Developer-1", "state": "failed", "exit": 1}) + "\n",
        encoding="utf-8",
        newline="\n",
    )

    retry_pkt = lanes.build_packet(
        root,
        [
            lanes.Assignment(
                "Developer-1",
                "developer",
                "T-0001",
                "validator update",
                attempt=2,
                source_run="L-0001",
            )
        ],
        "L-0002",
        2,
        2,
        25,
        16,
        "pi",
        "",
        "default",
        touch_by="",
    )
    assert len(retry_pkt.encode("utf-8")) < len(full_pkt.encode("utf-8"))
    assert "## Why this came back: the unit, not the batch" in retry_pkt
    assert "- fix src/a.py and nothing else." in retry_pkt
    assert "## Retry delta (from L-0001, attempt 1)" in retry_pkt
    assert "state=failed" in retry_pkt
    assert "FAILED tests/test_a.py::test_empty" in retry_pkt
    assert "LANE-RESULT:" in retry_pkt
    assert "## Read first, in this order" not in retry_pkt

    exec_pkt = lanes.build_packet(
        root,
        [lanes.Assignment("Developer-1", "developer", "T-0001", "validator update")],
        "L-0003",
        1,
        2,
        25,
        16,
        "pi",
        "deepseek-v4",
        "deepinfra",
        phase="execute",
        plan_text="## 1. Objective & Non-Goals\nMinimal change.\n",
        touch_by="",
    )
    assert len(exec_pkt.encode("utf-8")) < len(full_pkt.encode("utf-8"))
    assert "## Frozen plan" in exec_pkt
    assert "LANE-RESULT: <ok|replan|blocked|failed>" in exec_pkt


def test_print_only_leaves_ledger_memory_and_next_id_unmutated(cli, project: Path) -> None:
    """Option (b): --print writes preview Runs/L-*.md without mutating ledger, memory, or .next_id."""
    root = _init(cli, project)
    assert cli("--project", project, "task", "add", "developer", "preview task") == 0
    assert (
        cli(
            "--project",
            project,
            "remember",
            "Developer-1",
            "preview note about validator",
            "--key",
            "preview-key",
        )
        == 0
    )
    ledger_before = engine.ledger_path(root).read_text(encoding="utf-8")
    short_before = (engine.role_dir(root, "developer") / config.F_SHORT).read_text(encoding="utf-8")
    assert (
        cli(
            "--project",
            project,
            "lane",
            "start",
            "--agent",
            "developer-1",
            "--task",
            "T-0001",
            "--print",
        )
        == 0
    )
    assert Path(lanes.packet_path(root, "Developer-1", "L-0001")).is_file()
    assert engine.ledger_path(root).read_text(encoding="utf-8") == ledger_before
    assert (engine.role_dir(root, "developer") / config.F_SHORT).read_text(
        encoding="utf-8"
    ) == short_before
    assert not (lanes.lanes_dir(root) / ".next_id").exists()


def test_start_here_compact_and_charter_auto_refresh(cli, project: Path, monkeypatch) -> None:
    """StartHere.md fixes stale rules and stays compact; scaffold_role refreshes unmodified charters only."""
    root = _init(cli, project)
    monkeypatch.setattr(roster._resources, "self_invocation", lambda: "teamwork")
    brief = roster.start_here(
        "Developer-1", "developer", root, engine.docs_dir(root), set(config.ROLE_PARENT)
    )
    assert len(brief.encode("utf-8")) < 1600, len(brief.encode("utf-8"))
    assert "different* Reviewer merges" not in brief
    assert "pr open" in brief
    assert "LANE-RESULT:" in brief
    assert "never your own or the author's" in brief

    charter = engine.role_dir(root, "developer") / config.F_ROLE
    text = charter.read_text(encoding="utf-8")
    assert "<!-- charter-sha256: " in text

    stale = roster._stamp_charter("# Role: Developer\n\nOld bundled text.\n")
    charter.write_text(stale, encoding="utf-8", newline="\n")
    roster.scaffold_role(root, "developer", set(config.ROLE_PARENT))
    assert "Old bundled text." not in charter.read_text(encoding="utf-8")

    custom = charter.read_text(encoding="utf-8") + "\nCustom team note.\n"
    charter.write_text(custom, encoding="utf-8", newline="\n")
    roster.scaffold_role(root, "developer", set(config.ROLE_PARENT))
    assert "Custom team note." in charter.read_text(encoding="utf-8")


def test_load_compact_and_since_epoch_and_harness_budget_note(cli, project: Path, capsys) -> None:
    """load --compact trims output, --since-epoch returns unchanged delta, harness budget notes StartHere."""
    _init(cli, project)
    capsys.readouterr()
    assert cli("--project", project, "load", "Developer-1") == 0
    full_out = capsys.readouterr().out
    assert cli("--project", project, "load", "Developer-1", "--compact", "--since-epoch") == 0
    compact_out = capsys.readouterr().out
    assert len(compact_out.encode("utf-8")) < len(full_out.encode("utf-8"))
    assert cli("--project", project, "load", "Developer-1", "--since-epoch") == 0
    unchanged = capsys.readouterr().out
    assert "unchanged since seq" in unchanged
    assert len(unchanged.encode("utf-8")) < 200

    assert cli("--project", project, "harness", "budget") == 0
    budget_out = capsys.readouterr().out
    assert "StartHere.md avg" in budget_out


def test_preflight_cache_reused_and_surfaced_in_review_packet(cli, project: Path) -> None:
    """A green preflight --run verdict caches per revision+gateid and surfaces in review_packet."""
    _git(project, "init", "-q", "-b", "main")
    (project / ".gitignore").write_text(".tw/\n.pi/\n", encoding="utf-8", newline="\n")
    (project / "README.md").write_text("base\n", encoding="utf-8", newline="\n")
    _git(project, "add", ".")
    _git(project, "commit", "-qm", "base")
    root = _init(cli, project)
    marker = project / "gate-count.txt"
    script = project / "count_gate.py"
    script.write_text(
        "from pathlib import Path\n"
        f"p = Path({str(marker)!r})\n"
        "n = int(p.read_text()) if p.exists() else 0\n"
        "p.write_text(str(n + 1))\n",
        encoding="utf-8",
        newline="\n",
    )
    (root / config.F_SETTINGS).write_text(
        json.dumps({"PreflightCommand": f"{sys.executable} {script}"}),
        encoding="utf-8",
        newline="\n",
    )
    assert cli("--project", project, "task", "add", "developer", "cached gate task") == 0
    _git(project, "checkout", "-q", "-b", "developer/T-0001")
    (project / "README.md").write_text("base\nchange\n", encoding="utf-8", newline="\n")
    _git(project, "add", "README.md")
    _git(
        project,
        "commit",
        "-qm",
        "feat(docs): update readme\n\n"
        "Role: developer\nProducers: developer\nGoal: test cache\n"
        "Deliverable: README.md\nWhy: verify preflight cache\n"
        "Status: green\nResult: pass @base -> ok",
    )
    head = _git(project, "rev-parse", "--short", "HEAD")
    tasks = engine.parse_tasks(engine.task_file(root, "developer"))
    tasks[0]["branch"] = "developer/T-0001"
    tasks[0]["base"] = "main"
    tasks[0]["claimed_by"] = "Developer-1"
    tasks[0]["evidence"] = f"pytest @{head} -> 1 passed"
    engine.write_tasks(engine.task_file(root, "developer"), tasks, "developer")

    first = engine.run_preflight(root, "developer", tasks[0], run_gate=True)
    assert not first.failed, [c.detail for c in first.failed]
    assert marker.read_text(encoding="utf-8") == "1"
    second = engine.run_preflight(root, "developer", tasks[0], run_gate=True)
    assert not second.failed
    assert marker.read_text(encoding="utf-8") == "1"
    gate = next(c for c in second.checks if c.name == "gate")
    assert "(cached)" in gate.detail

    pkt = engine.review_packet(root, "developer", tasks[0])
    assert f"- preflight: PF-{first.digest} @{first.short_revision}" in pkt
    tasks[0]["review_fails"] = 1
    rework_pkt = engine.review_packet(root, "developer", tasks[0])
    assert "- checklist:" not in rework_pkt


def test_reviewer_self_credit_blocked_sibling_allowed_and_clipped_lookups(
    cli, project: Path, capsys
) -> None:
    """Reviewer credits are blocked; sibling Developer-2 credits pass; tests list clips; role/T-id resolves."""
    _git(project, "init", "-q", "-b", "main")
    (project / ".gitignore").write_text(".tw/\n.pi/\n", encoding="utf-8", newline="\n")
    (project / "README.md").write_text("base\n", encoding="utf-8", newline="\n")
    _git(project, "add", ".")
    _git(project, "commit", "-qm", "base")
    root = _init(cli, project)
    _git(project, "checkout", "-q", "-b", "work")
    (project / "README.md").write_text("base\nfixed\n", encoding="utf-8", newline="\n")
    _git(project, "add", "README.md")
    _git(project, "commit", "-qm", "fix")
    head = _git(project, "rev-parse", "--short", "HEAD")

    assert cli("--project", project, "task", "add", "developer", "credit check") == 0
    tasks = engine.parse_tasks(engine.task_file(root, "developer"))
    tasks[0]["claimed_by"] = "Developer-1"
    tasks[0]["branch"] = "work"
    tasks[0]["base"] = "main"
    tasks[0]["status"] = "review"
    tasks[0]["self_check"] = "passed"
    engine.write_tasks(engine.task_file(root, "developer"), tasks, "developer")

    for layer, area, by in (
        ("unit", "sib", "Developer-2"),
        ("acceptance", "rev", "Reviewer-1"),
    ):
        assert cli("--project", project, "tests", "add", "--layer", layer, "--area", area) == 0
        recs = engine.parse_tests(engine.tests_path(root))
        rec_id = [r["id"] for r in recs if r["area"] == area][0]
        assert (
            cli(
                "--project",
                project,
                "tests",
                "run",
                rec_id,
                "--by",
                by,
                "--result",
                "pass",
                "--rev",
                head,
                "--evidence",
                f"pytest @{head} -> 5 passed",
            )
            == 0
        )

    credits, _stale, _ctx = engine.creditable_tests(
        root, "developer", tasks[0], reviewer="Reviewer-1"
    )
    credit_ids = [r["id"] for r in credits]
    assert "TS-0001" in credit_ids
    assert "TS-0002" in credit_ids
    assert cli("--project", project, "tests", "add", "--layer", "unit", "--area", "auth") == 0
    recs = engine.parse_tests(engine.tests_path(root))
    auth_id = [r["id"] for r in recs if r["area"] == "auth"][0]
    assert (
        cli(
            "--project",
            project,
            "tests",
            "run",
            auth_id,
            "--by",
            "Developer-1",
            "--result",
            "pass",
            "--rev",
            head,
            "--evidence",
            f"pytest @{head} -> 5 passed",
        )
        == 0
    )
    assert (
        "author"
        in engine.credit_refusal(
            root, "developer", tasks[0], auth_id, reviewer="Reviewer-1"
        ).lower()
    )

    capsys.readouterr()
    assert cli("--project", project, "tests", "list") == 0
    compact = capsys.readouterr().out
    assert "evidence:" not in compact
    assert f"rev={head}" in compact
    assert cli("--project", project, "tests", "list", "--full", "--area", "sib", "--rev", head) == 0
    expanded = capsys.readouterr().out
    assert "TS-0001" in expanded and "TS-0002" not in expanded
    assert "evidence:" in expanded

    archive = engine.archive_path(root)
    archive.parent.mkdir(parents=True, exist_ok=True)
    archive.write_text(
        "# Archive\n\n## T-0001 (developer) credit check\n- ok\n", encoding="utf-8", newline="\n"
    )
    capsys.readouterr()
    assert cli("--project", project, "archive", "--task", "developer/T-0001") == 0
    assert "T-0001 (developer)" in capsys.readouterr().out
    assert cli("--project", project, "trace", "developer/T-0001") == 0
    assert "task T-0001" in capsys.readouterr().out


def test_lanerun_telemetry_and_metrics_export(cli, project: Path, tmp_path: Path, capsys) -> None:
    """lanerun writes token/byte telemetry into outcome JSON and metrics exports lane gauges/counters."""
    root = _init(cli, project)
    run_id = "L-0001"
    pkt = lanes.packet_path(root, "Developer-1", run_id)
    pkt.parent.mkdir(parents=True, exist_ok=True)
    pkt.write_text("x" * 400, encoding="utf-8", newline="\n")
    log = lanes.log_path(root, "Developer-1", run_id)
    log.write_text(
        json.dumps({"input_tokens": 120, "output_tokens": 30, "cost_usd": 0.015}) + "\n",
        encoding="utf-8",
        newline="\n",
    )
    run_file = lanes.run_path(root, run_id)
    run_file.parent.mkdir(parents=True, exist_ok=True)
    run_file.write_text(
        json.dumps(
            {
                "id": run_id,
                "agent": "Developer-1",
                "role": "developer",
                "packet": str(pkt),
                "log": str(log),
                "packet_bytes": 400,
                "total_tokens": 150,
                "phase": "execute",
                "tier": "executor",
            }
        )
        + "\n",
        encoding="utf-8",
        newline="\n",
    )
    code = lanerun.run(run_file, 10.0, [sys.executable, "-c", "pass"])
    assert code == 0
    outcome = json.loads(lanerun.outcome_path(run_file).read_text(encoding="utf-8"))
    assert outcome["packet_bytes"] == 400
    assert outcome["input_tokens"] == 120
    assert outcome["output_tokens"] == 30
    assert outcome["total_tokens"] == 150
    assert outcome["tokens_estimated"] is False
    assert outcome["phase"] == "execute"

    est = orchestrator.estimate_tokens_and_cost(400, "plain output text")
    assert est["tokens_estimated"] is True
    assert est["input_tokens"] == 100

    capsys.readouterr()
    assert cli("--project", project, "metrics") == 0
    metrics = capsys.readouterr().out
    assert "teamwork_lane_packet_bytes" in metrics
    assert "teamwork_lane_tokens_total" in metrics
