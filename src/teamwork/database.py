"""SQLite backup, restore, verification and migration as dict verdicts."""

from __future__ import annotations

import os
import sqlite3
import tempfile
from collections.abc import Iterator
from contextlib import closing, contextmanager
from pathlib import Path

from teamwork import io as io_util
from teamwork import store

_TIMEOUT = 5.0


@contextmanager
def _connect(path: Path) -> Iterator[sqlite3.Connection]:
    with closing(sqlite3.connect(str(path), timeout=_TIMEOUT)) as conn:
        conn.execute("PRAGMA busy_timeout=5000")
        with conn:
            yield conn


def _checkpoint(conn: sqlite3.Connection) -> bool:
    row = conn.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchone()
    return bool(row and int(row[0]) == 0)


def _schema_version(conn: sqlite3.Connection) -> int:
    try:
        row = conn.execute("SELECT MAX(version) FROM schema_migrations").fetchone()
    except sqlite3.Error:
        return 0
    return int(row[0]) if row and row[0] is not None else 0


def _version_on_disk(path: Path) -> int:
    if not path.is_file():
        return 0
    try:
        with closing(sqlite3.connect(str(path), timeout=_TIMEOUT)) as conn:
            return _schema_version(conn)
    except (OSError, sqlite3.Error):
        return 0


def _count_rows(conn: sqlite3.Connection) -> int:
    total = 0
    for statement in ("SELECT COUNT(*) FROM records", "SELECT COUNT(*) FROM events"):
        try:
            row = conn.execute(statement).fetchone()
        except sqlite3.Error:
            continue
        if row:
            total += int(row[0])
    return total


def _clear_wal_sidecars(path: Path) -> None:
    for suffix in ("-wal", "-shm"):
        Path(f"{path}{suffix}").unlink(missing_ok=True)


def backup(db_path: Path, dest: Path) -> dict:
    """Checkpoint the WAL and copy the live database to `dest`."""
    if not db_path.is_file():
        return {
            "ok": False,
            "bytes": 0,
            "checkpoint": False,
            "reason": f"source database not found: {db_path}",
        }
    try:
        dest.parent.mkdir(parents=True, exist_ok=True)
        fd, temp_name = tempfile.mkstemp(prefix=f".{dest.name}.", suffix=".backup", dir=dest.parent)
        os.close(fd)
        temp_path = Path(temp_name)
        try:
            with _connect(db_path) as source:
                checkpoint = _checkpoint(source)
                with _connect(temp_path) as target:
                    source.backup(target)
                    _checkpoint(target)
            _clear_wal_sidecars(temp_path)
            if dest.is_file():
                try:
                    os.chmod(temp_path, dest.stat().st_mode & 0o777)
                except OSError:
                    pass
            io_util._replace_with_retry(temp_path, dest)
            _clear_wal_sidecars(dest)
            return {"ok": True, "bytes": dest.stat().st_size, "checkpoint": checkpoint}
        finally:
            temp_path.unlink(missing_ok=True)
            _clear_wal_sidecars(temp_path)
    except (OSError, sqlite3.Error) as exc:
        return {
            "ok": False,
            "bytes": 0,
            "checkpoint": False,
            "reason": f"backup failed: {exc}",
        }


def restore(db_path: Path, src: Path, *, force: bool = False) -> dict:
    """Replace `db_path` from `src` using SQLite online backup under an exclusive lock."""
    if db_path.exists() and not force:
        return {
            "ok": False,
            "rows": 0,
            "reason": "destination exists; pass --force (force=True) to replace it",
        }
    if not src.is_file():
        return {"ok": False, "rows": 0, "reason": f"source database not found: {src}"}
    try:
        db_path.parent.mkdir(parents=True, exist_ok=True)
        lock_path = db_path.with_name(f".{db_path.name}.restore.lock")
        with io_util.lock(lock_path):
            if db_path.exists() and not force:
                return {
                    "ok": False,
                    "rows": 0,
                    "reason": "destination exists; pass --force (force=True) to replace it",
                }
            fd, temp_name = tempfile.mkstemp(
                prefix=f".{db_path.name}.", suffix=".restore", dir=db_path.parent
            )
            temp_path = Path(temp_name)
            os.close(fd)
            try:
                with _connect(src) as source:
                    with _connect(temp_path) as target:
                        source.backup(target)
                        _checkpoint(target)
                with closing(sqlite3.connect(str(temp_path), timeout=_TIMEOUT)) as check:
                    row = check.execute("PRAGMA integrity_check").fetchone()
                    integrity = str(row[0]) if row else "no result"
                    if integrity != "ok":
                        return {"ok": False, "rows": 0, "reason": f"restored image: {integrity}"}
                    rows = _count_rows(check)
                _clear_wal_sidecars(temp_path)
                if db_path.is_file():
                    with _connect(temp_path) as verified_src:
                        with _connect(db_path) as dst_conn:
                            verified_src.backup(dst_conn)
                            _checkpoint(dst_conn)
                else:
                    io_util._replace_with_retry(temp_path, db_path)
                    _clear_wal_sidecars(db_path)
                return {"ok": True, "rows": rows, "reason": ""}
            finally:
                temp_path.unlink(missing_ok=True)
                _clear_wal_sidecars(temp_path)
    except SystemExit as exc:
        return {"ok": False, "rows": 0, "reason": f"restore lock failed (exit {exc.code})"}
    except (OSError, sqlite3.Error) as exc:
        return {"ok": False, "rows": 0, "reason": f"restore failed: {exc}"}


def verify(db_path: Path) -> dict:
    """Report integrity, schema version and journal mode without mutating the db."""
    if not db_path.is_file():
        return {"ok": False, "integrity": "missing", "schema_version": 0, "journal_mode": ""}
    try:
        with closing(sqlite3.connect(str(db_path), timeout=_TIMEOUT)) as conn:
            row = conn.execute("PRAGMA integrity_check").fetchone()
            integrity = str(row[0]) if row else "unknown"
            mode = conn.execute("PRAGMA journal_mode").fetchone()
            journal_mode = str(mode[0]).lower() if mode else ""
            version = _schema_version(conn)
        return {
            "ok": integrity == "ok",
            "integrity": integrity,
            "schema_version": version,
            "journal_mode": journal_mode,
        }
    except (OSError, sqlite3.Error):
        return {"ok": False, "integrity": "unreadable", "schema_version": 0, "journal_mode": ""}


def migrate(db_path: Path) -> dict:
    """Apply store._MIGRATIONS through SQLiteStore and report the version change."""
    before = _version_on_disk(db_path)
    try:
        database = store.SQLiteStore(db_path)
        after = database.schema_version()
    except (OSError, sqlite3.Error) as exc:
        return {"ok": False, "from": before, "to": before, "reason": f"migrate failed: {exc}"}
    if after != store.SCHEMA_VERSION:
        return {
            "ok": False,
            "from": before,
            "to": after,
            "reason": f"schema version mismatch: expected {store.SCHEMA_VERSION}, got {after}",
        }
    return {"ok": True, "from": before, "to": after}
