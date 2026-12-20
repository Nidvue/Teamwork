"""The task command family: queue add, list, archive, next, set, check, reclaim, rm.

The bodies are byte-identical to the ones this module was extracted from; every
helper they call still lives in ``teamwork.engine`` and is imported from there.
"""

from __future__ import annotations

import datetime
import os
import re
from pathlib import Path

from ..engine import (
    DIR_LOCKS,
    DIR_RUNTIME,
    F_TASK_ARCHIVE,
    F_TASKS,
    FEATURE_OPEN_STATES,
    MANDATES,
    PRIORITY_ORDER,
    STATUSES,
    _closed_paths_for_task,
    _ledger_key,
    _print_mode_refusals,
    _task_has_execution_evidence,
    area_plan_note,
    bind_caller,
    branch_merged,
    check_area,
    check_claimant,
    die,
    executable,
    feature_executable_by,
    find_feature,
    find_slot_provider,
    find_task,
    instances_of,
    is_git_repo,
    ledger_append,
    list_roles,
    load_pulse_mode,
    load_task_queues,
    local_dep_map,
    lock,
    new_task,
    next_id,
    one_line,
    parse_tasks,
    pascal,
    project_of,
    project_root,
    read_feature_records,
    reap_slots,
    require_reason,
    require_runnable_task_graph,
    resolve_role,
    role_dir,
    task_file,
    task_graph_problems,
    task_is_inferred,
    today_iso,
    validate_actor,
    visible_feature_records,
    write_tasks,
)


def cmd_task_add(args) -> int:
    root = project_root(args)
    role = resolve_role(args.agent)
    path = task_file(root, role)
    caller = (
        os.environ.get("TEAMWORK_AGENT") or os.environ.get("TEAMWORK_LANE_AGENT") or ""
    ).strip()
    if caller:
        actor, arole = validate_actor(root, caller, "task author")
        bind_caller(actor, "task author")
        if arole != role and arole != "ceo":
            die(
                f"{actor} cannot add work to the {role} queue; add it to your own queue "
                "or ask the CEO to assign it.",
                2,
            )
    else:
        actor = args.agent
    mandate = (getattr(args, "mandate", "") or "explicit").strip().lower()
    basis = one_line(getattr(args, "basis", "") or "")
    key = one_line(getattr(args, "key", "") or "")
    if mandate not in MANDATES:
        die(f"--mandate '{mandate}' is not one of {', '.join(MANDATES)}", 2)
    if mandate == "inferred" and not basis:
        die(
            "an inferred mandate needs --basis '<why this work may be done>': the "
            "team derived the work itself, so the record must say what authorised it",
            2,
        )
    duplicate = None
    with lock(root / DIR_RUNTIME / DIR_LOCKS / f"role-{role}.lock"):
        tasks = parse_tasks(path)
        if key:
            duplicate = next((t for t in tasks if t.get("intake_key") == key), None)
        if duplicate is None:
            t = new_task(
                args.title,
                args.priority,
                args.shared,
                args.deps,
                args.tags,
                args.status,
                args.body or "",
                args.evidence,
                "na" if args.no_review else "required",
                getattr(args, "review_profile", ""),
                mandate,
                basis,
                key,
                getattr(args, "feature", "") or "",
                getattr(args, "files", "") or "",
            )
            if args.claimed_by:
                t["claimed_by"] = check_claimant(root, args.claimed_by, "claim", role)
            if getattr(args, "bug", False):
                t["kind"] = "bug"
            if (getattr(args, "feature", "") or "").strip():
                fid = args.feature.strip().upper()
                records, _rev = read_feature_records(root)
                at = find_feature(records, fid)
                if at is None:
                    die(f"unknown feature {fid}", 2)
                if records[at]["state"] not in FEATURE_OPEN_STATES:
                    die(
                        f"{fid} is [{records[at]['state']}]: a task needs a ready or active "
                        "feature (ready is the Architect's freeze)",
                        2,
                    )
                t["feature"] = fid
            wanted = t["title"].strip().lower()
            for existing in tasks:
                if existing["title"].strip().lower() == wanted:
                    print(
                        f"teamwork: {role} queue already has {existing['id']}: "
                        f"{existing['title']} - not duplicated"
                    )
                    return 0
            tasks.append(t)
            t["id"] = next_id(tasks, "T-")
            require_runnable_task_graph(root, role, tasks)
            write_tasks(path, tasks, role)
    if duplicate is not None:
        ledger_append(
            root,
            "task.duplicate",
            actor,
            duplicate["id"],
            f"intake key {key} repeated: {duplicate['title']}",
            "",
            role,
        )
        print(
            f"teamwork: {role} queue already has {duplicate['id']}: "
            f"{duplicate['title']} - intake key {key} repeated, nothing created"
        )
        return 0
    ledger_append(
        root,
        "task.add",
        actor,
        t["id"],
        f"[{t['priority']}] {t['title']}" + (f" ({mandate})" if mandate == "inferred" else ""),
        "",
        role,
    )
    print(
        f"teamwork: {role} queue + {t['id']} [{t['priority']}] {t['title']}"
        + (" [inferred]" if t["mandate"] == "inferred" else "")
        + (f" [for {t['claimed_by']}]" if t["claimed_by"] else "")
    )
    return 0


def _print_task(t: dict, prefix: str = "-") -> None:
    dep = f" deps={t['deps']}" if t["deps"] else ""
    shared = f" shared={t['shared']}" if t["shared"] else ""
    area = f" area={t['area']}" if t.get("area") else ""
    badge = " [inferred]" if t.get("mandate") == "inferred" else ""
    print(
        f"{prefix} {t['id']}{badge} [{t['priority']}/{t['status']}] {t['title']}{dep}{shared}{area}"
    )
    if t.get("evidence"):
        print(f"    evidence: {t['evidence']}")
    if t.get("repro"):
        print(f"    repro: {t['repro']}")
    if t["body"]:
        for line in t["body"].splitlines():
            print(f"    {line}")


def cmd_task_list(args) -> int:
    root = project_root(args)
    if not args.all and not args.agent:
        die("pass an agent name or --all")
    full = bool(getattr(args, "full", False))
    targets = list_roles(root) if args.all else [resolve_role(args.agent)]
    for name in targets:
        all_role_tasks = parse_tasks(task_file(root, name))
        tasks = (
            [t for t in all_role_tasks if t["status"] == args.status]
            if args.status
            else list(all_role_tasks)
        )
        if not tasks:
            continue
        lookup = local_dep_map(all_role_tasks)
        cache: dict = {}
        tasks = sorted(
            tasks, key=lambda t: (PRIORITY_ORDER.get(t["priority"], 9), t["created"], t["id"])
        )
        inst = instances_of(root, name)
        print(f"## {name} (shared queue; instances: {', '.join(inst) or '-'})")
        for t in tasks:
            ready = "READY" if executable(t, lookup, cache, root) else t["status"]
            if full:
                _print_task(t, "-")
            else:
                clipped = dict(t)
                for field in ("evidence", "body", "self_note", "review_evidence", "findings"):
                    val = str(clipped.get(field) or "")
                    if len(val) > 160:
                        clipped[field] = val[:157] + "..."
                _print_task(clipped, "-")
            print(f"    -> {ready}")
        print()
    return 0


ARCHIVED_TASK_FIELDS = (
    "self_note",
    "review_evidence",
    "findings",
    "body",
    "evidence",
    "repro",
    "mandate_basis",
    "review_artifacts",
    "self_artifacts",
)
TASK_ARCHIVE_DIR = "TaskArchive"
TASK_ARCHIVE_MAX_BYTES = 512 * 1024
TASK_ARCHIVE_MAX_ENTRIES = 200
TASK_ARCHIVE_SEGMENT_RE = re.compile(r"^\d{4}-\d{2}-\d+\.md$")
TASK_ARCHIVE_INDEX_HEAD = "| id | month | segment |"


def _archived_section(t: dict) -> str:
    """One archive section, carrying the fields the queue no longer stores."""
    lines = [f"## {t['id']} · {one_line(t.get('title')) or 'task'}", ""]
    lines.append(f"- status: {t['status']}")
    for field in ARCHIVED_TASK_FIELDS:
        value = (t.get(field) or "").strip()
        if value:
            lines.append(f"- {field}: {value}")
    return "\n".join(lines)


def _task_archive_month(t: dict) -> str:
    for field in ("created", "updated"):
        value = (t.get(field) or "").strip()
        if re.match(r"^\d{4}-\d{2}", value):
            return value[:7]
    return datetime.date.today().strftime("%Y-%m")


def _task_archive_header(role: str) -> str:
    return (
        f"# Task archive - {role}\n\nOwner: {role}. Closed evidence moved out of"
        f" `{F_TASKS}` so the queue stays a starting point, not a history.\n\n"
        f"Related: [{F_TASKS}]({F_TASKS})\n"
    )


def _task_archive_index_rows(text: str) -> dict[tuple[str, str, str], str]:
    rows: dict[tuple[str, str, str], str] = {}
    for line in text.splitlines():
        m = re.match(r"^\|\s*(T-\d+)\s*\|\s*(\d{4}-\d{2})\s*\|\s*(.*?)\s*\|\s*$", line)
        if not m:
            continue
        segment = m.group(3)
        linked = re.search(r"\((TaskArchive/[^)]+)\)", segment)
        if linked:
            segment = linked.group(1)
        elif not segment.startswith(TASK_ARCHIVE_DIR + "/"):
            segment = TASK_ARCHIVE_DIR + "/" + segment
        rows[(m.group(1), m.group(2), segment)] = ""
    return rows


def _write_task_archive_index(path: Path, role: str, rows: dict) -> None:
    base = path.read_text(encoding="utf-8") if path.is_file() else _task_archive_header(role)
    if TASK_ARCHIVE_INDEX_HEAD in base:
        head = base.split(TASK_ARCHIVE_INDEX_HEAD, 1)[0] + TASK_ARCHIVE_INDEX_HEAD
    else:
        head = base.rstrip() + "\n\n## Index\n\n" + TASK_ARCHIVE_INDEX_HEAD
    from ..records import write_record

    lines = [head.rstrip(), "|---|---|---|"]
    for task_id, month, segment in sorted(rows):
        name = segment.rsplit("/", 1)[-1]
        lines.append(f"| {task_id} | {month} | [{name}]({segment}) |")
    write_record(path, "\n".join(lines) + "\n")


def _task_archive_target(folder: Path, month: str, section: str) -> tuple[str, str]:
    from ..records_shard import shard_sort_key

    names = sorted(
        (p.name for p in folder.glob(f"{month}-*.md") if TASK_ARCHIVE_SEGMENT_RE.fullmatch(p.name)),
        key=shard_sort_key,
    )
    number = shard_sort_key(names[-1])[2] if names else 0
    if not number:
        return f"{month}-1.md", ""
    name = f"{month}-{number}.md"
    text = (folder / name).read_text(encoding="utf-8")
    size = len(text.encode("utf-8")) + len(section.encode("utf-8")) + 2
    entries = sum(1 for line in text.splitlines() if line.startswith("## ")) + 1
    if size > TASK_ARCHIVE_MAX_BYTES or entries > TASK_ARCHIVE_MAX_ENTRIES:
        return f"{month}-{number + 1}.md", ""
    return name, text


def _archived_evidence(root: Path, role: str, t: dict) -> bool:
    """True when a task's evidence lives in one of the role's archive shards.

    A section that carries only the status is not evidence: archiving must never
    turn a fabricated completion into a clean record. The legacy index pointer is
    still resolved so evidence written before sharding stays auditable.
    """
    pointer = (t.get("archived") or "").strip()
    rel, sep, _ = pointer.partition("#")
    if not sep:
        return False
    base = role_dir(root, role)
    if rel == F_TASK_ARCHIVE:
        path = base / F_TASK_ARCHIVE
    elif rel.startswith(TASK_ARCHIVE_DIR + "/"):
        name = rel[len(TASK_ARCHIVE_DIR) + 1 :]
        if "/" in name or not TASK_ARCHIVE_SEGMENT_RE.fullmatch(name):
            return False
        path = base / TASK_ARCHIVE_DIR / name
    else:
        return False
    if not path.is_file():
        return False
    text = path.read_text(encoding="utf-8")
    header = f"## {t['id']} "
    if header not in text:
        return False
    section = text.split(header, 1)[1].split("\n## ", 1)[0]
    for field in ARCHIVED_TASK_FIELDS:
        marker = f"- {field}: "
        if marker in section and section.split(marker, 1)[1].split("\n", 1)[0].strip():
            return True
    return False


def _archived_repro(root: Path, role: str, t: dict) -> bool:
    """True when a bug task's fail-to-pass repro lives in its archive shard."""
    pointer = (t.get("archived") or "").strip()
    rel, sep, _ = pointer.partition("#")
    if not sep:
        return False
    base = role_dir(root, role)
    if rel == F_TASK_ARCHIVE:
        path = base / F_TASK_ARCHIVE
    elif rel.startswith(TASK_ARCHIVE_DIR + "/"):
        name = rel[len(TASK_ARCHIVE_DIR) + 1 :]
        if "/" in name or not TASK_ARCHIVE_SEGMENT_RE.fullmatch(name):
            return False
        path = base / TASK_ARCHIVE_DIR / name
    else:
        return False
    if not path.is_file():
        return False
    text = path.read_text(encoding="utf-8")
    header = f"## {t['id']} "
    if header not in text:
        return False
    section = text.split(header, 1)[1].split("\n## ", 1)[0]
    marker = "- repro: "
    return marker in section and bool(section.split(marker, 1)[1].split("\n", 1)[0].strip())


def _replace_archived_section(base: Path, pointer: str, section: str) -> bool:
    """Replace an existing archived entry in place, so a re-archive cannot duplicate it."""
    rel, sep, _ = pointer.partition("#")
    if not sep or not rel.startswith(TASK_ARCHIVE_DIR + "/"):
        return False
    name = rel[len(TASK_ARCHIVE_DIR) + 1 :]
    if "/" in name or not TASK_ARCHIVE_SEGMENT_RE.fullmatch(name):
        return False
    path = base / TASK_ARCHIVE_DIR / name
    if not path.is_file():
        return False
    text = path.read_text(encoding="utf-8")
    header = section.splitlines()[0]
    if header not in text:
        return False
    before, rest = text.split(header, 1)
    if rest.startswith(" "):
        rest = rest.lstrip(" ")
    from ..records import write_record

    _, _, after = rest.partition("\n## ")
    replaced = before + section.rstrip("\n") + ("\n\n## " + after if after else "\n")
    write_record(path, replaced)
    return True


def cmd_task_archive(args) -> int:
    """Move a closed task's long evidence out of the queue, keeping its id."""
    from ..records import write_record

    root = project_root(args)
    role = resolve_role(args.agent)
    path = task_file(root, role)
    folder = role_dir(root, role) / TASK_ARCHIVE_DIR
    index = role_dir(root, role) / F_TASK_ARCHIVE
    with lock(root / DIR_RUNTIME / DIR_LOCKS / f"role-{role}.lock"):
        tasks = parse_tasks(path)
        rearchive = bool(getattr(args, "rearchive", False))
        if rearchive:
            closed = [
                t
                for t in tasks
                if t["status"] in ("done", "dropped")
                and t.get("archived")
                and any((t.get(field) or "").strip() for field in ARCHIVED_TASK_FIELDS)
            ]
        else:
            closed = [
                t for t in tasks if t["status"] in ("done", "dropped") and not t.get("archived")
            ]
        kept = [t for t in closed if t["status"] == "done" and not _task_has_execution_evidence(t)]
        closed = [t for t in closed if t not in kept]
        for t in kept:
            print(
                f"# kept {role} {t['id']} in the queue: done without execution evidence,"
                " which the audit must keep reporting"
            )
        if not closed:
            print(f"# nothing to archive in {role}")
            return 1 if kept else 0
        rows = (
            _task_archive_index_rows(index.read_text(encoding="utf-8")) if index.is_file() else {}
        )
        written: list[str] = []
        for t in closed:
            month = _task_archive_month(t)
            section = _archived_section(t)
            replaced = rearchive and _replace_archived_section(
                role_dir(root, role), str(t.get("archived") or ""), section
            )
            if not replaced:
                segment, text = _task_archive_target(folder, month, section)
                write_record(
                    folder / segment,
                    section + "\n" if not text else text.rstrip() + "\n\n" + section + "\n",
                )
                rows[(t["id"], month, f"{TASK_ARCHIVE_DIR}/{segment}")] = ""
                t["archived"] = f"{TASK_ARCHIVE_DIR}/{segment}#{t['id'].lower()}"
            written.append(str(t.get("archived") or "").partition("#")[0])
        _write_task_archive_index(index, role, rows)
        for t in closed:
            for field in ARCHIVED_TASK_FIELDS:
                t[field] = ""
        write_tasks(path, tasks, role)
    summary = ", ".join(sorted(set(written)))
    ledger_append(
        root,
        "task.archive",
        args.agent,
        role,
        f"{len(closed)} task(s) -> {summary}",
        "",
        role,
    )
    print(f"# archived {len(closed)} closed task(s) from {role} into {summary}")
    return 0


def cmd_task_next(args) -> int:
    """Highest-priority executable task in the ROLE queue; claims it by default."""
    root = project_root(args)
    role = resolve_role(args.agent)
    path = task_file(root, role)
    if not args.peek:
        from .. import claimbase

        claimbase.require_green_base(root)
    with lock(root / DIR_RUNTIME / DIR_LOCKS / f"role-{role}.lock"):
        tasks = parse_tasks(path)
        lookup = local_dep_map(tasks)
        cache: dict = {}
        ready = [t for t in tasks if executable(t, lookup, cache, root, args.agent)]
        mode, mode_source = load_pulse_mode(root)
        refused = [t for t in ready if task_is_inferred(t)] if mode != "auto" else []
        if refused:
            ready = [t for t in ready if not task_is_inferred(t)]
        if not ready:
            blocked = [
                t
                for t in tasks
                if t["status"] in ("todo", "doing", "paused", "selfcheck") and t not in refused
            ]
            print(
                f"teamwork: {args.agent} ({role}) has no unclaimed executable task"
                f" ({len(blocked)} other open: blocked, claimed or in progress"
                + (f", {len(refused)} refused: the accept mode is not auto" if refused else "")
                + ")"
            )
            _print_mode_refusals(refused, mode, mode_source)
            for t in sorted(blocked, key=lambda t: PRIORITY_ORDER.get(t["priority"], 9)):
                deps = t.get("deps") or "-"
                owner = t.get("claimed_by") or "-"
                print(
                    f"- {t['id']} [{t['priority']}] {t['status']} "
                    f"owner={owner} deps={deps} {one_line(t.get('title', ''))[:80]}"
                )
            return 3
        ready.sort(key=lambda t: (PRIORITY_ORDER.get(t["priority"], 9), t["created"], t["id"]))
        records = (
            visible_feature_records(root)
            if any((t.get("feature") or "").strip() for t in ready)
            else []
        )
        mine = [t for t in ready if feature_executable_by(root, args.agent, t, records)]
        if not mine:
            print(f"teamwork: {args.agent} ({role}) has no executable task of its own team")
            print(f"  ({len(ready)} ready in the queue, {len(ready)} held by another team)")
            for held in ready:
                at = find_feature(records, held.get("feature") or "")
                owner = records[at]["owner"] if at is not None else "-"
                print(
                    f"  - {held['id']} [{held['priority']}] feature={held.get('feature')} "
                    f"owner={owner}"
                )
            return 3
        ready = mine
        want = max(1, int(getattr(args, "capacity", 1) or 1))
        take = ready[:want] if want > 1 else ready[:1]
        best = take[0]
        if not args.peek:
            claimant = check_claimant(root, args.agent, "claim", role)
            for item in take:
                item["status"] = "doing"
                item["claimed_by"] = claimant
                item["updated"] = today_iso()
            write_tasks(path, tasks, role)
    _print_mode_refusals(refused, mode, mode_source)
    if not args.peek:
        for item in take:
            ledger_append(
                root,
                "task.claim",
                args.agent,
                item["id"],
                f"claimed {role} task: {item['title']}",
                "",
                role,
            )
    suffix = "" if args.peek else f"  (claimed by {args.agent})"
    extra = "" if args.peek or len(take) == 1 else f"  (+{len(take) - 1} more claimed)"
    print(
        f"NEXT for {args.agent} ({role} shared queue): {best['id']} "
        f"[{best['priority']}] {best['title']}{suffix}{extra}"
    )
    verb = "ALSO CLAIMED" if not args.peek else "ALSO READY"
    for item in take[1:]:
        print(f"  {verb}: {item['id']} [{item['priority']}] {item['title']}")
    if best.get("evidence"):
        print(f"    previous evidence: {best['evidence']}")
    for line in best["body"].splitlines():
        print(f"    {line}")
    return 0


def _task_drop_blockers(root: Path, task: dict) -> list[str]:
    """Why dropping ``task`` would abandon live work (T-0047).

    A bulk sweep must not be able to erase accepted, in-flight work with a canned
    reason. The three live signals are the same ones `reclaim` and `instance retire`
    already honour: a claim, an open branch, and the review gate. A drop that names
    none of them is a normal decision and needs no reason.
    """
    blockers: list[str] = []
    claimed = (task.get("claimed_by") or "").strip()
    if claimed:
        blockers.append(f"claimed_by {claimed}")
    branch = (task.get("branch") or "").strip()
    if branch:
        project = project_of(root)
        if is_git_repo(project) and not branch_merged(project, branch):
            blockers.append(f"open branch {branch}")
    if task.get("review", "required") != "na" and (
        task.get("self_check") == "passed" or task.get("status") == "review"
    ):
        blockers.append("in the review gate")
    return blockers


def cmd_task_set(args) -> int:
    root = project_root(args)
    role = resolve_role(args.agent)
    if not (args.handle or "").strip():
        die("a task handle must not be blank", 2)
    claimed = (
        os.environ.get("TEAMWORK_AGENT") or os.environ.get("TEAMWORK_LANE_AGENT") or args.by or ""
    ).strip()
    if claimed:
        actor, arole = validate_actor(root, claimed, "task set actor")
        bind_caller(actor, "task set actor")
        if arole not in (role, "ceo", "reviewer") and not args.force:
            die(
                f"{actor} ({arole}) cannot change the {role} queue; only the owning role, "
                "a Reviewer for a verdict, or the CEO may. Use --force <reason> only for "
                "a deliberate handover.",
                2,
            )
    else:
        actor, arole = args.agent, role
    if (
        getattr(args, "review_status", "") == "passed"
        and arole not in ("reviewer", "ceo")
        and not args.force
    ):
        die(
            "only a Reviewer or the CEO records a passing verdict; use the review command "
            "so the evidence and the independent check are recorded.",
            2,
        )
    path = task_file(root, role)
    needs_claim_check = False
    with lock(root / DIR_RUNTIME / DIR_LOCKS / f"role-{role}.lock"):
        tasks = parse_tasks(path)
        idx = find_task(tasks, args.handle)
        if idx is None:
            die(f"no task '{args.handle}' for {args.agent}")
        t = tasks[idx]
        needs_claim_check = bool(str(getattr(args, "claimed_by", None) or "").strip()) or (
            args.status == "doing"
            and pascal(args.agent) != pascal(role)
            and not t.get("claimed_by")
        )
    if needs_claim_check:
        from .. import claimbase

        claimbase.require_green_base(root)
    with lock(root / DIR_RUNTIME / DIR_LOCKS / f"role-{role}.lock"):
        tasks = parse_tasks(path)
        idx = find_task(tasks, args.handle)
        if idx is None:
            die(f"no task '{args.handle}' for {args.agent}")
        t = tasks[idx]
        if args.force:
            t["forced"] = (t.get("forced", "") + f" | {args.force}").strip(" |")
        drop_blockers: list[str] = []
        if args.status == "dropped":
            drop_blockers = _task_drop_blockers(root, t)
            if drop_blockers and not args.force:
                die(
                    f"refusing to drop {t['id']}: it is live work ({'; '.join(drop_blockers)}).\n"
                    "  Finish it, or drop it deliberately with\n"
                    f"  task set {args.agent} {t['id']} --status dropped --force "
                    "'<why this work is abandoned>'\n"
                    "  A bulk sweep may not erase accepted work silently: the reason and "
                    "the blockers are recorded and reported by `audit`.",
                    2,
                )
        if args.status:
            if args.status not in STATUSES:
                die(f"status must be one of {', '.join(STATUSES)}")
            if args.status == "doing" and not t.get("claimed_by"):
                if pascal(args.agent) != pascal(role):
                    t["claimed_by"] = check_claimant(root, args.agent, "claim", role)
            if args.status in ("done", "dropped") and not t.get("claimed_by"):
                if pascal(args.agent) != pascal(role):
                    t["claimed_by"] = check_claimant(root, args.agent, "claim", role)
            t["status"] = args.status
            if args.status == "dropped" and drop_blockers:
                t["dropped_under_live"] = "; ".join(drop_blockers)
        if getattr(args, "claimed_by", None) is not None:
            if str(args.claimed_by).strip():
                t["claimed_by"] = check_claimant(root, args.claimed_by, "claim", role)
            else:
                t["claimed_by"] = ""
        if args.priority:
            t["priority"] = args.priority.upper()
        if getattr(args, "branch", None) is not None:
            if not (args.force or "").strip():
                die("--branch needs --force '<why the recorded branch is wrong>'", 2)
            t["branch"] = args.branch.strip()
        if args.deps is not None:
            t["deps"] = args.deps
            require_runnable_task_graph(root, role, tasks)
        if args.title:
            t["title"] = args.title
        if getattr(args, "files", None) is not None:
            t["files"] = args.files.strip()
        if getattr(args, "area", None) is not None:
            t["area"] = check_area(args.area or "", 2)
        if args.evidence is not None:
            t["evidence"] = args.evidence.strip()
        if getattr(args, "authorize", None) is not None:
            die(
                "--authorize moved to its own CEO-only command: a free flag is not an "
                "authorization, and any role could claim it.\n"
                f"  teamwork.py authorize {role} {t['id']} --reason '<why this "
                "irreversible change must happen>' --by <CEO instance>",
                2,
            )
        if getattr(args, "review", None):
            if not (args.force or "").strip():
                die(
                    "--review needs --force '<why the review requirement is wrong>': "
                    "the flag decides whether independent review and self-check apply, "
                    "so flipping it is a record repair the ledger has to attribute.",
                    2,
                )
            t["review"] = args.review
            if args.review == "required":
                if t.get("self_check") == "na":
                    t["self_check"] = "pending"
                if t.get("review_status") == "na":
                    t["review_status"] = "pending"
            else:
                if t.get("self_check") in ("", "pending"):
                    t["self_check"] = "na"
                if t.get("review_status") in ("", "pending"):
                    t["review_status"] = "na"
            t["review_evidence"] = (
                (t.get("review_evidence") or "")
                + f" | review requirement set to {args.review} by {actor}: {args.force}"
            ).strip(" |")
        if getattr(args, "review_status", None):
            if not (args.force or "").strip():
                die(
                    "--review-status needs --force '<why the stored verdict is wrong>': "
                    "a review verdict is evidence, and rewriting one without a reason "
                    "is the record tampering the ledger exists to expose.",
                    2,
                )
            t["review_status"] = args.review_status
            t["review_evidence"] = (
                (t.get("review_evidence") or "")
                + f" | verdict repaired to {args.review_status} by {args.agent}: {args.force}"
            ).strip(" |")
        if args.force and not str(args.force).strip():
            die(
                "--force needs a reason: --force '<why this gate must be bypassed>'. "
                "It is recorded on the task and reported by `audit`.",
                2,
            )
        if args.status == "done" and not t.get("evidence") and not args.force:
            die(
                "refusing to mark done without evidence.\n"
                "  Evidence must be a command + revision + observed result, or an\n"
                "  artifact path, e.g.\n"
                f"  task set {args.agent} {t['id']} --status done \\\n"
                "      --evidence 'go test ./...@$(git rev-parse --short HEAD) -> ok 42 tests'\n"
                "  Use --force only for a genuine non-code task, and say why in --body.",
                2,
            )
        if (
            args.status == "review"
            and t.get("review", "required") != "na"
            and t.get("self_check") != "passed"
            and not args.force
        ):
            die(
                f"refusing to submit {t['id']} for review: run your own self-review and\n"
                "  self-test first.\n"
                f"  1) {args.agent}: task set {args.agent} {t['id']} --status selfcheck\n"
                f"  2) {args.agent}: selfcheck {args.agent} {t['id']} --by {args.agent} \\\n"
                "       --note '<what you re-read: edge cases, regressions, docs>' \\\n"
                "       --test '<self-test command @rev -> observed result>'\n"
                "  Step 2 records the self-check and submits the task for review.",
                2,
            )
        if (
            args.status == "done"
            and t.get("review", "required") != "na"
            and t.get("review_status") != "passed"
            and not args.force
        ):
            die(
                f"refusing to close {t['id']}: it needs an independent review.\n"
                f"  1) {args.agent}: task set {args.agent} {t['id']} --status review\n"
                f"  2) reviewer: review {args.agent} {t['id']} --by <Reviewer instance> \\\n"
                "       --result fail --findings '<what is wrong, with evidence>' \\\n"
                "       --detects '<the specific failure that finding catches>'\n"
                f"  3) reviewer: review {args.agent} {t['id']} --by <Reviewer instance> \\\n"
                "       --result pass --evidence '<verification command @rev -> result>'\n"
                "  Use --force only for a chore that is explicitly review=na.",
                2,
            )
        t["updated"] = today_iso()
        write_tasks(path, tasks, role)
    ledger_append(
        root,
        "task.status",
        actor,
        t["id"],
        f"{t['status']} [{t['priority']}] {t['title']}"
        + (f" area={t['area']}" if t.get("area") else "")
        + (f" review={t['review']}" if getattr(args, "review", None) else "")
        + (f" FORCED: {t['forced']}" if t.get("forced") else ""),
        "",
        role,
    )
    print(
        f"teamwork: {role} {t['id']} -> {t['status']} [{t['priority']}] {t['title']}"
        + (f" [{t['claimed_by']}]" if t.get("claimed_by") else "")
    )
    if t.get("evidence"):
        print(f"          evidence: {t['evidence']}")
    if getattr(args, "area", None) is not None:
        note = area_plan_note(root, t.get("area", ""))
        if note:
            print(note)
    return 0


def cmd_task_authorize(args) -> int:
    """CEO-only: record the one authorization that opens a closed lane.

    The caller is resolved from ``TEAMWORK_AGENT`` when it is set, so a Developer
    passing ``--by ceo`` still fails; ``--by`` is only the fallback identity. The
    ``task.authorize`` ledger record is what preflight trusts, not the task field
    (T-0046), and this command is its only writer.
    """
    root = project_root(args)
    role = resolve_role(args.role)
    if _ledger_key() is None:
        die(
            "teamwork.py authorize needs a signing key: export the variable named by "
            "TEAMWORK_LEDGER_KEY_ENV in the shell that starts the harness; never commit it",
            2,
        )
    path = task_file(root, role)
    from ..engine import caller_agent

    claimed = (
        os.environ.get("TEAMWORK_AGENT")
        or os.environ.get("TEAMWORK_LANE_AGENT")
        or caller_agent(root)
        or ""
    ).strip()
    bound = bind_caller(claimed or args.by, "authorizer")
    actor, arole = validate_actor(root, bound, "authorizer")
    if arole != "ceo":
        die(
            f"only the CEO authorizes a closed lane (you are {actor}, {arole}); "
            "TEAMWORK_AGENT wins over --by, so a lane cannot claim the CEO's name",
            2,
        )
    why = require_reason(args.reason, "a closed-lane change")
    with lock(root / DIR_RUNTIME / DIR_LOCKS / f"role-{role}.lock"):
        tasks = parse_tasks(path)
        idx = find_task(tasks, args.task)
        if idx is None:
            die(f"no task '{args.task}' on the {role} queue", 2)
        task = tasks[idx]
        task["undo_authorized"] = f"{actor}: {why}"
        task["updated"] = today_iso()
        write_tasks(path, tasks, role)
    from ..preflight import _gate_tree

    closed_paths = _closed_paths_for_task(root, _gate_tree(root, project_of(root), task), task)
    detail = f"closed lane authorized: {why}"
    if closed_paths:
        detail += " | paths=" + ",".join(closed_paths)
    ledger_append(
        root,
        "task.authorize",
        actor,
        task["id"],
        detail,
        "",
        role,
    )
    print(f"teamwork: {actor} authorized {task['id']} ({role}): {why}")
    return 0


def cmd_task_check(args) -> int:
    """Read-side twin of the write gate: the same invariants over the queues on disk."""
    root = project_root(args)
    queues = load_task_queues(root)
    problems = task_graph_problems(root)
    if not problems:
        print(f"# task graph: 0 problems in {len(queues)} role queue(s)")
        return 0
    print(f"teamwork: the task graph has {len(problems)} problem(s):")
    for problem in sorted(problems):
        print(f"  - {problem}")
    print(
        "  a dependency that never resolves is never executable: `task next` reports\n"
        "  the lane as idle, not the graph as broken. Repair the named edges with\n"
        "  `task set <agent> <T-id> --deps ...`."
    )
    return 2


def cmd_task_reclaim(args) -> int:
    """Return a stuck task to the pool so another instance can take it."""
    root = project_root(args)
    role = resolve_role(args.agent)
    path = task_file(root, role)
    actor, arole = validate_actor(root, args.by, "claimant")
    if arole != role:
        die(f"{actor} is {arole}, not {role}; only the task's own role can reclaim it")
    with lock(root / DIR_RUNTIME / DIR_LOCKS / f"role-{role}.lock"):
        tasks = parse_tasks(path)
        idx = find_task(tasks, args.handle)
        if idx is None:
            die(f"no task '{args.handle}' for {role}")
        t = tasks[idx]
        previous = t.get("claimed_by") or "-"
        if t.get("claimed_by") and pascal(t["claimed_by"]) != pascal(actor):
            reap_slots(root)
            provider = find_slot_provider(root, t["claimed_by"])
            if provider and not args.force:
                die(
                    f"refusing to reclaim {role}/{t['id']} from {t['claimed_by']}: "
                    f"that lane still holds a live {provider} slot, so it is working, "
                    "not silent. Coordinate with it; if you have confirmed the lane "
                    "is dead, repeat with --force <reason>.",
                    2,
                )
            if provider:
                args.force = require_reason(args.force, "reclaiming from a live lane")
        t["status"] = "todo"
        t["claimed_by"] = ""
        t["branch"] = t.get("branch") or ""
        t["updated"] = today_iso()
        prev_note = t.get("findings", "")
        forced_note = f" (forced: {args.force})" if args.force else ""
        t["findings"] = (
            prev_note + f" | reclaimed from {previous} by {actor}{forced_note}: {args.reason}"
        ).strip(" |")
        write_tasks(path, tasks, role)
    ledger_append(
        root, "task.reclaim", actor, t["id"], f"reclaimed from {previous}: {args.reason}", "", role
    )
    print(f"# {role} {t['id']} reclaimed from {previous} by {actor}")
    print(f"#   reason: {args.reason}")
    print(
        f"#   next: teamwork.py task next {actor}  (or branch start --agent {actor} "
        f"--task {t['id']})"
    )
    if t.get("branch"):
        print(f"#   note: branch {t['branch']} still exists; the new owner continues on it")
    return 0


def cmd_task_rm(args) -> int:
    root = project_root(args)
    role = resolve_role(args.agent)
    from ..engine import caller_agent, require_runnable_task_graph

    env_actor = (
        os.environ.get("TEAMWORK_AGENT") or os.environ.get("TEAMWORK_LANE_AGENT") or ""
    ).strip()
    wt_actor = caller_agent(root)
    if env_actor or wt_actor:
        bound = bind_caller(env_actor or wt_actor or args.by, "actor")
        if pascal(bound) != pascal(args.by):
            bind_caller(args.by, "actor")
    actor, arole = validate_actor(root, args.by, "actor")
    if arole != role and not args.force:
        die(f"only the {role} role may remove its own task (you are {actor})")
    if args.force:
        args.force = require_reason(args.force, "removing another role's task")
    if not (args.handle or "").strip():
        die("a task handle must not be blank", 2)
    path = task_file(root, role)
    with lock(root / DIR_RUNTIME / DIR_LOCKS / f"role-{role}.lock"):
        tasks = parse_tasks(path)
        idx = find_task(tasks, args.handle)
        if idx is None:
            die(f"no task '{args.handle}' for {args.agent}")
        blockers = _task_drop_blockers(root, tasks[idx])
        if blockers and not args.force:
            die(
                f"refusing to remove {role}/{tasks[idx]['id']}: "
                + "; ".join(blockers)
                + ". Pass --force <reason> to remove live work.",
                2,
            )
        previous = path.read_text(encoding="utf-8") if path.is_file() else None
        removed = tasks.pop(idx)
        write_tasks(path, tasks, role)
        if not args.force:
            try:
                require_runnable_task_graph(root, role, tasks)
            except SystemExit:
                if previous is not None:
                    from ..io import atomic_write

                    atomic_write(path, previous)
                raise
    ledger_append(
        root,
        "task.rm",
        actor,
        removed["id"],
        f"removed {removed['title']}" + (f" FORCED: {args.force}" if args.force else ""),
        "",
        role,
    )
    print(f"teamwork: {role} removed {removed['id']} {removed['title']}")
    return 0
