"""Unit: optional Postgres and Redis backends degrade cleanly and round-trip via fakes."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import time
import types
from pathlib import Path
from typing import Any

import pytest

import teamwork.backends as backends
from teamwork.backends import PostgresStore, RedisLockBackend, available
from teamwork.io import LOCK_STALE_SECONDS
from teamwork.locks import LockBackend
from teamwork.protocols import StorageBackend

_ROOT = Path(__file__).resolve().parents[2]


class _FakeDb:
    def __init__(self) -> None:
        self.version = 0
        self.records: dict[tuple[str, str], str] = {}
        self.events: list[tuple[int, str, str]] = []
        self.seq = 0


class _FakeCursor:
    def __init__(self, rows: list[tuple[Any, ...]] | None = None, rowcount: int = 0) -> None:
        self._rows = rows or []
        self.rowcount = rowcount

    def fetchone(self) -> tuple[Any, ...] | None:
        return self._rows[0] if self._rows else None

    def fetchall(self) -> list[tuple[Any, ...]]:
        return list(self._rows)


class _FakeConn:
    def __init__(self, db: _FakeDb) -> None:
        self.db = db
        self.closed = False
        self.commits = 0
        self.rollbacks = 0

    def execute(self, sql: str, params: tuple[Any, ...] | None = None) -> _FakeCursor:
        statement = " ".join(sql.split()).upper()
        args = tuple(params or ())
        if statement.startswith("SELECT MAX(VERSION)"):
            return _FakeCursor([(self.db.version,)])
        if statement.startswith("INSERT INTO TEAMWORK_SCHEMA_MIGRATIONS"):
            self.db.version = max(self.db.version, int(args[0]))
            return _FakeCursor()
        if statement.startswith("INSERT INTO TEAMWORK_RECORDS"):
            self.db.records[(args[0], args[1])] = args[2]
            return _FakeCursor(rowcount=1)
        if statement.startswith("SELECT PAYLOAD_JSON FROM TEAMWORK_RECORDS"):
            payload = self.db.records.get((args[0], args[1]))
            return _FakeCursor([(payload,)] if payload is not None else [])
        if statement.startswith("SELECT RECORD_ID, PAYLOAD_JSON FROM TEAMWORK_RECORDS"):
            return _FakeCursor(
                [
                    (rid, payload)
                    for (kind, rid), payload in sorted(self.db.records.items())
                    if kind == args[0]
                ]
            )
        if statement.startswith("DELETE FROM TEAMWORK_RECORDS"):
            key = (args[0], args[1])
            if key in self.db.records:
                del self.db.records[key]
                return _FakeCursor(rowcount=1)
            return _FakeCursor()
        if statement.startswith("INSERT INTO TEAMWORK_EVENTS"):
            self.db.seq += 1
            self.db.events.append((self.db.seq, args[0], args[1]))
            return _FakeCursor([(self.db.seq,)])
        return _FakeCursor()

    def commit(self) -> None:
        self.commits += 1

    def rollback(self) -> None:
        self.rollbacks += 1

    def close(self) -> None:
        self.closed = True


def _fake_psycopg_module(db: _FakeDb) -> types.ModuleType:
    module = types.ModuleType("psycopg")
    calls: list[tuple[str, dict[str, Any]]] = []
    connections: list[_FakeConn] = []

    def connect(dsn: str, **kwargs: Any) -> _FakeConn:
        calls.append((dsn, kwargs))
        conn = _FakeConn(db)
        connections.append(conn)
        return conn

    module.connect = connect
    module.calls = calls
    module.connections = connections
    return module


class _FakeRedisClient:
    def __init__(self, url: str, options: dict[str, Any]) -> None:
        self.url = url
        self.options = options
        self.values: dict[str, str] = {}
        self.expiries: dict[str, float] = {}
        self.clock = time.monotonic

    def _live(self, key: str, now: float) -> str | None:
        expiry = self.expiries.get(key)
        if expiry is not None and expiry <= now:
            self.values.pop(key, None)
            self.expiries.pop(key, None)
            return None
        return self.values.get(key)

    def eval(self, script: str, numkeys: int, *args: Any) -> Any:
        if numkeys == 2:
            lock_key, active_key = (str(args[i]) for i in range(2))
            holder = str(args[2])
            now = self.clock()
            if self._live(lock_key, now) != holder:
                return None
            return self._live(active_key, now)
        assert numkeys == 3
        lock_key, fence_key, active_key = (str(args[i]) for i in range(3))
        argv = args[3:]
        holder = str(argv[0])
        now = self.clock()
        current = self._live(lock_key, now)
        if "psetex" in script:
            if current is not None and current != holder:
                return 0
            ttl_sec = int(argv[1]) / 1000
            self.values[lock_key] = holder
            self.expiries[lock_key] = now + ttl_sec
            epoch = int(self.values.get(fence_key, "0")) + 1
            self.values[fence_key] = str(epoch)
            self.values[active_key] = f"{epoch}\n{holder}"
            self.expiries[active_key] = now + ttl_sec
            return epoch
        if "pexpire" in script:
            if current != holder:
                return 0
            ttl_sec = int(argv[1]) / 1000
            self.expiries[lock_key] = now + ttl_sec
            self.expiries[active_key] = now + ttl_sec
            return 1
        if "del" in script:
            if current != holder:
                return 0
            self.values.pop(lock_key, None)
            self.expiries.pop(lock_key, None)
            self.values.pop(active_key, None)
            self.expiries.pop(active_key, None)
            return 1
        return 0

    def get(self, key: str) -> str | None:
        return self._live(key, self.clock())


def _fake_redis_module() -> tuple[types.ModuleType, list[_FakeRedisClient]]:
    module = types.ModuleType("redis")
    clients: list[_FakeRedisClient] = []

    def from_url(url: str, **kwargs: Any) -> _FakeRedisClient:
        client = _FakeRedisClient(url, kwargs)
        clients.append(client)
        return client

    module.from_url = from_url
    return module, clients


def test_available_is_false_and_import_succeeds_in_bare_env() -> None:
    env = {key: value for key, value in os.environ.items() if not key.startswith("TEAMWORK_")}
    env["PYTHONPATH"] = str(_ROOT / "src")
    script = (
        "import json, sys; from teamwork.backends import available; "
        "print(json.dumps(available())); "
        "assert 'psycopg' not in sys.modules and 'redis' not in sys.modules"
    )
    result = subprocess.run(
        [sys.executable, "-S", "-c", script],
        cwd=_ROOT,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stderr
    assert json.loads(result.stdout.strip()) == {"postgres": False, "redis": False}


def test_available_uses_find_spec_without_importing_either_library(monkeypatch) -> None:
    probed: list[str] = []
    monkeypatch.setattr(
        backends.importlib.util,
        "find_spec",
        lambda name: probed.append(name) or types.SimpleNamespace(),
    )
    assert available() == {"postgres": True, "redis": True}
    assert sorted(probed) == ["psycopg", "redis"]
    assert "psycopg" not in sys.modules
    assert "redis" not in sys.modules


@pytest.mark.parametrize(
    ("module_name", "factory", "extra", "env_key"),
    [
        ("psycopg", PostgresStore, "postgres", "TEAMWORK_POSTGRES_DSN"),
        ("redis", RedisLockBackend, "redis", "TEAMWORK_REDIS_URL"),
    ],
)
def test_missing_extra_raises_clear_importerror_without_leaking_env(
    monkeypatch, module_name: str, factory, extra: str, env_key: str
) -> None:
    monkeypatch.setitem(sys.modules, module_name, None)
    monkeypatch.setenv(env_key, "postgresql-example-dsn")
    with pytest.raises(ImportError) as exc:
        factory()
    assert extra in str(exc.value)
    assert "s3cr3t" not in str(exc.value)


def test_constructors_require_env_configuration(monkeypatch) -> None:
    monkeypatch.setitem(sys.modules, "psycopg", _fake_psycopg_module(_FakeDb()))
    module, _ = _fake_redis_module()
    monkeypatch.setitem(sys.modules, "redis", module)
    monkeypatch.delenv("TEAMWORK_POSTGRES_DSN", raising=False)
    monkeypatch.delenv("TEAMWORK_REDIS_URL", raising=False)
    with pytest.raises(ValueError, match="TEAMWORK_POSTGRES_DSN"):
        PostgresStore()
    with pytest.raises(ValueError, match="TEAMWORK_REDIS_URL"):
        RedisLockBackend()


def test_postgres_store_roundtrip_uses_env_dsn(capsys, monkeypatch) -> None:
    dsn = "postgresql-example-dsn"
    module = _fake_psycopg_module(_FakeDb())
    monkeypatch.setitem(sys.modules, "psycopg", module)
    monkeypatch.setenv("TEAMWORK_POSTGRES_DSN", dsn)

    store = PostgresStore()
    assert isinstance(store, StorageBackend)
    assert module.calls[0][0] == dsn
    assert 0 < module.calls[0][1]["connect_timeout"] <= 60
    assert store.schema_version() == 1

    store.put_record("decision", "D-0002", {"title": "Use WAL", "status": "active"})
    store.put_record("decision", "D-0001", {"title": "Freeze API", "status": "active"})
    store.put_record("decision", "D-0002", {"title": "Use WAL", "status": "accepted"})
    assert store.get_record("decision", "D-0002") == {"status": "accepted", "title": "Use WAL"}
    assert [row["id"] for row in store.list_records("decision")] == ["D-0001", "D-0002"]
    markdown = store.export_markdown("decision")
    assert markdown == store.export_markdown("decision")
    assert "- D-0001 [active] Freeze API" in markdown

    assert store.append_event("review.pass", {"task": "T-0001"}) == 1
    assert store.append_event("pr.merge", {"task": "T-0001"}) == 2
    assert store.delete_record("decision", "D-0001") is True
    assert store.delete_record("decision", "D-0001") is False
    assert store.get_record("decision", "D-0001") is None
    assert all(
        conn.closed and conn.commits > 0 and conn.rollbacks == 0 for conn in module.connections
    )

    captured = capsys.readouterr()
    assert captured.out == ""
    assert captured.err == ""


def test_redis_lock_roundtrip_uses_env_url(capsys, monkeypatch) -> None:
    url = "redis-example-url"
    module, clients = _fake_redis_module()
    monkeypatch.setitem(sys.modules, "redis", module)
    monkeypatch.setenv("TEAMWORK_REDIS_URL", url)

    backend = RedisLockBackend()
    assert isinstance(backend, LockBackend)
    assert clients[0].url == url
    assert 0 < clients[0].options["socket_connect_timeout"] <= 60
    assert 0 < clients[0].options["socket_timeout"] <= 60

    assert backend.acquire("task:T-1", "Developer-1", 5.0) is True
    assert backend.owner("task:T-1") == "Developer-1"
    assert backend.acquire("task:T-1", "Developer-2", 5.0) is False
    assert backend.acquire("task:T-1", "Developer-1", 5.0) is True
    assert backend.renew("task:T-1", "Developer-2", 5.0) is False
    assert backend.renew("task:T-1", "Developer-1", 5.0) is True
    assert backend.release("task:T-1", "Developer-2") is False
    assert backend.release("task:T-1", "Developer-1") is True
    assert backend.owner("task:T-1") is None

    captured = capsys.readouterr()
    assert captured.out == ""
    assert captured.err == ""


def test_redis_lock_ttl_comes_from_lock_config_and_expires(monkeypatch) -> None:
    assert backends._DEFAULT_TTL_SECONDS == max(float(LOCK_STALE_SECONDS), 0.001)
    module, clients = _fake_redis_module()
    monkeypatch.setitem(sys.modules, "redis", module)
    monkeypatch.setenv("TEAMWORK_REDIS_URL", "redis://localhost:6379/0")
    backend = RedisLockBackend()
    client = clients[0]
    now = [1000.0]
    client.clock = lambda: now[0]

    assert backend.acquire("task:T-2", "Developer-1", 0.0) is True
    assert client.expiries["teamwork:lock:{task:T-2}"] == pytest.approx(now[0] + LOCK_STALE_SECONDS)
    now[0] += LOCK_STALE_SECONDS + 0.01
    assert backend.owner("task:T-2") is None
    assert backend.acquire("task:T-2", "Developer-2", 5.0) is True
