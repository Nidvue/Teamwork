"""Workspace, model, and meta CLI command handlers extracted from engine.py.

Owner: developer. Branch/commit/scan handlers live in integrationcmd.py,
scheduling/pulse/slot handlers in schedulingcmd.py, and quality/ledger
handlers in qualitycmd.py. Every handler is re-exported from engine."""

from __future__ import annotations


def cmd_agents_md(args) -> int:
    from .. import resources as _resources
    from ..engine import BEGIN, END, TEMPLATES_DIR, Path, die, write_lf

    project = getattr(args, "project", None)
    base = Path(project).expanduser().resolve() if project else Path.cwd()
    target = base / "AGENTS.md"
    template = TEMPLATES_DIR / "AGENTS.md"
    if not template.exists():
        die(f"missing template {template}")
    block = template.read_text(encoding="utf-8").strip()
    block = block.replace("<script>", _resources.portable_invocation())
    managed = f"{BEGIN}\n{block}\n{END}"
    if not target.exists():
        write_lf(target, managed + "\n")
        print(f"teamwork: created {target}")
        return 0
    text = target.read_text(encoding="utf-8")
    if BEGIN in text and END in text:
        pre = text.split(BEGIN)[0]
        post = text.split(END, 1)[1]
        write_lf(target, pre + managed + post)
        print(f"teamwork: updated teamwork section in {target}")
    else:
        write_lf(target, text.rstrip() + "\n\n" + managed + "\n")
        print(f"teamwork: appended teamwork section to {target}")
    return 0


def cmd_consolidate(args) -> int:
    from ..engine import consolidate_agent, die, list_roles, project_root, resolve_role

    root = project_root(args)
    names = list_roles(root) if (args.all or not args.agent) else [resolve_role(args.agent)]
    if not names:
        die("no agents in this workspace")
    actor = getattr(args, "by", "") or ""
    for name in names:
        consolidate_agent(root, name, dry_run=args.dry_run, actor=actor)
    return 0


def cmd_feature(args) -> int:
    from ..engine import _feature_add, _feature_check, _feature_list, _feature_set, project_root

    """`feature add|set|list|check` - the record set and its independence check."""
    root = project_root(args)
    verb = args.feature_cmd
    if verb == "list":
        return _feature_list(root, args)
    if verb == "check":
        return _feature_check(root, args)
    if verb == "add":
        return _feature_add(root, args)
    return _feature_set(root, args)


def cmd_init(args) -> int:
    from ..engine import (
        DEFAULT_PROVIDER_LIMITS,
        DEFAULT_ROSTER_TIER,
        DIR_LOCKS,
        DIR_RUNTIME,
        DIR_SLOTS,
        DIR_TEAM_MAP_TPL,
        DOCS,
        F_FEATURES,
        F_GLOBAL,
        F_MAP,
        SKILL_DIR,
        TEMPLATES_DIR,
        _preset_roles,
        argparse,
        cmd_agents_md,
        criteria_path,
        detect_agent_host,
        disputes_path,
        docs_dir,
        ensure_repo,
        ensure_team_identity,
        expand_roster,
        global_dir,
        instances_of,
        json,
        ledger_append,
        ledger_path,
        project_of,
        project_root,
        providers_path,
        refresh_unmodified_scaffolds,
        render_features,
        resolve_role,
        reviews_path,
        role_dir,
        roster_for,
        scaffold_instance,
        scaffold_role,
        skills_path,
        testplan_path,
        tests_path,
        write_criteria,
        write_disputes,
        write_lf,
        write_memory,
        write_reviews,
        write_skills,
        write_testplan,
        write_tests,
    )

    root = project_root(args)
    project = project_of(root)
    names = [n.strip() for n in (args.agents or "").split(",") if n.strip()]
    if names:
        roster = roster_for(names)
    else:
        tier = getattr(args, "roster", DEFAULT_ROSTER_TIER) or DEFAULT_ROSTER_TIER
        roster = expand_roster(tier)
        preset_roles = _preset_roles(root)
        if preset_roles:
            roster = roster_for(preset_roles)
        names = roster["instances"]
    root.mkdir(parents=True, exist_ok=True)
    (root / DIR_RUNTIME / DIR_LOCKS).mkdir(parents=True, exist_ok=True)
    (root / DIR_RUNTIME / DIR_SLOTS).mkdir(parents=True, exist_ok=True)
    pfile = providers_path(root)
    if not pfile.exists():
        import json

        write_lf(pfile, json.dumps(DEFAULT_PROVIDER_LIMITS, indent=2) + "\n")
    ensure_team_identity(root)
    global_dir(root).mkdir(parents=True, exist_ok=True)

    gi = global_dir(root) / ".gitignore"
    if not gi.exists():
        write_lf(gi, "*\n!.gitignore\n")

    gpath = global_dir(root) / F_GLOBAL
    if not gpath.exists():
        write_memory(gpath, [], F_GLOBAL, "all agents")

    dpath = disputes_path(root)
    if not dpath.exists():
        write_disputes(dpath, [])
    cpath = criteria_path(root)
    if not cpath.exists():
        write_criteria(cpath, [])
    rpath = reviews_path(root)
    if not rpath.exists():
        write_reviews(rpath, [])
    tpath = tests_path(root)
    if not tpath.exists():
        write_tests(tpath, [])
    ppath = testplan_path(root)
    if not ppath.exists():
        write_testplan(ppath, {})
    skpath = skills_path(root)
    if not skpath.exists():
        write_skills(skpath, [])
    if not ledger_path(root).exists():
        ledger_append(
            root,
            "decision.add",
            "system",
            "bootstrap",
            f"team '{root.name}' initialised with {len(names)} agent(s)",
        )
        ledger_append(root, "ledger.export", "system", "init", "ledger seeded at bootstrap")

    public = docs_dir(root)
    public.mkdir(parents=True, exist_ok=True)
    src_docs = TEMPLATES_DIR / "Docs"
    for filename, owner in DOCS.items():
        p = public / filename
        if p.exists():
            continue
        src = src_docs / filename
        if src.exists():
            write_lf(p, src.read_text(encoding="utf-8"))
        elif filename == F_FEATURES:
            write_lf(p, render_features([], p))
        else:
            write_lf(p, f"# {filename[:-3]}\n\nOwner: {owner}\n")
    readme = root / F_MAP
    if not readme.exists():
        src = TEMPLATES_DIR / DIR_TEAM_MAP_TPL
        text = src.read_text(encoding="utf-8") if src.exists() else "# Team workspace\n"
        write_lf(
            readme,
            text.replace("{project}", str(project))
            .replace("{skill}", str(SKILL_DIR))
            .replace("{docs}", str(public)),
        )

    created = []
    roles_seen = []
    staffed = {resolve_role(n) for n in names}
    for name in names:
        role = resolve_role(name)
        scaffold_role(root, role, staffed=staffed, force=args.force)
        if role not in roles_seen:
            roles_seen.append(role)
        scaffold_instance(root, name, role, staffed=staffed, force=args.force)
        created.append(name)
    refresh_unmodified_scaffolds(root)

    if not getattr(args, "no_ui", False):
        from .. import lanedisplay

        print(f"teamwork: {lanedisplay.ensure(SKILL_DIR, host=detect_agent_host())}")

    print(f"teamwork: workspace ready at {root}")
    print(f"teamwork: global memory {gpath}")
    print("teamwork: memory + task lists are per ROLE (shared by its instances)")
    print(f"teamwork: roster {roster.get('tier', 'explicit')} - {len(names)} instance(s)")
    folded = roster.get("unstaffed") or []
    if folded:
        print("teamwork: folded lanes (no seat, no separate charter to load): " + ", ".join(folded))
    for role in roster.get("missing_required") or []:
        print(f"teamwork: WARNING the roster has no '{role}': that gate cannot be closed")
    for role in roles_seen:
        inst = instances_of(root, role)
        print(f"  - {role:16s} shared: {role_dir(root, role)}  instances: {', '.join(inst)}")
    if "ceo" not in created:
        print("teamwork: note - no 'ceo' agent directory; the CEO is the leader session.")
    roles_now = [resolve_role(n) for n in created]
    if len(instances_of(root, "reviewer")) == 1:
        print(
            "teamwork: WARNING one Reviewer instance: that one lane verifies and merges "
            "every deliverable, so the queue serialises onto it and the Reviewer is "
            "the throughput ceiling. Add reviewer-2 (and reviewer-3) so the pulse can "
            "fan reviews out and one lane's stall does not stop the gate."
        )
    for required, why in (
        ("reviewer", "nothing can pass review or be merged"),
        ("architect", "no one freezes interfaces"),
    ):
        if required not in roles_now:
            print(
                f"teamwork: WARNING no '{required}' in the roster: {why}. "
                f"Add one: init --agents ...,{required}"
            )

    try:
        cmd_agents_md(argparse.Namespace(project=str(project)))
    except SystemExit:
        pass

    if not args.no_git:
        print()
        ensure_repo(project, commit=True)
        print(
            "teamwork: code/tests/docs live in the repo and are committed;\n"
            "           .pi/ working state stays local and uncommitted."
        )
    return 0


def cmd_instance(args) -> int:
    from ..engine import (
        _instance_add,
        _instance_apply,
        _instance_list,
        _instance_prune,
        _instance_retire,
        agents_dir,
        die,
        project_root,
        role_dir,
    )

    """Every role scales: `instance add|list|retire`.

    Roles differ in what they own, not in how many lanes may serve it: any role
    can run several instances, they share the role's memory and queue, and the
    memory lease (`memory claim`) keeps exactly one of them revising it. A
    retired lane's directory is MOVED to `Runtime/Retired/<Instance>/` so its
    Artifacts/, Reports/ and WorkLog.md survive as evidence; nothing is deleted.
    """
    root = project_root(args)
    if not role_dir(root, "ceo").parent.is_dir() and not agents_dir(root).is_dir():
        die("no workspace here: run `teamwork.py init` first")
    if args.instance_cmd == "list":
        return _instance_list(root, args.json)
    if args.instance_cmd == "retire":
        return _instance_retire(root, args)
    if args.instance_cmd == "prune":
        return _instance_prune(root, args)
    if args.instance_cmd == "apply":
        return _instance_apply(root, args)
    return _instance_add(root, args)


def cmd_load(args) -> int:
    from ..engine import (
        F_GLOBAL,
        F_SHORT,
        SHORT_CAP,
        _ledger_ready_before_render,
        consolidate_agent,
        die,
        global_dir,
        instances_of,
        knowledge_path,
        knowledge_tags,
        lessons_path,
        loadable_role,
        memory_holder_line,
        memory_injected_layer,
        memorypack,
        one_line,
        parse_date,
        parse_knowledge,
        parse_lessons,
        parse_memory,
        project_root,
        rank_knowledge,
        read_memory_claim,
        refresh_unmodified_scaffolds,
        resolve_role,
        role_dir,
        unknown_role_message,
    )

    root = project_root(args)
    role = resolve_role(args.agent)
    d = role_dir(root, role)
    if not loadable_role(root, role):
        die(unknown_role_message(root, args.agent, role))
    _ledger_ready_before_render(root)
    refresh_unmodified_scaffolds(root, args.agent)
    consolidate_agent(root, role, dry_run=False, quiet=True, actor=args.agent, strict=False)
    limit = args.limit or SHORT_CAP
    entries = parse_memory(d / F_SHORT)
    entries.sort(key=lambda e: parse_date(e["last_used"]), reverse=True)
    keep = entries[:limit]
    gcount = len(parse_memory(global_dir(root) / F_GLOBAL))
    inst = instances_of(root, role)
    task = getattr(args, "task", "") or ""
    compact = bool(getattr(args, "compact", False))
    since_epoch = bool(getattr(args, "since_epoch", False))
    if since_epoch or compact:
        import hashlib
        import json

        from .. import ctxepoch
        from ..config import DIR_RUNTIME
        from ..io import atomic_write
        from ..ledger import ledger_read
        from ..names import safe_component

        live_epoch = ctxepoch.epoch()
        lessons_all = parse_lessons(lessons_path(root, role))
        open_lessons = [item for item in lessons_all if item["status"] == "open"]
        knowledge_all = parse_knowledge(knowledge_path(root))
        active_knowledge = [item for item in knowledge_all if item["status"] == "active"]
        digest_src = json.dumps(
            {
                "short": keep,
                "lessons": open_lessons,
                "knowledge": active_knowledge,
                "task": task,
            },
            sort_keys=True,
            default=str,
        )
        state_hash = hashlib.sha256(digest_src.encode("utf-8")).hexdigest()[:16]
        events = ledger_read(root)
        seq = int(events[-1].get("n") or 0) if events else 0
        wm_path = root / DIR_RUNTIME / "LoadState" / f"{safe_component(args.agent)}.json"
        if since_epoch and wm_path.is_file():
            try:
                prev = json.loads(wm_path.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                prev = {}
            if (
                isinstance(prev, dict)
                and str(prev.get("epoch") or "") == live_epoch
                and str(prev.get("hash") or "") == state_hash
                and str(prev.get("task") or "") == task
            ):
                print(
                    f"# load {args.agent}: unchanged since seq {int(prev.get('seq') or 0)} "
                    f"({live_epoch or 'no-epoch'})"
                )
                return 0
        import json

        wm_path.parent.mkdir(parents=True, exist_ok=True)
        atomic_write(
            wm_path,
            json.dumps(
                {
                    "agent": args.agent,
                    "role": role,
                    "epoch": live_epoch,
                    "seq": seq,
                    "hash": state_hash,
                    "task": task,
                },
                indent=2,
                sort_keys=True,
            )
            + "\n",
        )
        if compact:
            print(
                f"# {args.agent} ({role}): short={len(keep)}/{len(entries)} "
                f"open_lessons={len(open_lessons)} knowledge={len(active_knowledge)} "
                f"global={gcount} seq={seq} epoch={live_epoch or '-'}"
            )
            if task:
                print(memorypack.index_block(root, role, task))
            else:
                for e in keep[:5]:
                    print(f"- [{e['key'] or 'note'}] {one_line(e['body'])[:120]}")
                for item in open_lessons[:5]:
                    print(
                        f"- [{item['id']}] {one_line(item.get('rule') or item.get('mistake') or '')[:120]}"
                    )
            return 0
    short, pack = "", ""
    short_ids: set[str] = set()
    if task:
        short_items = memorypack.short_entries(root, role, task, memorypack.SHORT_INJECT_BYTES)
        short_ids = {
            str(entry.get("id") or "").strip()
            for entry in short_items
            if str(entry.get("id") or "").strip()
        }
        short, pack = memory_injected_layer(
            root,
            role,
            task,
            memorypack.injected_budget(root, role, task),
            getattr(args, "agent", "") or role,
            exclude_ids=short_ids,
        )
    print(memorypack.index_block(root, role, task))
    print(
        f"# {args.agent} (shared {role} memory): {len(keep)}/{len(entries)} entries;"
        f" shared by {', '.join(inst) or role}; global {gcount}"
    )
    claim = read_memory_claim(root, role)
    if claim:
        pen = (
            f"READ-ONLY: {memory_holder_line(claim)}; remember/touch/forget are refused"
            f" until the lease is released (`memory status {role}`), reads and `recall`"
            f" always work"
        )
    else:
        pen = (
            f"memory is free: `memory claim {role} --by {args.agent} --reason '<what you"
            f" are about to update>'` holds the pen for a multi-entry update (a single"
            f" `remember` takes it)"
        )
    print(
        f"# {pen}; long-term NOT loaded -> teamwork.py recall"
        f' "<query>" --agent {role}; global -> teamwork.py recall "<query>" --global'
    )
    print()
    display_keep = [e for e in keep if not (task and str(e.get("id") or "").strip() in short_ids)]
    for e in display_keep:
        print(
            f"- [{e['key'] or 'note'}] importance={e['importance']} uses={e['uses']}"
            f" last_used={e['last_used']}: {e['body']}"
        )
    if not keep:
        print("- (empty: this is your first task or memory was just consolidated)")
    print()
    lessons = parse_lessons(lessons_path(root, role))
    if not lessons:
        print(
            f"# Lessons: none recorded for {role} "
            f"(record one with: teamwork.py lesson add --by {args.agent} --mistake ...)"
        )
    else:
        open_lessons = [item for item in lessons if item["status"] == "open"]
        fixed = sum(1 for item in lessons if item["status"] == "fixed")
        print(
            f"# Lessons ({role}) - open mistakes to avoid: {len(open_lessons)} open,"
            f" listed in the memory index above (the rule stays in Lessons.md)"
        )
        print(f"# fixed: {fixed}; full list: teamwork.py lesson list --role {role}")

    if task:
        if short:
            print(short)
        print(
            f"# memory pack for {task} -> '{memorypack.task_query(root, role, task)}'"
            f" (budget {memorypack.PACK_BUDGET_BYTES} bytes; not the static top-10)"
        )
        print(pack)
        return 0

    knowledge = parse_knowledge(knowledge_path(root))
    if knowledge:
        active = [item for item in knowledge if item["status"] == "active"]
        superseded = sum(1 for item in knowledge if item["status"] == "superseded")
        print()
        for item in rank_knowledge(active)[:10]:
            print(
                f"- [{item['id']}] [{item['kind']}] {one_line(item['topic'])}: "
                f"{one_line(item['statement'])} (uses={item['uses']}, tags={knowledge_tags(item)})"
            )
        print(
            f"# project knowledge: {len(active)} active, {superseded} superseded; "
            f'search: teamwork.py knowledge search "<topic>"'
        )
    return 0


def cmd_map(args) -> int:
    from ..engine import (
        CODE_DIRS,
        DIR_GLOBAL,
        DOCS,
        F_DISPUTES,
        F_GLOBAL,
        F_GLOBAL_ARCHIVE,
        F_LONG,
        F_SHORT,
        F_TASKS,
        TEST_HINTS,
        disputes_path,
        docs_dir,
        instances_of,
        list_roles,
        load_providers,
        parse_disputes,
        parse_memory,
        parse_tasks,
        project_of,
        project_root,
        reap_slots,
        reporting_tree_lines,
        role_dir,
        used_slots,
    )

    """Print the workspace map + where code/tests actually live in this repo."""
    root = project_root(args)
    project = project_of(root)
    reap_slots(root)
    limits = load_providers(root)
    print(f"# Team map  ({root})")
    slots_line = " · ".join(
        f"{prov} {len(used_slots(root, prov))}/{cap}"
        for prov, cap in sorted(limits.items())
        if prov != "default"
    )
    print(f"# concurrency slots: {slots_line}")
    print(f"# committed project docs: {docs_dir(root)}")
    print()
    print("project docs (committed, one owner each, no duplicates)")
    for filename, owner in DOCS.items():
        mark = "x" if (docs_dir(root) / filename).exists() else " "
        print(f"  [{mark}] {filename:20s} owner={owner}")
    print()
    print("shared")
    for rel in (f"{DIR_GLOBAL}/{F_GLOBAL}", f"{DIR_GLOBAL}/{F_GLOBAL_ARCHIVE}"):
        mark = "x" if (root / rel).exists() else " "
        print(f"  [{mark}] {rel}  (read-only except the CEO)")
    disputes = parse_disputes(disputes_path(root))
    open_d = [d for d in disputes if d["status"] != "resolved"]
    print(
        f"  [{'x' if disputes_path(root).exists() else ' '}] {F_DISPUTES}"
        f"  open={len(open_d)}"
        + (f"  escalated={sum(1 for d in open_d if d['escalated'])}" if open_d else "")
    )
    print()
    print("reporting lines (one parent per role; the CEO is the only lane to the user)")
    print(
        "(live: a leader carries its feature and the squad attached to it; the line is ROLE_PARENT)"
    )
    for line in reporting_tree_lines(root):
        print(line)
    print()
    print("roles (shared memory + queue) and their instances (private scratch)")
    for role in list_roles(root):
        d = role_dir(root, role)
        open_tasks = [
            t
            for t in parse_tasks(d / F_TASKS)
            if t["status"] in ("todo", "doing", "blocked", "review", "selfcheck")
        ]
        s = len(parse_memory(d / F_SHORT))
        long_n = len(parse_memory(d / F_LONG))
        inst = instances_of(root, role)
        print(
            f"  {role:16s} open={len(open_tasks):2d} mem(short/long)={s}/{long_n}  "
            f"instances={len(inst)} [{', '.join(inst) or '-'}]"
        )
    print()
    print("repository layout detected")
    code = [d for d in CODE_DIRS if (project / d).is_dir()]
    tests = (
        [
            d
            for d in project.iterdir()
            if d.is_dir() and any(h in d.name.lower() for h in TEST_HINTS)
        ]
        if project.is_dir()
        else []
    )
    print(f"  code:  {', '.join(code) if code else '(none matched - inspect the repo)'}")
    print(
        f"  tests: {', '.join(sorted(p.name for p in tests)) if tests else '(none matched - inspect the repo)'}"
    )
    print("  rule:  code first, tests second, docs third; run dev/test/design in parallel.")
    return 0


def cmd_model(args) -> int:
    from ..engine import (
        cmd_model_auto,
        die,
        known_instances,
        ledger_append,
        load_model_config,
        one_line,
        pascal,
        project_root,
        resolve_role,
        resolved_model,
        save_model_config,
    )

    """`teamwork model set|get|list` - configure the LLM of each agent."""
    root = project_root(args)
    config = load_model_config(root)
    if args.model_cmd == "auto":
        return cmd_model_auto(args)
    if args.model_cmd == "set":
        import os

        from ..engine import bind_caller, caller_agent, validate_actor

        env_actor = (
            os.environ.get("TEAMWORK_AGENT") or os.environ.get("TEAMWORK_LANE_AGENT") or ""
        ).strip()
        wt_actor = caller_agent(root)
        claimed = env_actor or wt_actor or (getattr(args, "by", "") or "").strip()
        if claimed:
            bound = bind_caller(claimed, "model configurer")
            actor, arole = validate_actor(root, bound, "model configurer")
            if arole not in ("ceo", "cto"):
                die(f"only the CEO or CTO may change model settings (you are {actor}, {arole})", 2)
        provider = (args.provider or "").strip()
        model = (args.model or "").strip()
        if not provider and not model:
            die("give at least --provider or --model")
        entry = {"provider": one_line(provider), "model": one_line(model)}
        wanted = pascal(args.agent)
        instance = next(
            (i for i in known_instances(root) if pascal(i) == wanted),
            "",
        )
        if instance:
            target, key = config["agents"], instance
        else:
            target, key = config["roles"], resolve_role(args.agent)
        if not key:
            die("name an agent or a role (e.g. reviewer-1, reviewer)")
        target[key] = entry
        save_model_config(root, config)
        print(f"# model for {key}: provider={provider or '-'} model={model or '-'}")
        ledger_append(
            root, "model.set", key, provider or model, f"{provider or '-'}/{model or '-'}"
        )
        return 0
    if args.model_cmd == "get":
        decision = resolved_model(root, args.agent)
        print(
            f"# {args.agent}: provider={decision['provider'] or '-'} "
            f"model={decision['model'] or '-'} ({decision['source']})"
        )
        return 0
    rows = [(a, resolved_model(root, a)) for a in known_instances(root)]
    for agent, d in sorted(rows):
        print(
            f"- {agent:22s} provider={d['provider'] or '-':14s} "
            f"model={d['model'] or '-':22s} ({d['source']})"
        )
    if not rows:
        print("- no agents yet")
    return 0


def cmd_model_auto(args) -> int:
    from ..engine import (
        COST_REFUSAL,
        _cost_gate,
        die,
        host_default,
        json,
        ledger_append,
        load_model_config,
        project_root,
        resolve_model_plan,
        save_model_config,
    )

    """`teamwork model auto [--apply] [--json]` - a plan; switching needs a demand."""

    root = project_root(args)
    apply_change = getattr(args, "apply", False)
    allow_switch = getattr(args, "allow_switch", False)
    reason = (getattr(args, "reason", "") or "").strip()
    if allow_switch and not reason:
        die("--allow-switch requires --reason '<who asked>' so the demand is recorded")
    if apply_change and not allow_switch:
        die(
            "refusing to switch models: automatic model routing is off by default and "
            "the model the user configured in Settings.json is kept. Change it only on "
            "an explicit demand: `teamwork model auto --apply --allow-switch "
            "--reason '<who asked>'`, or pin one lane with `teamwork model set "
            "<lane> --provider ... --model ...`"
        )
    plan = resolve_model_plan(root, allow_switch=allow_switch)
    if getattr(args, "json", False):
        print(json.dumps({"command": "model.auto", **plan}, indent=2, sort_keys=True))
    else:
        print(f"# model auto (host: {plan['host']})")
        for role, entry in sorted(plan["assignments"].items()):
            origin = entry["source"] or "nowhere"
            print(f"- {role:18s} {entry['tier']:8s} {entry['model']}  (from {origin})")
        for note in plan["notes"]:
            print(f"# {note}")
    if not apply_change:
        if not getattr(args, "json", False):
            print(
                "# dry run: rerun with --apply --allow-switch --reason '<who asked>' "
                "to write these into Settings.json"
            )
        return 0
    import os

    from ..engine import bind_caller, caller_agent, validate_actor

    env_actor = (
        os.environ.get("TEAMWORK_AGENT") or os.environ.get("TEAMWORK_LANE_AGENT") or ""
    ).strip()
    wt_actor = caller_agent(root)
    claimed = env_actor or wt_actor or (getattr(args, "by", "") or "").strip()
    if claimed:
        bound = bind_caller(claimed, "model configurer")
        actor, arole = validate_actor(root, bound, "model configurer")
        if arole not in ("ceo", "cto"):
            die(f"only the CEO or CTO may apply model settings (you are {actor}, {arole})", 2)
    if not _cost_gate(root):
        die(COST_REFUSAL, 3)
    if not plan["assignments"]:
        die("nothing to apply: no model found in the environment")
    unnamed = [
        (role, entry)
        for role, entry in sorted(plan["assignments"].items())
        if not entry.get("named")
    ]
    if unnamed:
        die(
            "refusing to apply a model nobody named: "
            + ", ".join(f"{role}={entry['model']}" for role, entry in unnamed)
            + " came from the host default ("
            + (host_default()[0] or "no host variable")
            + ") and nobody priced it. Name it in TEAMWORK_MODEL_STRONG, "
            "TEAMWORK_MODEL_ECONOMY or TEAMWORK_MODEL_ALT, or use `model set`"
        )
    config = load_model_config(root)
    for role, entry in plan["assignments"].items():
        target = config["agents"] if entry.get("scope") == "agent" else config["roles"]
        record: dict = {"provider": entry["provider"], "model": entry["model"]}
        if str(entry.get("tier") or "") in ("strong", "strong-alt"):
            record["allow_premium"] = True
            record["allow_reason"] = reason
        target[role] = record
    save_model_config(root, config)
    ledger_append(
        root,
        "model.auto",
        plan["host"],
        f"{len(plan['assignments'])} lanes",
        f"strong={plan['strong'] or '-'} economy={plan['economy'] or '-'} reason={reason}",
    )
    print(f"# applied to {len(plan['assignments'])} lanes")
    return 0


def cmd_selftest(args) -> int:
    from .. import resources as _resources
    from ..engine import (
        F_CRITERIA,
        F_GLOBAL,
        F_TASKS,
        IDENTITY_DOMAIN,
        SKILL_DIR,
        TEAM_ROOT_DIR,
        TEAMS_SUBDIR,
        Path,
        _digest,
        argparse,
        cmd_init,
        gate_report,
        new_task,
        os,
        parse_tasks,
        pascal,
        role_identity,
        slugify,
        sys,
        task_file,
        tempfile,
        write_tasks,
    )
    from ..portable import pid_alive
    from ..version import __version__ as VERSION

    """Offline, no-network smoke test of this installation.

    Used by CI and by `make verify`: it checks that the bundled skill assets
    resolve, that the core helpers behave, and that a workspace can be
    initialised and read back. It writes only inside a temporary directory.
    """

    checks = []

    def check(label, fn):
        try:
            fn()
        except Exception as exc:  # noqa: BLE001
            checks.append((label, False, f"{type(exc).__name__}: {exc}"))
        else:
            checks.append((label, True, "ok"))

    def _bundle():
        wanted = (
            "SKILL.md",
            "templates/AGENTS.md",
            "roles/developer.md",
            "references/Engineering.md",
        )
        missing = [name for name in wanted if not _resources.has_asset(name)]
        if missing:
            raise AssertionError("missing bundled asset(s): " + ", ".join(missing))

    def _helpers():
        if slugify("Hello, World!") != "hello-world":
            raise AssertionError(f"slugify -> {slugify('Hello, World!')!r}")
        if pascal("product-manager") != "ProductManager":
            raise AssertionError(f"pascal -> {pascal('product-manager')!r}")
        if not role_identity("developer")[1].endswith("@" + IDENTITY_DOMAIN):
            raise AssertionError("role_identity uses the wrong domain")
        prev = "0" * 64
        if _digest(prev, {"a": 1}) == _digest(prev, {"a": 2}):
            raise AssertionError("ledger digest ignores the record body")
        if pid_alive(os.getpid()) is not True:
            raise AssertionError("pid_alive(current process) should be True")

    check("bundled skill assets", _bundle)
    check("core helpers", _helpers)

    with tempfile.TemporaryDirectory(prefix="teamwork-selftest-") as tmp:
        project = Path(tmp) / "Sample Project"
        project.mkdir()
        team = "Selftest"

        def _workspace():
            ns = argparse.Namespace(
                project=str(project),
                team=team,
                agents="ceo,developer-1,reviewer-1",
                force=False,
                no_git=True,
                no_ui=True,
                no_star=True,
            )
            if cmd_init(ns) != 0:
                raise AssertionError("init returned a non-zero exit code")
            root = project / TEAM_ROOT_DIR / TEAMS_SUBDIR / team
            for name in (
                "Roles/Developer/" + F_TASKS,
                F_CRITERIA,
                "Tests.md",
                "Global/" + F_GLOBAL,
            ):
                if not (root / name).exists():
                    raise AssertionError(f"init did not create {name}")

        check("workspace init", _workspace)

        def _task_roundtrip():
            root = project / TEAM_ROOT_DIR / TEAMS_SUBDIR / team
            path = task_file(root, "developer")
            tasks = parse_tasks(path) if path.exists() else []
            tasks.append(new_task("selftest task", priority="P0"))
            write_tasks(path, tasks, "developer")
            again = parse_tasks(path)
            if not again or again[-1]["title"] != "selftest task":
                raise AssertionError("task queue round-trip failed")

        check("task queue round-trip", _task_roundtrip)

        def _gate():
            root = project / TEAM_ROOT_DIR / TEAMS_SUBDIR / team
            report = gate_report(root)
            if "blockers" not in report or "sections" not in report:
                raise AssertionError("gate_report shape changed")
            if not report["blockers"]:
                raise AssertionError("an empty workspace should still block STOP")

        check("stop-condition gate", _gate)

    width = max(len(c[0]) for c in checks)
    for label, ok, detail in checks:
        print(f"  {'PASS' if ok else 'FAIL'}  {label.ljust(width)}  {detail}")
    failed = [c for c in checks if not c[1]]
    print()
    print(f"teamwork selftest: {len(checks) - len(failed)}/{len(checks)} checks passed")
    print(f"  version:   {VERSION}")
    print(f"  python:    {sys.version.split()[0]} ({os.name})")
    print(f"  skill:     {SKILL_DIR}")
    return 1 if failed else 0


def cmd_ui(args) -> int:
    from ..engine import SKILL_DIR, detect_agent_host, die

    """`teamwork ui install|status` - the host adapter that draws the live wave."""
    from .. import lanedisplay

    running_host = detect_agent_host()
    if args.action == "install" and running_host not in lanedisplay.SUPPORTED_HOSTS:
        die(
            f"ui install supports pi and opencode only (detected {running_host!r}); "
            "ui status stays read-only"
        )
    if args.action == "status" and running_host not in lanedisplay.SUPPORTED_HOSTS:
        print(f"# lane display missing: host {running_host!r} has no display; status is read-only")
        return 1
    target_host = args.host if running_host == "pi" else running_host
    if args.action == "install":
        state = lanedisplay.install(
            SKILL_DIR, host=target_host, skills=args.dest, dry_run=args.dry_run
        )
    else:
        state = lanedisplay.status(SKILL_DIR, host=target_host, skills=args.dest)
    if not state.ok:
        die(state.detail)
    drawn = "registered" if state.registered else "not registered"
    copied = "installed" if state.installed else "missing"
    if args.dry_run and not (state.installed and state.registered):
        registration = f" and register it in {state.settings}" if state.settings else ""
        print(f"# would write {state.target}{registration}")
        return 0
    print(f"# lane display {copied}: {state.target}")
    if state.settings is not None:
        print(f"# settings {drawn}: {state.settings}")
    if args.action == "install" and running_host == "opencode":
        print(f"# {lanedisplay.OPENCODE_CONFIG_HINT}")
    if args.action == "install":
        return 0
    return int(not state.live)


def cmd_version(args) -> int:
    from ..version import __version__ as VERSION

    """`teamwork version` / `teamwork --version`."""
    print(f"teamwork {VERSION}")
    return 0
