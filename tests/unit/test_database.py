"""Unit: SQLite backup/restore round trips, verify verdicts and idempotent migration."""

from __future__ import annotations

from pathlib import Path

from teamwork import store
from teamwork.database import backup, migrate, restore, verify


def _seed(db_path: Path) -> store.SQLiteStore:
    database = store.SQLiteStore(db_path)
    database.put_record("task", "T-0001", {"title": "first", "status": "active"})
    database.put_record("task", "T-0002", {"title": "second", "status": "done"})
    database.append_event("task.add", {"id": "T-0001"})
    database.append_event("task.add", {"id": "T-0002"})
    return database


def test_backup_then_restore_recovers_exact_records_and_events(tmp_path: Path) -> None:
    db_path = tmp_path / "runtime" / "state.sqlite"
    database = _seed(db_path)
    dest = tmp_path / "backups" / "state.sqlite"

    saved = backup(db_path, dest)
    assert saved["ok"] is True
    assert saved["bytes"] > 0
    assert saved["checkpoint"] is True

    database.delete_record("task", "T-0001")
    database.put_record("task", "T-0002", {"title": "corrupted", "status": "active"})
    database.append_event("task.delete", {"id": "T-0001"})
    assert len(database.list_events()) == 3

    recovered = restore(db_path, dest, force=True)
    assert recovered["ok"] is True
    assert recovered["rows"] == 4

    reopened = store.SQLiteStore(db_path)
    assert [row["id"] for row in reopened.list_records("task")] == ["T-0001", "T-0002"]
    assert reopened.get_record("task", "T-0002") == {"title": "second", "status": "done"}
    events = reopened.list_events()
    assert [event["event_type"] for event in events] == ["task.add", "task.add"]
    assert [event["payload"] for event in events] == [{"id": "T-0001"}, {"id": "T-0002"}]


def test_verify_reports_ok_integrity_schema_and_wal(tmp_path: Path) -> None:
    db_path = tmp_path / "state.sqlite"
    _seed(db_path)

    report = verify(db_path)
    assert report["ok"] is True
    assert report["integrity"] == "ok"
    assert report["schema_version"] == store.SCHEMA_VERSION
    assert "wal" in report["journal_mode"]


def test_restore_refuses_overwrite_unless_forced(tmp_path: Path) -> None:
    live = tmp_path / "state.sqlite"
    _seed(live)
    source = tmp_path / "backup.sqlite"
    assert backup(live, source)["ok"] is True
    store.SQLiteStore(live).put_record("task", "S-0001", {"title": "sentinel"})

    refused = restore(live, source)
    assert refused["ok"] is False
    assert refused["rows"] == 0
    assert refused["reason"]
    assert store.SQLiteStore(live).get_record("task", "S-0001") is not None

    forced = restore(live, source, force=True)
    assert forced == {"ok": True, "rows": 4, "reason": ""}
    assert store.SQLiteStore(live).get_record("task", "S-0001") is None


def test_migrate_is_idempotent_on_fresh_and_migrated_db(tmp_path: Path) -> None:
    db_path = tmp_path / "nested" / "state.sqlite"

    first = migrate(db_path)
    assert first == {"ok": True, "from": 0, "to": store.SCHEMA_VERSION}

    second = migrate(db_path)
    assert second == {"ok": True, "from": store.SCHEMA_VERSION, "to": store.SCHEMA_VERSION}
    assert verify(db_path)["schema_version"] == store.SCHEMA_VERSION


def test_missing_and_corrupt_inputs_return_verdicts_not_tracebacks(tmp_path: Path) -> None:
    missing = tmp_path / "missing.sqlite"

    assert backup(missing, tmp_path / "out.sqlite")["ok"] is False
    report = verify(missing)
    assert report == {"ok": False, "integrity": "missing", "schema_version": 0, "journal_mode": ""}

    refused = restore(tmp_path / "live.sqlite", missing, force=True)
    assert refused["ok"] is False
    assert refused["rows"] == 0
    assert "not found" in refused["reason"]

    corrupt = tmp_path / "corrupt.sqlite"
    corrupt.write_text("not a database", encoding="utf-8")
    failed = restore(tmp_path / "live.sqlite", corrupt, force=True)
    assert failed["ok"] is False
    assert failed["rows"] == 0
    assert failed["reason"]
