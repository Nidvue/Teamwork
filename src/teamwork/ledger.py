"""Tamper-evident hash-chained ledger, signing sidecar, repair, and export manifest."""

from __future__ import annotations

import contextlib
import datetime
import hashlib
import json
import os
import sys
import time
import uuid
from collections.abc import Callable, Iterator
from pathlib import Path

from .config import (
    DIR_LOCKS,
    DIR_RUNTIME,
    F_AUDITREPORT,
    F_HEAD,
    F_LEDGER,
    F_LONG,
    F_MANIFEST,
    F_MEM_ARCHIVE,
    F_SETTINGS,
    F_SHORT,
    F_TASKS,
)
from .gitutil import current_branch, is_git_repo, run_git
from .io import RELEASE_ATTEMPTS, _steal_stale, atomic_write, die, lock
from .layout import (
    criteria_path,
    disputes_path,
    global_dir,
    list_roles,
    project_of,
    reviews_path,
    role_dir,
    team_root_or_die,
    testplan_path,
    tests_path,
    work_docs_dir,
    work_repo,
)
from .names import resolve_role
from .privacy import mask_secret_shapes

__all__ = [
    "LEDGER_ACTIONS",
    "LEDGER_DETAIL_CHARS",
    "LEDGER_SAMPLE_TIMEOUT",
    "SIGNED_LEDGER_NAME",
    "UNDECLARED_ACTION_WARNED",
    "_appendable_tail",
    "_cache_behind_locked",
    "_canon",
    "_clean_detail",
    "_digest",
    "_file_digest",
    "_head_confirms_tail",
    "_ledger_key",
    "_ledger_lock_path",
    "_ledger_ready_before_render",
    "_ledger_repair_locked",
    "_ledger_tail",
    "_ledger_until",
    "_ledger_valid",
    "_policy_project",
    "_refused_append",
    "_trailing_run",
    "_trim_signatures_tail",
    "_trim_torn_tail",
    "_try_ledger_lock",
    "_verify_signed_ledger",
    "_whole_head_cache",
    "ledger_append",
    "ledger_cache_behind",
    "ledger_export",
    "ledger_head_path",
    "ledger_key_hint",
    "ledger_path",
    "ledger_read",
    "ledger_signatures_path",
    "ledger_verify",
    "ledger_verify_sampled",
]

SIGNED_LEDGER_NAME = "Ledger.signatures.jsonl"
LEDGER_DETAIL_CHARS = 400
LEDGER_SAMPLE_TIMEOUT = 0.2

LEDGER_ACTIONS = (
    "ask.add",
    "ask.answer",
    "attention.add",
    "attention.resolve",
    "branch.retire",
    "branch.start",
    "commit",
    "contribute.approve",
    "contribute.export",
    "contribute.revoke",
    "coordination.check",
    "criteria.add",
    "criteria.reopen",
    "criteria.rm",
    "criteria.verify",
    "decision.add",
    "dispute.escalate",
    "dispute.open",
    "dispute.resolve",
    "dispute.round",
    "dispute.sign",
    "feature.add",
    "feature.set",
    "hooks.install",
    "instance.add",
    "instance.apply",
    "instance.retire",
    "knowledge.add",
    "knowledge.supersede",
    "knowledge.touch",
    "lane.cleanup",
    "lane.finish",
    "lane.preempt",
    "lane.sandbox.create-failed",
    "lane.start",
    "lane.stop",
    "ledger.cut",
    "ledger.export",
    "ledger.repair",
    "ledger.resign",
    "lesson.add",
    "lesson.fix",
    "memory.add",
    "memory.claim",
    "memory.claim.force",
    "memory.contest",
    "memory.dream",
    "memory.drop",
    "memory.evict",
    "memory.forget",
    "memory.global",
    "memory.grant",
    "memory.merge",
    "memory.pack",
    "memory.promote",
    "memory.release",
    "memory.renew",
    "memory.revoke",
    "memory.touch",
    "memory.update",
    "memory.verify",
    "message.done",
    "message.send",
    "message.take",
    "model.auto",
    "model.set",
    "orchestrator.disable",
    "orchestrator.enable",
    "orchestrator.handoff",
    "orchestrator.plan",
    "pr.base.repoint",
    "pr.merge",
    "pr.merge.archive",
    "pr.merge.dirty_disjoint",
    "pr.merge.forced",
    "pr.open",
    "pr.repair",
    "prompt.record",
    "pulse.observe",
    "read.sparse",
    "redline.close",
    "redline.record",
    "review.claim",
    "review.claim.released",
    "review.fail",
    "review.pass",
    "review.release",
    "review.renew",
    "review.reopen",
    "selfcheck",
    "skill.create",
    "skill.rm",
    "skill.share",
    "star.once",
    "swarm.scale",
    "swarm.start",
    "swarm.stop",
    "swarm.wave",
    "task.add",
    "task.archive",
    "task.authorize",
    "task.claim",
    "task.duplicate",
    "task.reclaim",
    "task.release",
    "task.rm",
    "task.status",
    "tests.add",
    "tests.repro",
    "tests.repro.supersede",
    "tests.require",
    "tests.rm",
    "tests.run",
    "wiki.prune",
)

UNDECLARED_ACTION_WARNED: set[str] = set()


def _env_value(name: str) -> str:
    return (os.environ.get(name) or "").strip()


def _policy_project(root: Path) -> Path:
    """The repository that owns ``root``: the team tree's project, or a bare path."""
    path = Path(root)
    if path.parent.name == "Teams":
        if len(path.parents) >= 3 and path.parents[1].name == ".tw":
            return path.parents[2]
        if len(path.parents) >= 4 and path.parent.parent.name == "Teamwork":
            return path.parents[3]
    return path


def _team_id(root: Path) -> str:
    path = root / F_SETTINGS
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return ""
    return str(data.get("TeamId") or "") if isinstance(data, dict) else ""


def _ensure_team_id(root: Path) -> str:
    existing = _team_id(root)
    if existing:
        return existing
    path = root / F_SETTINGS
    with lock(root / DIR_RUNTIME / DIR_LOCKS / "settings.lock"):
        data: dict = {}
        if path.exists():
            try:
                loaded = json.loads(path.read_text(encoding="utf-8"))
            except ValueError:
                loaded = {}
            if isinstance(loaded, dict):
                data = loaded
        current = str(data.get("TeamId") or "")
        if current:
            return current
        value = uuid.uuid4().hex
        data["TeamId"] = value
        path.parent.mkdir(parents=True, exist_ok=True)
        atomic_write(path, json.dumps(data, indent=2, sort_keys=True) + "\n")
        return value


def _ledger_key() -> bytes | None:
    """The signing key read by name from the environment, never stored."""
    name = _env_value("TEAMWORK_LEDGER_KEY_ENV")
    if not name:
        return None
    value = os.environ.get(name) or ""
    return value.encode("utf-8") if value else None


def ledger_key_hint() -> str:
    """Why the signing key is unreadable, naming the variable to export; ``""`` when set."""
    if _ledger_key() is not None:
        return ""
    name = _env_value("TEAMWORK_LEDGER_KEY_ENV")
    if name:
        return (
            "the ledger signing key is missing: TEAMWORK_LEDGER_KEY_ENV names "
            f"{name}, but {name} is empty in this lane"
        )
    return (
        "the ledger signing key is missing: TEAMWORK_LEDGER_KEY_ENV is not set "
        "in this lane, so a signed authorization cannot be verified"
    )


def ledger_signatures_path(root: Path) -> Path:
    """The opt-in sidecar of signatures over appended ledger lines."""
    return root / SIGNED_LEDGER_NAME


def _verify_signed_ledger(root: Path, key: bytes, *, require_all: bool = False) -> list:
    """Check the HMAC sidecar against the ledger lines it signed."""
    from . import ledgersign

    path = ledger_signatures_path(root)
    ledger = ledger_path(root)
    lines = (
        [
            ln
            for ln in ledger.read_text(encoding="utf-8", errors="replace").splitlines()
            if ln.strip()
        ]
        if ledger.exists()
        else []
    )
    if not path.exists():
        if require_all and lines:
            return ["signed ledger sidecar is missing for non-empty ledger"]
        return []
    entries = []
    for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
        if not line.strip():
            continue
        try:
            entry = json.loads(line)
        except ValueError:
            return ["signed ledger sidecar has an unreadable line"]
        if not isinstance(entry, dict):
            return ["signed ledger sidecar has an invalid entry"]
        entries.append(entry)
    if require_all and lines and not entries:
        return ["signed ledger sidecar is empty"]
    signed = set(lines)
    for index, entry in enumerate(entries):
        if not ledgersign.verify_line(entry, key):
            return [f"signed ledger entry {index}: invalid signature"]
        if entry.get("payload") not in signed:
            return [f"record {index + 1}: signed payload does not match the ledger line"]
    if require_all:
        if len(entries) != len(lines):
            return [
                f"signed ledger count mismatch: {len(entries)} signature(s) for "
                f"{len(lines)} ledger record(s)"
            ]
        for index, (entry, raw_line) in enumerate(zip(entries, lines, strict=True), 1):
            if entry.get("payload") != raw_line:
                return [f"record {index}: signed payload order mismatch"]
    return []


def ledger_path(root: Path) -> Path:
    return root / F_LEDGER


def ledger_head_path(root: Path) -> Path:
    return root / DIR_RUNTIME / F_HEAD


def _canon(record: dict) -> str:
    body = {k: v for k, v in record.items() if k != "hash"}
    return json.dumps(body, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def _digest(prev: str, record: dict) -> str:
    return hashlib.sha256((prev + _canon(record)).encode("utf-8")).hexdigest()


def _clean_detail(detail) -> str:
    """One line, masked, then clipped: the order is the whole point."""
    text = " ".join(str(detail or "").split())
    return mask_secret_shapes(text)[:LEDGER_DETAIL_CHARS]


def _ledger_tail(root: Path):
    """``(head_hash, n, hash_before_head, head_record)`` of the last record."""
    path = ledger_path(root)
    prev, n, before, last = "", 0, "", None
    if not path.exists():
        return prev, n, before, last
    for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            rec = json.loads(line)
        except ValueError:
            continue
        if not isinstance(rec, dict):
            continue
        before, last, prev, n = prev, rec, rec.get("hash", prev), n + 1
    return prev, n, before, last


def _refused_append(reason: str) -> str:
    """The one message an append prints when it refuses to extend a tail."""
    return (
        f"refusing to append a ledger record: {reason}. Nothing was written, "
        "because a record chained onto a tail `ledger verify` does not accept hides "
        "the break behind a fresh hash. Run `teamwork.py ledger verify`; a head "
        "cache that is only behind the file is healed by `teamwork.py ledger verify "
        "--reconcile` or `teamwork.py ledger repair`."
    )


def _ledger_until(root: Path, n: int) -> str:
    """Hash of the ``n``th parseable record, ``""`` for 0 or past the end."""
    path = ledger_path(root)
    if n <= 0 or not path.exists():
        return ""
    count = 0
    for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            rec = json.loads(line)
        except ValueError:
            continue
        if not isinstance(rec, dict):
            continue
        count += 1
        if count == n:
            return rec.get("hash", "")
    return ""


def _head_confirms_tail(root: Path, prev: str, n: int) -> None:
    """Refuse unless the head cache names the record the append builds on."""
    head = ledger_head_path(root)
    if not head.exists():
        return
    try:
        cached = json.loads(head.read_text(encoding="utf-8"))
        cached_n, cached_hash = int(cached.get("n", 0)), str(cached.get("hash") or "")
    except (ValueError, OSError, TypeError, AttributeError) as exc:
        die(_refused_append(f"the head cache {head} is unreadable ({exc})"))
    if cached_n == n and cached_hash == prev:
        return
    if n == 0 and cached_n > 0:
        die(
            _refused_append(
                f"the ledger file is empty while the head cache names {cached_n} "
                "record(s); refusing to re-seed over a trail that was there. "
                "Restore Ledger.jsonl, or remove Runtime/LedgerHead.json "
                "deliberately to start a new store"
            )
        )
    if 0 <= cached_n < n and cached_hash == _ledger_until(root, cached_n):
        print(
            f"teamwork: NOTE the head cache named record {cached_n} while the "
            f"ledger ends at {n}: reconciled before appending (a lost head write, "
            "not a broken chain)",
            file=sys.stderr,
        )
        return
    die(
        _refused_append(
            f"the head cache names record {cached_n} ({cached_hash[:12] or '<none>'}) "
            f"but the ledger file ends at record {n} ({prev[:12] or '<empty>'})"
        )
    )


def _appendable_tail(root: Path) -> tuple[str, int]:
    """The ``(prev, n)`` an append may extend, or a refusal that writes nothing."""
    prev, n, before, last = _ledger_tail(root)
    if last is not None:
        action = last.get("action")
        link = str(last.get("prev", ""))
        if link != before:
            die(
                _refused_append(
                    f"the last record (#{n}, {action}) links to prev "
                    f"{link[:12] or '<empty>'} instead of {before[:12] or '<empty>'} "
                    "(the chain is broken at the tail)"
                )
            )
        body = {k: v for k, v in last.items() if k != "hash"}
        if last.get("hash") != _digest(before, body):
            die(
                _refused_append(
                    f"the last record (#{n}, {action}) does not match its own "
                    "digest (the tail was altered)"
                )
            )
    _head_confirms_tail(root, prev, n)
    return prev, n


def _trim_signatures_tail(sig_path: Path, max_records: int) -> int:
    """Drop torn trailing lines and excess rows beyond ``max_records`` in the sidecar."""
    if not sig_path.exists():
        return 0
    text = sig_path.read_text(encoding="utf-8", errors="replace")
    lines = text.splitlines()
    while lines and not lines[-1].strip():
        lines.pop()
    dropped = 0
    while lines:
        try:
            rec = json.loads(lines[-1])
        except ValueError:
            rec = None
        if isinstance(rec, dict):
            break
        lines.pop()
        dropped += 1
    if max_records >= 0 and len(lines) > max_records:
        dropped += len(lines) - max_records
        lines = lines[:max_records]
    needs_newline = bool(lines) and not text.endswith("\n")
    if dropped or needs_newline:
        atomic_write(sig_path, "\n".join(lines) + ("\n" if lines else ""))
        try:
            os.chmod(sig_path, 0o600)
        except OSError:
            pass
    return dropped


def _trim_torn_tail(path: Path, sig_path: Path | None = None) -> int:
    """Drop unparseable trailing lines in the ledger and matching signature sidecar."""
    if not path.exists():
        return 0
    text = path.read_text(encoding="utf-8", errors="replace")
    lines = text.splitlines()
    while lines and not lines[-1].strip():
        lines.pop()
    dropped = 0
    while lines:
        try:
            rec = json.loads(lines[-1])
        except ValueError:
            rec = None
        if isinstance(rec, dict):
            break
        lines.pop()
        dropped += 1
    if dropped or not text.endswith("\n"):
        atomic_write(path, "\n".join(lines) + "\n")
    sidecar = (
        sig_path
        if sig_path is not None
        else (path.parent / SIGNED_LEDGER_NAME if path.name == F_LEDGER else None)
    )
    if sidecar is not None and sidecar.exists():
        kept_nonempty = sum(1 for line in lines if line.strip())
        _trim_signatures_tail(sidecar, kept_nonempty)
    return dropped


def ledger_append(
    root: Path,
    action: str,
    actor: str = "",
    target: str = "",
    detail: str = "",
    rev: str = "",
    role: str = "",
    _locked: bool = False,
    atomic_write_fn: Callable[[Path, str], None] | None = None,
) -> dict:
    """Append one tamper-evident record under a dedicated lock."""
    if action not in LEDGER_ACTIONS and action not in UNDECLARED_ACTION_WARNED:
        UNDECLARED_ACTION_WARNED.add(action)
        print(
            f"teamwork: WARNING undeclared ledger action {action!r}; declare it in "
            "LEDGER_ACTIONS (tests/unit/test_ledger_actions.py gates the drift)",
            file=sys.stderr,
        )

    path = ledger_path(root)
    path.parent.mkdir(parents=True, exist_ok=True)
    head = ledger_head_path(root)
    ctx = (
        contextlib.nullcontext()
        if _locked
        else lock(root / DIR_RUNTIME / DIR_LOCKS / "ledger.lock")
    )
    with ctx:
        dropped = _trim_torn_tail(path)
        if dropped:
            print(
                f"teamwork: WARNING dropped {dropped} torn trailing ledger line(s) "
                "before appending (a crash artefact; run `ledger verify`)",
                file=sys.stderr,
            )
        prev, n = _appendable_tail(root)
        record = {
            "ts": datetime.datetime.now().isoformat(timespec="seconds"),
            "n": n + 1,
            "actor": actor or "system",
            "role": role or (resolve_role(actor) if actor and actor != "system" else ""),
            "action": action,
            "target": mask_secret_shapes(str(target or "")),
            "detail": _clean_detail(detail),
            "rev": rev or "",
            "prev": prev,
        }
        record["hash"] = _digest(prev, record)
        line = json.dumps(record, ensure_ascii=False, sort_keys=True) + "\n"
        key = _ledger_key()
        sig_path: Path | None = None
        sig_line: str | None = None
        if key is not None:
            from . import ledgersign

            sig_path = ledger_signatures_path(root)
            sig_path.parent.mkdir(parents=True, exist_ok=True)
            entry = ledgersign.sign_line(line.rstrip("\n"), key)
            sig_line = json.dumps(entry, ensure_ascii=False, sort_keys=True) + "\n"
        with path.open("a", encoding="utf-8", newline="\n") as fh:
            fh.write(line)
            fh.flush()
            os.fsync(fh.fileno())
        if sig_path is not None and sig_line is not None:
            flags = os.O_WRONLY | os.O_CREAT | os.O_APPEND
            fd = os.open(sig_path, flags, 0o600)
            with os.fdopen(fd, "a", encoding="utf-8", newline="\n") as sf:
                sf.write(sig_line)
                sf.flush()
                os.fsync(sf.fileno())
            try:
                os.chmod(sig_path, 0o600)
            except OSError:
                pass
        write_fn = atomic_write if atomic_write_fn is None else atomic_write_fn
        write_fn(head, json.dumps({"n": record["n"], "hash": record["hash"]}) + "\n")
    return record


_default_ledger_append = ledger_append


def ledger_read(root: Path) -> list:
    path = ledger_path(root)
    if not path.exists():
        return []
    out = []
    for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
        if not line.strip():
            continue
        try:
            record = json.loads(line)
        except ValueError:
            record = None
        if not isinstance(record, dict):
            out.append(
                {
                    "n": 0,
                    "ts": "",
                    "actor": "<corrupt>",
                    "role": "",
                    "action": "corrupt",
                    "target": "",
                    "detail": line[:80],
                    "rev": "",
                    "hash": "",
                    "prev": "",
                }
            )
            continue
        out.append(record)
    return out


def _whole_head_cache(head: Path, attempts: int = 5) -> tuple[dict, tuple[int, str]]:
    """The cache and its ``(n, hash)``, re-read while the value is a torn prefix."""
    for _attempt in range(attempts):
        try:
            text = head.read_text(encoding="utf-8")
        except OSError:
            text = None
        data = None
        if text is not None:
            try:
                data = json.loads(text)
            except ValueError:
                data = None
        if isinstance(data, dict):
            try:
                return data, (int(data.get("n", 0)), str(data.get("hash") or ""))
            except (ValueError, TypeError):
                pass
        time.sleep(0.005)
    raise ValueError(f"{head} is not readable JSON")


def _ledger_lock_path(root: Path) -> Path:
    return root / DIR_RUNTIME / DIR_LOCKS / "ledger.lock"


@contextlib.contextmanager
def _try_ledger_lock(root: Path, timeout: float = LEDGER_SAMPLE_TIMEOUT) -> Iterator[bool]:
    """Acquire ``ledger.lock`` within ``timeout``, or yield ``False`` without exiting."""
    path = _ledger_lock_path(root)
    path.parent.mkdir(parents=True, exist_ok=True)
    token = f"{os.getpid()}.{time.time():.6f}"
    deadline = time.monotonic() + max(timeout, 0.0)
    acquired = False
    while True:
        try:
            fd = os.open(str(path), os.O_CREAT | os.O_EXCL | os.O_WRONLY)
        except FileExistsError:
            if _steal_stale(path):
                continue
        except PermissionError:
            pass
        else:
            wrote = False
            try:
                os.write(fd, token.encode())
                wrote = True
            finally:
                os.close(fd)
                if not wrote:
                    try:
                        path.unlink()
                    except OSError:
                        pass
            acquired = True
            break
        if time.monotonic() >= deadline:
            break
        time.sleep(0.005)
    try:
        yield acquired
    finally:
        if acquired:
            for _ in range(RELEASE_ATTEMPTS):
                try:
                    if path.read_text(encoding="utf-8").strip() != token:
                        break
                    path.unlink()
                    break
                except PermissionError:
                    time.sleep(0.01)
                except OSError:
                    break


def ledger_verify_sampled(
    root: Path,
    report_cache_lag: bool = True,
    reconcile: bool = False,
    timeout: float = LEDGER_SAMPLE_TIMEOUT,
    *,
    ledger_verify_fn: Callable | None = None,
) -> tuple[list[str], bool]:
    """Verify under ``ledger.lock`` once when available; return ``([], False)`` when busy."""
    verify_fn = ledger_verify if ledger_verify_fn is None else ledger_verify_fn
    with _try_ledger_lock(root, timeout=timeout) as acquired:
        if not acquired:
            return [], False
        return (
            verify_fn(
                root,
                reconcile=reconcile,
                _locked=True,
                report_cache_lag=report_cache_lag,
            ),
            True,
        )


def _ledger_valid(records: list) -> list:
    """The parseable records only."""
    return [r for r in records if r.get("action") != "corrupt"]


def _cache_behind_locked(
    root: Path,
    records: list | None = None,
    *,
    ledger_read_fn: Callable | None = None,
) -> bool:
    head = ledger_head_path(root)
    if not head.exists():
        return False
    try:
        _data, (cached, _hash) = _whole_head_cache(head)
    except (ValueError, OSError, TypeError):
        return False
    read_fn = ledger_read if ledger_read_fn is None else ledger_read_fn
    valid = _ledger_valid(read_fn(root) if records is None else records)
    return cached < len(valid)


def ledger_cache_behind(
    root: Path,
    records: list | None = None,
    *,
    _locked: bool = False,
    ledger_read_fn: Callable | None = None,
) -> bool:
    """True when the head cache lags the last *valid* record (a crash artefact)."""
    if not ledger_head_path(root).exists():
        return False
    if _locked:
        return _cache_behind_locked(root, records, ledger_read_fn=ledger_read_fn)
    with _try_ledger_lock(root) as acquired:
        if not acquired:
            return False
        return _cache_behind_locked(root, ledger_read_fn=ledger_read_fn)


def ledger_verify(
    root: Path,
    reconcile: bool = False,
    _locked: bool = False,
    records: list | None = None,
    report_cache_lag: bool = True,
    *,
    ledger_read_fn: Callable | None = None,
    team_identity_fn: Callable[[Path], str] | None = None,
) -> list:
    """Verify the chain. Returns [] when intact, else a list of problems."""
    read_fn = ledger_read if ledger_read_fn is None else ledger_read_fn
    tid_fn = _team_id if team_identity_fn is None else team_identity_fn
    if not _locked:
        team_root_or_die(root)
        with lock(_ledger_lock_path(root)):
            return ledger_verify(
                root,
                reconcile=reconcile,
                _locked=True,
                report_cache_lag=report_cache_lag,
                ledger_read_fn=read_fn,
                team_identity_fn=tid_fn,
            )
    problems = []
    prev = ""
    records = read_fn(root) if records is None else records
    valid = _ledger_valid(records)
    for i, r in enumerate(records, 1):
        if r.get("action") == "corrupt":
            problems.append(f"record {i}: unreadable line in the ledger")
            continue
        if r.get("prev", "") != prev:
            problems.append(f"record {i}: prev hash mismatch (chain broken)")
        expect = _digest(prev, {k: v for k, v in r.items() if k != "hash"})
        if r.get("hash") != expect:
            problems.append(f"record {i} ({r.get('action')}): digest mismatch (record altered)")
        prev = r.get("hash", "")
    key = _ledger_key()
    from . import policy

    project = _policy_project(root)
    require_signed = False
    if policy.has_active_policy(project):
        try:
            loaded_policy = policy.load_for(project)
        except (OSError, UnicodeError, ValueError) as exc:
            problems.append(f"repository policy is unreadable: {exc}")
        else:
            require_signed = bool(loaded_policy.require_signed_ledger)
            if require_signed:
                if key is None:
                    problems.append(
                        "repository policy requires a signed ledger but "
                        "TEAMWORK_LEDGER_KEY_ENV is not set"
                    )
                elif not ledger_signatures_path(root).is_file():
                    problems.append(
                        "repository policy requires a signed ledger but "
                        "Ledger.signatures.jsonl is missing"
                    )
    if key is not None:
        problems.extend(_verify_signed_ledger(root, key, require_all=require_signed))
    head = ledger_head_path(root)
    if head.exists():
        try:
            data, (cached_n, _cached_hash) = _whole_head_cache(head)
            if cached_n and not valid:
                problems.append(
                    f"the ledger is empty but the head cache knows "
                    f"{cached_n} record(s): the trail was deleted"
                )
            if valid and cached_n > len(valid):
                again = _ledger_valid(read_fn(root))
                if again:
                    valid = again
            if valid and cached_n > len(valid):
                problems.append(
                    f"head cache knows {cached_n} records but the ledger has "
                    f"{len(valid)}: records were removed (truncated)"
                )
            elif valid and (data.get("hash") != valid[-1].get("hash") or cached_n != len(valid)):
                if reconcile:
                    atomic_write(
                        head, json.dumps({"n": len(valid), "hash": valid[-1]["hash"]}) + "\n"
                    )
                elif report_cache_lag:
                    problems.append(
                        "head cache is behind the ledger (benign crash "
                        "artefact): re-run with --reconcile"
                    )
        except (ValueError, OSError, TypeError):
            problems.append("head cache is unreadable")
    manifest = work_docs_dir(root) / F_MANIFEST
    if manifest.exists():
        try:
            m = json.loads(manifest.read_text(encoding="utf-8"))
            recorded = int(m.get("ledger", {}).get("records", 0))
            manifest_team = str(m.get("team_id") or "")
            current_team = tid_fn(root)
            if manifest_team and manifest_team == current_team and recorded > len(records):
                problems.append(
                    f"the last audit export recorded {recorded} records, "
                    f"the ledger has {len(records)}: truncated after export"
                )
        except (ValueError, OSError, TypeError, AttributeError):
            problems.append(
                f"the audit manifest ({F_MANIFEST}) is unreadable: the truncation check cannot run"
            )
    return problems


def _trailing_run(dropped: list, total: int) -> set:
    """The line numbers that form the contiguous unreadable run at the end of the file."""
    run, expected = set(), total
    for line_no in sorted(dropped, reverse=True):
        if line_no != expected:
            break
        run.add(line_no)
        expected -= 1
    return run


def _ledger_repair_locked(
    args,
    root: Path,
    actor: str,
    *,
    ledger_verify_fn: Callable | None = None,
    ledger_append_fn: Callable | None = None,
) -> int:
    verify_fn = ledger_verify if ledger_verify_fn is None else ledger_verify_fn
    ledger_append = _default_ledger_append if ledger_append_fn is None else ledger_append_fn
    path = ledger_path(root)
    sig_path = ledger_signatures_path(root)
    good, dropped = [], []
    for i, line in enumerate(path.read_text(encoding="utf-8", errors="replace").splitlines(), 1):
        if not line.strip():
            continue
        try:
            record = json.loads(line)
        except ValueError:
            record = None
        if not isinstance(record, dict):
            dropped.append(i)
            continue
        good.append(line)
    if dropped and any(
        i not in _trailing_run(dropped, total=len(good) + len(dropped)) for i in dropped
    ):
        die(
            "refusing to repair: the unreadable line(s) at "
            f"{dropped} are not at the tail of the chain, so this is not a torn write - "
            "it is a record that was altered or a file that was spliced. Repair drops only "
            "a trailing run; anything else is an investigation (ledger verify reports it).",
            2,
        )
    sig_dropped = _trim_signatures_tail(sig_path, len(good)) if sig_path.exists() else 0
    if not dropped:
        if sig_dropped:
            print(f"# repaired sidecar: dropped {sig_dropped} torn/excess signature line(s)")
        else:
            print("# nothing to repair: every line parses")
        problems = verify_fn(root, reconcile=True, _locked=True)
        for pb in problems:
            print(f"- {pb}")
        return 1 if problems else 0
    atomic_write(path, "\n".join(good) + "\n")
    prev, n, _before, _last = _ledger_tail(root)
    atomic_write(ledger_head_path(root), json.dumps({"n": n, "hash": prev}) + "\n")
    ledger_append(
        root,
        "ledger.repair",
        actor,
        str(path),
        f"dropped {len(dropped)} unreadable line(s) at {dropped}: "
        f"{args.reason}" + (f" FORCED: {args.force}" if args.force else ""),
        _locked=True,
    )
    print(f"# repaired: dropped {len(dropped)} unreadable line(s) {dropped}")
    if sig_dropped:
        print(f"# repaired sidecar: dropped {sig_dropped} torn/excess signature line(s)")
    print(f"# reason recorded in the ledger as ledger.repair by {actor}")
    return 0


def _file_digest(path: Path) -> str:
    try:
        return hashlib.sha256(path.read_bytes()).hexdigest()
    except OSError:
        return ""


def ledger_export(
    root: Path,
    args,
    *,
    ledger_verify_fn: Callable | None = None,
    ledger_read_fn: Callable | None = None,
    ledger_append_fn: Callable | None = None,
    validate_actor_fn: Callable | None = None,
    team_identity_fn: Callable[[Path], str] | None = None,
    ensure_team_identity_fn: Callable[[Path], str] | None = None,
) -> int:
    """Emit an externally verifiable manifest of the whole trail."""
    verify_fn = ledger_verify if ledger_verify_fn is None else ledger_verify_fn
    read_fn = ledger_read if ledger_read_fn is None else ledger_read_fn
    ledger_append = _default_ledger_append if ledger_append_fn is None else ledger_append_fn
    tid_fn = _team_id if team_identity_fn is None else team_identity_fn
    ensure_tid_fn = _ensure_team_id if ensure_team_identity_fn is None else ensure_team_identity_fn
    project = work_repo(root)
    docs = work_docs_dir(root)
    state_root = project_of(root)
    problems = verify_fn(root, reconcile=True)
    records = read_fn(root)
    tracked = []
    for path, base in (
        (criteria_path(root), state_root),
        (tests_path(root), state_root),
        (testplan_path(root), state_root),
        (reviews_path(root), state_root),
        (disputes_path(root), state_root),
        (global_dir(root) / "GlobalMemory.md", state_root),
        (docs / "Project.md", project),
        (docs / "Plan.md", project),
        (docs / "Architecture.md", project),
        (docs / "Decisions.md", project),
        (docs / "Archive.md", project),
    ):
        if path.exists():
            tracked.append(
                {
                    "path": path.relative_to(base).as_posix(),
                    "sha256": _file_digest(path),
                    "bytes": path.stat().st_size,
                }
            )
    for role in list_roles(root):
        for fn in (F_SHORT, F_LONG, F_MEM_ARCHIVE, F_TASKS):
            p = role_dir(root, role) / fn
            if p.exists():
                tracked.append(
                    {
                        "path": p.relative_to(state_root).as_posix(),
                        "sha256": _file_digest(p),
                        "bytes": p.stat().st_size,
                    }
                )
    git_info = {"head": "", "branch": "", "dirty": None, "lfs_files": 0}
    if is_git_repo(project):
        git_info = {
            "head": run_git(project, "rev-parse", "HEAD").stdout.strip(),
            "branch": current_branch(project),
            "dirty": bool(run_git(project, "status", "--porcelain").stdout.strip()),
            "lfs_files": len(
                [
                    ln
                    for ln in run_git(project, "lfs", "ls-files", "--name-only").stdout.splitlines()
                    if ln.strip()
                ]
            ),
        }
    export_actor = "system"
    if getattr(args, "by", "") and validate_actor_fn is not None:
        export_actor, _er = validate_actor_fn(root, args.by, "exporter")
    ledger_append(
        root,
        "ledger.export",
        export_actor,
        str(docs / F_MANIFEST),
        f"manifest export ({len(records)} records before this event)",
    )
    records = read_fn(root)
    problems = verify_fn(root, reconcile=True)
    checkpoint_n = int(records[-1].get("n") or 0) if records else 0
    archive_rel = (docs / "Archive.md").relative_to(project).as_posix()
    external = [
        a
        for a in tracked
        if not str(a["path"]).startswith((".tw/", ".pi/")) and a["path"] != archive_rel
    ]
    internal = [a for a in tracked if str(a["path"]).startswith((".tw/", ".pi/"))]
    manifest: dict = {
        "generated_at": datetime.datetime.now().isoformat(timespec="seconds"),
        "team": root.name,
        "team_id": tid_fn(root) or ensure_tid_fn(root),
        "project": state_root.name,
        "ledger": {
            "records": len(records),
            "checkpoint_n": checkpoint_n,
            "head": records[-1]["hash"] if records else "",
            "verified": not problems,
            "problems": problems,
        },
        "git": git_info,
        "artifacts": sorted(external, key=lambda x: str(x["path"])),
        "local_state": sorted(internal, key=lambda x: str(x["path"])),
        "how_to_verify": [
            "1. teamwork.py ledger verify   # recompute the sha256 chain over Ledger.jsonl",
            f"2. take record #{checkpoint_n} (the ledger.export event) and compare its "
            "hash with ledger.head above: the chain up to this checkpoint must "
            "reproduce, and any record after it is work that happened later "
            "(a rebuilt or truncated trail cannot reproduce the checkpoint)",
            "3. for each artifact, `git show <git.head>:<path> | sha256sum` and compare "
            "with this manifest's sha256; the working-tree copy at a later revision is "
            "current output, not this snapshot",
            "4. git cat-file -t <git.head>   # the reviewed revision still exists",
            "5. teamwork.py trace <T-id|AC-id|P-id>   # follow any single claim",
            "note: artifacts are committed project output and are checkable by "
            "anyone; local_state is hidden working state, only checkable on the "
            "machine that produced it. Ledger.jsonl carries its own chain, so it is "
            "represented by ledger.head rather than a digest. docs/Team/Archive.md "
            "is append-only and gains an entry when a review passes, so it is not "
            "pinned as an artifact; follow its entries with `trace`.",
        ],
    }
    out_dir = docs
    out_dir.mkdir(parents=True, exist_ok=True)
    manifest_path = out_dir / F_MANIFEST
    report_path = out_dir / F_AUDITREPORT
    if args.dry_run:
        print(json.dumps(manifest, indent=2, ensure_ascii=False))
        return 0
    atomic_write(manifest_path, json.dumps(manifest, indent=2, ensure_ascii=False) + "\n")
    lines = [
        "# Audit report",
        "",
        f"- generated: {manifest['generated_at']}",
        f"- team: {manifest['team']}",
        f"- ledger: {manifest['ledger']['records']} records, "
        f"chain verified: {manifest['ledger']['verified']}",
        f"- checkpoint: record #{manifest['ledger']['checkpoint_n']} (the ledger.export "
        "event behind this manifest; later records are work that happened after it)",
        f"- head hash: `{manifest['ledger']['head'][:32]}`",
        f"- git: {manifest['git']['head'][:12] or '(none)'} on "
        f"{manifest['git']['branch'] or '-'}, dirty: {manifest['git']['dirty']}",
        f"- externally verifiable artifacts: {len(manifest['artifacts'])}",
        f"- local-only state files: {len(manifest.get('local_state', []))}",
        "",
        "## Verification (external, no trust required)",
        "",
        "```sh",
        "teamwork.py ledger verify    # recompute sha256 chain over Ledger.jsonl",
        "head=$(jq -r '.git.head' docs/Team/AuditManifest.json)",
        "jq -r '.artifacts[] | \"\\(.sha256)  \\(.path)\"' docs/Team/AuditManifest.json \\",
        "  | while read -r want path; do",
        "      got=$(git show \"$head:$path\" | sha256sum | cut -d' ' -f1)",
        '      test "$got" = "$want" || { echo "$path: $got != $want"; exit 1; }',
        "    done",
        "teamwork.py trace <T-id>     # follow any claim end to end",
        "```",
        "",
        "The hashes are a snapshot at `git.head`; a later edit to the working tree is",
        "current output and does not change this snapshot.",
        "",
        "## Artifacts",
        "",
        "| path | bytes | sha256 |",
        "|---|---|---|",
    ]
    for a in manifest["artifacts"]:
        lines.append(f"| {a['path']} | {a['bytes']} | `{a['sha256'][:16]}…` |")
    if problems:
        lines += ["", "## PROBLEMS", ""] + [f"- {p}" for p in problems]
    atomic_write(report_path, "\n".join(lines).rstrip() + "\n")
    print(f"# manifest: {manifest_path.relative_to(project)}")
    print(f"# report:   {report_path.relative_to(project)}")
    print(f"# ledger records: {len(records)} | chain verified: {not problems}")
    if problems:
        for p in problems:
            print(f"- PROBLEM {p}")
        return 1
    return 0


def _ledger_ready_before_render(
    root: Path,
    *,
    ledger_read_fn: Callable | None = None,
    ledger_verify_fn: Callable | None = None,
) -> None:
    """Settle the audit trail before a read command renders anything (T-0065)."""
    read_fn = ledger_read if ledger_read_fn is None else ledger_read_fn
    verify_fn = ledger_verify if ledger_verify_fn is None else ledger_verify_fn
    path = ledger_path(root)
    if not path.exists():
        return
    with lock(_ledger_lock_path(root)):
        dropped = _trim_torn_tail(path)
        records = read_fn(root)
        problems = verify_fn(root, _locked=True, records=records, report_cache_lag=False)
        head_only = [p for p in problems if p.startswith("head cache")]
        chain = [
            p
            for p in problems
            if not p.startswith(("head cache", "the last audit export recorded"))
        ]
        if chain:
            die(
                "the ledger is not usable, so nothing was rendered: "
                + "; ".join(chain)
                + ". Run `teamwork.py ledger verify`."
            )
        if not dropped and head_only:
            die(
                "the ledger is not usable, so nothing was rendered: "
                + "; ".join(head_only)
                + ". Run `teamwork.py ledger verify`."
            )
        if not dropped:
            return
        valid = _ledger_valid(records)
        atomic_write(
            ledger_head_path(root),
            json.dumps({"n": len(valid), "hash": valid[-1]["hash"] if valid else ""}) + "\n",
        )
        print(
            f"teamwork: WARNING dropped {dropped} torn trailing ledger line(s) "
            "before rendering (a crash artefact; `ledger repair` records it)",
            file=sys.stderr,
        )
