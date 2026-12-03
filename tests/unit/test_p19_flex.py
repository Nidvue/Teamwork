"""Unit: P-0019 dispatch seam, sharded record reads and lease fencing."""

from __future__ import annotations

import hashlib
import os
import subprocess
import sys
from pathlib import Path

from teamwork import dispatch, locks, records_shard

ROOT = Path(__file__).resolve().parents[2]
CLI = ROOT / "scripts" / "teamwork.py"
HELP_SHA256 = "c1b9d723f0936f2b1293733b27663d1551ef67ee54110340c0babd35454eb939"


def _help() -> str:
    env = dict(os.environ, COLUMNS="80")
    done = subprocess.run(
        [sys.executable, str(CLI), "--help"],
        capture_output=True,
        text=True,
        cwd=ROOT,
        env=env,
        timeout=60,
    )
    assert done.returncode == 0, done.stderr
    return done.stdout


def test_cli_help_surface_is_unchanged() -> None:
    from test_cli_contract import canonical_help

    assert hashlib.sha256(canonical_help(_help()).encode("utf-8")).hexdigest() == HELP_SHA256


def test_every_command_has_a_family() -> None:
    assert dispatch.unmapped_commands(_help()) == ()
    assert dispatch.family_of("commit") == "records"
    assert dispatch.family_of("metrics") == "operations"


def test_sharded_read_equals_the_monolith(tmp_path: Path) -> None:
    monolith = tmp_path / "mono"
    monolith.mkdir()
    entries = [f"- T-{n:04d} record" for n in range(1, 7)]
    (monolith / "Archive.md").write_text(
        "# Archive\n\n" + "\n".join(entries) + "\n", encoding="utf-8"
    )
    sharded = tmp_path / "sharded"
    (sharded / "Archive").mkdir(parents=True)
    (sharded / "Archive.md").write_text(
        "# Archive\n\n" + "\n".join(entries[:2]) + "\n", encoding="utf-8"
    )
    (sharded / "Archive" / "2026-11-1.md").write_text(
        "\n".join(entries[2:4]) + "\n", encoding="utf-8"
    )
    (sharded / "Archive" / "2026-11-2.md").write_text(
        "\n".join(entries[4:]) + "\n", encoding="utf-8"
    )
    assert records_shard.read_entry_texts(sharded) == records_shard.read_entry_texts(monolith)
    assert len(records_shard.read_entries(sharded)) == 6


def test_shard_names_are_validated() -> None:
    assert records_shard.is_shard_name("2026-11-3.md")
    assert not records_shard.is_shard_name("Archive.md")
    assert not records_shard.is_shard_name("../escape.md")


def test_in_memory_lease_fence_rejects_a_stale_writer() -> None:
    backend = locks.InMemoryLockBackend()
    assert backend.acquire("ledger", "developer", 30)
    epoch = backend.fence("ledger", "developer")
    assert epoch == 1
    assert backend.verify_fence("ledger", "developer", epoch)  # type: ignore[arg-type]
    assert backend.acquire("ledger", "developer", 30)
    assert backend.fence("ledger", "developer") == 2
    assert not backend.verify_fence("ledger", "developer", epoch)  # type: ignore[arg-type]
    assert backend.fence("ledger", "reviewer") is None


def test_sqlite_lease_fence_survives_a_new_backend(tmp_path: Path) -> None:
    db = tmp_path / "locks.sqlite"
    first = locks.SQLiteLockBackend(db)
    assert first.acquire("ledger", "developer", 30)
    epoch = first.fence("ledger", "developer")
    reopened = locks.SQLiteLockBackend(db)
    assert reopened.fence("ledger", "developer") == epoch
    assert reopened.verify_fence("ledger", "developer", epoch)  # type: ignore[arg-type]
