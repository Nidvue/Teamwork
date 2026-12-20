"""Unit tests for M7 Wave 2A token economy fixes (D2 HIGH-1, HIGH-2, HIGH-3, MEDIUM-2, MEDIUM-4)."""

from __future__ import annotations

import json
from pathlib import Path

from teamwork import config, engine, harness, lanes, memorypack, roster


def _team_root(project: Path) -> Path:
    return (
        project / engine.TEAM_ROOT_DIR / engine.TEAMS_SUBDIR / engine.team_slug(project)
    ).resolve()


def _init(cli, project: Path, agents: str = "ceo,developer-1,reviewer-1") -> Path:
    assert (
        cli("--project", project, "init", "--agents", agents, "--no-git", "--no-ui", "--no-star")
        == 0
    )
    return _team_root(project)


def test_oversized_packet_preserved_on_disk_while_cli_prompt_shortened(
    cli, project: Path, monkeypatch
) -> None:
    """D2 HIGH-1: full packet >16 KB stays on disk with true byte count; CLI argv gets short pointer."""
    root = _init(cli, project)
    assert cli("--project", project, "task", "add", "developer", "large packet task") == 0
    monkeypatch.setenv("TEAMWORK_ORCHESTRATOR", "off")
    monkeypatch.setattr(lanes, "build_packet", lambda *_a, **_kw: "BIG " * 5000)
    monkeypatch.setenv("TEAMWORK_LANE_CMD", "python fake.py {prompt}")
    captured: list[list[str]] = []

    def capture_argv(*args, **kwargs):
        captured.append(list(args))
        return ["python", "fake.py", args[2]]

    monkeypatch.setattr(lanes, "launcher_argv", capture_argv)
    lanes.spawn(
        root,
        [lanes.Assignment("Developer-1", "developer", "T-0001", "large packet task")],
        print_only=True,
    )
    packet_file = lanes.packet_path(root, "Developer-1", "L-0001")
    on_disk = packet_file.read_text(encoding="utf-8")
    assert len(on_disk.encode("utf-8")) > lanes.MAX_PROMPT_BYTES
    assert "BIG " * 100 in on_disk
    assert captured
    cli_prompt = captured[0][2]
    assert len(cli_prompt.encode("utf-8")) < 500
    assert "Read the lane packet at" in cli_prompt


def test_reviewer_memory_pack_queries_review_owner_task(cli, project: Path) -> None:
    """D2 HIGH-3: Reviewer packet resolves task query from review_owner while keeping Reviewer's own stores."""
    root = _init(cli, project)
    assert (
        cli("--project", project, "task", "add", "developer", "quantum flux capacitor calibration")
        == 0
    )
    assert (
        cli(
            "--project",
            project,
            "knowledge",
            "add",
            "--by",
            "Developer-1",
            "--topic",
            "flux capacitor",
            "--statement",
            "calibrate flux capacitor at 1.21 gigawatts",
            "--evidence",
            "pytest @abc1234 -> 1 passed",
        )
        == 0
    )
    assert (
        cli(
            "--project",
            project,
            "remember",
            "Reviewer-1",
            "reviewer checklist note on flux calibration",
            "--key",
            "rev-flux",
        )
        == 0
    )
    query = memorypack.task_query(root, "reviewer", "T-0001", query_role="developer")
    assert "quantum flux capacitor calibration" in query
    assert memorypack.task_query(root, "reviewer", "T-0001") == "T-0001"

    pkt = lanes.build_packet(
        root,
        [
            lanes.Assignment(
                "Reviewer-1",
                "reviewer",
                "T-0001",
                "quantum flux capacitor calibration",
                review_owner="developer",
            )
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
    assert "calibrate flux capacitor at 1.21 gigawatts" in pkt
    assert "rev-flux" in pkt or "reviewer checklist note on flux calibration" in pkt


def test_load_task_deduplicates_short_term_memory(cli, project: Path, capsys) -> None:
    """D2 MEDIUM-2: non-compact load --task prints each short-term memory note once."""
    _init(cli, project)
    assert cli("--project", project, "task", "add", "developer", "widget validator") == 0
    assert (
        cli(
            "--project",
            project,
            "remember",
            "Developer-1",
            "UNIQUE_SHORT_SENTINEL widget validator rule",
            "--key",
            "widget-note",
        )
        == 0
    )
    capsys.readouterr()
    assert cli("--project", project, "load", "Developer-1", "--task", "T-0001") == 0
    out = capsys.readouterr().out
    injected = out.split("\n# Lessons", 1)[1]
    assert "## Short-term memory for this task" in injected
    assert injected.count("UNIQUE_SHORT_SENTINEL") == 1


def test_harness_stale_scaffold_hint_readonly_and_starthere_bytes(
    cli, project: Path, capsys
) -> None:
    """D2 HIGH-2/LOW-2: harness budget emits read-only stale hint and budget_report exposes starthere_bytes."""
    root = _init(cli, project)
    charter = engine.role_dir(root, "developer") / config.F_ROLE
    stale = roster._stamp_charter("# Role: Developer\n\nLegacy bundled charter.\n")
    charter.write_text(stale, encoding="utf-8", newline="\n")

    report = harness.budget_report(project, root)
    assert report["starthere_bytes"] > 0
    assert "Roles/Developer/Role.md" in report["stale_scaffolds"]
    assert all("starthere_bytes" in row for row in report["rows"])

    capsys.readouterr()
    assert cli("--project", project, "harness", "budget") == 0
    out = capsys.readouterr().out
    assert "# hint: stale unmodified teamwork scaffolds detected" in out
    assert "Legacy bundled charter." in charter.read_text(encoding="utf-8")

    assert cli("--project", project, "load", "Developer-1") == 0
    assert "Legacy bundled charter." not in charter.read_text(encoding="utf-8")


def test_cleanup_finished_stamps_cleaned_and_skips_repeat(cli, project: Path) -> None:
    """D2 MEDIUM-4: terminal run records with nothing kept are stamped cleaned=True and skipped."""
    root = _init(cli, project)
    run_id = "L-0001"
    lanes.write_run(
        root,
        {
            "id": run_id,
            "agent": "Developer-1",
            "role": "developer",
            "task": "",
            "state": lanes.EXITED,
        },
    )
    assert lanes.cleanup_finished(root) == []
    saved = json.loads(lanes.run_path(root, run_id).read_text(encoding="utf-8"))
    assert saved["cleaned"] is True
    assert lanes.cleanup_finished(root) == []
