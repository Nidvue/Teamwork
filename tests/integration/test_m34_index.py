from __future__ import annotations

import hashlib
import os
import re
import subprocess
import sys
from pathlib import Path

import pytest
from tests.criteria_guard import assert_criteria_list_contract

from teamwork import config, engine

REPO_ROOT = Path(__file__).resolve().parents[2]
CLI_SHIM = REPO_ROOT / "scripts" / "teamwork.py"
ROSTER = "ceo,developer-1,release-engineer,tester-1"
QUERY_TERM = "m34"
DOC_PROJECT = """# Project

The context tree is read-only.

## Goals

A node resolves to a file that already exists.
"""
HIT_LINE = re.compile(r"^-\s+(-?\d+)\s+(ctx://\S+)\s+\[[a-z]+\]\s")


def run(project: Path, *argv: str) -> subprocess.CompletedProcess:
    env = os.environ.copy()
    env.pop("TEAMWORK_ROOT", None)
    env.pop("TEAMWORK_TEAM", None)
    env["TEAMWORK_SKILL_DIR"] = str(REPO_ROOT)
    env["PYTHONIOENCODING"] = "utf-8"
    env["PYTHONUTF8"] = "1"
    return subprocess.run(
        [sys.executable, str(CLI_SHIM), "--project", str(project), *map(str, argv)],
        cwd=str(project),
        env=env,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        shell=False,
        check=False,
        timeout=120,
    )


def ok(project: Path, *argv: str) -> str:
    proc = run(project, *argv)
    assert proc.returncode == 0, (
        f"command {argv!r} exited {proc.returncode}, expected 0\n"
        f"stdout:\n{proc.stdout}\nstderr:\n{proc.stderr}"
    )
    return proc.stdout


def team_root(project: Path) -> Path:
    return (
        project / config.TEAM_ROOT_DIR / config.TEAMS_SUBDIR / engine.team_slug(project)
    ).resolve()


def index_file(project: Path) -> Path:
    return team_root(project) / config.DIR_RUNTIME / "search.sqlite"


def source_hashes(project: Path) -> set[str]:
    digests = set()
    for path in sorted(project.rglob("*")):
        if path.is_file() and path.suffix in (".md", ".jsonl"):
            rel = path.relative_to(project).as_posix().encode()
            digests.add(hashlib.sha256(rel + b"\0" + path.read_bytes()).hexdigest())
    return digests


def hits(text: str) -> list[tuple[str, int]]:
    found = []
    for line in text.splitlines():
        match = HIT_LINE.match(line)
        if match:
            found.append((match.group(2), int(match.group(1))))
    return found


@pytest.fixture(scope="module")
def ws(tmp_path_factory: pytest.TempPathFactory) -> Path:
    project = tmp_path_factory.mktemp("m34") / "SampleProject"
    project.mkdir()
    ok(project, "init", "--agents", ROSTER, "--no-git")
    doc = project / "docs" / "Team" / "Project.md"
    doc.parent.mkdir(parents=True, exist_ok=True)
    doc.write_text(DOC_PROJECT, encoding="utf-8")
    ok(
        project,
        "knowledge",
        "add",
        "--by",
        "Developer-1",
        "--topic",
        "Context tree",
        "--statement",
        f"The tree is read-only; {QUERY_TERM} marks the index corpus.",
        "--evidence",
        "pytest @abc -> 1 passed",
        "--kind",
        "fact",
        "--tags",
        "context,tree",
        "--importance",
        "4",
    )
    ok(
        project,
        "remember",
        "developer",
        f"Recall {QUERY_TERM} before reading L2.",
        "--by",
        "Developer-1",
        "--key",
        "index",
        "--importance",
        "3",
    )
    ok(
        project,
        "task",
        "add",
        "developer",
        f"Certify the {QUERY_TERM} retrieval index",
        "--priority",
        "P1",
    )
    ok(project, "index", "rebuild")
    return project


@pytest.mark.parametrize(
    ("term", "scope"),
    [
        ("context", "ctx://"),
        ("read-only", "ctx://project/knowledge"),
        (QUERY_TERM, "ctx://project"),
        ("index", "ctx://role/developer"),
        ("project", "ctx://project/docs"),
    ],
)
def test_index_query_result_equals_file_scan_find(ws: Path, term: str, scope: str) -> None:
    indexed = hits(ok(ws, "index", "query", term, "--scope", scope))
    scanned = hits(ok(ws, "context", "find", term, "--scope", scope, "--limit", "0"))
    assert indexed
    assert set(indexed) == set(scanned)
    assert indexed == sorted(indexed, key=lambda hit: (-hit[1], hit[0]))


def test_tree_substring_matches_worktree_on_both_paths(ws: Path) -> None:
    task_uri = "ctx://role/developer/tasks/T-0001"
    assert "worktree" in ok(ws, "context", "read", task_uri).casefold()

    indexed = hits(ok(ws, "index", "query", "tree"))
    scanned = hits(ok(ws, "context", "find", "tree", "--limit", "0"))
    assert any(uri == task_uri for uri, _ in indexed)
    assert any(uri == task_uri for uri, _ in scanned)
    assert set(indexed) == set(scanned)


def test_short_term_uses_file_scan_fallback(ws: Path) -> None:
    indexed = hits(ok(ws, "index", "query", "go"))
    scanned = hits(ok(ws, "context", "find", "go", "--limit", "0"))
    assert indexed
    assert set(indexed) == set(scanned)


def test_delete_and_rebuild_is_byte_identical_and_sources_unchanged(ws: Path) -> None:
    target = index_file(ws)
    assert target.is_file()
    before_sources = source_hashes(ws)
    queries = [("context", "ctx://"), (QUERY_TERM, "ctx://project")]
    before = [
        run(ws, "index", "query", term, "--scope", scope).stdout.encode() for term, scope in queries
    ]
    assert all(b"- " in payload for payload in before)

    target.unlink()
    assert not target.exists()
    ok(ws, "index", "rebuild")
    assert target.is_file()

    after = [
        run(ws, "index", "query", term, "--scope", scope).stdout.encode() for term, scope in queries
    ]
    assert after == before
    assert source_hashes(ws) == before_sources


def test_index_status_reports_presence_count_and_build_without_writing(ws: Path) -> None:
    target = index_file(ws)
    out = ok(ws, "index", "status")
    lines = out.splitlines()
    assert lines[0] == f"- index: {target}"
    assert lines[1] == "- state: present"
    assert lines[2].startswith("- documents: ")
    assert int(lines[2].split(": ", 1)[1]) > 0
    assert lines[3].startswith("- built: ")
    assert lines[3] != "- built: -"

    before = (target.read_bytes(), target.stat().st_mtime_ns)
    assert ok(ws, "index", "status") == out
    assert (target.read_bytes(), target.stat().st_mtime_ns) == before


def test_index_status_on_fresh_team_reports_missing_without_writing(tmp_path: Path) -> None:
    project = tmp_path / "Fresh"
    project.mkdir()
    ok(project, "init", "--agents", "ceo", "--no-git")
    target = index_file(project)
    assert not target.exists()
    assert ok(project, "index", "status").splitlines() == [
        f"- index: {target}",
        "- state: missing",
        "- documents: 0",
        "- built: -",
    ]
    assert not target.exists()


def test_criteria_list_contract_holds() -> None:
    """The durable guard: every shipped criterion is verified, whoever proposed it.

    The original count named AC-P0/AC-M33 records that a published-history rewrite
    replaced; the invariant that survives is that no criterion is left unverified.
    """
    if not (REPO_ROOT / ".pi" / "Teamwork" / "Teams" / "Teamwork" / "Criteria.md").is_file():
        pytest.skip("no local team tree in CI")
    env = os.environ.copy()
    env.pop("TEAMWORK_ROOT", None)
    env.pop("TEAMWORK_TEAM", None)
    env["TEAMWORK_SKILL_DIR"] = str(REPO_ROOT)
    proc = subprocess.run(
        [sys.executable, str(CLI_SHIM), "criteria", "list"],
        cwd=str(REPO_ROOT),
        env=env,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        shell=False,
        check=False,
        timeout=120,
    )
    assert_criteria_list_contract(REPO_ROOT, proc)
