"""Unit: SQLiteStore WAL mode, schema versioning, CRUD, events, and deterministic Markdown export."""

from __future__ import annotations

from pathlib import Path

from teamwork.store import SCHEMA_VERSION, SQLiteStore


def test_sqlite_store_initializes_wal_and_schema_version(tmp_path: Path) -> None:
    store = SQLiteStore(tmp_path / "runtime" / "state.sqlite")
    assert store.schema_version() == SCHEMA_VERSION
    assert store.journal_mode() == "wal"

    reopened = SQLiteStore(tmp_path / "runtime" / "state.sqlite")
    assert reopened.schema_version() == SCHEMA_VERSION


def test_sqlite_store_record_crud_and_deterministic_export(tmp_path: Path) -> None:
    store = SQLiteStore(tmp_path / "state.sqlite")
    store.put_record("decision", "D-0002", {"title": "Use WAL", "status": "active"})
    store.put_record("decision", "D-0001", {"title": "Freeze API", "status": "active"})
    store.put_record("decision", "D-0002", {"title": "Use SQLite WAL", "status": "accepted"})

    got = store.get_record("decision", "D-0002")
    assert got == {"title": "Use SQLite WAL", "status": "accepted"}
    assert [row["id"] for row in store.list_records("decision")] == ["D-0001", "D-0002"]

    exported_first = store.export_markdown("decision")
    exported_second = store.export_markdown("decision")
    assert exported_first == exported_second
    assert "- D-0001 [active] Freeze API" in exported_first
    assert "- D-0002 [accepted] Use SQLite WAL" in exported_first

    assert store.delete_record("decision", "D-0001") is True
    assert store.delete_record("decision", "D-0001") is False
    assert store.get_record("decision", "D-0001") is None


def test_sqlite_store_event_append_and_cursor_replay(tmp_path: Path) -> None:
    store = SQLiteStore(tmp_path / "state.sqlite")
    seq1 = store.append_event("review.pass", {"task": "T-0001"})
    seq2 = store.append_event("pr.merge", {"pr": "P-0001"})
    assert seq2 > seq1

    all_events = store.list_events()
    assert [e["event_type"] for e in all_events] == ["review.pass", "pr.merge"]

    after_first = store.list_events(since_seq=seq1)
    assert len(after_first) == 1
    assert after_first[0]["event_type"] == "pr.merge"

    only_reviews = store.list_events(event_type="review.pass")
    assert len(only_reviews) == 1
    assert only_reviews[0]["payload"] == {"task": "T-0001"}
