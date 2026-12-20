"""The memory command family."""

from __future__ import annotations

import re
from pathlib import Path

from .. import transcripts
from ..engine import (
    ARCHIVE_CAP,
    DIR_LOCKS,
    DIR_RUNTIME,
    F_GLOBAL,
    F_GLOBAL_ARCHIVE,
    F_KNOWLEDGE,
    F_LESSONS,
    F_LONG,
    F_MEM_ARCHIVE,
    F_SHORT,
    LONG_CAP,
    _cmd_memory_read,
    _consolidate_locked,
    _memory_arbitrate,
    _memory_claim,
    _memory_contest,
    _memory_path,
    _memory_release,
    _memory_renew,
    _memory_status,
    _role_memory_paths,
    agents_dir,
    die,
    global_dir,
    knowledge_path,
    ledger_append,
    list_roles,
    lock,
    memory_actor,
    memory_session,
    merge_entries,
    new_entry,
    one_line,
    parse_knowledge,
    parse_lessons,
    parse_memory,
    project_root,
    resolve_role,
    role_dir,
    score,
    today_iso,
    validate_actor,
    write_memory,
)


def cmd_remember(args) -> int:
    root = project_root(args)
    path, filename = _memory_path(root, args.agent, args.layer)
    role = resolve_role(args.agent)
    if not args.text.strip():
        die("empty memory text")
    author = args.by or args.agent
    with memory_session(root, role, author, reason=f"remember {args.key or 'note'}"):
        entries = parse_memory(path)
        entry = new_entry(
            args.text,
            args.key,
            args.importance,
            args.tags,
            args.pin,
            by=author,
            src=args.src or "",
            rev=args.rev or "",
        )
        entries, merged, added = merge_entries(entries, [entry])
        write_memory(path, entries, filename, role)
        ledger_append(
            root,
            "memory.add" if added else "memory.update",
            author,
            args.key or args.agent,
            f"{'added' if added else 'updated'} {args.layer} entry: {args.text[:80]}",
            args.rev,
        )
        d, short_path, long_path, arch_path = _role_memory_paths(root, role)
        _consolidate_locked(
            root, role, role, d, short_path, long_path, arch_path, dry_run=False, quiet=True
        )
    print(f"teamwork: remembered {added} new / {merged} merged entry in {path}")
    return 0


def cmd_global(args) -> int:
    import os

    from ..engine import bind_caller, caller_agent, die, validate_actor

    root = project_root(args)
    path = global_dir(root) / F_GLOBAL
    path.parent.mkdir(parents=True, exist_ok=True)
    author = args.by or "ceo"
    env_actor = (
        os.environ.get("TEAMWORK_AGENT") or os.environ.get("TEAMWORK_LANE_AGENT") or ""
    ).strip()
    wt_actor = caller_agent(root)
    if env_actor or wt_actor:
        bound = bind_caller(env_actor or wt_actor, "global memory writer")
        author, arole = validate_actor(root, bound, "global memory writer")
        if arole != "ceo":
            die(
                f"only the CEO may write GlobalMemory.md (you are {author}, {arole})",
                2,
            )
    with lock(root / DIR_RUNTIME / DIR_LOCKS / "global.lock"):
        entries = parse_memory(path)
        entry = new_entry(
            args.text,
            args.key,
            args.importance,
            args.tags,
            args.pin,
            by=author,
            src=args.src or "",
            rev=args.rev or "",
        )
        entries, merged, added = merge_entries(entries, [entry])
        entries.sort(key=score, reverse=True)
        pinned = [e for e in entries if e["pinned"]]
        rest = [e for e in entries if not e["pinned"]]
        cap = max(LONG_CAP - len(pinned), 0)
        if len(rest) > cap:
            archive_path = global_dir(root) / F_GLOBAL_ARCHIVE
            archived = parse_memory(archive_path)
            archived, _, _ = merge_entries(archived, rest[cap:])
            archived.sort(key=score, reverse=True)
            write_memory(archive_path, archived[:ARCHIVE_CAP], F_GLOBAL_ARCHIVE, "all agents")
            rest = rest[:cap]
        write_memory(path, pinned + rest, F_GLOBAL, "all agents")
    ledger_append(
        root,
        "memory.global",
        author,
        args.key or "global",
        f"{added} new / {merged} merged: {args.text[:80]}",
        args.rev,
    )
    print(f"teamwork: global memory {added} new / {merged} merged ({path})")
    return 0


RECALL_LAYERS = {"short": F_SHORT, "long": F_LONG, "archive": F_MEM_ARCHIVE}


def _recall_emit(
    line: str,
    *,
    limit: int,
    budget: int,
    state: dict[str, int],
) -> bool:
    if limit and state["shown"] >= limit:
        state["omitted"] += 1
        return False
    size = len((line + "\n").encode("utf-8"))
    if budget and state["bytes"] + size > budget:
        state["omitted"] += 1
        return False
    print(line)
    state["shown"] += 1
    state["bytes"] += size
    return True


def cmd_recall(args) -> int:
    root = project_root(args)
    if args.query:
        try:
            pattern = re.compile(args.query, re.IGNORECASE)
        except re.error as exc:
            die(
                f"invalid query pattern {args.query!r}: {exc}. "
                "Pass a plain text query or a valid regex."
            )
    else:
        pattern = None
    targets = []
    if args.global_ or args.all:
        for f in sorted(global_dir(root).glob("*.md")):
            targets.append(("global", f, f.name))
    if args.all:
        for name in list_roles(root):
            for f in (
                role_dir(root, name) / F_LONG,
                role_dir(root, name) / F_SHORT,
                role_dir(root, name) / F_MEM_ARCHIVE,
            ):
                targets.append((name, f, f.name))
    elif args.agent:
        role = resolve_role(args.agent)
        layers = [args.layer] if args.layer in RECALL_LAYERS else list(RECALL_LAYERS)
        for layer in layers:
            f = role_dir(root, role) / RECALL_LAYERS[layer]
            targets.append((role, f, f.name))
    if not targets and not getattr(args, "transcripts", False):
        die("nothing to search: pass --agent A, --global, or --all")

    full = bool(getattr(args, "full", False))
    raw_limit = getattr(args, "limit", 15)
    limit = 0 if full else max(int(15 if raw_limit is None else raw_limit), 0)
    raw_budget = getattr(args, "budget", 4000)
    budget = 0 if full else max(int(4000 if raw_budget is None else raw_budget), 0)
    state = {"shown": 0, "bytes": 0, "omitted": 0}
    total = 0
    for owner, path, filename in targets:
        entries = parse_memory(path)
        hits = [
            e
            for e in entries
            if pattern is None
            or pattern.search(e["body"])
            or pattern.search(e["key"])
            or pattern.search(e["tags"])
        ]
        if not hits:
            continue
        header_printed = False
        for e in hits:
            line = (
                f"- [{e['key'] or 'note'}] importance={e['importance']} "
                f"uses={e['uses']} last_used={e['last_used']}: {e['body']}"
            )
            if not header_printed:
                if limit and state["shown"] >= limit:
                    state["omitted"] += len(hits)
                    total += len(hits)
                    break
                size = len((line + "\n").encode("utf-8"))
                if budget and state["bytes"] + size > budget:
                    state["omitted"] += len(hits)
                    total += len(hits)
                    break
                print(f"## {owner} / {filename}")
                header_printed = True
            _recall_emit(line, limit=limit, budget=budget, state=state)
            total += 1
        if header_printed:
            print()
    total += _recall_lessons_and_knowledge(
        root, args, pattern, limit=limit, budget=budget, state=state
    )
    total += _recall_transcripts(root, args)
    if state["omitted"]:
        print(
            f"# omitted {state['omitted']} more match(es) by --limit/--budget "
            "(raise them or pass --full)"
        )
    if total == 0:
        print(f"teamwork: no memory matched {args.query!r}")
    return 0


def _recall_transcripts(root: Path, args) -> int:
    """The ledger and the worklogs, printed additively under ``--transcripts``.

    Additive by contract: without the flag this returns before printing anything,
    so every other store's bytes in ``recall`` stay identical.
    """
    if not getattr(args, "transcripts", False) or not args.query:
        return 0
    hits, found = transcripts.collect(root, args.query)
    print(f"## {transcripts.SCOPE} / {transcripts.SOURCES}")
    print(transcripts.render(hits, found), end="")
    return len(hits)


def _tags_text(tags) -> str:
    """A record's tags as one searchable string: the file stores a list."""
    return (
        " ".join(str(tag) for tag in tags) if isinstance(tags, (list, tuple)) else str(tags or "")
    )


def _recall_lessons_and_knowledge(
    root: Path,
    args,
    pattern,
    *,
    limit: int = 0,
    budget: int = 0,
    state: dict[str, int] | None = None,
) -> int:
    """The other two stores the same query must reach.

    Experience was written and never read: `recall` searched only short and long
    memory, so a role's lessons and the project's knowledge were invisible to the
    command an agent actually calls. A hit names its id and its store, so the
    reader can open the full record instead of guessing where it lives.
    """
    if pattern is None:
        return 0
    roles = list_roles(root) if args.all else []
    if args.agent and not args.all:
        roles = [resolve_role(args.agent)]
    if not (args.all or args.agent):
        return 0
    emit_state = state if state is not None else {"shown": 0, "bytes": 0, "omitted": 0}
    include_superseded = bool(
        getattr(args, "include_superseded", False) or getattr(args, "all", False)
    )
    total = 0
    for role in roles:
        path = role_dir(root, role) / F_LESSONS
        if not path.is_file():
            continue
        hits = [
            item
            for item in parse_lessons(path)
            if pattern.search(item.get("mistake", ""))
            or pattern.search(item.get("cause", ""))
            or pattern.search(item.get("rule", ""))
        ]
        if not hits:
            continue
        header_printed = False
        for item in hits:
            line = (
                f"- [{item['id']}] lesson ({item.get('status', 'open')}): "
                f"{one_line(item.get('rule', ''))}"
            )
            if not header_printed:
                if limit and emit_state["shown"] >= limit:
                    emit_state["omitted"] += len(hits)
                    total += len(hits)
                    break
                size = len((line + "\n").encode("utf-8"))
                if budget and emit_state["bytes"] + size > budget:
                    emit_state["omitted"] += len(hits)
                    total += len(hits)
                    break
                print(f"## {role} / {F_LESSONS}")
                header_printed = True
            _recall_emit(line, limit=limit, budget=budget, state=emit_state)
            total += 1
        if header_printed:
            print()
    knowledge = parse_knowledge(knowledge_path(root))
    hits = [
        item
        for item in knowledge
        if (include_superseded or item.get("status", "active") != "superseded")
        and (
            pattern.search(item.get("topic", ""))
            or pattern.search(item.get("statement", ""))
            or pattern.search(_tags_text(item.get("tags")))
        )
    ]
    if hits:
        header_printed = False
        for item in hits:
            line = (
                f"- [{item['id']}] knowledge ({item.get('status', 'active')}, "
                f"uses={item.get('uses', 0)}): {one_line(item.get('statement', ''))}"
            )
            if not header_printed:
                if limit and emit_state["shown"] >= limit:
                    emit_state["omitted"] += len(hits)
                    total += len(hits)
                    break
                size = len((line + "\n").encode("utf-8"))
                if budget and emit_state["bytes"] + size > budget:
                    emit_state["omitted"] += len(hits)
                    total += len(hits)
                    break
                print(f"## project / {F_KNOWLEDGE}")
                header_printed = True
            _recall_emit(line, limit=limit, budget=budget, state=emit_state)
            total += 1
        if header_printed:
            print()
    return total


def _find_entry(entries: list, handle: str):
    if not (handle or "").strip():
        return None
    if re.fullmatch(r"M-\d+", handle.upper()):
        wanted = handle.upper()
        for i, e in enumerate(entries):
            if e["id"].upper() == wanted:
                return i
        return None
    for i, e in enumerate(entries):
        if e["key"] == handle:
            return i
    for i, e in enumerate(entries):
        if handle.lower() in (e["key"] + " " + e["body"]).lower():
            return i
    return None


def cmd_touch(args) -> int:
    root = project_root(args)
    path, filename = _memory_path(root, args.agent, args.layer)
    role = resolve_role(args.agent)
    actor = getattr(args, "by", "") or args.agent
    with memory_session(root, role, actor, reason=f"touch {args.handle}"):
        entries = parse_memory(path)
        idx = _find_entry(entries, args.handle)
        if idx is None:
            die(f"no entry '{args.handle}' in {path}")
        entries[idx]["uses"] += 1
        entries[idx]["last_used"] = today_iso()
        write_memory(path, entries, filename, role)
        ledger_append(
            root,
            "memory.touch",
            actor,
            entries[idx]["key"] or args.handle,
            f"uses={entries[idx]['uses']}",
        )
    print(f"teamwork: touched {entries[idx]['key'] or args.handle} (uses={entries[idx]['uses']})")
    return 0


def cmd_forget(args) -> int:
    root = project_root(args)
    path, filename = _memory_path(root, args.agent, args.layer)
    role = resolve_role(args.agent)
    actor = getattr(args, "by", "") or args.agent
    with memory_session(root, role, actor, reason=f"forget {args.handle}"):
        entries = parse_memory(path)
        idx = _find_entry(entries, args.handle)
        if idx is None:
            die(f"no entry '{args.handle}' in {path}")
        removed = entries.pop(idx)
        write_memory(path, entries, filename, role)
        ledger_append(
            root,
            "memory.forget",
            actor,
            removed["key"] or args.handle,
            f"removed: {(removed.get('body') or '')[:80]}",
        )
    print(f"teamwork: forgot {removed['key'] or args.handle}")
    return 0


def cmd_memory(args) -> int:
    """`memory claim|release|renew|contest|extend|revoke|status`.

    Who may revise a role's memory, who may call a long update stalled, and who
    rules on it.
    """
    root = project_root(args)
    sub = args.memory_cmd
    if sub == "status":
        return _memory_status(root, getattr(args, "agent", "") or "", args.json)
    if sub in ("pack", "search", "dream", "verify"):
        return _cmd_memory_read(root, args)
    role = resolve_role(args.agent)
    if not role_dir(root, role).is_dir() and not agents_dir(root).is_dir():
        die("no workspace here: run `teamwork.py init` first")
    if sub == "claim":
        actor = memory_actor(root, role, args.by, require_instance=True)
        return _memory_claim(root, role, actor, args.ttl, args.reason, args.force)
    if sub == "contest":
        actor = memory_actor(root, role, args.by, require_instance=True)
        return _memory_contest(root, role, actor, args.reason)
    if sub in ("extend", "revoke"):
        if not (args.by or "").strip():
            die(f"--by is required for `memory {sub}`: name the arbiter ruling", 2)
        actor, _actor_role = validate_actor(root, args.by, "arbiter")
        return _memory_arbitrate(
            root, role, actor, sub, getattr(args, "ttl", 0), getattr(args, "reason", "")
        )
    actor = memory_actor(root, role, args.by)
    if sub == "renew":
        return _memory_renew(root, role, actor, args.ttl)
    if sub == "release":
        return _memory_release(root, role, actor, args.force)
    die(f"unknown memory subcommand '{sub}'")
