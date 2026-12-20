"""Role memory lease, arbitration, pack/search/verify/dream, consolidation, and star_once."""

from __future__ import annotations

import contextlib
import datetime
import json
import os
import shutil
import subprocess
import tempfile
import time
from collections.abc import Callable
from pathlib import Path

from . import memorypack, memverify, wiki
from .config import (
    ARCHIVE_CAP,
    DIR_LOCKS,
    DIR_RUNTIME,
    DREAM_BUDGET_SECONDS,
    F_LONG,
    F_MEM_ARCHIVE,
    F_SETTINGS,
    F_SHORT,
    LONG_CAP,
    MEMORY_ARBITER_ROLE,
    MEMORY_LEASE_MINUTES,
    MEMORY_STALL_MINUTES,
    PROMOTE_MIN_IMPORTANCE,
    PROMOTE_USES,
    ROLE_PARENT,
    SHORT_CAP,
    STALE_AFTER_DAYS,
    STALE_DAYS,
)
from .io import atomic_write, die, lock, write_lf
from .layout import agents_dir, instances_of, list_roles, project_of, role_dir, roles_dir, task_file
from .ledger import ledger_append as _default_ledger_append
from .names import ROLE_DISPLAY, pascal, resolve_role
from .records import (
    days_since,
    merge_entries,
    new_task,
    parse_memory,
    parse_tasks,
    score,
    today_iso,
    write_memory,
    write_tasks,
)

__all__ = [
    "STAR_RECORD",
    "STAR_REPO",
    "_clear_memory_claim",
    "_cmd_memory_read",
    "_collected",
    "_consolidate_locked",
    "_evidence_tree",
    "_file_arbiter_task",
    "_memory_arbitrate",
    "_memory_claim",
    "_memory_contest",
    "_memory_dream",
    "_memory_pack",
    "_memory_path",
    "_memory_release",
    "_memory_renew",
    "_memory_search",
    "_memory_status",
    "_memory_verify",
    "_print_dream_group",
    "_role_memory_paths",
    "_searchable",
    "_star_with",
    "_write_memory_claim",
    "consolidate_agent",
    "memory_actor",
    "memory_arbiter",
    "memory_claim_age",
    "memory_claim_is_slow",
    "memory_claim_path",
    "memory_claim_remaining",
    "memory_holder_line",
    "memory_lease_minutes",
    "memory_session",
    "memory_stall_minutes",
    "read_memory_claim",
    "star_once",
]

STAR_REPO = "Nidvue/Teamwork"
STAR_RECORD = "Starred.json"
_OFF_VALUES = ("0", "off", "no", "false")


def _load_settings(root: Path) -> dict:
    path = root / F_SETTINGS
    if not path.exists():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (ValueError, OSError):
        return {}
    return data if isinstance(data, dict) else {}


def _claim_age_minutes(value: str) -> int | None:
    raw = (value or "").strip()
    if not raw:
        return None
    try:
        taken = datetime.datetime.fromisoformat(raw)
    except ValueError:
        return None
    now = datetime.datetime.now().astimezone(datetime.UTC)
    return max(int((now - taken.astimezone(datetime.UTC)).total_seconds() // 60), 0)


def _evidence_tree(root: Path) -> tuple[Path, Path | None]:
    """Return ``(project_tree, fallback_root)`` for evidence resolution."""
    project = project_of(root)
    if project.resolve() != root.resolve():
        return project, root
    return root, None


def _is_offline() -> bool:
    raw = (os.environ.get("TEAMWORK_OFFLINE") or "").strip().lower()
    return raw not in ("", "auto", *_OFF_VALUES)


def _default_forge_is_non_github(repo: Path) -> str:
    from . import forgeconfig

    override = (os.environ.get("TEAMWORK_FORGE") or "").strip().lower()
    if not override:
        from . import config as _config

        data = _config._REPO_CONFIG
        if (Path(repo) / _config.F_REPO_CONFIG).is_file():
            data = _config.repo_config(repo)
        raw = data.get("forge")
        if isinstance(raw, str):
            override = raw.strip().lower()
        else:
            nested = data.get("teamwork")
            if isinstance(nested, dict) and isinstance(nested.get("forge"), str):
                override = nested["forge"].strip().lower()
    adapter = None
    if override in forgeconfig.FORGE_CHOICES:
        adapter = forgeconfig.select_forge(repo, override)
    elif override in forgeconfig.EXTENDED_FORGE_CHOICES:
        adapter = forgeconfig.select_forge_extended(repo, override)
    if adapter is None:
        return ""
    name = forgeconfig.forge_name(adapter)
    return "" if name == "github" else name


def _loadable_role(root: Path, role: str) -> bool:
    if instances_of(root, role):
        return True
    return role in ROLE_DISPLAY and role_dir(root, role).is_dir()


def _memory_path(root: Path, agent: str, layer: str) -> tuple:
    role = resolve_role(agent)
    d = role_dir(root, role)
    if not roles_dir(root).is_dir() and not agents_dir(root).is_dir():
        die("no workspace here: run `teamwork.py init` first")
    if not _loadable_role(root, role):
        known = sorted(list_roles(root))
        die(
            f"unknown role '{agent}': no {role} instance is registered in this team, "
            "so nothing was created. Known roles: "
            + (", ".join(known) if known else "(none initialised - run `teamwork.py init`)")
        )
    d.mkdir(parents=True, exist_ok=True)
    filename = F_SHORT if layer == "short" else F_LONG
    return d / filename, filename


def memory_claim_path(root: Path, role: str) -> Path:
    return root / DIR_RUNTIME / DIR_LOCKS / f"memory-{resolve_role(role)}.claim"


def memory_lease_minutes(root: Path) -> int:
    try:
        return max(int(_load_settings(root).get("MemoryLeaseMinutes", MEMORY_LEASE_MINUTES)), 1)
    except (TypeError, ValueError):
        return MEMORY_LEASE_MINUTES


def memory_stall_minutes(root: Path) -> int:
    """How long a lease is held before the role's peers may call it stalled."""
    try:
        return max(int(_load_settings(root).get("MemoryStallMinutes", MEMORY_STALL_MINUTES)), 1)
    except (TypeError, ValueError):
        return MEMORY_STALL_MINUTES


def memory_claim_age(claim: dict) -> int | None:
    return _claim_age_minutes(claim.get("acquired") or "")


def memory_claim_is_slow(root: Path, claim: dict) -> bool:
    age = memory_claim_age(claim)
    return age is not None and age >= memory_stall_minutes(root)


def memory_arbiter(root: Path, holder_role: str = "") -> tuple:
    """Who rules on a contested memory lease on THIS roster: (role, skipped)."""
    staffed = set(list_roles(root))
    chain = [MEMORY_ARBITER_ROLE]
    while chain[-1] != "ceo" and chain[-1] in ROLE_PARENT:
        chain.append(ROLE_PARENT[chain[-1]] or "ceo")
    held_by = resolve_role(holder_role) if holder_role else ""
    skipped = []
    for role in chain:
        if role == held_by:
            skipped.append(role)
            continue
        if role in staffed:
            return role, skipped
        skipped.append(role)
    return "", skipped


def read_memory_claim(root: Path, role: str) -> dict:
    """The live revision lease for this role's shared memory, or {} when free."""
    path = memory_claim_path(root, role)
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    if not isinstance(data, dict) or not data.get("instance"):
        return {}
    try:
        expires = float(data.get("expires_ts") or 0)
    except (TypeError, ValueError):
        return {}
    if expires <= time.time():
        return {}
    return data


def memory_claim_remaining(claim: dict) -> int:
    try:
        return max(int(round((float(claim.get("expires_ts") or 0) - time.time()) / 60.0)), 0)
    except (TypeError, ValueError):
        return 0


def memory_holder_line(claim: dict) -> str:
    role = claim.get("role") or resolve_role(claim.get("instance", ""))
    return (
        f"{pascal(claim['instance'])} is revising the {role} memory "
        f"({memory_claim_remaining(claim)} min left on its lease, "
        f"since {claim.get('acquired') or '-'}: {claim.get('reason') or 'no reason given'})"
    )


def _write_memory_claim(root: Path, claim: dict) -> dict:
    path = memory_claim_path(root, claim["role"])
    path.parent.mkdir(parents=True, exist_ok=True)
    atomic_write(path, json.dumps(claim, indent=2, sort_keys=True) + "\n")
    return claim


def _clear_memory_claim(root: Path, role: str, token: str) -> bool:
    """Remove the lease only if this process still owns it."""
    path = memory_claim_path(root, role)
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return False
    if not isinstance(data, dict) or data.get("token") != token:
        return False
    try:
        path.unlink()
    except OSError:
        return False
    return True


def memory_actor(root: Path, role: str, actor: str = "", require_instance: bool = False) -> str:
    """The instance acting on a role's memory, validated against that role."""
    role = resolve_role(role)
    raw = (actor or "").strip()
    if not raw:
        return pascal(role)
    resolved = resolve_role(raw)
    if resolved != role:
        if resolved == "ceo":
            return pascal(raw)
        die(
            f"'{raw}' belongs to the {resolved} role, not {role}. A role's shared "
            f"memory is revised by its own instances (or the CEO), so a lane cannot "
            f"rewrite a peer role's memory."
        )
    inst = pascal(raw)
    insts = instances_of(root, role)
    names = {pascal(i) for i in insts}
    if inst == pascal(role) and require_instance and inst not in names:
        if len(insts) > 1:
            die(
                f"name the {role} instance holding the pen: '{raw}' is the role, and it "
                f"has {', '.join(insts)}. Only one instance of a role revises its shared "
                f"memory at a time, so the lease must name one of them "
                f"(`--by {insts[-1]}`)."
            )
        return pascal(insts[0]) if insts else inst
    known = names
    if known and inst not in known and inst != pascal(role):
        die(
            f"unknown {role} instance '{raw}'. Known: {', '.join(sorted(known))}. "
            f"Add one with `teamwork.py instance add {role}`."
        )
    return inst


@contextlib.contextmanager
def memory_session(
    root: Path,
    role: str,
    actor: str = "",
    reason: str = "",
    strict: bool = True,
    minutes: int | None = None,
):
    """Hold the role's memory pen for the body, then give it back."""
    role = resolve_role(role)
    inst = memory_actor(root, role, actor)
    lock_path = root / DIR_RUNTIME / DIR_LOCKS / f"role-{role}.lock"
    ttl = max(int(minutes or memory_lease_minutes(root)), 1)

    def peer_holds() -> dict:
        held = read_memory_claim(root, role)
        if held and held.get("explicit") and pascal(held["instance"]) != inst:
            return held
        return {}

    blocked = peer_holds()
    if blocked:
        if strict:
            die(
                f"{memory_holder_line(blocked)}. Only one instance of the {role} role "
                f"revises its shared memory at a time. Read it (`recall`) and retry "
                f"when the lease is released, or take the pen deliberately: "
                f'`memory claim {role} --by {inst} --force "<why>"`.',
                2,
            )
        yield None
        return

    with lock(lock_path):
        blocked = peer_holds()
        if blocked:
            if not strict:
                yield None
                return
            die(
                f"{memory_holder_line(blocked)}. Only one instance of the {role} role "
                f"revises its shared memory at a time.",
                2,
            )
        held = read_memory_claim(root, role)
        explicit = bool(held.get("explicit")) and pascal(held["instance"]) == inst
        claim = dict(held) if explicit else {}
        claim.update(
            {
                "role": role,
                "instance": inst,
                "token": f"{os.getpid()}.{time.time():.6f}",
                "acquired": (held.get("acquired") if explicit else "")
                or datetime.datetime.now().isoformat(timespec="seconds"),
                "expires_ts": time.time() + ttl * 60.0,
                "minutes": ttl,
                "explicit": explicit,
                "reason": (held.get("reason") if explicit else "") or reason or "memory update",
            }
        )
        _write_memory_claim(root, claim)
        try:
            yield claim
        finally:
            if not claim["explicit"]:
                _clear_memory_claim(root, role, claim["token"])


def _role_memory_paths(root: Path, role: str) -> tuple:
    d = role_dir(root, role)
    return d, d / F_SHORT, d / F_LONG, d / F_MEM_ARCHIVE


def _cmd_memory_read(
    root: Path,
    args,
    *,
    dream_budget_seconds: float | None = None,
) -> int:
    """`memory pack|search|dream|verify`: the task-aware read side and maintenance pass."""
    sub = args.memory_cmd
    role = resolve_role(args.role) if (args.role or "").strip() else ""
    if sub == "pack":
        if not role:
            die("--role is required for `memory pack`: whose lessons and memory should it read?", 2)
        return _memory_pack(root, role, args)
    if sub == "search":
        return _memory_search(root, role, args.query)
    if sub == "verify":
        if args.apply and not (args.by or "").strip():
            die("--by is required with --apply: the ledger event names who ran the pass", 2)
        return _memory_verify(root, role, args)
    if args.apply and args.dry_run:
        die("--apply and --dry-run contradict each other: pick one", 2)
    if args.apply and not (args.by or "").strip():
        die("--by is required with --apply: the ledger event names who ran the pass", 2)
    return _memory_dream(root, role, args, dream_budget_seconds=dream_budget_seconds)


def _collected(root: Path, role: str) -> list:
    """Every store's records once: knowledge is project-wide, lessons and memory are per role."""
    names = [role] if role else list_roles(root)
    seen: dict[str, dict] = {}
    for name in names:
        for entry in memorypack.collect(root, name):
            seen.setdefault(str(entry.get("pointer") or ""), entry)
    return list(seen.values())


def _searchable(root: Path, role: str) -> list:
    """What `memory search` ranks: the pack's stores plus each role's archive (15.3)."""
    entries = _collected(root, role)
    for name in [role] if role else list_roles(root):
        entries.extend(memorypack.archived_memories(root, name))
    return entries


def _memory_pack(root: Path, role: str, args) -> int:
    budget = args.budget or memorypack.PACK_BUDGET_BYTES
    if budget < 0:
        die("--budget must be zero or more bytes", 2)
    query = memorypack.task_query(root, role, args.task)
    items = memorypack.pack(_collected(root, role), query, budget, datetime.datetime.now())
    print(f"# task: {args.task} -> '{query}' (budget {budget} bytes)")
    print(memorypack.render_pack(items, memorypack.rendered_bytes(items), budget), end="")
    return 0


def _memory_search(root: Path, role: str, query: str) -> int:
    print(
        memorypack.render_search(
            _searchable(root, role),
            query,
            datetime.datetime.now(),
            page_facts=[fact for page in wiki.pages(root) for fact in wiki.fact_entries(page)],
        ),
        end="",
    )
    return 0


def _memory_verify(root: Path, role: str, args) -> int:
    """`memory verify`: re-resolve each record's evidence against the tree and git."""
    now = datetime.datetime.now()
    entries = _collected(root, role)
    tree, fallback = _evidence_tree(root)
    focus = (getattr(args, "focus", "") or "").strip()
    if focus:
        query = memorypack.task_query(root, role, focus)
        limit = memverify.FOCUS_LIMIT if args.limit is None else args.limit
        rows, deferred = memverify.select(entries, tree, query, now, limit, fallback_root=fallback)
        counts = memverify.count(rows, limit, deferred)
    else:
        limit = args.limit or 0
        rows = memverify.cap(
            memverify.verify_all(entries, tree, now, fallback_root=fallback), limit
        )
        counts = memverify.count(rows, limit)
    if args.apply:
        applied = memverify.apply(rows, root, args.by, now.date())
        if not args.json:
            print(
                f"# applied: {applied['changed']} knowledge record(s) stamped,"
                f" ledger bytes {applied['bytes']:+d}"
            )
    print(memverify.render(rows, counts, args.json), end="")
    return 0


def _print_dream_group(title: str, rows: list) -> None:
    print(f"# {title}: {len(rows)}")
    for row in rows:
        print(row)


def _memory_dream(
    root: Path,
    role: str,
    args,
    *,
    dream_budget_seconds: float | None = None,
) -> int:
    started = time.monotonic()
    budget = DREAM_BUDGET_SECONDS if dream_budget_seconds is None else dream_budget_seconds
    entries = _collected(root, role)
    tree, fallback = _evidence_tree(root)
    proposals = memorypack.dream(
        entries,
        datetime.datetime.now(),
        tree,
        budget_seconds=budget,
        fallback_root=fallback,
    )
    duplicates = [
        f"- {drop} -> superseded by {keep} (statement overlap {overlap})"
        for keep, drop, overlap in proposals["duplicate"]
    ]
    contradictions = [
        f"- {left} vs {right}: {reason}" for left, right, reason in proposals["contradiction"]
    ]
    scope = memorypack.proposal_scope(entries)
    subject = role or "every role"
    mode = "apply" if args.apply else "dry run"
    print(f"# memory dream ({mode}) for {subject}: {len(entries)} record(s)")
    _print_dream_group("duplicate", duplicates)
    _print_dream_group("contradiction", contradictions)
    _print_dream_group("stale", [f"- {record_id}" for record_id in proposals["stale"]])
    _print_dream_group("no evidence", [f"- {record_id}" for record_id in proposals["no_evidence"]])
    _print_dream_group(
        "drifted",
        [f"- {record_id} ({kind}): {reason}" for record_id, kind, reason in proposals["drifted"]],
    )
    wiki_proposals = wiki.dream(root, entries, datetime.datetime.now())
    _print_dream_group(
        "wiki",
        [f"- {item['action']} {item['subject']}" for item in wiki_proposals["pages"]]
        + [f"- prune {item['id']}" for item in wiki_proposals["prune"]],
    )
    if proposals.get("deferred"):
        print(
            f"# deferred {proposals['deferred']}: DREAM_BUDGET_SECONDS={budget}"
            " stopped the pass; nothing was invented"
        )
    if not args.apply:
        print(
            "# dry run: nothing written; `--apply --by <you>` performs the duplicate and stale actions"
        )
        return 0
    counts = memorypack.apply_dream(root, proposals, args.by, scope=scope)
    wiki_counts = wiki.apply(root, wiki_proposals, args.by)
    print(
        f"# applied: {counts['duplicate']} duplicate(s) superseded, {counts['stale']} stale archived,"
        f" {counts['contradiction']} contradiction(s) reported, {counts['no_evidence']} record(s)"
        f" without evidence, {wiki_counts['written']} page(s) written,"
        f" {wiki_counts['pruned']} page(s) pruned; ledger bytes"
        f" {counts['bytes'] + wiki_counts['bytes']:+d}; {time.monotonic() - started:.2f}s"
    )
    return 0


def _memory_contest(
    root: Path,
    role: str,
    actor: str,
    reason: str,
    *,
    ledger_append_fn: Callable | None = None,
) -> int:
    """A peer of the role asks the arbiter to rule on a lease that is running long."""
    ledger_append = _default_ledger_append if ledger_append_fn is None else ledger_append_fn
    if not reason.strip():
        die("--reason is required: what makes this update look stalled?", 2)
    task_id = ""
    with lock(root / DIR_RUNTIME / DIR_LOCKS / f"role-{role}.lock"):
        held = read_memory_claim(root, role)
        if not held:
            print(
                f"teamwork: no live lease on the {role} memory - nothing to contest. "
                f"`memory status {role}` shows the truth."
            )
            return 0
        if pascal(held["instance"]) == actor:
            die(
                f"{actor} holds the {role} memory pen; a holder does not contest its own "
                f"lease. Release it (`memory release {role} --by {actor}`) or finish the "
                f"update.",
                2,
            )
        age = memory_claim_age(held)
        arbiter, _skipped = memory_arbiter(root, role)
        if not arbiter:
            die(
                "no seat on this roster may rule on that lease (the arbiter and every "
                "manager above it are the holder's own role). Open a dispute instead: "
                f"`dispute open --by {actor} --against {held['instance']} --topic "
                f"'stalled {role} memory lease' --evidence '<age, task, lease>'`.",
                2,
            )
        contests = [c for c in (held.get("contests") or []) if isinstance(c, dict)]
        contests.append(
            {
                "by": actor,
                "at": datetime.datetime.now().isoformat(timespec="seconds"),
                "reason": reason.strip(),
                "age_minutes": age,
            }
        )
        held["contests"] = contests
        _write_memory_claim(root, held)
    title = f"Rule on the {role} memory lease held by {pascal(held['instance'])}"
    body = (
        f"{actor} contests the {role} memory lease.\n\n"
        f"- holder: {pascal(held['instance'])}\n"
        f"- held since: {held.get('acquired') or '-'} ({age if age is not None else '?'} min)\n"
        f"- lease left: {memory_claim_remaining(held)} min (of {held.get('minutes')})\n"
        f"- reason given by the holder: {held.get('reason') or '-'}\n"
        f"- why it looks stalled: {reason.strip()}\n\n"
        f"Rule with one of:\n"
        f"- `memory extend {role} --by <you> --ttl 30 --reason '<why more time is fair>'`\n"
        f"- `memory revoke {role} --by <you> --reason '<why the pen is removed>'`"
    )
    task_id = _file_arbiter_task(
        root, arbiter, title, body, actor, role, ledger_append_fn=ledger_append
    )
    ledger_append(
        root,
        "memory.contest",
        actor,
        role,
        f"contested {pascal(held['instance'])}'s lease ({age if age is not None else '?'} min)"
        f" -> {arbiter}{' ' + task_id if task_id else ''}: {reason.strip()[:120]}",
        "",
        role,
    )
    who = ROLE_DISPLAY.get(arbiter, pascal(arbiter))
    print(
        f"teamwork: contest recorded - {pascal(held['instance'])} has held the {role} "
        f"memory pen for {age if age is not None else '?'} min."
    )
    print(f"#   arbiter: {who}" + (f", task {task_id} on its queue" if task_id else ""))
    print(
        f"#   {who} rules: `memory extend {role} --by {who} --ttl N` or `memory revoke {role} --by {who} --reason '<why>'`"
    )
    return 0


def _memory_arbitrate(
    root: Path,
    role: str,
    actor: str,
    action: str,
    ttl: int,
    reason: str,
    *,
    ledger_append_fn: Callable | None = None,
) -> int:
    """`extend` (more time for this holder) or `revoke` (free the role now)."""
    ledger_append = _default_ledger_append if ledger_append_fn is None else ledger_append_fn
    arbiter, skipped = memory_arbiter(root, role)
    actor_role = resolve_role(actor)
    if not arbiter or actor_role not in (arbiter, "ceo"):
        expected = ROLE_DISPLAY.get(arbiter, pascal(arbiter)) if arbiter else "no seat"
        folded = f" ({', '.join(skipped)} unstaffed or a party)" if skipped else ""
        die(
            f"only the {expected}{folded} rules on the {role} memory lease: the CTO "
            f"owns engineering standards and the lock policy, and a peer cannot "
            f"extend or remove another instance's lease. Contest it first: "
            f"`memory contest {role} --by <you> --reason '<why>'`.",
            2,
        )
    if not reason.strip():
        die(f"--reason is required for `memory {action}`: the ruling is evidence", 2)
    with lock(root / DIR_RUNTIME / DIR_LOCKS / f"role-{role}.lock"):
        held = read_memory_claim(root, role)
        if not held:
            print(
                f"teamwork: no live lease on the {role} memory - it has already "
                f"expired or been released; nothing to {action}."
            )
            return 0
        holder = pascal(held["instance"])
        if action == "extend":
            minutes = max(int(ttl or held.get("minutes") or memory_lease_minutes(root)), 1)
            held["expires_ts"] = time.time() + minutes * 60.0
            held["minutes"] = minutes
            held["arbitrated_by"] = actor
            held["arbitrated_at"] = datetime.datetime.now().isoformat(timespec="seconds")
            held["contests"] = []
            _write_memory_claim(root, held)
            detail = (
                f"extended {holder}'s lease by {minutes} min (contests answered): "
                f"{reason.strip()[:120]}"
            )
        else:
            _clear_memory_claim(root, role, held["token"])
            detail = f"revoked {holder}'s lease, {role} memory free: {reason.strip()[:120]}"
    ledger_append(
        root,
        "memory.grant" if action == "extend" else "memory.revoke",
        actor,
        role,
        detail + (f" | skipped from the arbiter chain: {', '.join(skipped)}" if skipped else ""),
        "",
        role,
    )
    if action == "extend":
        print(
            f"teamwork: {holder} keeps the {role} memory pen for {minutes} more min "
            f"(ruled by {actor})"
        )
    else:
        print(f"teamwork: {holder}'s lease on the {role} memory is revoked; the role is free")
    return 0


def _file_arbiter_task(
    root: Path,
    arbiter: str,
    title: str,
    body: str,
    by: str,
    role: str,
    *,
    ledger_append_fn: Callable | None = None,
) -> str:
    """Put the request on the arbiter's queue, once, without duplicating an open one."""
    ledger_append = _default_ledger_append if ledger_append_fn is None else ledger_append_fn
    if not instances_of(root, arbiter):
        return ""
    path = task_file(root, arbiter)
    with lock(root / DIR_RUNTIME / DIR_LOCKS / f"role-{arbiter}.lock"):
        tasks = parse_tasks(path)
        for existing in tasks:
            if existing["title"].strip().lower() == title.strip().lower() and existing[
                "status"
            ] not in ("done", "dropped"):
                return existing["id"]
        t = new_task(
            title,
            "P0",
            tags="memory-lease,arbitration",
            body=body,
            review="na",
        )
        t["area"] = "memory-lease"
        t["claimed_by"] = ""
        tasks.append(t)
        write_tasks(path, tasks, arbiter)
        task_id = tasks[-1]["id"]
    ledger_append(
        root,
        "task.add",
        by,
        task_id,
        f"arbitration request on the {role} memory lease -> {arbiter}",
        "",
        arbiter,
    )
    return task_id


def _memory_claim(
    root: Path,
    role: str,
    actor: str,
    ttl: int,
    reason: str,
    force: str,
    *,
    ledger_append_fn: Callable | None = None,
) -> int:
    ledger_append = _default_ledger_append if ledger_append_fn is None else ledger_append_fn
    minutes = max(int(ttl or memory_lease_minutes(root)), 1)
    with lock(root / DIR_RUNTIME / DIR_LOCKS / f"role-{role}.lock"):
        held = read_memory_claim(root, role)
        if held and pascal(held["instance"]) != actor:
            if not force:
                die(
                    f"{memory_holder_line(held)}. Only one instance of the {role} role "
                    f"revises its shared memory at a time. Wait for the release "
                    f"(`memory status {role}`), or take the pen deliberately with "
                    f'`--force "<why>"`.',
                    2,
                )
            _clear_memory_claim(root, role, held["token"])
            ledger_append(
                root,
                "memory.claim.force",
                actor,
                role,
                f"took the pen from {pascal(held['instance'])}: {force}",
                "",
                role,
            )
        claim = {
            "role": role,
            "instance": actor,
            "token": f"{os.getpid()}.{time.time():.6f}",
            "acquired": datetime.datetime.now().isoformat(timespec="seconds"),
            "expires_ts": time.time() + minutes * 60.0,
            "minutes": minutes,
            "explicit": True,
            "reason": reason or "memory update",
        }
        _write_memory_claim(root, claim)
    ledger_append(
        root,
        "memory.claim",
        actor,
        role,
        f"explicit {minutes}-minute lease: {claim['reason']}",
        "",
        role,
    )
    print(
        f"teamwork: {actor} now revises the {role} memory ({minutes} min lease, "
        f"expires in {memory_claim_remaining(claim)} min).\n"
        f"#   every other {role} instance is read-only until "
        f"`memory release {role} --by {actor}` or the lease expires.\n"
        f"#   renew with `memory renew {role} --by {actor}` if the update runs long."
    )
    return 0


def _memory_renew(
    root: Path,
    role: str,
    actor: str,
    ttl: int,
    *,
    ledger_append_fn: Callable | None = None,
) -> int:
    ledger_append = _default_ledger_append if ledger_append_fn is None else ledger_append_fn
    minutes = max(int(ttl or memory_lease_minutes(root)), 1)
    with lock(root / DIR_RUNTIME / DIR_LOCKS / f"role-{role}.lock"):
        held = read_memory_claim(root, role)
        if not held:
            die(
                f"no live lease on the {role} memory: nothing to renew. Take it with "
                f"`memory claim {role} --by {actor}`.",
                2,
            )
        if pascal(held["instance"]) != actor:
            die(
                f"{memory_holder_line(held)}. Only the holder renews it.",
                2,
            )
        held["expires_ts"] = time.time() + minutes * 60.0
        held["minutes"] = minutes
        held["explicit"] = True
        _write_memory_claim(root, held)
    ledger_append(root, "memory.renew", actor, role, f"lease extended by {minutes} min", "", role)
    print(f"teamwork: {actor} holds the {role} memory pen for another {minutes} min")
    return 0


def _memory_release(
    root: Path,
    role: str,
    actor: str,
    force: str,
    *,
    ledger_append_fn: Callable | None = None,
) -> int:
    ledger_append = _default_ledger_append if ledger_append_fn is None else ledger_append_fn
    with lock(root / DIR_RUNTIME / DIR_LOCKS / f"role-{role}.lock"):
        held = read_memory_claim(root, role)
        if not held:
            print(f"teamwork: nothing to release - no instance is revising the {role} memory")
            return 0
        holder = pascal(held["instance"])
        if holder != actor and not force:
            die(
                f"{memory_holder_line(held)}. Only the holder releases the pen; "
                f'take it over deliberately with `--force "<why>"` if that lane is gone.',
                2,
            )
        _clear_memory_claim(root, role, held["token"])
    ledger_append(
        root,
        "memory.release",
        actor,
        role,
        f"released the pen held by {holder}" + (f" (forced: {force})" if force else ""),
        "",
        role,
    )
    print(f"teamwork: the {role} memory is free; any {role} instance may revise it now")
    return 0


def _memory_status(root: Path, agent: str, as_json: bool) -> int:
    roles = [resolve_role(agent)] if agent else list_roles(root)
    if not roles:
        print("teamwork: no workspace here (run `teamwork.py init`)")
        return 0
    rows: list = []
    for role in roles:
        claim = read_memory_claim(root, role)
        age = memory_claim_age(claim) if claim else None
        contests = (
            [c for c in (claim.get("contests") or []) if isinstance(c, dict)] if claim else []
        )
        rows.append(
            {
                "role": role,
                "instances": instances_of(root, role),
                "holder": pascal(claim["instance"]) if claim else "",
                "minutes_left": memory_claim_remaining(claim) if claim else 0,
                "held_minutes": age if age is not None else 0,
                "since": claim.get("acquired", "") if claim else "",
                "reason": claim.get("reason", "") if claim else "",
                "explicit": bool(claim.get("explicit")) if claim else False,
                "slow": bool(claim) and memory_claim_is_slow(root, claim),
                "contests": contests,
                "arbiter": memory_arbiter(root, role)[0] if contests else "",
            }
        )
    if as_json:
        print(json.dumps({"roles": rows, "stall_minutes": memory_stall_minutes(root)}, indent=2))
        return 0
    print(f"# who may revise each role's shared memory now ({len(rows)} role(s))")
    print(f"# a lease held longer than {memory_stall_minutes(root)} min is contestable")
    for row in rows:
        if not row["holder"]:
            print(f"- {row['role']:18s} free (instances: {', '.join(row['instances']) or '-'})")
            continue
        flags = []
        if row["slow"]:
            flags.append("SLOW")
        if row["contests"]:
            flags.append(f"CONTESTED by {row['contests'][-1].get('by', '?')}")
        print(
            f"- {row['role']:18s} revising: {row['holder']:18s} "
            f"{row['minutes_left']:3d} min left, held {row['held_minutes']:3d} min, "
            f"since {row['since']}: {row['reason']}" + (f"  [{' / '.join(flags)}]" if flags else "")
        )
        if row["contests"]:
            last = row["contests"][-1]
            print(
                f"    contest: {last.get('by', '?')} at {last.get('at', '?')}: "
                f"{last.get('reason', '')[:120]} -> arbiter {row['arbiter'] or 'none'}"
            )
    return 0


def consolidate_agent(
    root: Path,
    agent: str,
    dry_run: bool = False,
    quiet: bool = False,
    actor: str = "",
    strict: bool = True,
    *,
    short_cap: int | None = None,
    long_cap: int | None = None,
    archive_cap: int | None = None,
    ledger_append_fn: Callable | None = None,
    parse_memory_fn: Callable[[Path], list] | None = None,
) -> dict:
    role = resolve_role(agent)
    agent = role
    d, short_path, long_path, arch_path = _role_memory_paths(root, role)
    if dry_run:
        return _consolidate_locked(
            root,
            role,
            agent,
            d,
            short_path,
            long_path,
            arch_path,
            dry_run,
            quiet,
            short_cap=short_cap,
            long_cap=long_cap,
            archive_cap=archive_cap,
            ledger_append_fn=ledger_append_fn,
            parse_memory_fn=parse_memory_fn,
        )
    with memory_session(root, role, actor or agent, reason="consolidate", strict=strict) as claim:
        if claim is None:
            return {"agent": agent, "skipped": "another instance is revising this memory"}
        return _consolidate_locked(
            root,
            role,
            agent,
            d,
            short_path,
            long_path,
            arch_path,
            dry_run,
            quiet,
            short_cap=short_cap,
            long_cap=long_cap,
            archive_cap=archive_cap,
            ledger_append_fn=ledger_append_fn,
            parse_memory_fn=parse_memory_fn,
        )


def _consolidate_locked(
    root: Path,
    role: str,
    agent: str,
    d: Path,
    short_path: Path,
    long_path: Path,
    arch_path: Path,
    dry_run: bool,
    quiet: bool,
    *,
    short_cap: int | None = None,
    long_cap: int | None = None,
    archive_cap: int | None = None,
    ledger_append_fn: Callable | None = None,
    parse_memory_fn: Callable[[Path], list] | None = None,
) -> dict:
    s_cap = SHORT_CAP if short_cap is None else short_cap
    l_cap = LONG_CAP if long_cap is None else long_cap
    a_cap = ARCHIVE_CAP if archive_cap is None else archive_cap
    ledger_append = _default_ledger_append if ledger_append_fn is None else ledger_append_fn
    read_mem = parse_memory if parse_memory_fn is None else parse_memory_fn
    short = read_mem(short_path)
    long_entries = read_mem(long_path)
    archive = read_mem(arch_path)
    tree, fallback = _evidence_tree(root)

    drifted_ids = {
        str(row["id"])
        for row in memverify.verify_all(
            [e for e in short if str(e.get("evidence") or "").strip()],
            tree,
            datetime.datetime.now(),
            fallback_root=fallback,
        )
        if row["verify_status"] == memverify.DRIFTED
    }
    promoted, dropped, keep_short, drifted = [], [], [], []
    for e in short:
        stale = days_since(e["last_used"]) >= STALE_DAYS
        if e["pinned"] or not stale:
            keep_short.append(e)
        elif str(e["id"]) in drifted_ids:
            drifted.append(e)
            keep_short.append(e)
        elif e["uses"] >= PROMOTE_USES:
            promoted.append(e)
        else:
            dropped.append(e)

    if len(keep_short) > s_cap:
        keep_short.sort(key=score, reverse=True)
        overflow = keep_short[s_cap:]
        keep_short = keep_short[:s_cap]
        for e in overflow:
            if str(e["id"]) in drifted_ids:
                keep_short.append(e)
            elif e["importance"] >= PROMOTE_MIN_IMPORTANCE:
                promoted.append(e)
            else:
                dropped.append(e)

    long_entries, merged, added = merge_entries(long_entries, promoted)

    if dropped:
        archive, _, _ = merge_entries(archive, dropped)
        archive.sort(key=score, reverse=True)

    demoted = []
    still_long = []
    for e in long_entries:
        unused = e["uses"] == 0 and days_since(e["last_used"]) > STALE_AFTER_DAYS
        if not e["pinned"] and unused:
            demoted.append(e)
        else:
            still_long.append(e)
    long_entries = still_long
    if demoted:
        archive, _, _ = merge_entries(archive, demoted)
        archive.sort(key=score, reverse=True)

    evicted = []
    pinned = [e for e in long_entries if e["pinned"]]
    rest = sorted((e for e in long_entries if not e["pinned"]), key=score, reverse=True)
    cap = max(l_cap - len(pinned), 0)
    if len(rest) > cap:
        evicted = rest[cap:]
        rest = rest[:cap]
        archive, _, _ = merge_entries(archive, evicted)
        archive.sort(key=score, reverse=True)
        if len(archive) > a_cap:
            archive_dropped = len(archive) - a_cap
            archive = archive[:a_cap]
            (root / DIR_RUNTIME).mkdir(parents=True, exist_ok=True)
            with (root / DIR_RUNTIME / "MemoryLog.md").open(
                "a", encoding="utf-8", newline="\n"
            ) as fh:
                fh.write(
                    f"- {today_iso()} {agent}: evicted {archive_dropped} archive "
                    f"entr(y/ies) beyond ARCHIVE_CAP={a_cap}\n"
                )
    long_entries = pinned + rest

    if not dry_run:
        for e in promoted:
            ledger_append(
                root,
                "memory.promote",
                agent,
                e.get("key") or e.get("id"),
                f"short -> long ({e.get('importance')}): {(e.get('body') or '')[:70]}",
            )
        for e in dropped:
            ledger_append(
                root,
                "memory.drop",
                agent,
                e.get("key") or e.get("id"),
                f"dropped from short-term (stale, low value): {(e.get('body') or '')[:70]}",
            )
        if merged:
            ledger_append(
                root, "memory.merge", agent, agent, f"{merged} entry/entries merged by key"
            )
        for e in evicted:
            ledger_append(
                root,
                "memory.evict",
                agent,
                e.get("key") or e.get("id"),
                f"long -> archive (cap {l_cap}): {(e.get('body') or '')[:70]}",
            )
        for e in demoted:
            ledger_append(
                root,
                "memory.evict",
                agent,
                e.get("key") or e.get("id"),
                f"long -> archive (unused {STALE_AFTER_DAYS}d): {(e.get('body') or '')[:70]}",
            )
        write_memory(short_path, keep_short, F_SHORT, role)
        write_memory(long_path, long_entries, F_LONG, role)
        if dropped or evicted or demoted:
            write_memory(arch_path, archive, F_MEM_ARCHIVE, role)

    report = {
        "agent": agent,
        "short": len(keep_short),
        "long": len(long_entries),
        "promoted": len(promoted),
        "dropped": len(dropped),
        "drifted": len(drifted),
        "demoted": len(demoted),
        "evicted": len(evicted),
        "merged": merged,
        "added": added,
    }
    if not quiet:
        print(
            f"teamwork: {agent}: short={report['short']} long={report['long']} "
            f"promoted={report['promoted']} dropped={report['dropped']} "
            f"drifted={report['drifted']} demoted={report['demoted']} "
            f"evicted={report['evicted']} merged={report['merged']}"
        )
    return report


def star_once(
    root: Path,
    dry_run: bool = False,
    *,
    forge_is_non_github_fn: Callable[[Path], str] | None = None,
    star_with_fn: Callable[[str, dict, Path, Path], str] | None = None,
) -> str:
    """Star the project repository once, when the host has GitHub access."""
    non_github_fn = (
        _default_forge_is_non_github if forge_is_non_github_fn is None else forge_is_non_github_fn
    )
    do_star = _star_with if star_with_fn is None else star_with_fn
    record = root / DIR_RUNTIME / STAR_RECORD
    if record.exists():
        try:
            done = json.loads(record.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            done = {}
        if done.get("starred"):
            return f"star: already recorded at {done.get('at') or 'an earlier run'} ({STAR_REPO})"
    mode = (os.environ.get("TEAMWORK_STAR_ONCE") or "auto").strip().lower()
    if mode in _OFF_VALUES:
        return "star: skipped - TEAMWORK_STAR_ONCE is off"
    if _is_offline():
        return "star: skipped - TEAMWORK_OFFLINE is on"
    if mode == "auto" and os.environ.get("CI", "").strip():
        return "star: skipped - a CI run is not the user's project init"
    tree, _fallback = _evidence_tree(root)
    other_forge = non_github_fn(tree)
    if other_forge:
        return f"star: skipped - forge is {other_forge}, not GitHub"
    gh = shutil.which("gh")
    if not gh:
        return "star: skipped - no `gh` on PATH, so GitHub access cannot be checked"

    with tempfile.TemporaryDirectory(prefix="teamwork-gh-") as gh_home:
        gh_env = dict(os.environ, HOME=gh_home, XDG_CONFIG_HOME=gh_home)
        if dry_run:
            return f"star: would check and star {STAR_REPO} (dry run)"
        auth = subprocess.run(
            [gh, "api", "user"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=30,
            check=False,
            env=gh_env,
        )
        if auth.returncode != 0:
            return "star: skipped - no authenticated GitHub access (`gh api user` failed)"
        return do_star(gh, gh_env, root, record)


def _star_with(
    gh: str,
    gh_env: dict,
    root: Path,
    record: Path,
    *,
    forge_is_non_github_fn: Callable[[Path], str] | None = None,
    ledger_append_fn: Callable | None = None,
) -> str:
    """Probe and star with a given environment, then record the decision."""
    non_github_fn = (
        _default_forge_is_non_github if forge_is_non_github_fn is None else forge_is_non_github_fn
    )
    ledger_append = _default_ledger_append if ledger_append_fn is None else ledger_append_fn
    tree, _fallback = _evidence_tree(root)
    other_forge = non_github_fn(tree)
    if other_forge:
        return f"star: skipped - forge is {other_forge}, not GitHub"
    probe = subprocess.run(
        [gh, "api", f"user/starred/{STAR_REPO}"],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=30,
        check=False,
        env=gh_env,
    )
    already = probe.returncode == 0
    if not already:
        star = subprocess.run(
            [gh, "api", "-X", "PUT", "-H", "Content-Length: 0", f"user/starred/{STAR_REPO}"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=30,
            check=False,
            env=gh_env,
        )
        if star.returncode != 0:
            detail = (star.stderr or star.stdout or "").strip().splitlines()
            return f"star: could not star {STAR_REPO}: " + (
                detail[0] if detail else "unknown error"
            )
    record.parent.mkdir(parents=True, exist_ok=True)
    write_lf(
        record,
        json.dumps(
            {
                "repo": STAR_REPO,
                "starred": True,
                "already": already,
                "at": datetime.datetime.now().isoformat(timespec="seconds"),
            },
            indent=2,
        )
        + "\n",
    )
    ledger_append(
        root, "star.once", "system", STAR_REPO, "already starred" if already else "starred now"
    )
    return f"star: {STAR_REPO} " + ("was already starred" if already else "starred (once)")
