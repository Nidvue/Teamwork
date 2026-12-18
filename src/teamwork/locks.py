"""Pluggable distributed LockBackend protocol with SQLite-WAL and in-memory TTL leases."""

from __future__ import annotations

import sqlite3
import time
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Protocol, runtime_checkable


@runtime_checkable
class LockBackend(Protocol):
    """Lease-based exclusive lock contract for single-host or distributed multi-node teams."""

    def acquire(self, key: str, holder: str, ttl_seconds: float) -> bool: ...

    def renew(self, key: str, holder: str, ttl_seconds: float) -> bool: ...

    def release(self, key: str, holder: str) -> bool: ...

    def owner(self, key: str) -> str | None: ...

    def fence(self, key: str, holder: str) -> int | None: ...

    def verify_fence(self, key: str, holder: str, epoch: int) -> bool: ...


class InMemoryLockBackend:
    """Fast in-process LockBackend for unit tests and single-process orchestration."""

    def __init__(self) -> None:
        self._leases: dict[str, tuple[str, float, int]] = {}
        self._epochs: dict[str, int] = {}

    def _purge(self, key: str, now: float) -> None:
        entry = self._leases.get(key)
        if entry is not None and entry[1] <= now:
            self._leases.pop(key, None)

    def acquire(self, key: str, holder: str, ttl_seconds: float) -> bool:
        now = time.monotonic()
        self._purge(key, now)
        entry = self._leases.get(key)
        if entry is not None and entry[0] != holder:
            return False
        epoch = self._epochs.get(key, 0) + 1
        self._epochs[key] = epoch
        self._leases[key] = (holder, now + max(ttl_seconds, 0.001), epoch)
        return True

    def renew(self, key: str, holder: str, ttl_seconds: float) -> bool:
        now = time.monotonic()
        self._purge(key, now)
        entry = self._leases.get(key)
        if entry is None or entry[0] != holder:
            return False
        self._leases[key] = (holder, now + max(ttl_seconds, 0.001), entry[2])
        return True

    def release(self, key: str, holder: str) -> bool:
        now = time.monotonic()
        self._purge(key, now)
        entry = self._leases.get(key)
        if entry is None or entry[0] != holder:
            return False
        self._leases.pop(key, None)
        return True

    def owner(self, key: str) -> str | None:
        now = time.monotonic()
        self._purge(key, now)
        entry = self._leases.get(key)
        return entry[0] if entry is not None else None

    def fence(self, key: str, holder: str) -> int | None:
        """Return the current fencing epoch when ``holder`` owns a live lease."""
        now = time.monotonic()
        self._purge(key, now)
        entry = self._leases.get(key)
        return entry[2] if entry is not None and entry[0] == holder else None

    def verify_fence(self, key: str, holder: str, epoch: int) -> bool:
        """True only for the holder whose lease still carries ``epoch``."""
        return self.fence(key, holder) == epoch


class SQLiteLockBackend:
    """Atomic SQLite-WAL lease lock backend with automatic TTL expiry."""

    def __init__(self, db_path: Path) -> None:
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        with self._connect() as conn:
            conn.execute(
                "CREATE TABLE IF NOT EXISTS leases ("
                "lock_key TEXT PRIMARY KEY, "
                "holder TEXT NOT NULL, "
                "expires_at REAL NOT NULL, "
                "epoch INTEGER NOT NULL DEFAULT 0)"
            )
            conn.execute(
                "CREATE TABLE IF NOT EXISTS lock_epochs ("
                "lock_key TEXT PRIMARY KEY, "
                "epoch INTEGER NOT NULL DEFAULT 0)"
            )
            columns = {str(row[1]) for row in conn.execute("PRAGMA table_info(leases)")}
            if "epoch" not in columns:
                conn.execute("ALTER TABLE leases ADD COLUMN epoch INTEGER NOT NULL DEFAULT 0")
            existing_epochs = conn.execute("SELECT lock_key, epoch FROM leases").fetchall()
            for row_key, row_epoch in existing_epochs:
                conn.execute(
                    "INSERT INTO lock_epochs (lock_key, epoch) VALUES (?, ?) "
                    "ON CONFLICT(lock_key) DO UPDATE SET "
                    "epoch = MAX(lock_epochs.epoch, excluded.epoch)",
                    (row_key, row_epoch),
                )

    @contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        conn = sqlite3.connect(str(self.db_path), timeout=5.0)
        try:
            conn.execute("PRAGMA journal_mode=WAL")
            conn.execute("PRAGMA busy_timeout=5000")
            with conn:
                yield conn
        finally:
            conn.close()

    def acquire(self, key: str, holder: str, ttl_seconds: float) -> bool:
        now = time.time()
        expires = now + max(ttl_seconds, 0.001)
        with self._connect() as conn:
            conn.execute("DELETE FROM leases WHERE lock_key = ? AND expires_at <= ?", (key, now))
            row = conn.execute(
                "SELECT holder, epoch FROM leases WHERE lock_key = ?", (key,)
            ).fetchone()
            if row is not None and str(row[0]) != holder:
                return False
            lease_epoch = int(row[1]) if row is not None else 0
            epoch_row = conn.execute(
                "SELECT epoch FROM lock_epochs WHERE lock_key = ?", (key,)
            ).fetchone()
            prev_epoch = max(lease_epoch, int(epoch_row[0]) if epoch_row is not None else 0)
            epoch = prev_epoch + 1
            conn.execute(
                "INSERT INTO lock_epochs (lock_key, epoch) VALUES (?, ?) "
                "ON CONFLICT(lock_key) DO UPDATE SET epoch = excluded.epoch",
                (key, epoch),
            )
            conn.execute(
                "INSERT INTO leases (lock_key, holder, expires_at, epoch) VALUES (?, ?, ?, ?) "
                "ON CONFLICT(lock_key) DO UPDATE SET holder = excluded.holder, "
                "expires_at = excluded.expires_at, epoch = excluded.epoch",
                (key, holder, expires, epoch),
            )
            return True

    def renew(self, key: str, holder: str, ttl_seconds: float) -> bool:
        now = time.time()
        expires = now + max(ttl_seconds, 0.001)
        with self._connect() as conn:
            cur = conn.execute(
                "UPDATE leases SET expires_at = ? WHERE lock_key = ? AND holder = ? AND expires_at > ?",
                (expires, key, holder, now),
            )
            return cur.rowcount > 0

    def release(self, key: str, holder: str) -> bool:
        with self._connect() as conn:
            cur = conn.execute(
                "DELETE FROM leases WHERE lock_key = ? AND holder = ?",
                (key, holder),
            )
            return cur.rowcount > 0

    def owner(self, key: str) -> str | None:
        now = time.time()
        with self._connect() as conn:
            conn.execute("DELETE FROM leases WHERE lock_key = ? AND expires_at <= ?", (key, now))
            row = conn.execute("SELECT holder FROM leases WHERE lock_key = ?", (key,)).fetchone()
            return str(row[0]) if row is not None else None

    def fence(self, key: str, holder: str) -> int | None:
        """Return the current fencing epoch when ``holder`` owns a live lease."""
        now = time.time()
        with self._connect() as conn:
            conn.execute("DELETE FROM leases WHERE lock_key = ? AND expires_at <= ?", (key, now))
            row = conn.execute(
                "SELECT holder, epoch FROM leases WHERE lock_key = ?", (key,)
            ).fetchone()
            if row is None or str(row[0]) != holder:
                return None
            return int(row[1])

    def verify_fence(self, key: str, holder: str, epoch: int) -> bool:
        """Refuse a protected write from a stale lease after reacquisition."""
        return self.fence(key, holder) == epoch
