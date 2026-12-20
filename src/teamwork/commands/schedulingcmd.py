"""Board, loop, parallel, pulse, slot, stage, and status CLI handlers."""

from __future__ import annotations


def cmd_board(args) -> int:
    from ..engine import (
        PRIORITY_ORDER,
        STATUSES,
        _board_tables,
        die,
        executable,
        instances_of,
        list_roles,
        load_providers,
        local_dep_map,
        parse_tasks,
        project_root,
        reap_slots,
        task_file,
        used_slots,
    )

    """One line per role: status counts, the next executable task, slot usage.

    ``--write``/``--check`` act on the committed board's two task tables instead,
    which is what makes the board a product invariant rather than a test-only one.
    """
    root = project_root(args)
    if getattr(args, "json", False) and not (
        getattr(args, "write", False) or getattr(args, "check", False)
    ):
        die("--json reports --write or --check; it has no meaning for the summary view", 2)
    if getattr(args, "write", False) or getattr(args, "check", False):
        return _board_tables(args, root)
    names = list_roles(root)
    print("# priority-ordered; READY = todo with all dependencies done")
    print("# one shared queue per ROLE; several instances may serve it")
    print()
    for name in names:
        tasks = parse_tasks(task_file(root, name))
        inst = instances_of(root, name)
        label = f"{name:16s} ({len(inst)} instance{'s' if len(inst) != 1 else ''})"
        if not tasks:
            print(f"- {label} (empty)")
            continue
        counts: dict = {}
        for t in tasks:
            counts[t["status"]] = counts.get(t["status"], 0) + 1
        lookup = local_dep_map(tasks)
        cache: dict = {}
        ready = sorted(
            (t for t in tasks if executable(t, lookup, cache, root)),
            key=lambda t: (PRIORITY_ORDER.get(t["priority"], 9), t["created"]),
        )
        summary = " ".join(f"{k}={counts[k]}" for k in STATUSES if counts.get(k))
        print(f"- {label} {summary}")
        if ready:
            top = ready[0]
            badge = " [inferred]" if top.get("mandate") == "inferred" else ""
            print(
                f"  next={top['id']}{badge} [{top['priority']}] {top['title']}"
                + f" claimed_by={top.get('claimed_by') or 'pool'}"
            )
        else:
            print("  next=- (idle or all blocked)")
    limits = load_providers(root)
    reap_slots(root)
    slots = " · ".join(
        f"{p} {len(used_slots(root, p))}/{c}" for p, c in sorted(limits.items()) if p != "default"
    )
    print()
    print(f"# slots: {slots}")
    print("# parallelism: teamwork.py parallel    idle lanes: teamwork.py pulse")
    return 0


def cmd_loop(args) -> int:
    from ..engine import LOOP_CLIP_LIMIT, clip, gate_report, project_root

    """Stop-condition check: may the team stop, or must the loop continue?"""
    root = project_root(args)
    full = bool(getattr(args, "full", False))
    report = gate_report(root, full=full)
    print(f"# Loop status ({root})")
    print()
    clipped = 0
    passed = 0
    for sec in report["sections"]:
        print(f"## {sec['title']}")
        for line in sec["lines"]:
            if not full and line.startswith("[x] "):
                passed += 1
                continue
            view = line if full else clip(line, LOOP_CLIP_LIMIT)
            clipped += view != line
            print(f"- {view}")
        print()
    if passed or clipped:
        detail = []
        if passed:
            detail.append(f"{passed} passing record(s)")
        if clipped:
            detail.append(f"{clipped} line(s) clipped")
        print(f"# {' and '.join(detail)}: `loop --full` prints them whole")
        print()
    blockers = report["blockers"]
    print(
        "> CONTINUE"
        if blockers
        else "> STOP - all goals verified; the CEO can write the final report"
    )
    for b in blockers:
        print(f"  ! {b}")
    return 1 if blockers else 0


def cmd_parallel(args) -> int:
    from ..engine import (
        executable,
        instances_of,
        list_roles,
        load_providers,
        local_dep_map,
        parse_tasks,
        project_root,
        reap_slots,
        resolve_role,
        task_file,
        used_slots,
    )

    """How much parallelism is available right now, and what to start."""
    root = project_root(args)
    limits = load_providers(root)
    reap_slots(root)
    print(f"# Parallelism plan ({root})")
    print()
    print("## provider slots")
    total_free = 0
    for prov, cap in sorted(limits.items()):
        if prov == "default":
            continue
        used = used_slots(root, prov)
        free = max(cap - len(used), 0)
        total_free += free
        print(f"- {prov:16s} used={len(used):<4d} cap={cap:<5d} free={free}")
    print(f"- TOTAL free slots: {total_free}")
    print()

    ready_by_role: dict = {}
    ready_total = 0
    for name in list_roles(root):
        tasks = parse_tasks(task_file(root, name))
        lookup = local_dep_map(tasks)
        cache: dict = {}
        for t in tasks:
            if executable(t, lookup, cache, root):
                role = resolve_role(name)
                ready_by_role.setdefault(role, []).append(
                    (t["priority"], name, t["id"], t["title"])
                )
                ready_total += 1
    print("## executable work")
    if not ready_by_role:
        print("- none (nothing unblocked)")
    for role, items in sorted(ready_by_role.items()):
        items.sort()
        print(
            f"- {role:16s} {len(items)} ready"
            + f"  next: {items[0][1]}/{items[0][2]} [{items[0][0]}] {items[0][3]}"
        )
    print(f"- TOTAL ready tasks: {ready_total}")
    print()

    awaiting = 0
    for name in list_roles(root):
        for t in parse_tasks(task_file(root, name)):
            if (
                t.get("review", "required") != "na"
                and t.get("review_status") != "passed"
                and t["status"] in ("review", "done")
            ):
                awaiting += 1
    print("## guidance")
    focused = (
        "ollama-cloud"
        if "ollama-cloud" in limits
        else next((p for p in limits if p != "default"), "ollama-cloud")
    )
    focused_free = max(limits.get(focused, 8) - len(used_slots(root, focused)), 0)
    bulk = "deepseek" if "deepseek" in limits else focused
    bulk_free = max(limits.get(bulk, 0) - len(used_slots(root, bulk)), 0)
    running = sum(len(used_slots(root, p)) for p in limits if p != "default")
    lanes = min(ready_total, focused_free + bulk_free)
    print(f"- focused reasoning lanes ({focused}): {focused_free} free")
    print(f"- bulk fanout lanes ({bulk}): {bulk_free} free")
    print(f"- start up to {lanes} new lane(s) now (ready tasks: {ready_total})")
    if running:
        print(
            f"- {running} lane(s) already hold a slot: hand the next task to a"
            " running lane before spawning another (keeps memory and context warm)"
        )
    if awaiting:
        review_lanes = len(instances_of(root, "reviewer"))
        print(
            f"- review queue: {awaiting} deliverable(s), {review_lanes} lane(s); "
            f"add a Reviewer lane when the queue exceeds {2 * max(review_lanes, 1)}"
        )
    if ready_total > lanes:
        print("- more ready work than slots: queue it by priority, do not oversubscribe")
    print(
        "- independent sub-tasks only: one writer per file, no two agents on the"
        " same file, and never more lanes than the provider cap allows"
    )
    return 0


def cmd_pulse(args) -> int:
    from ..engine import (
        DIR_LOCKS,
        DIR_RUNTIME,
        LANE_WIP,
        _apply_scale,
        _claim_note,
        _foldable_instances,
        _move_to_retired,
        _pulse_feature_teams,
        _pulse_review_claim,
        _ready_for_role,
        _scale_plan,
        agent_dir,
        argparse,
        awaiting_review,
        busy_instances,
        days_since,
        feature_executable_by,
        find_slot_provider,
        find_task,
        held_review_items,
        idle_instances,
        instances_of,
        ledger_append,
        list_agents,
        list_roles,
        load_providers,
        load_pulse_minutes,
        load_pulse_mode,
        lock,
        memory_dream_line,
        open_review_items,
        parse_tasks,
        pascal,
        project_root,
        reap_slots,
        resolve_role,
        review_is_held,
        set_pulse_minutes,
        stale_claims,
        task_file,
        today_iso,
        used_slots,
        visible_feature_records,
        write_pulse_heartbeat,
        write_tasks,
    )

    """CEO wake-up: find idle lanes and hand them runnable work immediately."""
    root = project_root(args)
    if args.interval is not None:
        set_pulse_minutes(root, args.interval)
    minutes = load_pulse_minutes(root)
    write_pulse_heartbeat(root, minutes, getattr(args, "agent", "") or "ceo")
    mode, mode_source = load_pulse_mode(root, getattr(args, "mode", "") or "")
    reap_slots(root)

    idle = idle_instances(root)
    busy = busy_instances(root)
    awaiting = awaiting_review(root)
    open_items = open_review_items(root)
    claims = held_review_items(root)

    ready_by_role = {}
    for role in list_roles(root):
        items = _ready_for_role(root, role)
        if items:
            ready_by_role[role] = items
    feature_records = visible_feature_records(root)

    print(f"# Pulse ({root})")
    print(f"# interval: every {minutes} min | {len(busy)} busy, {len(idle)} idle lane(s)")
    print(f"# accept mode: {mode} (from {mode_source})")
    print(memory_dream_line(root))
    print()

    print(f"## idle lanes ({len(idle)})")
    if idle:
        by_role: dict = {}
        for a in idle:
            by_role.setdefault(resolve_role(a), []).append(a)
        for role, inst in sorted(by_role.items()):
            ready = len(ready_by_role.get(role, []))
            print(f"- {role:16s} idle={', '.join(inst)}  ready_work={ready}")
    else:
        print("- none (every lane is working)")
    print()

    print("## ready work by role")
    total_ready = 0
    for role, items in sorted(ready_by_role.items()):
        total_ready += len(items)
        top = items[0]
        print(
            f"- {role:16s} {len(items):3d} ready  next: {top['id']} "
            f"[{top['priority']}] {top['title']}"
        )
    if not ready_by_role:
        print("- none")
    print(f"- awaiting independent review: {len(awaiting)} ({len(open_items)} unclaimed)")
    review_lanes = len(instances_of(root, "reviewer"))
    if open_items:
        oldest = max(days_since(t.get("created") or "") for _, t in open_items)
        print(
            f"# review capacity: {review_lanes} lane(s), {len(open_items)} unclaimed, "
            f"oldest {oldest}d - add a lane when unclaimed > {2 * max(review_lanes, 1)}"
        )
    print()

    _pulse_feature_teams(root, feature_records)

    if awaiting:
        print(f"## deliverables awaiting review ({len(awaiting)})")
        for name, t in awaiting:
            print(
                f"- {name}/{t['id']} [{t['priority']}/{t['status']}] {t['title']}  {_claim_note(t)}"
            )
        print()

    scale = getattr(args, "scale", True)
    if scale:
        plan_scale = _scale_plan(root)
        if plan_scale and args.commit and mode == "auto":
            added = _apply_scale(root, plan_scale, getattr(args, "agent", "") or "ceo")
            if added:
                idle = idle_instances(root)
                busy = busy_instances(root)
                print(f"## scaled to the work ({len(added)} new instance(s)): " + ", ".join(added))
                print(
                    "# one lane carries LANE_WIP units and one Reviewer takes one deliverable, "
                    "so the work - not the roster - bounds the wave"
                )
                print()
        elif plan_scale:
            print(
                "## scale plan ("
                + ", ".join(f"{role} +{count}" for role, count in plan_scale)
                + ")"
            )
            print("# apply with `pulse --commit` (auto mode) or `instance add <role>`")
            print()

    will_spawn = False
    spawn_skip_why = ""
    if args.commit and mode == "auto" and getattr(args, "spawn", True):
        from .. import lanes as lane_runtime

        ready_ok, spawn_skip_why = lane_runtime.launcher_ready(
            root, getattr(args, "host", "") or ""
        )
        will_spawn = bool(ready_ok)

    claim_holders = {pascal(lane) for _own, t, lane, _age in claims if review_is_held(t)}
    capacity: dict[str, int] = {}
    for a in list_agents(root):
        role_name = resolve_role(a)
        held = sum(
            1
            for t in parse_tasks(task_file(root, role_name))
            if pascal(t.get("claimed_by") or "") == pascal(a)
            and t["status"] in ("doing", "selfcheck")
        )
        per_lane = 1 if will_spawn else LANE_WIP
        limit = 1 if role_name == "reviewer" else per_lane
        if role_name == "reviewer" and pascal(a) in claim_holders:
            limit = 0
        capacity[a] = max(limit - (0 if role_name == "reviewer" else held), 0)
    plan = []
    by_role = {}
    for a in sorted(capacity):
        by_role.setdefault(resolve_role(a), []).append(a)
    for role, inst_list in sorted(by_role.items()):
        items = list(ready_by_role.get(role, []))
        open_list = list(open_items)
        while items or (role == "reviewer" and open_list):
            progressed = False
            for inst in inst_list:
                if capacity[inst] <= 0:
                    continue
                if role == "reviewer" and open_list:
                    own, t = open_list.pop(0)
                    plan.append(("reviewer", inst, t, f"deliverable review: {t['title']}", own))
                    capacity[inst] -= 1
                    progressed = True
                    continue
                if not items:
                    continue
                slot = next(
                    (
                        index
                        for index, candidate in enumerate(items)
                        if (
                            not (candidate.get("claimed_by") or "").strip()
                            or pascal(candidate.get("claimed_by") or "")
                            in (pascal(inst), pascal(role))
                        )
                        and feature_executable_by(root, inst, candidate, feature_records)
                    ),
                    None,
                )
                if slot is None:
                    continue
                item = items.pop(slot)
                plan.append((role, inst, item, item["title"], ""))
                capacity[inst] -= 1
                progressed = True
            if not progressed:
                break

    limits = load_providers(root)
    slot_holders = {pascal(a) for a in list_agents(root) if find_slot_provider(root, a)}
    free_slots = sum(
        max(cap - len(used_slots(root, prov)), 0)
        for prov, cap in limits.items()
        if prov != "default"
    )
    deferred = []
    new_slot_lanes = {pascal(entry[1]) for entry in plan} - slot_holders
    if len(new_slot_lanes) > free_slots:
        granted: set[str] = set()
        kept = []
        for entry in plan:
            lane = pascal(entry[1])
            if lane not in slot_holders and lane not in granted:
                if len(granted) >= free_slots:
                    deferred.append(entry)
                    continue
                granted.add(lane)
            kept.append(entry)
        plan = kept
        print(
            f"# capacity: {len(new_slot_lanes)} lane(s) need a new slot, {free_slots} "
            f"free - deferring {len(deferred)} assignment(s) instead of "
            "over-subscribing the provider"
        )
    if mode == "observe":
        print("## would accept (observe - nothing is claimed)")
    elif mode == "off":
        print("## dispatch plan (off - report only, nothing is claimed)")
    else:
        print("## dispatch plan")
    if not plan:
        print("- nothing to dispatch")
    for role, inst, task, title, review_owner in plan:
        tid = f"{review_owner}/{task['id']}" if review_owner else (task["id"] if task else "Review")
        print(f"- {inst:16s} <- {tid} [{role}] {title}")
    if deferred:
        print(
            "# deferred until a lease frees: "
            + ", ".join(
                f"{entry[1]}<-{entry[2]['id'] if entry[2] else 'review'}" for entry in deferred
            )
        )
    print()

    if mode == "observe":
        actor = getattr(args, "agent", "") or "ceo"
        recorded = 0
        for role, inst, task, _title, review_owner in plan:
            if task is None:
                continue
            target = f"{review_owner}/{task['id']}" if review_owner else task["id"]
            ledger_append(
                root,
                "pulse.observe",
                actor,
                task["id"],
                f"would accept {target} on {inst} (mode {mode})",
                "",
                role,
            )
            recorded += 1
        if recorded:
            print(f"# observe: {recorded} assignment(s) recorded as pulse.observe; nothing claimed")
            print()

    if args.commit and plan:
        if mode != "auto":
            print(
                f"# --commit downgraded: accept mode is {mode} ({mode_source}) - "
                f"reported {len(plan)} assignment(s), claimed 0"
                + (" (the would-accept records above stand)" if mode == "observe" else "")
            )
        elif spawn_skip_why:
            print(f"# spawn skipped: {spawn_skip_why}.")
            print("# tasks were left untouched (`todo`) because no launcher is ready to run them.")
        else:
            applied = []
            for role, inst, task, _title, review_owner in plan:
                if task is None:
                    continue
                if review_owner:
                    if _pulse_review_claim(root, review_owner, task["id"], inst):
                        applied.append(f"{inst}<-{review_owner}/{task['id']} (claim)")
                    continue
                path = task_file(root, role)
                from ..records import executable as _task_executable
                from ..records import local_dep_map as _local_dep_map

                claimed_record = None
                with lock(root / DIR_RUNTIME / DIR_LOCKS / f"role-{role}.lock"):
                    tasks = parse_tasks(path)
                    idx = find_task(tasks, task["id"])
                    if idx is None or tasks[idx]["status"] != "todo":
                        continue
                    owner = (tasks[idx].get("claimed_by") or "").strip()
                    if owner and pascal(owner) not in (pascal(inst), pascal(role)):
                        continue
                    if not _task_executable(tasks[idx], _local_dep_map(tasks), {}, root, inst):
                        continue
                    tasks[idx]["status"] = "doing"
                    tasks[idx]["claimed_by"] = owner or inst
                    tasks[idx]["updated"] = today_iso()
                    write_tasks(path, tasks, role)
                    claimed_record = tasks[idx]
                    applied.append(f"{inst}<-{task['id']}")
                if claimed_record is not None:
                    ledger_append(
                        root,
                        "task.claim",
                        getattr(args, "agent", "") or "ceo",
                        claimed_record["id"],
                        f"pulse assigned {role}/{claimed_record['id']} to {inst}",
                        "",
                        role,
                    )
            print(
                f"# applied {len(applied)} assignment(s)"
                + (f": {', '.join(applied)}" if applied else "")
            )
    elif plan and not args.commit:
        if mode == "auto":
            print("# dry run: add --commit to apply these assignments")
        else:
            print(f"# accept mode {mode}: report only - --commit would not claim here")
    print()

    stale = stale_claims(root)
    if stale:
        print("## abandoned claims (no lease, no update)")
        for role, t, age in stale[:6]:
            print(
                f"- {role} {t['id']} held by {t['claimed_by']} for {age // 60}h+: "
                f"reclaim with `task reclaim {role} {t['id']} --as <other> "
                "--reason 'owner silent'`"
            )
        print()

    foldable, _kept = _foldable_instances(
        root, keep_required=True, mutate=bool(args.commit and mode == "auto")
    )
    if foldable:
        print(f"## idle lanes to fold ({len(foldable)})")
        for name, role in foldable:
            print(
                f"- {name:16s} ({role}) - no task, pen, slot, lane or claim: "
                "`instance prune` folds it"
            )
        if args.commit and mode != "auto":
            print(
                f"# folding skipped: the accept mode is {mode}, so this wake is a report, "
                "not a dispatch. Nothing was retired."
            )
        elif args.commit:
            by = getattr(args, "agent", "") or "ceo"
            folded = []
            for name, role in foldable:
                source = agent_dir(root, name)
                if not source.is_dir():
                    continue
                _move_to_retired(
                    root,
                    name,
                    source,
                    role,
                    by,
                    "pulse: idle with nothing to take",
                    [],
                )
                folded.append(name)
            if folded:
                print(
                    f"# folded {len(folded)} idle instance(s) and released their resources: "
                    + ", ".join(folded)
                )
                print("# add one back on demand with `instance add <role>`")
        print()

    print("## CEO next actions")
    if args.commit and mode == "auto" and getattr(args, "spawn", True):
        print(
            "- the swarm runs the plan above now: measured waves until it drains; re-arm this pulse"
        )
    elif mode == "auto":
        print("- assign the plan above to the idle lanes and tell each to start now")
    else:
        print(
            f"- accept mode {mode}: the plan is a report, not a dispatch - no lane has "
            "been given work"
        )
    review_idle = [a for a in idle if resolve_role(a) == "reviewer"]
    if open_items and review_idle:
        print(
            f"- {len(open_items)} deliverable(s) unclaimed: hand each one to a DIFFERENT "
            f"Reviewer lane ({', '.join(review_idle)}) - never queue them all on one lane"
        )
        print(
            "  review <role> <T-id> --claim --by <lane>   # take it, then verdict it; "
            "--release hands it back"
        )
    elif open_items:
        print(
            f"- {len(open_items)} deliverable(s) await review and no Reviewer lane is "
            "idle: start another Reviewer lane, or claim them when one frees"
        )
    if claims:
        taken = ", ".join(f"{own}/{t['id']}={lane}" for own, t, lane, _age in claims[:4])
        print(f"- claimed: {taken} - an unresponsive lane frees its claim when the lease expires")
    capacity_units = len(idle) * LANE_WIP
    if total_ready > capacity_units:
        print(
            f"- {total_ready - capacity_units} ready task(s) have no free lane: queue by "
            "priority, release finished leases or fan out on deepseek"
        )
    if not idle and not total_ready:
        print("- nothing to dispatch: check blocked tasks and open disputes")
    print(
        f"- re-arm this pulse: schedule the next wake every {minutes} min "
        "(each wake: `pulse --commit --spawn` dispatches and returns; "
        "`swarm run` is one async wave, `--wait` drains)"
    )
    if args.commit and getattr(args, "spawn", True):
        print()
        if mode != "auto":
            print(
                f"# spawn skipped: the accept mode is {mode}, so the swarm would dispatch "
                "nothing. Nothing was started."
            )
            return 0 if plan else 3
        if spawn_skip_why:
            print(
                "# the plan above is the deliverable this wake owes; the protocol still "
                "completes with one agent wearing the hats."
            )
            return 0
        from .. import lanes as lane_runtime

        before = len(lane_runtime.load_runs(root))
        code = lane_runtime.cmd_swarm(
            argparse.Namespace(
                project=getattr(args, "project", None),
                team=getattr(args, "team", None),
                lanes=0,
                fixed=False,
                waves=0,
                minutes=None,
                lane_minutes=None,
                poll=0.0,
                mode=mode,
                host="",
                by=getattr(args, "agent", "") or "ceo",
                dry_run=False,
                scale=getattr(args, "scale", True),
                quiet_header=True,
            )
        )
        if code:
            return code
        started = len(lane_runtime.load_runs(root)) > before
        return 0 if (plan or started) else 3
    return 0 if plan else 3


def cmd_slot(args) -> int:
    from ..engine import (
        COST_REFUSAL,
        DIR_AGENTS,
        DIR_LOCKS,
        DIR_ROLES,
        DIR_RUNTIME,
        DIR_SLOTS,
        SLOT_TTL_MINUTES,
        _cost_gate,
        _slot_release,
        _slot_renew,
        _slot_rows,
        atomic_write,
        bind_caller,
        caller_agent,
        check_claimant,
        die,
        find_slot_provider,
        load_providers,
        lock,
        os,
        pascal,
        project_root,
        providers_path,
        reap_slots,
        require_reason,
        safe_component,
        slot_file,
        slots_dir,
        time,
        used_slots,
        validate_actor,
    )

    root = project_root(args)
    if not (root / DIR_ROLES).is_dir() and not (root / DIR_AGENTS).is_dir():
        die(f"no workspace at {root}: run `teamwork.py init` first (or fix TEAMWORK_ROOT)")
    limits = load_providers(root)
    agent = getattr(args, "agent", "") or ""
    provider = args.provider or (find_slot_provider(root, agent) if agent else "")
    provider = provider or os.environ.get("TEAMWORK_PROVIDER") or "ollama-cloud"
    cap = limits.get(provider, limits.get("default", 8))

    if args.slot_cmd == "list":
        reaped = reap_slots(root)
        base = root / DIR_RUNTIME / DIR_SLOTS
        provs = (
            sorted({*limits, *(p.name for p in base.iterdir() if p.is_dir())})
            if base.is_dir()
            else sorted(limits)
        )
        for prov in provs:
            if prov == "default" or (args.provider and prov != args.provider):
                continue
            used = used_slots(root, prov)
            limit = limits.get(prov, limits.get("default", 8))
            print(
                f"- {prov:16s} {len(used):>4d}/{limit:<5d} free={max(limit - len(used), 0)}"
                + (f"  [{_slot_rows(root, prov)}]" if used else "")
            )
        print(f"# lease TTL {SLOT_TTL_MINUTES}m; renew while working, release when done")
        if reaped:
            print(f"# reaped {len(reaped)} expired lease(s)")
        return 0

    if args.slot_cmd == "reap":
        reaped = reap_slots(root, args.provider or "")
        print(
            f"# reaped {len(reaped)} expired lease(s)"
            + (f": {', '.join(reaped)}" if reaped else "")
        )
        return 0

    if args.slot_cmd == "release":
        env_actor = (
            os.environ.get("TEAMWORK_AGENT") or os.environ.get("TEAMWORK_LANE_AGENT") or ""
        ).strip()
        wt_actor = caller_agent(root)
        claimed_by = env_actor or wt_actor or (getattr(args, "by", "") or "").strip()
        if claimed_by:
            bound = bind_caller(claimed_by, "releaser")
            actor, arole = validate_actor(root, bound, "releaser")
            if pascal(actor) != pascal(args.agent) and arole != "ceo" and not args.force:
                die(
                    f"{actor} cannot release {args.agent}'s lease; only the holder or "
                    "the CEO can. Use --force <reason> to override."
                )
            if args.force:
                args.force = require_reason(args.force, "releasing another lane's lease")
        with lock(root / DIR_RUNTIME / DIR_LOCKS / f"slots-{provider}.lock"):
            return _slot_release(args, root, provider, cap)

    if args.slot_cmd == "renew":
        env_actor = (
            os.environ.get("TEAMWORK_AGENT") or os.environ.get("TEAMWORK_LANE_AGENT") or ""
        ).strip()
        wt_actor = caller_agent(root)
        claimed_by = env_actor or wt_actor or (getattr(args, "by", "") or "").strip()
        if claimed_by:
            bound = bind_caller(claimed_by, "slot holder")
            actor, arole = validate_actor(root, bound, "slot holder")
            if pascal(actor) != pascal(args.agent) and arole != "ceo":
                die(f"{actor} cannot renew {args.agent}'s lease; only the holder or the CEO can.")
        with lock(root / DIR_RUNTIME / DIR_LOCKS / f"slots-{provider}.lock"):
            return _slot_renew(args, root, provider)

    if not _cost_gate(root):
        die(COST_REFUSAL, 3)
    check_claimant(root, agent, "slot holder")
    deadline = time.monotonic() + max(args.wait, 0)
    lock_path = root / DIR_RUNTIME / DIR_LOCKS / f"slots-{provider}.lock"
    while True:
        with lock(lock_path):
            reaped = reap_slots(root, provider, _locked=True)
            used = used_slots(root, provider)
            if safe_component(args.agent) in used:
                f = slot_file(root, provider, args.agent)
                parts = f.read_text(encoding="utf-8").strip().split("|")
                while len(parts) < 4:
                    parts.append("-")
                parts[2] = f"{time.time():.3f}"
                atomic_write(f, "|".join(parts) + "\n")
                print(f"# {args.agent} already held a {provider} slot; renewed ({len(used)}/{cap})")
                return 0
            if len(used) < cap:
                d = slots_dir(root, provider)
                d.mkdir(parents=True, exist_ok=True)
                now = f"{time.time():.3f}"
                atomic_write(
                    slot_file(root, provider, args.agent),
                    f"{safe_component(args.agent)}|{now}|{now}|{args.task or '-'}\n",
                )
                print(
                    f"# acquired {provider} slot for {args.agent}"
                    f" ({len(used) + 1}/{cap} used, {cap - len(used) - 1} free)"
                )
                if reaped:
                    print(f"# reaped {len(reaped)} expired lease(s) first")
                return 0
        if time.monotonic() >= deadline:
            die(
                f"{provider} is at its concurrency cap ({len(used)}/{cap}).\n"
                f"  Do not block a lane. Options:\n"
                f"  - do work needing no slot (read, plan, review a peer's output);\n"
                f"  - fan out elsewhere: slot acquire --agent {args.agent} "
                "--provider deepseek;\n"
                f"  - release finished lanes: slot release --agent <other>;\n"
                f"  - raise the cap in {providers_path(root)} if the provider allows it.",
                3,
            )
        time.sleep(1.0)


def cmd_stage(args) -> int:
    from ..engine import (
        F_TASKS,
        STAGE_ORDER,
        _stage_now,
        attention_path,
        executable,
        list_roles,
        local_dep_map,
        open_attention,
        parse_attention,
        parse_tasks,
        project_root,
        role_dir,
        stage_of,
    )

    """One line per in-flight task: the stage the frozen table gives its record.

    Read-only: it classifies the queues as they are on disk and writes nothing.
    """
    root = project_root(args)
    now = _stage_now(getattr(args, "now", ""))
    open_items = open_attention(parse_attention(attention_path(root)))
    cache: dict = {}
    rows = []
    for role in list_roles(root):
        tasks = parse_tasks(role_dir(root, role) / F_TASKS)
        lookup = local_dep_map(tasks)
        for task in tasks:
            if task["status"] in ("done", "dropped"):
                continue
            stage, fact = stage_of(
                task,
                open_items=open_items,
                deps_ready=executable(task, lookup, cache, root),
                now=now,
            )
            rows.append((stage, role, task["id"], fact))
    for stage, role, task_id, fact in sorted(
        rows, key=lambda row: (STAGE_ORDER.get(row[0], 9), row[1], row[2])
    ):
        print(f"{task_id} {role} {stage} - {fact}")
    return 0


def cmd_status(args) -> int:
    from ..engine import (
        _lane_model_text,
        _status_counts,
        datetime,
        die,
        instances_of,
        json,
        lane_runtime_live,
        list_roles,
        pascal,
        project_root,
        status_meta,
        status_snapshot,
    )

    """Compact live state: busy rows in full, idle and ended detail as one count.

    The panel and the feed answer two different questions. The panel is for a
    person watching the team, so it prints what is working and one aggregate line
    for the idle seats (`idle: 12 (activated 18, retired 4)`) - an idle seat is a
    seat to fold, not a row to read. The JSON feed keeps every row for the widget,
    which applies the same rule: busy rows and live lanes, idle collapsed to a
    count.
    """
    root = project_root(args)
    rows, lanes_shown = status_snapshot(root)
    counts = _status_counts(root, rows)
    meta = status_meta(root, rows, lanes_shown)
    counts.update(meta)
    staffed = sum(len(instances_of(root, role)) for role in list_roles(root))
    wanted = (getattr(args, "agent", "") or "").strip()
    if wanted:
        rows = [row for row in rows if pascal(row["instance"]) == pascal(wanted)]
        lanes_shown = [lane for lane in lanes_shown if pascal(lane["instance"]) == pascal(wanted)]
        if not rows:
            die(f"no instance named {wanted!r}", 2)
    counts["lanes"] = len(lanes_shown)
    if getattr(args, "json", False):
        payload = {
            "schema": 5,
            "generated": datetime.datetime.now().isoformat(timespec="seconds"),
            "count": len(rows),
            "counts": counts,
            "instances": rows,
            "lanes": lanes_shown,
        }
        print(json.dumps(payload, indent=2))
        return 0
    busy = [row for row in rows if row["state"] == "busy"]
    stalled = [row for row in rows if row["state"] == "stalled"]
    idle = len(rows) - len(busy) - len(stalled)
    print(
        f"# Status ({len(busy)} busy, {len(stalled)} stalled, {idle} idle, "
        f"{staffed} staffed, {counts['retired']} retired)"
    )
    live = [lane for lane in lanes_shown if lane["state"] in lane_runtime_live()]
    if live:
        print(f"# Lanes ({len(live)} live, {counts['lanes_ended']} ended not shown)")
        for lane in live:
            model = _lane_model_text(lane["provider"], lane["model"])
            print(
                f"- {lane['id']:7s} {lane['instance']:16s} {lane['state']:9s} "
                f"{lane['task'] or '-':13s} {lane['elapsed_text']:>7s} {model}"
            )
    elif counts["lanes_ended"]:
        print(f"# Lanes (0 live, {counts['lanes_ended']} ended not shown)")
    if not rows:
        print("- no instance")
        return 3
    for row in busy:
        percent = "-" if row["progress_pct"] is None else f"{row['progress_pct']}%"
        head = (
            f"- {row['instance']:16s} {row['state']:5s} {row['task'] or '-':13s} "
            f"{row['title'][:40]:40s} {row['elapsed_text']:>7s} {percent:>4s} "
        )
        print((head + str(row["progress"]))[:110])
    if idle:
        print(
            f"- idle: {idle} seat(s) (staffed {staffed}, retired "
            f"{counts['retired']}) - fold them: teamwork.py instance prune --keep-required"
        )
    return 0
