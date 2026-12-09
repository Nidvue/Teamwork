"""System certification of the ci-history tool against Architecture 27.6 and 27.10."""

from __future__ import annotations

import json
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
TOOL = ROOT / "scripts" / "ci_history.py"
FIXTURE = ROOT / "tests" / "fixtures" / "ci_history"

TAXONOMY = (
    "infra-runner",
    "config",
    "dependency-cve",
    "release-drift",
    "identity-bot",
    "identity-committer",
    "privacy",
    "docs-contract",
    "platform",
    "flaky-test",
    "code-defect",
    "unknown",
)
PRECEDENCE = TAXONOMY[:-1]

ROOT_KEYS = {
    "schema_version",
    "generated_at",
    "source",
    "window",
    "months",
    "workflows",
    "jobs",
    "classes",
    "episodes",
    "failures",
    "commits",
    "releases",
    "backlog",
}

CLASS_KEYS = {
    "class",
    "failures",
    "runs",
    "first_seen",
    "last_seen",
    "recurrence_weeks",
    "episodes",
    "mttr_seconds",
    "examples",
}

EPISODE_KEYS = {
    "class",
    "episode_id",
    "status",
    "opened_at",
    "opening_run_id",
    "opening_sha",
    "closed_at",
    "closing_run_id",
    "closing_sha",
    "last_failure_at",
    "failure_count",
    "run_count",
    "duration_hours",
    "reopened_from",
    "signatures",
    "evidence",
}


def run_tool(
    directory: Path, stem: str = "doc"
) -> tuple[subprocess.CompletedProcess[str], bytes, bytes]:
    json_path = directory / f"{stem}.json"
    md_path = directory / f"{stem}.md"
    proc = subprocess.run(
        [
            sys.executable,
            str(TOOL),
            "--input",
            "dir",
            "--dir",
            str(FIXTURE),
            "--json",
            str(json_path),
            "--md",
            str(md_path),
        ],
        capture_output=True,
        text=True,
        encoding="utf-8",
        cwd=ROOT,
    )
    return proc, json_path.read_bytes(), md_path.read_bytes()


def section(markdown: str, number: int) -> str:
    start = markdown.index(f"## {number}.")
    end = markdown.find("\n## ", start + 1)
    return markdown[start:] if end == -1 else markdown[start:end]


def table_cells(line: str) -> list[str]:
    return [cell.strip() for cell in line.strip().strip("|").split("|")]


def test_two_runs_are_byte_identical_and_schema_is_frozen(tmp_path: Path) -> None:
    first, first_json, first_md = run_tool(tmp_path, "first")
    second, second_json, second_md = run_tool(tmp_path, "second")

    assert first.returncode == 0, first.stderr
    assert second.returncode == 0, second.stderr
    assert first.stdout == second.stdout
    assert first_json == second_json
    assert first_md == second_md

    doc = json.loads(first_json)
    assert set(doc) == ROOT_KEYS
    assert doc["schema_version"] == 2
    assert doc["generated_at"] is None or isinstance(doc["generated_at"], str)
    assert isinstance(doc["episodes"], list)

    for entry in doc["classes"]:
        assert set(entry) == CLASS_KEYS
        assert "closed" not in entry


def test_taxonomy_and_precedence_are_frozen(tmp_path: Path) -> None:
    proc, json_bytes, _ = run_tool(tmp_path)
    assert proc.returncode == 0, proc.stderr
    doc = json.loads(json_bytes)

    assert [entry["class"] for entry in doc["classes"]] == list(TAXONOMY)

    failures = {failure["run_id"]: failure for failure in doc["failures"]}
    collision = failures[1002]
    assert collision["class"] == "identity-committer"
    assert collision["matched"] == ["identity-committer", "privacy"]
    assert PRECEDENCE.index(collision["class"]) < PRECEDENCE.index("privacy")
    assert collision["signature"] == "S-IDENTITY-COMMITTER"
    assert collision["confidence"] == "proven"

    for failure in doc["failures"]:
        assert failure["class"] in TAXONOMY
        assert set(failure["matched"]) <= set(TAXONOMY)
        if "unknown" in failure["matched"]:
            assert failure["matched"] == ["unknown"]
        ordered = [PRECEDENCE.index(name) for name in failure["matched"] if name in PRECEDENCE]
        assert ordered == sorted(ordered)


def test_unknown_signatures_are_reported_not_dropped(tmp_path: Path) -> None:
    proc, json_bytes, markdown_bytes = run_tool(tmp_path)
    assert proc.returncode == 0, proc.stderr
    doc = json.loads(json_bytes)
    markdown = markdown_bytes.decode("utf-8")

    failures = {failure["run_id"]: failure for failure in doc["failures"]}
    assert failures[1014]["class"] == "unknown"
    assert failures[1015]["class"] == "unknown"
    assert doc["window"]["incomplete_jobs"] == 1

    unknown_class = next(entry for entry in doc["classes"] if entry["class"] == "unknown")
    unknown_failures = [failure for failure in doc["failures"] if failure["class"] == "unknown"]
    assert unknown_class["failures"] == len(unknown_failures) == 2
    for failure in unknown_failures:
        assert failure["evidence"]
        assert failure["signature"]

    gaps = section(markdown, 9)
    assert "1014" in gaps
    assert "1015" in gaps


def test_episodes_are_the_only_additive_key_and_totals_agree(tmp_path: Path) -> None:
    proc, json_bytes, _ = run_tool(tmp_path)
    assert proc.returncode == 0, proc.stderr
    doc = json.loads(json_bytes)

    episodes = doc["episodes"]
    assert episodes
    for episode in episodes:
        assert set(episode) == EPISODE_KEYS
        assert episode["class"] in TAXONOMY
        assert episode["status"] in {"open", "closed"}
        assert re.fullmatch(rf"{re.escape(episode['class'])}#[1-9][0-9]*", episode["episode_id"])
        if episode["status"] == "closed":
            assert episode["closed_at"] is not None
            assert episode["closing_run_id"] is not None
            assert episode["closing_sha"] is not None
            assert isinstance(episode["duration_hours"], float)
            assert round(episode["duration_hours"], 1) == episode["duration_hours"]
            assert episode["duration_hours"] > 0
            assert episode["closed_at"] > episode["opened_at"]
        else:
            assert episode["closed_at"] is None
            assert episode["closing_run_id"] is None
            assert episode["closing_sha"] is None
            assert episode["duration_hours"] is None

    ordered = [(item["class"], item["opened_at"], item["opening_run_id"]) for item in episodes]
    assert ordered == sorted(ordered)

    for entry in doc["classes"]:
        own = [item for item in episodes if item["class"] == entry["class"]]
        assert entry["episodes"] == len(own)
        previous = None
        for episode in own:
            if episode["reopened_from"] is not None:
                assert episode["reopened_from"] == previous
            previous = episode["episode_id"]

    reopened = [item for item in episodes if item["reopened_from"] is not None]
    assert reopened
    assert any(item["status"] == "open" for item in episodes)
    assert any(entry["episodes"] == 0 for entry in doc["classes"])

    opening_runs: dict[int, set[str]] = {}
    for episode in episodes:
        opening_runs.setdefault(episode["opening_run_id"], set()).add(episode["class"])
    assert any(len(classes) >= 2 for classes in opening_runs.values())
    for matched_class in ("identity-committer", "privacy"):
        assert any(item["class"] == matched_class for item in episodes)


def test_markdown_section_five_matches_the_episode_json(tmp_path: Path) -> None:
    proc, json_bytes, markdown_bytes = run_tool(tmp_path)
    assert proc.returncode == 0, proc.stderr
    doc = json.loads(json_bytes)
    markdown = markdown_bytes.decode("utf-8")

    headings = [f"## {number}." for number in range(1, 10)]
    for heading in headings:
        assert heading in markdown

    body = section(markdown, 5)
    rows = [
        line for line in body.splitlines() if line.startswith("|") and not line.startswith("|---")
    ]
    header = table_cells(rows[0])
    columns = {name: index for index, name in enumerate(header)}
    rendered = {table_cells(row)[0]: table_cells(row) for row in rows[1:]}

    with_episodes = [entry["class"] for entry in doc["classes"] if entry["episodes"]]
    assert set(rendered) == set(with_episodes)

    for name in with_episodes:
        values = rendered[name]
        own = [item for item in doc["episodes"] if item["class"] == name]
        closed = [item for item in own if item["status"] == "closed"]
        open_items = [item for item in own if item["status"] == "open"]
        assert int(values[columns["episodes"]]) == len(own)
        assert values[columns["open / closed"]] == f"{len(open_items)} / {len(closed)}"
        assert int(values[columns["recurrences"]]) == sum(
            1 for item in own if item["reopened_from"] is not None
        )
        assert int(values[columns["failures covered"]]) == sum(
            item["failure_count"] for item in own
        )
