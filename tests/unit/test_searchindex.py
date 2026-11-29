"""Unit: the disposable SQLite FTS5 retrieval index (Architecture.md 21).

Layer ``unit``, area ``searchindex``. The index is built from a real team tree,
queried through the CLI and compared with the file-scan ``context find`` path on
the same fixture. The source records are hashed before and after every mutation
so a rebuild can never become a second Source of Truth.

Owner: developer. Layer: unit. Area: searchindex.
"""

from __future__ import annotations

import hashlib
import sqlite3
from pathlib import Path

import pytest

from teamwork import config, engine, searchindex

AGENTS = "ceo,developer-1,release-engineer,tester-1"

DOC_PROJECT = """# Project

The project builds the context tree and it is read-only.

## Goals

A sidecar used to hold the summary was removed.
"""

DOC_CLI = """# CLI

Commands are documented after they work.

## Context

`context read` prints one computed level.
"""

SKILL_CONTEXT = """---
name: tw-context
description: "Distil a context node into a stable L0 line"
kind: workflow
---

# tw-context

Use it when a lane needs navigation without loading full files.
"""


def team_root(project: Path) -> Path:
    return project / config.TEAM_ROOT_DIR / config.TEAMS_SUBDIR / engine.team_slug(project)


def tree_hash(root: Path, skip_sqlite: bool = False) -> str:
    digest = hashlib.sha256()
    for path in sorted(p for p in root.rglob("*") if p.is_file()):
        if skip_sqlite and "search.sqlite" in path.name:
            continue
        digest.update(str(path.relative_to(root)).replace("\\", "/").encode())
        digest.update(path.read_bytes())
    return digest.hexdigest()


def output_hash(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


@pytest.fixture
def ws(cli, project: Path, capsys) -> Path:
    assert cli("--project", project, "init", "--agents", AGENTS, "--no-git") == 0
    capsys.readouterr()
    root = team_root(project)

    knowledge = engine.new_knowledge(
        "Context tree",
        "A sidecar used to hold the summary is gone.",
        "pytest @abc -> 1 passed",
        "Developer-1",
        "developer",
        kind="experience",
        tags="context,tree",
        importance=4,
        task="T-0001",
    )
    knowledge["id"] = "K-0001"
    engine.write_knowledge(engine.knowledge_path(root), [knowledge])

    lesson = engine.new_lesson(
        "developer",
        "Ship the parser before the CLI",
        "The command was never wired",
        "Run the command once before committing",
        "pytest @abc -> failed",
        "Developer-1",
        task="T-0001",
    )
    lesson["id"] = "L-0001"
    engine.write_lessons(engine.lessons_path(root, "developer"), [lesson])

    task = engine.new_task("Context find stays deterministic", priority="P1")
    task["id"] = "T-0001"
    task["area"] = "searchindex"
    engine.write_tasks(engine.role_dir(root, "developer") / config.F_TASKS, [task], "developer")

    short = engine.new_entry(
        "Read L1 before L2.", key="context", importance=3, by="Developer-1", src="T-0001"
    )
    engine.write_memory(
        engine.role_dir(root, "developer") / config.F_SHORT,
        [short],
        config.F_SHORT,
        "developer",
    )
    global_entry = engine.new_entry("The context view is read-only.", key="global", by="CEO")
    engine.write_memory(
        engine.global_dir(root) / config.F_GLOBAL,
        [global_entry],
        config.F_GLOBAL,
        "ceo",
    )

    for relative, text in (("Team/Project.md", DOC_PROJECT), ("guide/cli.md", DOC_CLI)):
        path = project / "docs" / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
    skill = project / ".agents" / "skills" / "tw-context" / "SKILL.md"
    skill.parent.mkdir(parents=True, exist_ok=True)
    skill.write_text(SKILL_CONTEXT, encoding="utf-8")
    return project


def test_rebuild_creates_the_disposable_index_without_rewriting_records(
    cli, ws: Path, capsys
) -> None:
    root = team_root(ws)
    before = tree_hash(ws)
    assert cli("--project", ws, "index", "rebuild") == 0
    capsys.readouterr()
    result = searchindex.rebuild(root)
    assert result["path"] == str(root / config.DIR_RUNTIME / "search.sqlite")
    assert result["documents"] > 10
    assert result["built"]
    assert tree_hash(ws, skip_sqlite=True) == before

    state = searchindex.status(root)
    assert state["exists"] is True
    assert state["documents"] == result["documents"]
    assert state["built"] == result["built"]
    index_bytes = Path(result["path"]).read_bytes()
    assert cli("--project", ws, "index", "status") == 0
    out = capsys.readouterr().out
    assert "- state: present" in out
    assert f"- documents: {result['documents']}" in out
    assert Path(result["path"]).read_bytes() == index_bytes
    connection = sqlite3.connect(result["path"])
    assert connection.execute("PRAGMA journal_mode").fetchone()[0] == "wal"
    connection.close()


def test_query_matches_the_file_scan_result_set(cli, ws: Path, capsys) -> None:
    assert cli("--project", ws, "index", "rebuild") == 0
    capsys.readouterr()
    for query in ("sidecar", "context", "deterministic"):
        assert cli("--project", ws, "context", "find", query, "--limit", "0") == 0
        scanned = [
            line
            for line in capsys.readouterr().out.splitlines()
            if line.startswith("- ") and not line.startswith("- no context")
        ]
        assert cli("--project", ws, "index", "query", query) == 0
        indexed = [
            line
            for line in capsys.readouterr().out.splitlines()
            if line.startswith("- ") and not line.startswith("- no context")
        ]
        assert indexed == scanned, query
        assert scanned, query


def test_scope_limits_hits_and_an_unknown_scope_exits_two(cli, ws: Path, capsys) -> None:
    assert cli("--project", ws, "index", "rebuild") == 0
    capsys.readouterr()
    assert cli("--project", ws, "index", "query", "context", "--scope", "ctx://project") == 0
    scoped = capsys.readouterr().out
    assert "ctx://project" in scoped
    assert "ctx://role" not in scoped
    assert cli("--project", ws, "index", "query", "context", "--scope", "ctx://nope") == 2
    assert "unknown context URI" in capsys.readouterr().err


def test_delete_and_rebuild_restore_byte_identical_answers(cli, ws: Path, capsys) -> None:
    root = team_root(ws)
    assert cli("--project", ws, "index", "rebuild") == 0
    capsys.readouterr()
    assert cli("--project", ws, "index", "query", "context", "--scope", "ctx://project") == 0
    first = capsys.readouterr().out
    assert first
    for suffix in ("", "-wal", "-shm"):
        path = Path(str(searchindex.index_path(root)) + suffix)
        if path.exists():
            path.unlink()
    assert cli("--project", ws, "index", "status") == 0
    assert "- state: missing" in capsys.readouterr().out
    assert cli("--project", ws, "index", "query", "context") == 2
    assert "run `teamwork index rebuild` first" in capsys.readouterr().err
    assert cli("--project", ws, "index", "rebuild") == 0
    capsys.readouterr()
    assert cli("--project", ws, "index", "query", "context", "--scope", "ctx://project") == 0
    second = capsys.readouterr().out
    assert output_hash(second) == output_hash(first)


def test_fts5_absence_refuses_rebuild_and_query_but_not_context_find(
    cli, ws: Path, capsys, monkeypatch: pytest.MonkeyPatch
) -> None:
    real_connect = sqlite3.connect

    def connect(database, *args, **kwargs):
        if database == ":memory:":
            raise sqlite3.OperationalError("no such module: fts5")
        return real_connect(database, *args, **kwargs)

    monkeypatch.setattr(searchindex.sqlite3, "connect", connect)
    with pytest.raises(searchindex.FTS5Unavailable, match="FTS5 is unavailable"):
        searchindex.rebuild(team_root(ws))
    assert cli("--project", ws, "index", "rebuild") != 0
    assert "FTS5 is unavailable" in capsys.readouterr().err
    assert cli("--project", ws, "index", "query", "context") != 0
    assert "FTS5 is unavailable" in capsys.readouterr().err
    assert cli("--project", ws, "context", "find", "context") == 0
    assert "ctx://" in capsys.readouterr().out


def test_query_matches_trigram_substring_inside_a_word(cli, ws: Path, capsys) -> None:
    root = team_root(ws)
    assert cli("--project", ws, "index", "rebuild") == 0
    capsys.readouterr()
    hits = searchindex.query(root, "tree")
    assert any(hit["uri"] == "ctx://role/developer/tasks/T-0001" for hit in hits)
    assert all(isinstance(hit["bm25"], float) for hit in hits)
    assert cli("--project", ws, "context", "find", "tree", "--limit", "0") == 0
    scanned = [
        line
        for line in capsys.readouterr().out.splitlines()
        if line.startswith("- ") and not line.startswith("- no context")
    ]
    assert cli("--project", ws, "index", "query", "tree") == 0
    indexed = [
        line
        for line in capsys.readouterr().out.splitlines()
        if line.startswith("- ") and not line.startswith("- no context")
    ]
    assert indexed == scanned
    assert any("ctx://role/developer/tasks/T-0001" in line for line in indexed)


def test_short_term_query_delegates_to_the_file_scan_path(cli, ws: Path, capsys) -> None:
    assert cli("--project", ws, "index", "rebuild") == 0
    capsys.readouterr()
    for term in ("st", "go"):
        assert cli("--project", ws, "context", "find", term, "--limit", "0") == 0
        scanned = [
            line
            for line in capsys.readouterr().out.splitlines()
            if line.startswith("- ") and not line.startswith("- no context")
        ]
        assert scanned, term
        assert cli("--project", ws, "index", "query", term) == 0
        indexed = [
            line
            for line in capsys.readouterr().out.splitlines()
            if line.startswith("- ") and not line.startswith("- no context")
        ]
        assert indexed == scanned, term
    hits = searchindex.query(team_root(ws), "st")
    assert any(hit["uri"] == "ctx://role/developer/tasks/T-0001" for hit in hits)


def test_rebuild_determinism_is_unchanged_with_the_trigram_index(cli, ws: Path, capsys) -> None:
    root = team_root(ws)
    before = tree_hash(ws)
    assert cli("--project", ws, "index", "rebuild") == 0
    capsys.readouterr()
    assert cli("--project", ws, "index", "query", "tree") == 0
    first = capsys.readouterr().out
    assert first
    assert cli("--project", ws, "index", "rebuild") == 0
    capsys.readouterr()
    assert cli("--project", ws, "index", "query", "tree") == 0
    second = capsys.readouterr().out
    assert output_hash(second) == output_hash(first)
    assert tree_hash(ws, skip_sqlite=True) == before
    connection = sqlite3.connect(searchindex.index_path(root))
    schema = connection.execute(
        "SELECT sql FROM sqlite_master WHERE name = 'documents'"
    ).fetchone()[0]
    assert "trigram" in schema
    assert connection.execute("PRAGMA journal_mode").fetchone()[0] == "wal"
    connection.close()


def test_missing_trigram_refuses_query_but_not_context_find(
    cli, ws: Path, capsys, monkeypatch: pytest.MonkeyPatch
) -> None:
    real_connect = sqlite3.connect

    def connect(database, *args, **kwargs):
        if database == ":memory:":
            raise sqlite3.OperationalError("no such module: trigram")
        return real_connect(database, *args, **kwargs)

    monkeypatch.setattr(searchindex.sqlite3, "connect", connect)
    assert cli("--project", ws, "index", "query", "tree") != 0
    message = capsys.readouterr().err
    assert "FTS5 is unavailable" in message
    assert "trigram tokenizer is required" in message
    assert cli("--project", ws, "context", "find", "tree") == 0
    assert "ctx://" in capsys.readouterr().out


def test_index_command_is_registered_and_documented() -> None:
    import argparse

    parser = engine.build_parser()
    action = next(
        item
        for item in parser._actions
        if isinstance(item, argparse._SubParsersAction) and "index" in item.choices
    )
    subparser = action.choices["index"]
    nested = next(
        item for item in subparser._actions if isinstance(item, argparse._SubParsersAction)
    )
    assert set(nested.choices) == {"rebuild", "query", "status"}
    docs = ""
    for path in sorted((Path(__file__).resolve().parents[2] / "docs" / "guide").glob("cli*.md")):
        docs += path.read_text(encoding="utf-8")
    for command in ("index rebuild", "index query", "index status"):
        assert command in docs
