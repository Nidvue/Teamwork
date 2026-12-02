"""Unit: LockBackend conformance, contention refusal, renewal, release, and TTL expiry."""

from __future__ import annotations

import time
from pathlib import Path

from teamwork.locks import InMemoryLockBackend, LockBackend, SQLiteLockBackend


def _exercise_backend(backend: LockBackend) -> None:
    assert isinstance(backend, LockBackend)
    assert backend.acquire("path:src/app.py", "Developer-1", ttl_seconds=5.0) is True
    assert backend.owner("path:src/app.py") == "Developer-1"
    assert backend.acquire("path:src/app.py", "Developer-2", ttl_seconds=5.0) is False
    assert backend.acquire("path:src/app.py", "Developer-1", ttl_seconds=5.0) is True
    assert backend.renew("path:src/app.py", "Developer-2", ttl_seconds=5.0) is False
    assert backend.renew("path:src/app.py", "Developer-1", ttl_seconds=5.0) is True
    assert backend.release("path:src/app.py", "Developer-2") is False
    assert backend.release("path:src/app.py", "Developer-1") is True
    assert backend.owner("path:src/app.py") is None


def test_in_memory_and_sqlite_lock_backends(tmp_path: Path) -> None:
    _exercise_backend(InMemoryLockBackend())
    _exercise_backend(SQLiteLockBackend(tmp_path / "locks.sqlite"))


def test_sqlite_lock_expires_after_ttl(tmp_path: Path) -> None:
    backend = SQLiteLockBackend(tmp_path / "ttl.sqlite")
    assert backend.acquire("task:T-1", "Developer-1", ttl_seconds=0.05) is True
    time.sleep(0.08)
    assert backend.owner("task:T-1") is None
    assert backend.acquire("task:T-1", "Developer-2", ttl_seconds=5.0) is True
    assert backend.owner("task:T-1") == "Developer-2"
