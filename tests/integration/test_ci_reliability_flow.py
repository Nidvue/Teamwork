from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
TOOL = ROOT / "scripts" / "ci_history.py"
FIXTURE = ROOT / "tests" / "fixtures" / "ci_history"
REPORT = ROOT / "docs" / "Team" / "CIReliability.md"
NOW = "2026-12-09T00:00:00Z"


def audited(
    tmp_path: Path, *extra: str, directory: Path = FIXTURE
) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [
            sys.executable,
            str(TOOL),
            "--input",
            "dir",
            "--dir",
            str(directory),
            "--now",
            NOW,
            *extra,
        ],
        capture_output=True,
        text=True,
        encoding="utf-8",
        cwd=ROOT,
    )


def test_two_audits_are_byte_identical_and_match_the_committed_report(tmp_path: Path) -> None:
    first = audited(tmp_path, "--json", str(tmp_path / "a.json"), "--md", str(tmp_path / "a.md"))
    second = audited(tmp_path, "--json", str(tmp_path / "b.json"), "--md", str(tmp_path / "b.md"))

    assert first.returncode == 0, first.stderr
    assert second.returncode == 0, second.stderr
    assert first.stdout == second.stdout
    assert (tmp_path / "a.json").read_bytes() == (tmp_path / "b.json").read_bytes()
    assert (tmp_path / "a.md").read_bytes() == (tmp_path / "b.md").read_bytes()

    doc = json.loads((tmp_path / "a.json").read_text(encoding="utf-8"))
    window = doc["window"]
    assert window["runs"] == 17
    assert window["failed_runs"] == 16
    assert window["failed_jobs"] == 17
    assert window["incomplete_jobs"] == 1

    failures = sum(entry["failures"] for entry in doc["classes"])
    assert failures == window["failed_jobs"]
    assert len(doc["episodes"]) == 14
    assert sum(1 for item in doc["episodes"] if item["status"] == "closed") == 8
    for entry in doc["classes"]:
        assert entry["failures"] <= entry["runs"]

    committed = REPORT.read_text(encoding="utf-8")
    for line in (
        "- window: 2026-11-02T10:00:00Z to 2026-12-08T10:00:00Z",
        "- runs: 17",
        "- failed runs: 16",
        "- failed jobs: 17",
        "- incomplete jobs: 1 (UNVERIFIED)",
        "| 2026-11 | 10 | 10 | 100.0% |",
        "| 2026-12 | 7 | 6 | 85.7% |",
    ):
        assert line in committed


def test_every_class_has_an_episode_and_a_reproducible_mttr(tmp_path: Path) -> None:
    proc = audited(tmp_path, "--json", str(tmp_path / "doc.json"))
    assert proc.returncode == 0, proc.stderr
    doc = json.loads((tmp_path / "doc.json").read_text(encoding="utf-8"))

    for entry in doc["classes"]:
        own = [item for item in doc["episodes"] if item["class"] == entry["class"]]
        assert entry["episodes"] == len(own)
        failed = [item for item in own if item["status"] == "closed"]
        if failed and entry["mttr_seconds"] is not None:
            assert entry["mttr_seconds"] > 0
        assert isinstance(entry["recurrence_weeks"], int)
        assert entry["recurrence_weeks"] >= 0


def test_unknown_signatures_are_reported_not_dropped(tmp_path: Path) -> None:
    proc = audited(tmp_path, "--json", str(tmp_path / "doc.json"), "--md", str(tmp_path / "doc.md"))
    assert proc.returncode == 0, proc.stderr
    doc = json.loads((tmp_path / "doc.json").read_text(encoding="utf-8"))
    markdown = (tmp_path / "doc.md").read_text(encoding="utf-8")

    unknown = [failure for failure in doc["failures"] if failure["class"] == "unknown"]
    assert [failure["run_id"] for failure in unknown] == [1014, 1015]
    for failure in unknown:
        assert failure["signature"]
        assert failure["evidence"]
    assert "unknown" in markdown
    assert "1014" in markdown
    assert "1015" in markdown


def test_fail_on_unknown_is_opt_in(tmp_path: Path) -> None:
    proc = audited(tmp_path, "--fail-on-unknown")
    assert proc.returncode != 0


def test_unreadable_input_exits_two_without_writing_a_report(tmp_path: Path) -> None:
    proc = audited(
        tmp_path,
        "--json",
        str(tmp_path / "none.json"),
        "--md",
        str(tmp_path / "none.md"),
        directory=tmp_path / "absent",
    )
    assert proc.returncode == 2
    assert not (tmp_path / "none.json").exists()
    assert not (tmp_path / "none.md").exists()
