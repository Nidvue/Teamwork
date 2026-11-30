"""Optional Postgres and Redis coordination backends; the core stays stdlib-only."""

from __future__ import annotations

import datetime
import importlib.util
import json
import os
from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from typing import Any

from .io import LOCK_STALE_SECONDS, LOCK_TIMEOUT
from .locks import LockBackend
from .protocols import StorageBackend

_CONNECT_TIMEOUT_SECONDS = min(float(LOCK_TIMEOUT), 5.0)
_DEFAULT_TTL_SECONDS = max(float(LOCK_STALE_SECONDS), 0.001)

_SCHEMA: tuple[str, ...] = (
    "CREATE TABLE IF NOT EXISTS teamwork_schema_migrations "
    "(version INTEGER PRIMARY KEY, applied_at TIMESTAMPTZ NOT NULL)",
    "CREATE TABLE IF NOT EXISTS teamwork_records ("
    "kind TEXT NOT NULL, record_id TEXT NOT NULL, payload_json TEXT NOT NULL, "
    "updated_at TIMESTAMPTZ NOT NULL, PRIMARY KEY (kind, record_id))",
    "CREATE TABLE IF NOT EXISTS teamwork_events ("
    "seq BIGSERIAL PRIMARY KEY, event_type TEXT NOT NULL, "
    "payload_json TEXT NOT NULL, created_at TIMESTAMPTZ NOT NULL)",
    "CREATE INDEX IF NOT EXISTS idx_teamwork_records_kind ON teamwork_records(kind)",
)

_PG_EXTRA = "PostgresStore requires the 'postgres' extra: pip install teamwork[postgres]"
_REDIS_EXTRA = "RedisLockBackend requires the 'redis' extra: pip install teamwork[redis]"

_ACQUIRE_SCRIPT = (
    "local current = redis.call('get', KEYS[1]) "
    "if current and current ~= ARGV[1] then return 0 end "
    "redis.call('psetex', KEYS[1], ARGV[2], ARGV[1]) return 1"
)
_RENEW_SCRIPT = (
    "if redis.call('get', KEYS[1]) == ARGV[1] then "
    "return redis.call('pexpire', KEYS[1], ARGV[2]) else return 0 end"
)
_RELEASE_SCRIPT = (
    "if redis.call('get', KEYS[1]) == ARGV[1] then "
    "return redis.call('del', KEYS[1]) else return 0 end"
)


def available() -> dict:
    """Report whether each optional extra is installed, without importing it."""
    return {
        "postgres": importlib.util.find_spec("psycopg") is not None,
        "redis": importlib.util.find_spec("redis") is not None,
    }


def _utc_now() -> str:
    return datetime.datetime.now(datetime.UTC).replace(microsecond=0).isoformat()


class PostgresStore(StorageBackend):
    """StorageBackend persisting records and events in Postgres through psycopg."""

    def __init__(self) -> None:
        try:
            import psycopg
        except ImportError:
            raise ImportError(_PG_EXTRA) from None
        dsn = os.environ.get("TEAMWORK_POSTGRES_DSN", "").strip()
        if not dsn:
            raise ValueError("TEAMWORK_POSTGRES_DSN is not set")
        self._psycopg = psycopg
        self._dsn = dsn
        self._init_schema()

    @contextmanager
    def _transaction(self) -> Iterator[Any]:
        conn = self._psycopg.connect(self._dsn, connect_timeout=_CONNECT_TIMEOUT_SECONDS)
        try:
            yield conn
        except BaseException:
            conn.rollback()
            raise
        else:
            conn.commit()
        finally:
            conn.close()

    def _init_schema(self) -> None:
        with self._transaction() as conn:
            for ddl in _SCHEMA:
                conn.execute(ddl)
            conn.execute(
                "INSERT INTO teamwork_schema_migrations (version, applied_at) "
                "VALUES (%s, %s) ON CONFLICT (version) DO NOTHING",
                (1, _utc_now()),
            )

    def schema_version(self) -> int:
        with self._transaction() as conn:
            row = conn.execute("SELECT MAX(version) FROM teamwork_schema_migrations").fetchone()
        return int(row[0]) if row is not None and row[0] is not None else 0

    def put_record(self, kind: str, record_id: str, payload: Mapping[str, Any]) -> None:
        encoded = json.dumps(dict(payload), sort_keys=True, ensure_ascii=False)
        with self._transaction() as conn:
            conn.execute(
                "INSERT INTO teamwork_records (kind, record_id, payload_json, updated_at) "
                "VALUES (%s, %s, %s, %s) "
                "ON CONFLICT (kind, record_id) DO UPDATE SET "
                "payload_json = EXCLUDED.payload_json, updated_at = EXCLUDED.updated_at",
                (kind, record_id, encoded, _utc_now()),
            )

    def get_record(self, kind: str, record_id: str) -> dict[str, Any] | None:
        with self._transaction() as conn:
            row = conn.execute(
                "SELECT payload_json FROM teamwork_records WHERE kind = %s AND record_id = %s",
                (kind, record_id),
            ).fetchone()
        if row is None:
            return None
        loaded = json.loads(str(row[0]))
        return dict(loaded) if isinstance(loaded, dict) else None

    def list_records(self, kind: str) -> list[dict[str, Any]]:
        with self._transaction() as conn:
            rows = conn.execute(
                "SELECT record_id, payload_json FROM teamwork_records "
                "WHERE kind = %s ORDER BY record_id ASC",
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
        with self._transaction() as conn:
            cur = conn.execute(
                "DELETE FROM teamwork_records WHERE kind = %s AND record_id = %s",
                (kind, record_id),
            )
            return cur.rowcount > 0

    def append_event(self, event_type: str, payload: Mapping[str, Any]) -> int:
        encoded = json.dumps(dict(payload), sort_keys=True, ensure_ascii=False)
        with self._transaction() as conn:
            cur = conn.execute(
                "INSERT INTO teamwork_events (event_type, payload_json, created_at) "
                "VALUES (%s, %s, %s) RETURNING seq",
                (event_type, encoded, _utc_now()),
            )
            row = cur.fetchone()
        return int(row[0]) if row is not None else 0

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


class RedisLockBackend(LockBackend):
    """LockBackend holding TTL leases in Redis through redis-py."""

    def __init__(self, *, ttl_seconds: float | None = None) -> None:
        try:
            import redis
        except ImportError:
            raise ImportError(_REDIS_EXTRA) from None
        url = os.environ.get("TEAMWORK_REDIS_URL", "").strip()
        if not url:
            raise ValueError("TEAMWORK_REDIS_URL is not set")
        self._ttl_seconds = float(ttl_seconds) if ttl_seconds is not None else _DEFAULT_TTL_SECONDS
        self._client = redis.from_url(
            url,
            socket_connect_timeout=_CONNECT_TIMEOUT_SECONDS,
            socket_timeout=_CONNECT_TIMEOUT_SECONDS,
            decode_responses=True,
        )

    @staticmethod
    def _key(key: str) -> str:
        return f"teamwork:lock:{key}"

    def _milliseconds(self, ttl_seconds: float) -> int:
        ttl = float(ttl_seconds) if ttl_seconds > 0 else self._ttl_seconds
        return max(1, int(ttl * 1000))

    def acquire(self, key: str, holder: str, ttl_seconds: float) -> bool:
        ms = self._milliseconds(ttl_seconds)
        return bool(self._client.eval(_ACQUIRE_SCRIPT, 1, self._key(key), holder, ms))

    def renew(self, key: str, holder: str, ttl_seconds: float) -> bool:
        ms = self._milliseconds(ttl_seconds)
        return bool(self._client.eval(_RENEW_SCRIPT, 1, self._key(key), holder, ms))

    def release(self, key: str, holder: str) -> bool:
        return bool(self._client.eval(_RELEASE_SCRIPT, 1, self._key(key), holder))

    def owner(self, key: str) -> str | None:
        value = self._client.get(self._key(key))
        return str(value) if value is not None else None
