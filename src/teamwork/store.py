"""Stdlib SQLite-WAL transactional store with schema versioning and deterministic Markdown export."""

from __future__ import annotations

import datetime
import json
import re
import sqlite3
from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from pathlib import Path
from typing import Any

SCHEMA_VERSION = 2
_IDENT_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")


def validate_identifier(name: str) -> str:
    """Validate a SQLite table or column identifier against ``^[A-Za-z_][A-Za-z0-9_]*$``."""
    text = str(name or "")
    if not _IDENT_RE.fullmatch(text):
        raise ValueError(f"invalid SQLite identifier: {name!r}")
    return text


_MIGRATIONS: tuple[tuple[int, str], ...] = (
    (
        1,
        """
        CREATE TABLE IF NOT EXISTS schema_migrations (
            version INTEGER PRIMARY KEY,
            applied_at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS records (
            kind TEXT NOT NULL,
            record_id TEXT NOT NULL,
            payload_json TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            PRIMARY KEY (kind, record_id)
        );
        CREATE TABLE IF NOT EXISTS events (
            seq INTEGER PRIMARY KEY AUTOINCREMENT,
            event_type TEXT NOT NULL,
            payload_json TEXT NOT NULL,
            created_at TEXT NOT NULL
        );
        CREATE INDEX IF NOT EXISTS idx_records_kind ON records(kind);
        CREATE INDEX IF NOT EXISTS idx_events_type ON events(event_type);
        """,
    ),
    (
        2,
        """
        ALTER TABLE records ADD COLUMN epoch INTEGER NOT NULL DEFAULT 0;
        """,
    ),
)


def _migration_statements(ddl: str) -> tuple[str, ...]:
    return tuple(part.strip() for part in ddl.split(";") if part.strip())


def _utc_now() -> str:
    return datetime.datetime.now(datetime.UTC).replace(microsecond=0).isoformat()


class SQLiteStore:
    """Zero-dependency SQLite-WAL backend satisfying the StorageBackend protocol."""

    def __init__(self, db_path: Path) -> None:
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_db()

    @contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        conn = sqlite3.connect(str(self.db_path), timeout=5.0)
        try:
            conn.execute("PRAGMA journal_mode=WAL")
            conn.execute("PRAGMA synchronous=NORMAL")
            conn.execute("PRAGMA busy_timeout=5000")
            conn.execute("PRAGMA foreign_keys=ON")
            with conn:
                yield conn
        finally:
            conn.close()

    def _init_db(self) -> None:
        conn = sqlite3.connect(str(self.db_path), timeout=5.0, isolation_level=None)
        try:
            conn.execute("PRAGMA journal_mode=WAL")
            conn.execute("PRAGMA synchronous=NORMAL")
            conn.execute("PRAGMA busy_timeout=5000")
            conn.execute("PRAGMA foreign_keys=ON")
            conn.execute("BEGIN IMMEDIATE")
            try:
                conn.execute(
                    "CREATE TABLE IF NOT EXISTS schema_migrations "
                    "(version INTEGER PRIMARY KEY, applied_at TEXT NOT NULL)"
                )
                current = self._current_version(conn)
                for version, ddl in _MIGRATIONS:
                    if version <= current:
                        continue
                    for statement in _migration_statements(ddl):
                        conn.execute(statement)
                    conn.execute(
                        "INSERT OR IGNORE INTO schema_migrations (version, applied_at) VALUES (?, ?)",
                        (version, _utc_now()),
                    )
            except BaseException:
                conn.execute("ROLLBACK")
                raise
            else:
                conn.execute("COMMIT")
        finally:
            conn.close()

    @staticmethod
    def _current_version(conn: sqlite3.Connection) -> int:
        row = conn.execute("SELECT MAX(version) FROM schema_migrations").fetchone()
        return int(row[0]) if row and row[0] is not None else 0

    def schema_version(self) -> int:
        with self._connect() as conn:
            return self._current_version(conn)

    def journal_mode(self) -> str:
        with self._connect() as conn:
            row = conn.execute("PRAGMA journal_mode").fetchone()
            return str(row[0]).lower() if row else ""

    def put_record(
        self, kind: str, record_id: str, payload: Mapping[str, Any], epoch: int = 0
    ) -> None:
        encoded = json.dumps(dict(payload), sort_keys=True, ensure_ascii=False)
        conn = sqlite3.connect(str(self.db_path), timeout=5.0, isolation_level=None)
        try:
            conn.execute("PRAGMA journal_mode=WAL")
            conn.execute("PRAGMA synchronous=NORMAL")
            conn.execute("PRAGMA busy_timeout=5000")
            conn.execute("PRAGMA foreign_keys=ON")
            conn.execute("BEGIN IMMEDIATE")
            try:
                row = conn.execute(
                    "SELECT epoch FROM records WHERE kind = ? AND record_id = ?",
                    (kind, record_id),
                ).fetchone()
                current_epoch = int(row[0]) if row and row[0] is not None else 0
                if epoch and current_epoch and epoch < current_epoch:
                    raise ValueError(
                        f"stale fencing epoch {epoch} for {kind}/{record_id} (current {current_epoch})"
                    )
                stored_epoch = max(current_epoch, int(epoch or 0))
                conn.execute(
                    "INSERT INTO records (kind, record_id, payload_json, updated_at, epoch) "
                    "VALUES (?, ?, ?, ?, ?) "
                    "ON CONFLICT(kind, record_id) DO UPDATE SET "
                    "payload_json = excluded.payload_json, "
                    "updated_at = excluded.updated_at, "
                    "epoch = MAX(records.epoch, excluded.epoch)",
                    (kind, record_id, encoded, _utc_now(), stored_epoch),
                )
            except BaseException:
                conn.execute("ROLLBACK")
                raise
            else:
                conn.execute("COMMIT")
        finally:
            conn.close()

    def get_record(self, kind: str, record_id: str) -> dict[str, Any] | None:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT payload_json FROM records WHERE kind = ? AND record_id = ?",
                (kind, record_id),
            ).fetchone()
        if row is None:
            return None
        loaded = json.loads(str(row[0]))
        return dict(loaded) if isinstance(loaded, dict) else None

    def list_records(self, kind: str) -> list[dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT record_id, payload_json FROM records WHERE kind = ? ORDER BY record_id ASC",
                (kind,),
            ).fetchall()
        out: list[dict[str, Any]] = []
        for record_id, payload_json in rows:
            item = json.loads(str(payload_json))
            if isinstance(item, dict):
                item.setdefault("id", str(record_id))
                out.append(item)
        return out

    def delete_record(self, kind: str, record_id: str) -> bool:
        with self._connect() as conn:
            cur = conn.execute(
                "DELETE FROM records WHERE kind = ? AND record_id = ?",
                (kind, record_id),
            )
            return cur.rowcount > 0

    def append_event(self, event_type: str, payload: Mapping[str, Any]) -> int:
        encoded = json.dumps(dict(payload), sort_keys=True, ensure_ascii=False)
        with self._connect() as conn:
            cur = conn.execute(
                "INSERT INTO events (event_type, payload_json, created_at) VALUES (?, ?, ?)",
                (event_type, encoded, _utc_now()),
            )
            return int(cur.lastrowid or 0)

    def list_events(
        self, event_type: str | None = None, since_seq: int = 0
    ) -> list[dict[str, Any]]:
        with self._connect() as conn:
            if event_type:
                rows = conn.execute(
                    "SELECT seq, event_type, payload_json, created_at FROM events "
                    "WHERE event_type = ? AND seq > ? ORDER BY seq ASC",
                    (event_type, since_seq),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT seq, event_type, payload_json, created_at FROM events "
                    "WHERE seq > ? ORDER BY seq ASC",
                    (since_seq,),
                ).fetchall()
        return [
            {
                "seq": int(seq),
                "event_type": str(etype),
                "payload": json.loads(str(pjson)),
                "created_at": str(created_at),
            }
            for seq, etype, pjson, created_at in rows
        ]

    def export_markdown(self, kind: str) -> str:
        items = self.list_records(kind)
        lines = [f"# {kind.capitalize()} ({len(items)})", ""]
        for item in items:
            rid = str(item.get("id") or "")
            summary = str(item.get("title") or item.get("summary") or item.get("statement") or "")
            status = str(item.get("status") or "")
            tag = f" [{status}]" if status else ""
            lines.append(f"- {rid}{tag} {summary}".rstrip())
        return "\n".join(lines).rstrip() + "\n"
