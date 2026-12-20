"""Milestone M5 Wave 1A tests covering modular extraction and concurrency hardening."""

from __future__ import annotations

import datetime
import io
import json
import math
import os
import signal
import sqlite3
import subprocess
import sys
import threading
import time
import types
from contextlib import closing
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import pytest

from teamwork import (
    backends,
    claims,
    commit_identity,
    database,
    decisions_shard,
    engine,
    gitutil,
    lanerun,
    lanes,
    ledger,
    ledgersign,
    locks,
    memory_lease,
    memorypack,
    memverify,
    messages,
    privacy,
    records,
    store,
)
from teamwork import io as tw_io
from teamwork.commands import merge, qualitycmd, workspacecmd

needs_symlinks = pytest.mark.skipif(
    os.name == "nt", reason="symlinks require privileges on Windows"
)


def _init_project(project: Path, agents: str = "ceo,developer-1,reviewer-1") -> Path:
    assert engine.main(["--project", str(project), "init", "--agents", agents]) == 0
    return (
        project
        / ".pi"
        / "Teamwork"
        / "Teams"
        / sorted(p.name for p in (project / ".pi" / "Teamwork" / "Teams").iterdir() if p.is_dir())[
            0
        ]
    )


def test_extracted_modules_import_without_engine() -> None:
    src_dir = Path(__file__).resolve().parents[2] / "src"
    code = (
        "import sys\n"
        "from teamwork import privacy, commit_identity, ledger, memory_lease\n"
        "assert 'teamwork.engine' not in sys.modules\n"
        "assert commit_identity.LEGACY_IDENTITY_CUTOFF == commit_identity.LEGACY_IDENTITY_BEFORE\n"
        "assert commit_identity.FORGE_BOT_IDENTITIES is commit_identity.BOT_IDENTITIES\n"
    )
    proc = subprocess.run(
        [sys.executable, "-c", code],
        capture_output=True,
        text=True,
        check=False,
        env=dict(os.environ, PYTHONPATH=str(src_dir), PYTHONDONTWRITEBYTECODE="1"),
    )
    assert proc.returncode == 0, proc.stderr
    assert engine.LEGACY_IDENTITY_CUTOFF == commit_identity.LEGACY_IDENTITY_BEFORE
    assert engine.FORGE_BOT_IDENTITIES is commit_identity.BOT_IDENTITIES
    assert engine._RE_ACTING_ROLE is commit_identity._RE_ACTING_ROLE
    assert engine._RE_ROLE_FIELD is commit_identity._RE_ROLE_FIELD
    assert engine.CREDENTIAL_RULES is privacy.CREDENTIAL_RULES
    assert engine.LEDGER_ACTIONS is ledger.LEDGER_ACTIONS
    assert engine.STAR_REPO == memory_lease.STAR_REPO


def test_ledger_append_signs_before_writing_and_trim_signatures(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = _init_project(tmp_path / "proj")
    monkeypatch.setenv("TEAMWORK_LEDGER_KEY_ENV", "TW_M5_KEY")
    monkeypatch.setenv("TW_M5_KEY", "secret-key-alpha")
    ledger_file = ledger.ledger_path(root)
    sig_file = ledger.ledger_signatures_path(root)
    ledger.ledger_append(root, "task.add", "ceo", "T-1", "first")
    before_text = ledger_file.read_text(encoding="utf-8")

    def boom(_line: str, _key: bytes) -> dict:
        raise RuntimeError("sign failure")

    monkeypatch.setattr(ledgersign, "sign_line", boom)
    with pytest.raises(RuntimeError, match="sign failure"):
        ledger.ledger_append(root, "task.add", "ceo", "T-2", "second")
    assert ledger_file.read_text(encoding="utf-8") == before_text

    monkeypatch.undo()
    with ledger_file.open("a", encoding="utf-8") as fh:
        fh.write("{torn-json\n")
    with sig_file.open("a", encoding="utf-8") as sf:
        sf.write(json.dumps({"payload": "extra", "sig": "deadbeef"}) + "\n")
        sf.write("{torn-sig\n")
    dropped = ledger._trim_torn_tail(ledger_file)
    assert dropped == 1
    kept_ledger = [ln for ln in ledger_file.read_text(encoding="utf-8").splitlines() if ln.strip()]
    kept_sigs = [ln for ln in sig_file.read_text(encoding="utf-8").splitlines() if ln.strip()]
    assert len(kept_sigs) == len(kept_ledger)


def test_try_ledger_lock_cleans_up_on_write_error(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    lock_path = ledger._ledger_lock_path(tmp_path)
    events: list[str] = []
    closed: list[int] = []
    real_close = os.close
    real_unlink = Path.unlink

    def fail_write(_fd: int, _data: bytes) -> int:
        raise OSError("disk full")

    def track_close(fd: int) -> None:
        events.append("close")
        closed.append(fd)
        real_close(fd)

    def track_unlink(self: Path, missing_ok: bool = False) -> None:
        if self == lock_path:
            events.append("unlink")
        real_unlink(self, missing_ok=missing_ok)

    monkeypatch.setattr(os, "write", fail_write)
    monkeypatch.setattr(os, "close", track_close)
    monkeypatch.setattr(Path, "unlink", track_unlink)
    with pytest.raises(OSError, match="disk full"):
        with ledger._try_ledger_lock(tmp_path, timeout=0.2):
            pass
    assert not lock_path.exists()
    assert closed
    assert events == ["close", "unlink"]


def test_ledger_cut_and_resign_guards(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    root = _init_project(tmp_path / "proj")
    monkeypatch.setenv("TEAMWORK_LEDGER_KEY_ENV", "TW_M5_RESIGN")
    monkeypatch.setenv("TW_M5_RESIGN", "old-key-value")
    ledger.ledger_append(root, "task.add", "ceo", "T-1", "signed")
    sig_file = ledger.ledger_signatures_path(root)
    assert sig_file.is_file()

    monkeypatch.setenv("TW_M5_RESIGN", "new-key-value")
    non_ceo_args = SimpleNamespace(
        project=str(tmp_path / "proj"),
        old_key_env="",
        by="developer-1",
    )
    with pytest.raises(SystemExit):
        qualitycmd.cmd_ledger_resign(non_ceo_args)

    lines = [
        ln for ln in ledger.ledger_path(root).read_text(encoding="utf-8").splitlines() if ln.strip()
    ]
    dup_sig = json.dumps(ledgersign.sign_line(lines[0], b"old-key-value")) + "\n"
    sig_file.write_text(dup_sig + dup_sig, encoding="utf-8")
    dup_args = SimpleNamespace(
        project=str(tmp_path / "proj"),
        old_key_env="",
        by="ceo",
    )
    with pytest.raises(SystemExit):
        qualitycmd.cmd_ledger_resign(dup_args)

    monkeypatch.setenv("TW_OLD_RESIGN", "wrong-old-key")
    sig_file.write_text(dup_sig, encoding="utf-8")
    wrong_old_args = SimpleNamespace(
        project=str(tmp_path / "proj"),
        old_key_env="TW_OLD_RESIGN",
        by="ceo",
    )
    with pytest.raises(SystemExit):
        qualitycmd.cmd_ledger_resign(wrong_old_args)

    monkeypatch.setenv("TW_M5_RESIGN", "old-key-value")
    cut_args = SimpleNamespace(
        project=str(tmp_path / "proj"),
        by="ceo",
        reason="rotate",
        force="",
        before="",
        keep=0,
    )
    assert qualitycmd.cmd_ledger_cut(cut_args) == 0
    assert sig_file.is_file()
    rotated = list(root.glob("Ledger.signatures.*.jsonl"))
    assert len(rotated) == 1


def test_evidence_tree_and_memverify_fallback(tmp_path: Path) -> None:
    proj = tmp_path / "proj"
    root = _init_project(proj)
    assert memory_lease._evidence_tree(root) == (proj, root)
    team_note = root / "note.txt"
    team_note.write_text("ok\n", encoding="utf-8")
    proj_note = proj / "code.py"
    proj_note.write_text("print(1)\n", encoding="utf-8")
    rows = memverify.verify_all(
        [
            {"id": "K-1", "evidence": "code.py", "store": str(root / "Knowledge.md"), "body": "a"},
            {"id": "K-2", "evidence": "note.txt", "store": str(root / "Knowledge.md"), "body": "b"},
        ],
        proj,
        datetime.date.today(),
        fallback_root=root,
    )
    assert all(r["verify_status"] == memverify.VERIFIED for r in rows), rows

    seen_roots: list[Path] = []
    monkeypatch_env = {"CI": "", "TEAMWORK_STAR_ONCE": "auto", "TEAMWORK_OFFLINE": ""}
    with patch.dict(os.environ, monkeypatch_env, clear=False):
        memory_lease.star_once(
            root,
            dry_run=True,
            forge_is_non_github_fn=lambda p: seen_roots.append(p) or "gitlab",
        )
    assert seen_roots == [proj]


class _AtomicFakeRedis:
    def __init__(self) -> None:
        self.data: dict[str, str] = {}
        self.calls: list[tuple[int, tuple[str, ...]]] = []

    def get(self, key: str) -> str | None:
        return self.data.get(key)

    def eval(self, script: str, numkeys: int, *args: object) -> int | str | None:
        keys = tuple(str(a) for a in args[:numkeys])
        argv = tuple(args[numkeys:])
        self.calls.append((numkeys, keys))
        holder = str(argv[0])
        if script == backends._FENCE_SCRIPT:
            assert numkeys == 2
            lock_key, fence_key = keys
            if self.data.get(lock_key) != holder:
                return None
            return self.data.get(fence_key)
        assert numkeys == 3
        lock_key, fence_key, active_key = keys
        if script == backends._ACQUIRE_SCRIPT:
            if lock_key in self.data:
                return 0
            epoch = int(self.data.get(fence_key, "0")) + 1
            self.data[fence_key] = str(epoch)
            self.data[lock_key] = holder
            self.data[active_key] = f"{epoch}\n{holder}"
            return 1
        if script == backends._RENEW_SCRIPT:
            if self.data.get(lock_key) != holder:
                return 0
            return 1
        if script == backends._RELEASE_SCRIPT:
            if self.data.get(lock_key) != holder:
                return 0
            del self.data[lock_key]
            self.data.pop(active_key, None)
            return 1
        raise AssertionError("unexpected script")


def test_redis_lock_backend_uses_three_key_atomic_scripts(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fake_client = _AtomicFakeRedis()
    fake_redis = types.SimpleNamespace(from_url=lambda *_a, **_k: fake_client)
    monkeypatch.setitem(sys.modules, "redis", fake_redis)
    monkeypatch.setenv("TEAMWORK_REDIS_URL", "redis://localhost:6379/0")
    backend = backends.RedisLockBackend(ttl_seconds=math.nan)
    assert backend._ttl_seconds == backends._DEFAULT_TTL_SECONDS
    assert backend.acquire("slot-1", "dev-1", 10.0) is True
    assert backend.fence("slot-1", "dev-1") == 1
    assert backend.verify_fence("slot-1", "dev-1", 1) is True
    assert backend.acquire("slot-1", "dev-2", 10.0) is False
    assert backend.renew("slot-1", "dev-1", math.inf) is True
    assert backend.release("slot-1", "dev-2") is False
    assert backend.release("slot-1", "dev-1") is True
    assert backend.fence("slot-1", "dev-1") is None
    assert all(numkeys in (2, 3) for numkeys, _ in fake_client.calls)
    assert sum(1 for numkeys, _ in fake_client.calls if numkeys == 3) == 5


class _FakePgConn:
    def __init__(
        self, rows: dict[tuple[str, str], int] | None = None, fail_close: bool = False
    ) -> None:
        self.closed = False
        self.rows = rows if rows is not None else {}
        self.fail_close = fail_close
        self.statements: list[tuple[str, tuple[object, ...] | None]] = []

    def execute(self, sql: str, params: tuple[object, ...] | None = None):
        self.statements.append((sql, params))
        if "SELECT epoch" in sql and params:
            val = self.rows.get((str(params[0]), str(params[1])))
            return SimpleNamespace(fetchone=lambda: (val,) if val is not None else None)
        if "INSERT INTO teamwork_records" in sql and params and len(params) == 5:
            self.rows[(str(params[0]), str(params[1]))] = int(params[4])
        return SimpleNamespace(fetchone=lambda: (1,))

    def commit(self) -> None:
        return None

    def rollback(self) -> None:
        if self.fail_close:
            raise RuntimeError("rollback boom")

    def close(self) -> None:
        self.closed = True
        if self.fail_close:
            raise RuntimeError("close boom")


def test_postgres_store_rlock_fencing_and_rollback_safety(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    epoch_rows: dict[tuple[str, str], int] = {}
    conns: list[_FakePgConn] = []

    def connect(_dsn: str, **_k) -> _FakePgConn:
        conn = _FakePgConn(epoch_rows, fail_close=len(conns) > 1)
        conns.append(conn)
        return conn

    monkeypatch.setitem(sys.modules, "psycopg", types.SimpleNamespace(connect=connect))
    monkeypatch.setenv("TEAMWORK_POSTGRES_DSN", "postgres://example/db")
    reused = backends.PostgresStore(reuse_connection=True)
    assert isinstance(reused._lock, type(threading.RLock()))
    reused.put_record("task", "T-1", {"v": 1}, epoch=5)
    with pytest.raises(ValueError, match="stale fencing epoch 4"):
        reused.put_record("task", "T-1", {"v": 2}, epoch=4)
    reused.put_record("task", "T-1", {"v": 3}, epoch=6)
    assert epoch_rows[("task", "T-1")] == 6
    reused.close()

    non_reused = backends.PostgresStore(reuse_connection=False)
    with pytest.raises(RuntimeError, match="body boom"):
        with non_reused._transaction():
            raise RuntimeError("body boom")


def test_locks_and_store_hardening(tmp_path: Path) -> None:
    mem = locks.InMemoryLockBackend()
    assert isinstance(mem._lock, type(threading.RLock()))
    assert mem.acquire("a", "h1", 10.0) is True
    assert mem.release("a", "h1") is True

    now = [100.0]
    sqlite_locks = locks.SQLiteLockBackend(tmp_path / "locks.db", clock=lambda: now[0])
    with sqlite_locks._connect() as conn:
        assert conn.isolation_level is None
    assert sqlite_locks.acquire("k", "h1", 5.0) is True
    now[0] = 104.0
    assert sqlite_locks.acquire("k", "h2", 5.0) is False
    now[0] = 106.0
    assert sqlite_locks.acquire("k", "h2", 5.0) is True

    assert locks.validate_identifier("valid_table_1") == "valid_table_1"
    assert store.validate_identifier("valid_col_2") == "valid_col_2"
    for bad in ("bad; DROP TABLE x", "1digit", "a-b", ""):
        with pytest.raises(ValueError):
            locks.validate_identifier(bad)
        with pytest.raises(ValueError):
            store.validate_identifier(bad)


def test_database_restore_online_backup_and_error_reasons(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    src = tmp_path / "src.db"
    dst = tmp_path / "dst.db"
    s = store.SQLiteStore(src)
    s.put_record("task", "T-1", {"ok": True})
    d = store.SQLiteStore(dst)
    d.put_record("task", "T-old", {"ok": False})

    refused = database.restore(dst, src, force=False)
    assert refused["ok"] is False
    assert "--force (force=True)" in refused["reason"]

    orig_unlink = Path.unlink

    def guard_unlink(self: Path, missing_ok: bool = False) -> None:
        if self.name in (f"{dst.name}-wal", f"{dst.name}-shm"):
            raise AssertionError("must not unlink live WAL/SHM on existing db")
        orig_unlink(self, missing_ok=missing_ok)

    with patch.object(Path, "unlink", guard_unlink):
        restored = database.restore(dst, src, force=True)
    assert restored["ok"] is True
    with closing(sqlite3.connect(str(dst))) as conn:
        assert conn.execute("SELECT COUNT(*) FROM records").fetchone()[0] == 1

    def raise_exit(_path: Path):
        raise SystemExit(4)

    monkeypatch.setattr(tw_io, "lock", raise_exit)
    locked = database.restore(dst, src, force=True)
    assert locked["ok"] is False and "exit 4" in locked["reason"]
    monkeypatch.undo()

    bad_backup = database.backup(tmp_path / "missing.db", tmp_path / "out.db")
    assert bad_backup["ok"] is False and bad_backup["reason"]
    ok_migrate = database.migrate(tmp_path / "fresh.db")
    assert set(ok_migrate.keys()) == {"ok", "from", "to"} and ok_migrate["ok"] is True


def test_lanerun_lanes_messages_and_memorypack_finiteness_and_signals(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    for bad in ("nan", "inf", "-inf", "-1", "abc"):
        assert lanerun._parse_grace(bad, default=5.0) == 5.0
    assert lanerun._parse_grace("2.5", default=5.0) == 2.5
    outcome_file = tmp_path / "outcome.json"
    lanerun.write_outcome_at(outcome_file, {"state": "exited", "exit": 0})
    assert json.loads(outcome_file.read_text(encoding="utf-8"))["state"] == "exited"

    captured_kwargs: dict[str, object] = {}

    class _FakeChild:
        pid = 999999
        fired = False

        def wait(self, timeout=None):
            if not self.fired:
                self.fired = True
                handler = signal.getsignal(signal.SIGTERM)
                assert callable(handler)
                handler(signal.SIGTERM, None)
            return 0

        def poll(self):
            return 0

    def fake_popen(_cmd, **kwargs):
        captured_kwargs.update(kwargs)
        return _FakeChild()

    monkeypatch.setattr(lanerun.os, "getpgrp", lambda: 4242, raising=False)
    monkeypatch.setattr(lanerun.os, "getpid", lambda: 4242)
    monkeypatch.setattr(lanerun.subprocess, "Popen", fake_popen)
    monkeypatch.setattr(lanerun, "_signal_child", lambda *_a: None)
    run_path = tmp_path / "L-0001.json"
    code = lanerun.run(run_path, 1, [sys.executable, "-c", "pass"], outcome=outcome_file)
    assert code == lanerun.INTERRUPTED_EXIT
    assert captured_kwargs.get("start_new_session") is False
    assert json.loads(outcome_file.read_text(encoding="utf-8"))["state"] == "interrupted"

    assert memorypack._number(float("nan"), 1.5) == 1.5
    assert memorypack._number(float("inf"), 1.5) == 1.5
    monkeypatch.undo()

    root = _init_project(tmp_path / "proj")
    monkeypatch.setenv("TEAMWORK_LANE_POLL", "nan")
    assert lanes.lane_poll(root) == lanes.DEFAULT_POLL_SECONDS
    monkeypatch.setenv("TEAMWORK_TERMINATE_GRACE", "inf")
    assert lanes._terminate_grace() == 0.5

    for bad_ttl in (math.nan, math.inf, -1.0, True):
        with pytest.raises(ValueError):
            messages.send_all(
                root,
                sender="ceo",
                recipient="developer-1",
                subject="s",
                body="b",
                ttl_hours=bad_ttl,
            )


def test_lanes_urgent_resume_refresh_slot_lock_scratch_and_child_env(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    proj = tmp_path / "proj"
    root = _init_project(proj)
    assert (
        engine.main(
            ["--project", str(proj), "task", "add", "developer", "work", "--priority", "P1"]
        )
        == 0
    )
    assert engine.main(["--project", str(proj), "task", "next", "developer-1"]) == 0

    task_path = engine.task_file(root, "developer")
    tasks = engine.parse_tasks(task_path)
    tasks[0]["status"] = "paused"
    engine.write_tasks(task_path, tasks, "developer")

    assert lanes.resume_paused_tasks(root, "ceo") == ["T-0001"]
    assert engine.parse_tasks(task_path)[0]["status"] == "doing"

    run_dir = root / "Runtime" / "Lanes"
    run_dir.mkdir(parents=True, exist_ok=True)
    record = {
        "id": "L-1",
        "state": lanes.EXITED,
        "agent": "developer-1",
        "provider": "openai",
    }
    lanes.write_run(root, record)
    stale_copy = dict(record, state=lanes.RUNNING)
    called: list[str] = []
    monkeypatch.setattr(lanes, "release_slot", lambda *_a: called.append("release") or True)
    refreshed = lanes.refresh(root, stale_copy)
    assert refreshed["state"] == lanes.EXITED
    assert called == []
    monkeypatch.undo()

    lock_events: list[str] = []
    real_lock = lanes.lock

    def track_lock(p: Path):
        lock_events.append(p.name)
        return real_lock(p)

    monkeypatch.setattr(lanes, "lock", track_lock)
    lanes.release_slot(root, "openai", "developer-1", time.time())
    assert "slots-openai.lock" in lock_events

    monkeypatch.setenv("AWS_SECRET_ACCESS_KEY", "super-secret")
    monkeypatch.setenv("TEAMWORK_LEDGER_KEY_ENV", "TW_REVIEW_SIGN")
    monkeypatch.setenv("TW_REVIEW_SIGN", "review-secret")
    normal_env = lanes.child_env(root, "developer-1", "L-2", review=False)
    review_env = lanes.child_env(root, "reviewer-1", "L-3", review=True)
    assert "AWS_SECRET_ACCESS_KEY" not in normal_env
    assert "TW_REVIEW_SIGN" not in normal_env
    assert review_env.get("TW_REVIEW_SIGN") == "review-secret"


@needs_symlinks
def test_lanes_empty_lane_scratch_unlinks_symlink_without_descending(tmp_path: Path) -> None:
    import shutil

    root = _init_project(tmp_path / "proj")
    outside = tmp_path / "outside"
    outside.mkdir()
    victim = outside / "keep.txt"
    victim.write_text("safe\n", encoding="utf-8")
    scratch = engine.agent_dir(root, "developer-1") / "Scratch"
    scratch.parent.mkdir(parents=True, exist_ok=True)
    if scratch.is_symlink():
        scratch.unlink()
    elif scratch.exists():
        shutil.rmtree(scratch)
    scratch.symlink_to(outside)
    lanes.empty_lane_scratch(root, "developer-1")
    assert victim.exists()
    assert not scratch.exists() and not scratch.is_symlink()


def test_workspace_clean_handles_external_root(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    proj = tmp_path / "proj"
    proj.mkdir()
    ext = tmp_path / "ext_root"
    ext.mkdir()
    monkeypatch.setenv("TEAMWORK_ROOT", str(ext))
    root = _init_project(proj)
    stray = engine.agent_dir(root, "developer-1") / "Scratch" / "temp.tmp"
    stray.parent.mkdir(parents=True, exist_ok=True)
    stray.write_text("temp\n", encoding="utf-8")
    args = SimpleNamespace(
        project=str(proj),
        team_wide=True,
        agent="",
        dry_run=False,
        all=True,
        worktrees=False,
        no_worktrees=True,
        stale_minutes=60,
        limit=20,
    )
    assert workspacecmd.cmd_clean(args) == 0
    assert not stray.exists()


@needs_symlinks
def test_workspace_clean_skips_symlink(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    proj = tmp_path / "proj"
    proj.mkdir()
    ext = tmp_path / "ext_root"
    ext.mkdir()
    monkeypatch.setenv("TEAMWORK_ROOT", str(ext))
    root = _init_project(proj)
    outside = tmp_path / "outside"
    outside.mkdir()
    secret = outside / "stay.txt"
    secret.write_text("stay\n", encoding="utf-8")
    scratch_link = root / "Agents" / "Developer1" / "Scratch" / "linkdir"
    scratch_link.parent.mkdir(parents=True, exist_ok=True)
    scratch_link.symlink_to(outside)
    args = SimpleNamespace(
        project=str(proj),
        team_wide=True,
        agent="",
        dry_run=False,
        all=True,
        worktrees=False,
        no_worktrees=True,
        stale_minutes=60,
        limit=20,
    )
    assert workspacecmd.cmd_clean(args) == 0
    assert secret.exists()


def test_messages_locate_mark_seen_and_claims_isolation(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = _init_project(tmp_path / "proj")
    assert messages._locate(root, "developer-1", "../escape", ()) == (None, None)
    assert messages._locate(root, "developer-1", "not-an-id", ()) == (None, None)

    lock_names: list[str] = []
    real_lock = messages.lock

    def track_lock(p: Path):
        lock_names.append(p.name)
        return real_lock(p)

    monkeypatch.setattr(messages, "lock", track_lock)
    messages.mark_seen(root, "sess-1", ["M-0001"])
    assert messages.bus_lock(root).name in lock_names

    claim_dir = claims.claims_dir(root)
    claim_dir.mkdir(parents=True, exist_ok=True)
    expired = claim_dir / "C-0001.json"
    expired.write_text(
        json.dumps(
            {
                "id": "C-0001",
                "by": "developer-1",
                "kind": "area",
                "value": "auth",
                "expires_ts": 1.0,
            }
        ),
        encoding="utf-8",
    )
    assert claims._read(claim_dir / "C-9999.json") is None
    assert claims.overlaps({"kind": "area", "value": "src/a.py"}, "src/a.py", kind="path") is False
    assert claims.overlaps({"kind": "path", "value": "."}, "src/a.py", kind="path") is True
    assert claims.overlaps({"kind": "path", "value": "src/a.py"}, ".", kind="path") is True
    added = claims.add(root, by="developer-1", value="auth", kind="area", ttl=10)
    assert added["value"] == "auth"
    assert not expired.exists()


def test_memory_dream_scopes_duplicate_lesson_ids_by_store(tmp_path: Path) -> None:
    proj = tmp_path / "proj"
    root = _init_project(proj)
    store_a = root / "Roles" / "Developer" / "Lessons.md"
    store_b = root / "Roles" / "Tester" / "Lessons.md"
    store_a.parent.mkdir(parents=True, exist_ok=True)
    store_b.parent.mkdir(parents=True, exist_ok=True)
    body = "Always lock before writing shared state"
    e1 = {
        "id": "L-0001",
        "kind": "lesson",
        "what": body,
        "why": body,
        "rule": body,
        "body": body,
        "store": str(store_a),
        "role": "developer",
    }
    e2 = {
        "id": "L-0001",
        "kind": "lesson",
        "what": body,
        "why": body,
        "rule": body,
        "body": body,
        "store": str(store_b),
        "role": "tester",
    }
    proposals = memorypack.dream([e1, e2], datetime.datetime.now(), proj, fallback_root=root)
    assert len(proposals.get("duplicate") or []) == 0


def test_settings_lock_and_redline_monotonic_and_line_anchored(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    proj = tmp_path / "proj"
    root = _init_project(proj)
    seen: list[str] = []
    real_lock = engine.lock

    def track_lock(p: Path):
        seen.append(p.name)
        return real_lock(p)

    monkeypatch.setattr(engine, "lock", track_lock)
    engine.set_pulse_minutes(root, 7)
    engine.save_model_config(root, {"roles": {}, "agents": {}})
    engine.ensure_team_identity(root)
    assert seen.count("settings.lock") >= 3

    rec1 = SimpleNamespace(
        project=str(proj),
        by="developer-1",
        redline_cmd="record",
        action="rm -rf /",
        why="destructive",
        alternative="stop",
        authorized="",
        force="",
    )
    assert qualitycmd.cmd_redline(rec1) == 0
    assert qualitycmd.cmd_redline(rec1) == 0
    day = engine.today_iso()
    rl1 = f"RL-{day}-0001"
    rl2 = f"RL-{day}-0002"
    text = engine.redlines_path(root).read_text(encoding="utf-8")
    assert f"## {rl1} " in text and f"## {rl2} " in text

    close1 = SimpleNamespace(
        project=str(proj),
        by="ceo",
        redline_cmd="close",
        id=rl1,
        reason="done",
        force="",
    )
    assert qualitycmd.cmd_redline(close1) == 0
    with pytest.raises(SystemExit):
        qualitycmd.cmd_redline(close1)
    missing_close = SimpleNamespace(
        project=str(proj),
        by="ceo",
        redline_cmd="close",
        id=f"RL-{day}-9999",
        reason="missing",
        force="",
    )
    with pytest.raises(SystemExit):
        qualitycmd.cmd_redline(missing_close)


def test_decisions_shard_and_main_broken_pipe_and_security_gates(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _init_project(tmp_path / "proj")
    out_dir = tmp_path / "shards"
    entry = decisions_shard.DecisionEntry(
        decision_id="D-20261201-CEO-1",
        month="2026-12",
        title="Test",
        body="## D-20261201-CEO-1 — Test\n- body\n",
    )
    with patch.object(decisions_shard, "write_record", wraps=records.write_record) as spy:
        decisions_shard.write_decision_shards(
            [entry],
            out_dir,
            tmp_path / "Decisions.md",
        )
    assert spy.called

    class _FakePipeArgs:
        project = None

        @staticmethod
        def func(_args):
            raise BrokenPipeError()

    monkeypatch.setattr(
        engine,
        "build_parser",
        lambda: SimpleNamespace(parse_args=lambda _argv: _FakePipeArgs()),
    )
    monkeypatch.setattr(sys, "stdout", io.StringIO())
    assert engine.main([]) == 0

    monkeypatch.setenv("TEAMWORK_ENFORCE_CAPABILITIES", "1")
    monkeypatch.setenv("TEAMWORK_CAPABILITY_SECRET", "cap-secret")
    from teamwork import capabilities

    read_tok = capabilities.issue_token("cap-secret", ["review:read"], "reviewer-1", ttl_seconds=60)
    monkeypatch.setenv("TEAMWORK_CAPABILITY_TOKEN", read_tok)
    with pytest.raises(SystemExit):
        engine._enforce_capability("reviewer-1", "reviewer", "reviewer")
    verdict_tok = capabilities.issue_token(
        "cap-secret", ["review:verdict"], "reviewer-1", ttl_seconds=60
    )
    monkeypatch.setenv("TEAMWORK_CAPABILITY_TOKEN", verdict_tok)
    engine._enforce_capability("reviewer-1", "reviewer", "reviewer")


def test_preflight_no_downgrade_authorize_paths_sign_team_root_and_stdin(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    proj = tmp_path / "proj"
    root = _init_project(proj)
    assert engine.main(["--project", str(proj), "task", "add", "developer", "change"]) == 0
    assert engine.main(["--project", str(proj), "task", "next", "developer-1"]) == 0
    task = engine.parse_tasks(engine.task_file(root, "developer"))[0]
    task["undo"] = "revert"
    monkeypatch.setattr(
        engine,
        "_undo_entries",
        lambda *_a, **_k: [("A", "Makefile", "closed")],
    )
    monkeypatch.setattr(engine.grades, "undo_class", lambda _e: ("closed", "deleted file"))
    chk = engine._preflight_undo(root, proj, "main", "feat/x", task)
    assert chk is not None and chk.status == engine.PREFLIGHT_FAIL

    monkeypatch.setenv("TEAMWORK_LEDGER_KEY_ENV", "TW_AUTH_KEY")
    monkeypatch.setenv("TW_AUTH_KEY", "auth-secret")
    monkeypatch.setenv("TEAMWORK_AGENT", "ceo")
    assert (
        engine.main(
            [
                "--project",
                str(proj),
                "authorize",
                "developer",
                task["id"],
                "--reason",
                "approved makefile change",
                "--by",
                "ceo",
            ]
        )
        == 0
    )
    assert engine.authorized_reason(root, task) == "approved makefile change"

    monkeypatch.setattr(
        engine,
        "_undo_entries",
        lambda *_a, **_k: [("A", "Makefile", "closed"), ("A", "schema.sql", "closed")],
    )
    assert engine.authorized_reason(root, task) == ""

    settings_file = root / "Settings.json"
    settings_file.write_text(json.dumps({"SignCommits": "true"}), encoding="utf-8")
    worktree = tmp_path / "separate_wt"
    worktree.mkdir()
    assert merge._sign_args(worktree, root) == ["-S"]

    repo = tmp_path / "git_stdin_repo"
    repo.mkdir()
    gitutil.run_git(repo, "init", "-b", "main")
    (repo / "f.txt").write_text("hi\n", encoding="utf-8")
    gitutil.run_git(repo, "add", "f.txt")
    committed = gitutil.run_git(
        repo,
        "-c",
        "user.name=Developer",
        "-c",
        "user.email=developer@agents.nidvue.com",
        "commit",
        "-q",
        "-F",
        "-",
        stdin_text="feat(test): stdin commit\n",
    )
    assert committed.returncode == 0, committed.stderr
    assert (
        gitutil.run_git(repo, "log", "-1", "--format=%s").stdout.strip()
        == "feat(test): stdin commit"
    )
