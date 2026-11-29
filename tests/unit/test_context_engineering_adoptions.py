"""Unit tests for the context-engineering adoptions (M35)."""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path

import pytest

from teamwork import config, engine, lanerun, lanes, messages, searchindex


def _init_ws(cli, project: Path) -> Path:
    assert (
        cli("--project", project, "init", "--agents", "ceo,developer-1,reviewer-1", "--no-git") == 0
    )
    root = project / config.TEAM_ROOT_DIR / config.TEAMS_SUBDIR / engine.team_slug(project)
    assert (
        cli(
            "--project",
            project,
            "knowledge",
            "add",
            "--by",
            "ceo",
            "--topic",
            "retrieval-anchor",
            "--statement",
            "Indexed context find uses search.sqlite trigram FTS5.",
            "--evidence",
            "src/teamwork/searchindex.py:1",
        )
        == 0
    )
    return root


def test_context_find_uses_searchindex_when_built_and_falls_back(
    cli, project: Path, capsys, monkeypatch: pytest.MonkeyPatch
) -> None:
    _init_ws(cli, project)
    capsys.readouterr()

    assert cli("--project", project, "context", "find", "trigram") == 0
    scan_out = capsys.readouterr().out
    assert "ctx://project/knowledge/K-0001" in scan_out

    assert cli("--project", project, "index", "rebuild") == 0
    capsys.readouterr()

    called = {"query": 0}
    real_query = searchindex.query

    def spy_query(r: Path, text: str, scope: str | None = None):
        called["query"] += 1
        return real_query(r, text, scope=scope)

    monkeypatch.setattr(searchindex, "query", spy_query)
    assert cli("--project", project, "context", "find", "trigram") == 0
    idx_out = capsys.readouterr().out
    assert called["query"] == 1
    assert idx_out == scan_out

    def broken_query(r: Path, text: str, scope: str | None = None):
        raise sqlite3.OperationalError("database is locked")

    monkeypatch.setattr(searchindex, "query", broken_query)
    assert cli("--project", project, "context", "find", "trigram") == 0
    fallback_out = capsys.readouterr().out
    assert fallback_out == scan_out


def test_searchindex_scope_check_and_wal_uri(cli, project: Path, capsys) -> None:
    root = _init_ws(cli, project)
    assert cli("--project", project, "index", "rebuild") == 0
    capsys.readouterr()

    uri = searchindex._read_only_uri(searchindex.index_path(root))
    assert uri.endswith("?mode=ro")
    assert "immutable=1" not in uri

    hits = searchindex.query(root, "trigram", scope="ctx://project/knowledge")
    assert hits
    assert "ctx://project/knowledge/K-0001" in {h["uri"] for h in hits}
    assert all(
        h["uri"] == "ctx://project/knowledge" or h["uri"].startswith("ctx://project/knowledge/")
        for h in hits
    )
    with pytest.raises(ValueError, match="unknown context URI"):
        searchindex.query(root, "trigram", scope="ctx://project/nonexistent")


def test_bus_read_watermark_suppresses_repeated_team_announcements(tmp_path: Path) -> None:
    root = tmp_path / "repo"
    messages.send(root, sender="CEO", recipient="team:Teamwork", subject="Freeze interface v1")
    messages.send(root, sender="CEO", recipient="Developer-1", subject="Direct task ping")

    bus_keys = messages.bus_keys_for(session="s1", team="Teamwork")
    first = messages.packet_lines(root, "Developer-1", bus_keys=bus_keys, session="s1", mark=True)
    text1 = "\n".join(first)
    assert "Freeze interface v1" in text1
    assert "Direct task ping" in text1

    second = messages.packet_lines(root, "Developer-1", bus_keys=bus_keys, session="s1", mark=True)
    text2 = "\n".join(second)
    assert "Freeze interface v1" not in text2
    assert "Direct task ping" in text2

    messages.send(root, sender="CEO", recipient="team:Teamwork", subject="Freeze interface v2")
    third = messages.packet_lines(root, "Developer-1", bus_keys=bus_keys, session="s1", mark=True)
    assert "Freeze interface v2" in "\n".join(third)


def test_retry_delta_lines_injects_prior_outcome_and_log_tail(cli, project: Path) -> None:
    root = _init_ws(cli, project)
    run_file = lanes.run_path(root, "L-0001")
    run_file.parent.mkdir(parents=True, exist_ok=True)
    run_file.write_text(
        json.dumps({"id": "L-0001", "agent": "Developer-1", "state": "timeout"}) + "\n",
        encoding="utf-8",
    )
    lanerun.write_outcome(
        run_file,
        {"state": "timeout", "exit": 124, "at": "2026-11-29T23:55:00", "seconds": 1500.0},
    )
    log_file = lanes.log_path(root, "Developer-1", "L-0001")
    log_file.parent.mkdir(parents=True, exist_ok=True)
    log_file.write_text("step 1 ok\nFAILED tests/unit/test_x.py::test_y\n", encoding="utf-8")

    first_attempt = lanes.Assignment(
        instance="Developer-1", role="developer", task="T-0001", title="Fix x", attempt=1
    )
    assert lanes.retry_delta_lines(root, first_attempt) == []

    retry = lanes.Assignment(
        instance="Developer-1",
        role="developer",
        task="T-0001",
        title="Fix x",
        attempt=2,
        source_run="L-0001",
    )
    packet = lanes.build_packet(
        root,
        [retry],
        run_id="L-0002",
        attempt=2,
        attempts=2,
        minutes=25,
        tool_budget=16,
        host="pi",
        model="default",
        provider="default",
    )
    assert "## Retry delta (from L-0001, attempt 1)" in packet
    assert "state=timeout exit=124 seconds=1500.0" in packet
    assert "FAILED tests/unit/test_x.py::test_y" in packet
