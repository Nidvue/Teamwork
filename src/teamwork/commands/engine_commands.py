"""All CLI command handlers extracted from engine.py (R-26).

Owner: developer. The parser and gates stay in engine.py; this module owns the
command implementations. Every handler is re-exported from engine so the CLI
and every importer keep the same public names.
"""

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


def cmd_archive(args) -> int:
    from ..engine import archive_path, archive_view_text, project_of, project_root, re, resolve_role

    root = project_root(args)
    full = bool(getattr(args, "full", False))
    path = archive_path(root)
    wanted_tasks = [
        value.strip().upper() for value in (getattr(args, "task", None) or []) if value.strip()
    ]
    if not path.exists():
        if wanted_tasks:
            for task in wanted_tasks:
                print(f"# no archive entry for {task}")
            return 0
        print(f"# no archive yet ({path.relative_to(project_of(root))})")
        print("# entries are appended automatically when a review passes")
        return 0
    text = path.read_text(encoding="utf-8")
    if wanted_tasks:
        body = text.rstrip().split("\n## ")[1:]
        matches = [
            block
            for block in body
            if any(
                re.match(
                    rf"^{re.escape(task)}(?:\s|$)",
                    block.split("\n", 1)[0].strip(),
                    re.IGNORECASE,
                )
                for task in wanted_tasks
            )
        ]
        for task in wanted_tasks:
            if not any(
                re.match(
                    rf"^{re.escape(task)}(?:\s|$)",
                    block.split("\n", 1)[0].strip(),
                    re.IGNORECASE,
                )
                for block in body
            ):
                print(f"# no archive entry for {task}")
        if not matches:
            return 0
        limit = 0 if full or args.all else args.limit
        shown = matches if not limit or len(matches) <= limit else matches[-limit:]
        print(archive_view_text("\n\n".join("## " + b.rstrip() for b in shown), full))
        return 0
    if args.agent:
        role = resolve_role(args.agent)
        blocks = text.split("\n## ")
        hits = [
            b
            for b in blocks[1:]
            if f"({role})" in b.split("\n", 1)[0] or f"({role}-" in b.split("\n", 1)[0]
        ]
        print(f"# Archived results for {role} ({path.relative_to(project_of(root))})")
        for b in hits:
            print(archive_view_text("\n## " + b.rstrip(), full))
        if not hits:
            print("- none")
        return 0
    entries = text.rstrip().split("\n## ")
    header, body = entries[0], entries[1:]
    limit = 0 if full or args.all else args.limit
    shown = body if not limit or len(body) <= limit else body[-limit:]
    out = "\n## ".join([header] + shown) if shown else header
    print(archive_view_text(out.rstrip(), full))
    if len(shown) < len(body):
        print(
            f"\n# {len(shown)} of {len(body)} entries (most recent first): "
            "`archive --all` lists them all, `archive --full` prints evidence whole"
        )
    return 0


def cmd_ask(args) -> int:
    from ..engine import (
        DIR_LOCKS,
        DIR_RUNTIME,
        QUESTION_BLOCKS,
        blocking_questions,
        die,
        find_question,
        json,
        ledger_append,
        lock,
        new_question,
        one_line,
        open_questions,
        parse_questions,
        project_root,
        question_line,
        questions_path,
        today_iso,
        validate_actor,
        write_questions,
    )

    """Record, list or answer a clarifying question with options.

    The store exists so an ambiguity becomes a decision a person makes, not a
    guess a model makes. ``ask add`` refuses fewer than two options - a question
    with one answer is a request for permission, and it invites the team to
    answer itself - and a ``blocks`` question holds ``loop`` at CONTINUE until
    ``ask answer`` records a choice.
    """
    root = project_root(args)
    path = questions_path(root)
    if args.ask_cmd == "list":
        items = parse_questions(path)
        if not getattr(args, "all", False):
            items = open_questions(items)
        if getattr(args, "json", False):
            for item in items:
                print(json.dumps(item, sort_keys=True))
            return 0
        if not items:
            print("# no open questions")
            return 0
        for item in items:
            print(question_line(item))
            for index, option in enumerate(item.get("options") or [], start=1):
                mark = " *" if str(index) == str(item.get("recommend")) else ""
                print(f"    {index}. {option}{mark}")
        return 0
    if args.ask_cmd == "gate":
        blocked = blocking_questions(parse_questions(path))
        if not blocked:
            print("# questions gate: no blocking question is open")
            return 0
        print(f"# questions gate: {len(blocked)} blocking question(s) open")
        for item in blocked:
            print(f"- {question_line(item)}")
        return 1
    if args.ask_cmd == "add":
        actor, _role = validate_actor(root, args.by, "question author")
        text = (args.question or "").strip()
        if not text:
            die("ask add needs --question '<the ambiguity in one line>'", 2)
        options = [one_line(value) for value in (args.option or []) if one_line(value)]
        if len(options) < 2:
            die(
                "ask add needs at least two --option values: a question with one "
                "answer is a request for permission, and the team would answer it "
                "itself instead of asking the user",
                2,
            )
        if len(options) > 5:
            die("ask add takes at most five --option values: narrow the choice", 2)
        recommend = int(getattr(args, "recommend", 0) or 0)
        if recommend and not (1 <= recommend <= len(options)):
            die(f"--recommend {recommend} is outside the {len(options)} option(s)", 2)
        blocks = (getattr(args, "blocks", "") or "intake").strip().lower()
        if blocks not in QUESTION_BLOCKS:
            die(f"--blocks must be one of {', '.join(QUESTION_BLOCKS)}", 2)
        with lock(root / DIR_RUNTIME / DIR_LOCKS / "questions.lock"):
            items = parse_questions(path)
            item = new_question(text, options, blocks, recommend, actor)
            items.append(item)
            write_questions(path, items)
        ledger_append(
            root,
            "ask.add",
            actor,
            item["id"],
            f"[blocks={item['blocks']}] {one_line(text)[:90]} ({len(options)} options)",
        )
        print(f"teamwork: opened {question_line(item)}")
        print(
            "          answer it with: teamwork.py ask answer "
            + item["id"]
            + " --choice N --by <you>"
        )
        return 0
    if args.ask_cmd == "answer":
        actor, _role = validate_actor(root, args.by, "answerer")
        with lock(root / DIR_RUNTIME / DIR_LOCKS / "questions.lock"):
            items = parse_questions(path)
            index = find_question(items, args.handle)
            if index is None:
                die(f"no question '{args.handle}'", 2)
            item = items[index]
            if item["status"] != "open":
                die(f"{item['id']} is already {item['status']}", 2)
            choice = str(getattr(args, "choice", "") or "").strip()
            if not choice.isdigit() or not (1 <= int(choice) <= len(item["options"])):
                die(
                    f"--choice must be 1..{len(item['options'])}: "
                    + "; ".join(f"{i}. {opt}" for i, opt in enumerate(item["options"], start=1)),
                    2,
                )
            item["status"] = "answered"
            item["answered_by"] = actor
            item["answered"] = today_iso()
            item["choice"] = choice
            item["note"] = one_line(getattr(args, "note", "") or "")
            write_questions(path, items)
        ledger_append(
            root,
            "ask.answer",
            actor,
            item["id"],
            f"choice {item['choice']}: {item['options'][int(item['choice']) - 1][:90]}",
        )
        print(
            f"teamwork: answered {item['id']} by {actor} -> "
            f"{item['choice']}. {item['options'][int(item['choice']) - 1]}"
        )
        return 0
    die(f"unknown ask command '{args.ask_cmd}'")
    return 2


def cmd_attention(args) -> int:
    from ..engine import (
        DIR_LOCKS,
        DIR_RUNTIME,
        _task_exists,
        attention_line,
        attention_path,
        die,
        find_attention,
        ledger_append,
        lock,
        new_attention,
        one_line,
        open_attention,
        parse_attention,
        project_root,
        today_iso,
        validate_actor,
        write_attention,
    )

    """Record, list or resolve an item that needs a person."""
    root = project_root(args)
    path = attention_path(root)
    if args.attention_cmd == "list":
        for item in open_attention(parse_attention(path)):
            print(attention_line(item))
        return 0
    if args.attention_cmd == "add":
        actor, _role = validate_actor(root, args.by, "attention author")
        text = (args.text or "").strip()
        if not text:
            die("attention add needs --text '<what a person must answer or grant>'")
        named = (args.task or "").strip().upper()
        if named and not _task_exists(root, named):
            die(
                f"no task '{args.task}' in any role queue: the id is what releases that "
                "task in `stage`, so it must exist - drop --task for an item that names "
                "no task"
            )
        with lock(root / DIR_RUNTIME / DIR_LOCKS / "attention.lock"):
            items = parse_attention(path)
            item = new_attention(text, args.kind, actor, named)
            items.append(item)
            write_attention(path, items)
        ledger_append(
            root,
            "attention.add",
            actor,
            item["id"],
            f"[{item['kind']}]"
            + (f" {item['task']}" if item["task"] else "")
            + f" {one_line(text)[:90]}",
        )
        print(f"teamwork: opened {attention_line(item)}")
        return 0
    actor, _role = validate_actor(root, args.by, "resolver")
    if args.attention_cmd != "resolve":
        die(f"unknown attention command '{args.attention_cmd}'")
    resolution = (getattr(args, "resolution", "") or "").strip()
    if not resolution:
        die("attention resolve needs --resolution '<what the person decided>'")
    with lock(root / DIR_RUNTIME / DIR_LOCKS / "attention.lock"):
        items = parse_attention(path)
        index = find_attention(items, args.id)
        if index is None:
            die(f"no attention item '{args.id}'")
        item = items[index]
        if item["status"] != "open":
            die(f"{item['id']} is already {item['status']} (by {item['resolved_by'] or '-'})")
        item["status"] = "resolved"
        item["resolved_by"] = actor
        item["resolved"] = today_iso()
        item["resolution"] = one_line(resolution)
        write_attention(path, items)
    ledger_append(root, "attention.resolve", actor, item["id"], one_line(resolution)[:120])
    print(f"teamwork: resolved {item['id']} by {actor}: {item['resolution']}")
    return 0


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


def cmd_branch(args) -> int:
    from ..engine import (
        DEFAULT_BASE,
        DIR_LOCKS,
        DIR_RUNTIME,
        Path,
        _find_task_anywhere,
        _link_toolchain,
        _safe_ref,
        _worktree_registered,
        branch_exists,
        branch_merged,
        branch_name,
        check_claimant,
        current_branch,
        die,
        find_task,
        gate_identity,
        is_git_repo,
        lane_worktree,
        ledger_append,
        list_roles,
        lock,
        parse_tasks,
        pascal,
        project_of,
        project_root,
        resolve_role,
        run_git,
        task_file,
        team_relative,
        today_iso,
        validate_actor,
        work_repo,
        write_tasks,
    )

    root = project_root(args)
    project = project_of(root)
    here = work_repo(root)
    if not is_git_repo(project):
        die("not a git repository: run `teamwork.py repo`")

    if args.branch_cmd == "list":
        print(f"# Branches ({project})")
        r = run_git(project, "branch", "--format=%(refname:short)")
        print(r.stdout.rstrip() or "  (none)")
        print()
        print("# task -> branch -> PR -> state")
        rows = 0
        for role in list_roles(root):
            for t in parse_tasks(task_file(root, role)):
                if not t.get("branch"):
                    continue
                state = "merged" if branch_merged(project, t["branch"]) else "open"
                print(
                    f"- {role} {t['id']} {t['branch']} pr={t.get('pr') or '-'} "
                    f"{t.get('status')} ({state}) by {t.get('claimed_by') or '-'}"
                )
                rows += 1
        if not rows:
            print("- none")
        return 0

    task, task_path, task_role, _idx = _find_task_anywhere(root, args.task, args.agent)
    if task is None:
        die(f"no task '{args.task}' on the {resolve_role(args.agent)} queue")
    actor, arole = validate_actor(root, args.agent, "branch owner")
    if arole != task_role:
        die(f"{actor} is {arole}, but {task['id']} belongs to the {task_role} queue")
    if task.get("claimed_by") and pascal(task["claimed_by"]) != pascal(actor):
        if pascal(actor) != pascal(task_role):
            die(
                f"{task['id']} is already claimed by {task['claimed_by']}; "
                f"{actor} cannot start a branch for it. Reclaim it deliberately "
                f"(`task reclaim {task_role} {task['id']} --as {actor} --reason ...`)."
            )
    args.agent = actor
    base = args.base or DEFAULT_BASE
    if not branch_exists(project, base):
        base = current_branch(project) or "HEAD"
    branch = task.get("branch") or branch_name(args.agent, task["id"], task["title"])
    if not branch_exists(project, branch):
        branch = _safe_ref(project, branch)
        r = run_git(project, "branch", branch, base)
        if r.returncode != 0:
            die(f"could not create {branch} from {base}: {r.stderr.strip()}")

    worktree_note = ""
    worktree_abs = ""
    shared_reason = ""
    if not getattr(args, "shared", False):
        wt = lane_worktree(root, args.agent, task["id"])
        wt.parent.mkdir(parents=True, exist_ok=True)
        if not _worktree_registered(project, wt):
            r = run_git(project, "worktree", "add", "--", str(wt), branch)
            if r.returncode != 0:
                die(f"worktree add failed for {branch}: {r.stderr.strip()}")
        from ..gitutil import relative_gitfile

        relative_gitfile(wt)
        _link_toolchain(project, wt)
        worktree_note = team_relative(root, wt)
        worktree_abs = str(wt)
    else:
        shared_reason = (getattr(args, "reason", "") or "").strip() or str(
            task.get("shared_reason") or ""
        ).strip()
        if not shared_reason:
            die(
                f"refusing --shared for {task['id']}: its own worktree is the default and "
                "the shared checkout is the exception (D-20261117-CEO-2 a).\n"
                "  A worktree cannot be isolated from a peer's uncommitted work, so the"
                " exception is recorded on the task, not assumed:\n"
                f"  teamwork.py branch start --agent {args.agent} --task {task['id']} "
                "--shared --reason '<why this task cannot work in its own worktree>'",
                2,
            )
        print(
            f"# shared checkout: {args.agent} works in the main checkout for {task['id']}."
            "\n#   --shared is the exception, not the rule: two lanes in one tree commit"
            " on each other's branches."
            f"\n#   reason recorded on the task: {shared_reason}"
        )
        r = run_git(here, "checkout", branch)
        if r.returncode != 0:
            die(f"could not switch to {branch} in {here}: {r.stderr.strip()}")

    gate, _command = gate_identity(root, Path(worktree_abs) if worktree_abs else project)

    with lock(root / DIR_RUNTIME / DIR_LOCKS / f"role-{task_role}.lock"):
        tasks = parse_tasks(task_path)
        idx = find_task(tasks, task["id"])
        tasks[idx]["branch"] = branch
        tasks[idx]["base"] = base
        tasks[idx]["gate"] = gate
        if worktree_note:
            tasks[idx]["worktree"] = worktree_note
        if shared_reason:
            tasks[idx]["shared_reason"] = shared_reason
        tasks[idx]["claimed_by"] = tasks[idx].get("claimed_by") or check_claimant(
            root, args.agent, "claim", task_role
        )
        if tasks[idx]["status"] == "todo":
            tasks[idx]["status"] = "doing"
        tasks[idx]["updated"] = today_iso()
        write_tasks(task_path, tasks, task_role)

    ledger_append(
        root,
        "branch.start",
        args.agent,
        task["id"],
        f"{branch} from {base}"
        + (f" (worktree {worktree_note})" if worktree_note else "")
        + (f" gate {gate}" if gate else ""),
        "",
        task_role,
    )
    print(f"# branch {branch} for {args.agent} on {task['id']} ({task_role})")
    print(f"#   commit: teamwork.py commit --role {task_role} --task {task['id']} ...")
    if worktree_note:
        print(f"#   worktree: {worktree_abs}")
    print(f"#   submit: teamwork.py pr open --agent {args.agent} --task {task['id']}")
    return 0


def cmd_code_scanning(args) -> int:
    from ..engine import (
        OFFLINE_SCAN,
        SCAN_BLOCKING,
        UNREADABLE_SCAN,
        _scan_alerts,
        argparse,
        cmd_task_add,
        parse_tasks,
        project_of,
        project_root,
        scan_owner,
        task_file,
    )

    """Read the forge's code-scanning alerts and route each one to its owner.

    A red alert on the default branch is a known defect in the shipped revision,
    so this is a release gate: the Release Engineer reads it, and the role that
    owns the file receives the fix as a task. ``--commit`` does the routing
    (one task per (owner, rule, path)); without it the plan is printed only.
    """
    root = project_root(args)
    project = project_of(root)
    alerts, provenance = _scan_alerts(project, args.limit, args.full)
    print(f"# code scanning ({provenance})")
    if provenance.startswith(OFFLINE_SCAN):
        print(f"- skipped: {provenance}")
        print("# the release gate is UNVERIFIED; rerun without TEAMWORK_OFFLINE")
        return 2
    if provenance.startswith(UNREADABLE_SCAN):
        print(f"- cannot verify: {provenance}")
        print("# the release gate is UNVERIFIED for this revision; fix the read first")
        return 2
    if not alerts:
        print("- no open alert")
        return 0
    blocking = [a for a in alerts if str(a.get("severity") or "").lower() in SCAN_BLOCKING]
    plan: dict[tuple, dict] = {}
    for alert in alerts:
        path = str(alert.get("path") or "")
        role = scan_owner(path)
        severity = str(alert.get("severity") or "?")
        where = f"{path}:{alert.get('line') or '?'}" if path else "?"
        print(f"- #{alert.get('number')} [{severity}] {alert.get('rule')} {where} -> {role}")
        if args.full and alert.get("description"):
            print(f"    {alert['description']}")
        key = (role, str(alert.get("rule") or ""), path)
        plan.setdefault(
            key,
            {
                "role": role,
                "rule": str(alert.get("rule") or ""),
                "path": path,
                "severity": severity,
                "numbers": [],
            },
        )["numbers"].append(alert.get("number"))
    if not args.commit:
        if blocking:
            print(
                f"# {len(blocking)} blocking alert(s): route them with"
                " `code-scanning --commit` before the next push"
            )
        else:
            print(f"# {len(alerts)} open alert(s), none blocking")
        return 1 if blocking else 0
    filed = 0
    for (role, rule, path), item in sorted(plan.items()):
        title = f"Code scanning: {rule} in {path or '(whole repo)'}"
        numbers = ",".join(f"#{n}" for n in item["numbers"] if n)
        body = (
            f"Code scanning alert(s) {numbers} on the default branch.\n"
            f"rule: {rule}\nseverity: {item['severity']}\nfile: {path}\n"
            f"read again with: teamwork.py code-scanning\n"
            f"close by fixing the code, or by a recorded false-positive triage signed"
            f" by the Security Auditor (never silently);"
            f" the Release Engineer re-reads the forge after the push."
        )
        priority = "P0" if item["severity"].lower() in SCAN_BLOCKING else "P2"
        before = len(parse_tasks(task_file(root, role)))
        cmd_task_add(
            argparse.Namespace(
                project=str(project),
                team=getattr(args, "team", ""),
                agent=role,
                title=title,
                priority=priority,
                shared=numbers,
                deps="",
                tags="security,code-scanning",
                status="todo",
                body=body,
                evidence=provenance,
                no_review=False,
                claimed_by="",
                bug=False,
            )
        )
        after = len(parse_tasks(task_file(root, role)))
        if after > before:
            filed += 1
    print(f"# filed {filed} code-scanning task(s) across {len(plan)} file(s)")
    print("teamwork: the Release Engineer owns the gate; the file owner fixes it")
    return 1 if blocking else 0


def cmd_commit(args) -> int:
    from ..engine import (
        DEFAULT_BASE,
        DIR_LOCKS,
        DIR_RUNTIME,
        _find_task_anywhere,
        _git_author,
        _primary_checkout_dirty,
        area_plan_note,
        build_commit_message,
        check_area,
        current_branch,
        die,
        ensure_lfs,
        find_task,
        git_timeout,
        is_binary_content,
        is_git_repo,
        ledger_append,
        lfs_text_mismatch,
        lfs_tracked,
        list_roles,
        lock,
        one_line,
        parse_tasks,
        pinned_identity_env,
        project_of,
        project_root,
        resolve_role,
        run_git,
        slugify,
        subprocess,
        task_commit_identity,
        task_file,
        task_worktree,
        today_iso,
        work_repo,
        write_tasks,
    )

    """Stage, LFS-track and commit a coherent change-set with the fixed style."""
    root = project_root(args)
    project = work_repo(root)
    if not is_git_repo(project):
        die("not a git repository here: run `teamwork.py repo` first")
    dirty_primary = _primary_checkout_dirty(root, project)
    if dirty_primary:
        die(
            f"refusing to commit work in {project}: the primary checkout "
            f"{project_of(root)} has uncommitted path(s): "
            + ", ".join(dirty_primary)
            + ". A records pass stages what it finds there, so one lane's "
            "edit can land in another lane's commit. Commit or clean those "
            "paths first, or commit on the primary checkout deliberately.",
            2,
        )

    raw_area = getattr(args, "area", None) or ""
    area = check_area(raw_area, 2) if raw_area else ""

    base = DEFAULT_BASE
    here = current_branch(project)
    role = resolve_role(args.role or "developer")
    known_roles = list_roles(root)
    if known_roles and role not in known_roles:
        die(
            f"unknown role '{args.role}' for the commit identity. Known roles: "
            f"{', '.join(known_roles)}"
        )
    if args.task:
        t_role = role
        path_t = task_file(root, t_role)
        if find_task(parse_tasks(path_t), args.task) is None:
            die(
                f"no task '{args.task}' on the {t_role} queue, so this commit would "
                f"be attributed to a role that does not own the work. Commit it as "
                f"the owning role, or drop --task.",
                2,
            )
        task, _p, _r, _i = _find_task_anywhere(root, args.task, t_role)
        if task and task.get("branch") and here != task["branch"] and not args.allow_main:
            die(
                f"you are on branch '{here}' but {task['id']} belongs to "
                f"'{task['branch']}'. Switch branches before committing "
                "(one task, one branch).",
                2,
            )
        recorded_tree = task_worktree(root, task or {})
        if recorded_tree is not None and recorded_tree.is_dir() and project != recorded_tree:
            die(
                f"{task['id']} owns the worktree {recorded_tree}, but this commit runs in "
                f"{project}. Work happens in the task's own tree: two lanes in one checkout "
                "commit on each other's branches, and the evidence names a tree the "
                "reviewer cannot read.\n"
                f"  cd {recorded_tree}   # then run the same command there\n"
                "  or start the task in the shared checkout deliberately:\n"
                "    teamwork.py branch start --agent <you> --task <T-id> --shared",
                2,
            )
    if here == base and not args.allow_main:
        die(
            f"refusing to commit directly on '{base}'. main only receives merges "
            "performed by the Reviewer.\n"
            "  start a branch for this task first:\n"
            "    teamwork.py branch start --agent <you> --task <T-id>\n"
            "  or merge through the Reviewer:\n"
            "    teamwork.py pr open ... then the Reviewer's pass merges it",
            2,
        )

    name, email = task_commit_identity(role, project_of(root))
    identity_env = pinned_identity_env(name, email)
    would_author = _git_author(project, identity_env)
    if would_author != (name, email):
        die(
            f"refusing to commit: git would author it as {would_author[0]} "
            f"<{would_author[1]}>, which is not the identity this command pins "
            f"({name} <{email}>). The commit identity is pinned for this command, so "
            "a mismatch means git ignored the environment; run `git var "
            "GIT_AUTHOR_IDENT` here and check for a wrapper that rewrites "
            "GIT_AUTHOR_*.",
            2,
        )

    meta = {
        "type": args.type,
        "area": area,
        "task": args.task,
        "goal": args.goal,
        "deliverable": args.deliverable,
        "why": args.why,
        "status": args.status,
        "result": args.result,
        "docs": args.docs,
        "refs": args.refs,
    }
    if not meta["goal"]:
        die("--goal is required: what were you asked to achieve?")
    if not meta["deliverable"]:
        die("--deliverable is required: what did you produce?")
    if not meta["status"]:
        die("--status is required: the actual state (implemented/reviewed/tested/blocked)")
    if not meta["result"]:
        die(
            "--result is required: the observed outcome, e.g. "
            "'go test ./... @a1b2c3 -> ok 53 tests'"
        )
    if not meta["why"]:
        die("--why is required: why this change is the right one")

    message = build_commit_message(role, meta)

    ensure_lfs(project, quiet=True)
    if args.paths:
        paths = [x.strip() for x in args.paths.split(",") if x.strip()]
        adds = [["git", "-C", str(project), "add", "--", p] for p in paths]
    elif args.all:
        adds = [["git", "-C", str(project), "add", "-A"]]
    else:
        die("pass --paths a,b or --all to stage the change-set")

    if args.dry_run:
        print(f"# identity: {name} <{email}>")
        print(f"# staging: {' '.join(adds[0])}")
        print("--- commit message ---")
        print(message.rstrip())
        return 0

    for cmd in adds:
        r = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=git_timeout(),
        )
        if r.returncode != 0:
            die(f"git add failed: {r.stderr.strip()}")
    staged = run_git(project, "diff", "--cached", "--name-only").stdout.strip()
    if not staged:
        print("teamwork: nothing staged; nothing to commit")
        return 0
    if args.check_lfs:
        big = []
        for line in staged.splitlines():
            fp = project / line
            try:
                if (
                    fp.is_file()
                    and fp.stat().st_size > args.lfs_threshold
                    and is_binary_content(fp)
                    and not lfs_tracked(project, line)
                ):
                    big.append(f"{line} ({fp.stat().st_size // 1024} KiB)")
            except OSError:
                pass
        if big:
            die(
                "refusing to commit large unstaged-in-LFS file(s):\n  "
                + "\n  ".join(big)
                + "\n  add a pattern to .gitattributes (teamwork.py repo) or raise"
                " --lfs-threshold",
                2,
            )
        mismatched = [line for line in staged.splitlines() if lfs_text_mismatch(project, line)]
        if mismatched:
            die(
                "refusing to commit text file(s) that .gitattributes routes into Git "
                "LFS:\n  "
                + "\n  ".join(mismatched)
                + "\n  this file is text but a LFS pattern captures its name; LFS is "
                "for binaries, and a document in LFS is unreadable without a client."
                "\n  drop the pattern from .gitattributes, or make the content binary.",
                2,
            )

    r = run_git(
        project,
        "-c",
        f"user.name={name}",
        "-c",
        f"user.email={email}",
        "commit",
        "-F",
        "-",
        timeout=git_timeout(),
        env=identity_env,
        stdin_text=message,
    )
    if r.returncode != 0:
        die(f"git commit failed: {r.stderr.strip()}")
    sha = run_git(project, "rev-parse", "--short", "HEAD").stdout.strip()
    landed = run_git(project, "log", "-1", "--format=%an <%ae>").stdout.strip()
    if landed != f"{name} <{email}>":
        die(
            f"commit {sha} landed authored by {landed}, not {name} <{email}>. A hook "
            "or config rewrote the author; amend it as the acting role before "
            "pushing:\n"
            f"  git -c user.name={name} -c user.email={email} commit --amend "
            "--reset-author --no-edit",
            2,
        )
    print(f"teamwork: committed {sha} as {landed}")
    print(f"          {message.splitlines()[0]}")
    print(f"          files: {len(staged.splitlines())}")
    note = area_plan_note(root, area)
    if note:
        print(note)

    detail = f"{message.splitlines()[0]} | {len(staged.splitlines())} file(s) {sha}"
    if meta.get("result"):
        detail += f" | {one_line(meta['result'])}"
    ledger_append(
        root,
        "commit",
        name,
        args.task or "commit",
        detail,
        sha,
    )
    if args.task:
        role_with_task = resolve_role(role)
        path = task_file(root, role_with_task)
        with lock(root / DIR_RUNTIME / DIR_LOCKS / f"role-{role_with_task}.lock"):
            tasks = parse_tasks(path)
            idx = find_task(tasks, args.task)
            if idx is not None:
                if area:
                    tasks[idx]["area"] = slugify(area, 24)
                prev = tasks[idx].get("evidence", "")
                entry = f"commit {sha}"
                tasks[idx]["evidence"] = f"{prev}; {entry}" if prev else entry
                tasks[idx]["updated"] = today_iso()
                write_tasks(path, tasks, role_with_task)
                print(f"          recorded commit {sha} on {tasks[idx]['id']}")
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


def cmd_coordination(args) -> int:
    from ..engine import _coordination_print, coordination_report, json, ledger_append, project_root

    """`teamwork coordination [--strict] [--json] [--commit]` - health, not ceremony."""

    root = project_root(args)
    report = coordination_report(root)
    if getattr(args, "json", False):
        print(json.dumps({"command": "coordination", **report}, indent=2, sort_keys=True))
    else:
        _coordination_print(report, root)
    counts = {key: 0 for key in ("high", "medium", "low")}
    for finding in report["findings"]:
        counts[finding["severity"]] += 1
    if getattr(args, "commit", False):
        ledger_append(
            root,
            "coordination.check",
            "ceo",
            "",
            f"{counts['high']} high / {counts['medium']} medium / {counts['low']} low finding(s)",
        )
    if getattr(args, "strict", False) and counts["high"]:
        return 1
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


def cmd_ledger(args) -> int:
    from ..engine import (
        _ledger_valid,
        cmd_ledger_cut,
        cmd_ledger_repair,
        ledger_export,
        ledger_path,
        ledger_read,
        ledger_verify,
        pascal,
        project_root,
        team_root_or_die,
    )

    root = project_root(args)
    if args.ledger_cmd == "cut":
        return cmd_ledger_cut(args)
    if args.ledger_cmd == "repair":
        return cmd_ledger_repair(args)
    if args.ledger_cmd == "resign":
        return cmd_ledger_resign(args)

    if args.ledger_cmd == "verify":
        problems = ledger_verify(
            team_root_or_die(root), reconcile=getattr(args, "reconcile", False)
        )
        records = ledger_read(root)
        valid = _ledger_valid(records)
        print(f"# Ledger verify ({ledger_path(root)})")
        print(f"# records: {len(valid)} | head: {valid[-1]['hash'][:16] if valid else '-'}")
        if problems:
            for p in problems:
                print(f"- PROBLEM {p}")
            print("# the trail has been altered or truncated")
            return 1
        print("- chain intact, every digest matches")
        return 0

    if args.ledger_cmd == "export":
        return ledger_export(root, args)

    if args.ledger_cmd == "show":
        records = ledger_read(root)
        if args.action:
            records = [r for r in records if r.get("action", "").startswith(args.action)]
        if args.actor:
            records = [r for r in records if pascal(r.get("actor", "")) == pascal(args.actor)]
        if args.target:
            records = [
                r for r in records if args.target.upper() in str(r.get("target", "")).upper()
            ]
        tail = records[-args.tail :] if args.tail else records
        print(f"# Ledger ({len(records)} match, showing {len(tail)})")
        for r in tail:
            print(
                f"- {r.get('ts', '')} #{int(r.get('n') or 0):04d} "
                f"{r.get('action', '?'):16s} "
                f"{r.get('actor', '-'):16s} {r.get('target', '-'):10s} "
                f"{r.get('detail', '')}"
            )
        return 0

    return 0


def cmd_ledger_cut(args) -> int:
    import os

    from ..engine import (
        DIR_LOCKS,
        DIR_RUNTIME,
        atomic_write,
        die,
        ledger_append,
        ledger_head_path,
        ledger_path,
        ledger_read,
        ledger_signatures_path,
        lock,
        project_root,
        require_reason,
        shutil,
        validate_actor,
    )

    """Declare a fresh cut: preserve the current trail and seed a new chain."""

    root = project_root(args)
    actor, arole = validate_actor(root, args.by, "cutter")
    if arole != "ceo" and not args.force:
        die(
            f"only the CEO may declare a ledger cut (you are {actor}). A cut changes "
            "the chain every reader and the audit manifest bind to; use --force <reason> "
            "to override deliberately.",
            2,
        )
    if args.force:
        args.force = require_reason(args.force, "declaring a ledger cut")
    path = ledger_path(root)
    if not path.exists():
        die("no ledger to cut")
    with lock(root / DIR_RUNTIME / DIR_LOCKS / "ledger.lock"):
        records = ledger_read(root)
        if not records:
            die("the ledger is empty: there is nothing to preserve")
        head = records[-1].get("hash", "")
        suffix = 2
        while (root / f"Ledger.cut{suffix}.jsonl").exists():
            suffix += 1
        preserved = root / f"Ledger.cut{suffix}.jsonl"
        shutil.copy2(path, preserved)
        head_path = ledger_head_path(root)
        if head_path.exists():
            shutil.copy2(head_path, root / DIR_RUNTIME / f"LedgerHead.cut{suffix}.json")
        sig_path = ledger_signatures_path(root)
        if sig_path.exists():
            shutil.copy2(sig_path, root / f"Ledger.signatures.cut{suffix}.jsonl")
            atomic_write(sig_path, "")
            try:
                os.chmod(sig_path, 0o600)
            except OSError:
                pass
        atomic_write(path, "")
        head_path.unlink(missing_ok=True)
        ledger_append(
            root,
            "ledger.cut",
            actor,
            preserved.name,
            f"cut {suffix + 1} declared: {len(records)} record(s) preserved at "
            f"{preserved.name} with head {head[:12]}; {args.reason}"
            + (f" FORCED: {args.force}" if args.force else ""),
            _locked=True,
        )
    print(f"# preserved {len(records)} record(s) at {preserved} (head {head[:12]})")
    print(f"# new chain seeded at {path} with the ledger.cut record by {actor}")
    return 0


def cmd_ledger_repair(args) -> int:
    from ..engine import (
        DIR_LOCKS,
        DIR_RUNTIME,
        _ledger_repair_locked,
        die,
        ledger_path,
        lock,
        project_root,
        require_reason,
        validate_actor,
    )

    """Repair a torn tail: drop unreadable/partial trailing lines and log it."""
    root = project_root(args)
    actor, arole = validate_actor(root, args.by, "repairer")
    if arole not in ("ceo", "reviewer") and not args.force:
        die(
            f"only the CEO or a Reviewer may repair the audit trail (you are "
            f"{actor}). Use --force <reason> to override."
        )
    if args.force:
        args.force = require_reason(args.force, "repairing the audit trail")
    if not ledger_path(root).exists():
        die("no ledger to repair")
    with lock(root / DIR_RUNTIME / DIR_LOCKS / "ledger.lock"):
        return _ledger_repair_locked(args, root, actor)


def _resign_entries(path) -> list[dict]:
    import json

    from ..engine import die

    if not path.is_file():
        die(f"no signature sidecar at {path}: there is nothing to re-sign", 2)
    entries = []
    for number, line in enumerate(
        path.read_text(encoding="utf-8", errors="replace").splitlines(), 1
    ):
        if not line.strip():
            continue
        try:
            entry = json.loads(line)
        except ValueError:
            die(f"signed ledger sidecar line {number} is unreadable; nothing was re-signed", 2)
        if not isinstance(entry, dict) or not isinstance(entry.get("payload"), str):
            die(f"signed ledger sidecar line {number} has no payload; nothing was re-signed", 2)
        entries.append(entry)
    return entries


def cmd_ledger_resign(args) -> int:
    """Re-sign every signature in the sidecar under the configured key."""
    import collections
    import json
    import os

    from .. import ledgersign
    from ..engine import (
        DIR_LOCKS,
        DIR_RUNTIME,
        _ledger_key,
        atomic_write,
        die,
        ledger_append,
        ledger_path,
        ledger_signatures_path,
        ledger_verify,
        lock,
        project_root,
        validate_actor,
    )

    root = project_root(args)
    key = _ledger_key()
    if key is None:
        die(
            "teamwork.py ledger resign needs a signing key: export the variable named by "
            "TEAMWORK_LEDGER_KEY_ENV in the shell; never commit it",
            2,
        )
    old_key_env = (getattr(args, "old_key_env", "") or "").strip()
    old_key: bytes | None = None
    if old_key_env:
        old_raw = os.environ.get(old_key_env) or ""
        if not old_raw:
            die(
                f"teamwork.py ledger resign: --old-key-env {old_key_env} is unset or empty; "
                "nothing was re-signed",
                2,
            )
        old_key = old_raw.encode("utf-8")
    actor = "system"
    if getattr(args, "by", ""):
        actor, arole = validate_actor(root, args.by, "resigner")
        if arole != "ceo":
            die(
                f"only the CEO may re-sign the ledger sidecar (you are {actor}, {arole}); "
                "nothing was re-signed",
                2,
            )
    path = ledger_signatures_path(root)
    ledger_file = ledger_path(root)
    with lock(root / DIR_RUNTIME / DIR_LOCKS / "ledger.lock"):
        entries = _resign_entries(path)
        ledger_lines = (
            [
                ln
                for ln in ledger_file.read_text(encoding="utf-8", errors="replace").splitlines()
                if ln.strip()
            ]
            if ledger_file.exists()
            else []
        )
        available = collections.Counter(ledger_lines)
        for number, entry in enumerate(entries, 1):
            payload = entry["payload"]
            if available.get(payload, 0) <= 0:
                die(
                    f"signed ledger sidecar line {number} payload does not match "
                    "Ledger.jsonl 1-to-1; nothing was re-signed",
                    2,
                )
            available[payload] -= 1
        if old_key is not None:
            for number, entry in enumerate(entries, 1):
                if not ledgersign.verify_line(entry, old_key):
                    die(
                        f"signed ledger sidecar line {number} failed verification under "
                        f"{old_key_env}; nothing was re-signed",
                        2,
                    )
        text = "".join(
            json.dumps(
                ledgersign.sign_line(entry["payload"], key), ensure_ascii=False, sort_keys=True
            )
            + "\n"
            for entry in entries
        )
        atomic_write(path, text)
        try:
            os.chmod(path, 0o600)
        except OSError:
            pass
        ledger_append(
            root,
            "ledger.resign",
            actor,
            "",
            f"re-signed {len(entries)} signature(s)",
            _locked=True,
        )
        problems = ledger_verify(root, _locked=True)
    if problems:
        for problem in problems:
            print(f"- PROBLEM {problem}")
        print("# the trail has been altered or truncated")
        return 1
    print(f"# ledger resign: re-signed {len(entries)} signature(s); verification passed")
    return 0


def cmd_links(args) -> int:
    from ..engine import link_report, project_root, work_repo

    root = project_root(args)
    project = work_repo(root)
    rep = link_report(project, root)
    issues = len(rep["broken"]) + len(rep["external_bad"]) + len(rep["bare"])
    if not args.no_reciprocity:
        issues += len(rep["missing_back"])
    print(f"# Link check ({project})")
    print(f"# {len(rep['files'])} markdown file(s), {rep['links']} internal link(s)")
    print()
    print("## broken internal links")
    for rel, label, target, why in rep["broken"]:
        print(f"- {rel}: [{label}]({target}) - {why}")
    if not rep["broken"]:
        print("- none")
    print()
    print("## external links that are not valid direct URLs")
    for rel, label, target in rep["external_bad"]:
        print(f"- {rel}: [{label}]({target}) - use a full https:// URL")
    if not rep["external_bad"]:
        print("- none")
    print()
    print("## bare URLs (wrap them as [title](url))")
    for rel, url in rep["bare"]:
        print(f"- {rel}: {url}")
    if not rep["bare"]:
        print("- none")
    print()
    if not args.no_reciprocity:
        print("## missing back-links (docs must reference each other both ways)")
        for src, dst in rep["missing_back"]:
            print(f"- {src} links to {dst} but {dst} does not link back")
        if not rep["missing_back"]:
            print("- none")
        print()
    print(f"# issues: {issues}")
    return 1 if issues else 0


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
    consolidate_agent(root, role, dry_run=False, quiet=True, actor=args.agent, strict=False)
    limit = args.limit or SHORT_CAP
    entries = parse_memory(d / F_SHORT)
    entries.sort(key=lambda e: parse_date(e["last_used"]), reverse=True)
    keep = entries[:limit]
    gcount = len(parse_memory(global_dir(root) / F_GLOBAL))
    inst = instances_of(root, role)
    task = getattr(args, "task", "") or ""
    short, pack = "", ""
    if task:
        short, pack = memory_injected_layer(
            root,
            role,
            task,
            memorypack.injected_budget(root, role, task),
            getattr(args, "agent", "") or role,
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
    for e in keep:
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
        target[role] = {"provider": entry["provider"], "model": entry["model"]}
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


def cmd_preflight(args) -> int:
    from ..engine import (
        _print_preflight,
        die,
        find_task,
        parse_tasks,
        project_root,
        resolve_role,
        run_preflight,
        task_file,
    )

    """The author's whole mechanical gate, offline, before `selfcheck`.

    Every check is local: no network, no forge, no Reviewer. It exits 1 on one
    failing check so it can be a shell `&&` gate, and prints the exact command that
    clears each finding - a report an author has to translate is a report they skip.
    """
    root = project_root(args)
    role = resolve_role(args.agent)
    path = task_file(root, role)
    tasks = parse_tasks(path)
    idx = find_task(tasks, args.handle)
    if idx is None:
        die(f"no task '{args.handle}' for {role}")
    result = run_preflight(root, role, tasks[idx], run_gate=getattr(args, "run", False))
    _print_preflight(result)
    return 1 if result.failed else 0


def cmd_prompt(args) -> int:
    from ..engine import (
        DIR_LOCKS,
        DIR_RUNTIME,
        _read_text_arg,
        die,
        has_enhanced,
        ledger_append,
        lock,
        new_prompt,
        one_line,
        parse_prompt,
        project_root,
        prompt_path,
        validate_actor,
        write_prompt,
    )

    """Record the original prompt, its research rounds and the enhanced prompt.

    The enhanced prompt is what the plan decomposes, and it exists so the team
    improves the request from evidence instead of restating it. ``record``
    refuses an empty original (the ground truth), fewer than one research round
    (an unread prompt) and an empty enhanced text (no improvement to decompose).
    """
    root = project_root(args)
    path = prompt_path(root)
    if args.prompt_cmd in ("show", "list"):
        items = parse_prompt(path)
        if not items:
            print("# no prompt recorded yet")
            return 0
        item = items[-1] if args.prompt_cmd == "show" else None
        for entry in [item] if item else items:
            print(f"## {entry['id']} · {entry.get('title') or 'prompt'}")
            print(f"- recorded_by: {entry.get('recorded_by') or '-'}")
            print(f"- rounds: {len(entry.get('rounds') or [])}")
            print(f"- evidence: {entry.get('evidence') or '-'}")
            print("")
            print("### Original prompt (verbatim)")
            print(entry.get("original") or "")
            print("")
            print("### Research rounds")
            for index, round_text in enumerate(entry.get("rounds") or [], start=1):
                print(f"{index}. {round_text}")
            print("")
            print("### Enhanced prompt")
            print(entry.get("enhanced") or "")
            print("")
        return 0
    if args.prompt_cmd == "gate":
        if has_enhanced(parse_prompt(path)):
            print("# prompt gate: an enhanced prompt is recorded")
            return 0
        print(
            "# prompt gate: no enhanced prompt yet - research the request, then "
            "record it with `prompt record`"
        )
        return 1
    if args.prompt_cmd != "record":
        die(f"unknown prompt command '{args.prompt_cmd}'", 2)
    actor, _role = validate_actor(root, args.by, "prompt author")
    original = _read_text_arg(
        getattr(args, "original", "") or "", getattr(args, "original_file", "")
    )
    enhanced = _read_text_arg(
        getattr(args, "enhanced", "") or "", getattr(args, "enhanced_file", "")
    )
    if not original.strip():
        die(
            "prompt record needs the user's prompt verbatim: --original '<text>' or "
            "--original-file <path>. The original is the ground truth and is never "
            "edited.",
            2,
        )
    if not enhanced.strip():
        die(
            "prompt record needs --enhanced '<text>' or --enhanced-file <path>: the "
            "enhanced prompt is what the plan decomposes, and an empty one means the "
            "request was restated rather than improved.",
            2,
        )
    rounds = [one_line(item) for item in (getattr(args, "round", None) or []) if one_line(item)]
    if len(rounds) < 1:
        die(
            "prompt record needs at least one --round '<what the pass found, with its "
            "evidence>': one unread prompt is the failure this gate exists to stop. "
            "Run a second round when the first leaves a fact unresolved.",
            2,
        )
    with lock(root / DIR_RUNTIME / DIR_LOCKS / "prompt.lock"):
        items = parse_prompt(path)
        item = new_prompt(
            original,
            enhanced,
            rounds,
            actor,
            one_line(getattr(args, "evidence", "") or ""),
        )
        items.append(item)
        write_prompt(path, items)
    ledger_append(
        root,
        "prompt.record",
        actor,
        item["id"],
        f"{len(rounds)} research round(s); enhanced prompt {len(enhanced)} chars",
    )
    print(f"teamwork: recorded {item['id']} ({len(rounds)} research round(s))")
    print("          the plan decomposes the enhanced prompt; the original stays verbatim")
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
        limit = 1 if role_name == "reviewer" else LANE_WIP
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
                        if feature_executable_by(root, inst, candidate, feature_records)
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
                with lock(root / DIR_RUNTIME / DIR_LOCKS / f"role-{role}.lock"):
                    tasks = parse_tasks(path)
                    idx = find_task(tasks, task["id"])
                    if idx is None or tasks[idx]["status"] != "todo":
                        continue
                    tasks[idx]["status"] = "doing"
                    tasks[idx]["claimed_by"] = tasks[idx].get("claimed_by") or inst
                    tasks[idx]["updated"] = today_iso()
                    write_tasks(path, tasks, role)
                    applied.append(f"{inst}<-{task['id']}")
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
        from .. import lanes as lane_runtime

        ready, why = lane_runtime.launcher_ready(root, getattr(args, "host", "") or "")
        if not ready:
            print(f"# spawn skipped: {why}.")
            print(
                "# the plan above is the deliverable this wake owes; the protocol still "
                "completes with one agent wearing the hats."
            )
            return 0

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
            )
        )
        if code:
            return code
        started = len(lane_runtime.load_runs(root)) > before
        return 0 if (plan or started) else 3
    return 0 if plan else 3


def cmd_redline(args) -> int:
    import re

    from ..engine import (
        DIR_LOCKS,
        DIR_RUNTIME,
        atomic_write,
        die,
        ledger_append,
        lock,
        mask_secret_shapes,
        project_root,
        redlines_path,
        require_reason,
        today_iso,
        validate_actor,
    )

    """Record a refused red-line action, or close a resolved one."""
    root = project_root(args)
    path = redlines_path(root)
    path.parent.mkdir(parents=True, exist_ok=True)
    actor, arole = validate_actor(root, args.by, "reporter")
    if args.redline_cmd == "close" and arole != "ceo" and not args.force:
        die(
            f"only the CEO closes a red line: it records that the user authorized "
            f"the action (you are {actor}). Use --force <reason> to override."
        )
    if args.redline_cmd == "close" and args.force:
        args.force = require_reason(args.force, "closing a red line")
    redline_lock = root / DIR_RUNTIME / DIR_LOCKS / "redlines.lock"
    if args.redline_cmd == "record":
        if not args.action.strip() or not args.why.strip():
            die("--action and --why are required: what was refused and why it is a red line")
        header = (
            "# Red lines - attempted and refused actions\n\n"
            "> A red line is never crossed silently: the refusal is\n"
            "> recorded here, escalated to the CEO, and audited.\n\n"
            "Related: [team map](../TeamMap.md) | "
            "[disputes](../Disputes.md)\n"
        )
        day = today_iso()
        with lock(redline_lock):
            existing = path.read_text(encoding="utf-8") if path.exists() else header
            seq = 0
            for match in re.finditer(r"^## RL-\d{4}-\d{2}-\d{2}-(\d+)\b", existing, re.MULTILINE):
                seq = max(seq, int(match.group(1)))
            entry_id = f"RL-{day}-{seq + 1:04d}"
            block = [
                f"## {entry_id} · {args.by}",
                f"- date: {day}",
                f"- status: {args.authorized if args.authorized else 'refused'}",
                f"- reported by: {actor} ({arole})",
                f"- attempted action: {args.action}",
                f"- why it is a red line: {args.why}",
                f"- safe alternative: {args.alternative or '-'}",
                f"- user authorization: {args.authorized or 'none (the action stays refused)'}",
                "",
            ]
            rendered = mask_secret_shapes("\n".join(block))
            updated = existing.rstrip("\n") + "\n\n" + rendered
            atomic_write(path, updated)
        ledger_append(
            root,
            "redline.record",
            actor,
            entry_id,
            f"{args.why[:80]} | authorized: {args.authorized or 'no'}",
        )
        print(f"# red line {entry_id} recorded by {actor}")
        print(f"#   {args.action[:80]}")
        print(f"#   status: {args.authorized or 'refused'} (escalate to the CEO)")
        return 0
    with lock(redline_lock):
        if not path.exists():
            print("# no red lines recorded")
            return 0
        text = path.read_text(encoding="utf-8")
        pattern = re.compile(rf"^(## {re.escape(args.id)})(?=\s|$)(.*)$", re.MULTILINE)
        heading_match = pattern.search(text)
        if heading_match is None:
            die(f"no red line '{args.id}'")
        line_tail = heading_match.group(2)
        if "[closed by " in line_tail:
            die(f"red line '{args.id}' is already closed")
        updated = (
            text[: heading_match.start()]
            + f"{heading_match.group(1)} [closed by {actor}]{line_tail}"
            + text[heading_match.end() :]
        )
        atomic_write(path, updated)
    ledger_append(
        root,
        "redline.close",
        actor,
        args.id,
        (args.reason or "resolved") + (f" FORCED: {args.force}" if args.force else ""),
    )
    print(f"# {args.id} closed by {actor}")
    return 0


def cmd_selfcheck(args) -> int:
    from ..engine import (
        DIR_LOCKS,
        DIR_RUNTIME,
        PREFLIGHT_SETTINGS_KEY,
        _settings_string,
        _task_undo_class,
        artifact_digests,
        die,
        find_task,
        grades,
        ledger_append,
        lock,
        parse_tasks,
        pascal,
        project_of,
        project_root,
        require_reason,
        resolve_role,
        run_preflight,
        task_file,
        today_iso,
        validate_actor,
        write_tasks,
    )

    """Author's own review + test, mandatory before submitting for review."""
    root = project_root(args)
    role = resolve_role(args.agent)
    path = task_file(root, role)
    actor, arole = validate_actor(root, args.by or args.agent, "self-check actor")
    if arole != role and not args.force:
        die(
            f"{actor} is {arole}; only the owning {role} role may self-check a "
            f"{role} task. Use --force <reason> only to hand the work over deliberately.",
            2,
        )
    if args.result not in ("pass", "fail"):
        die("--result must be pass or fail")
    if not args.note.strip():
        die("a self-check needs --note '<what you re-read and why it is sound>'")
    if args.force:
        args.force = require_reason(args.force, "the self-check ownership rule")
    if args.result == "pass" and not args.test.strip():
        die(
            "a passing self-check needs --test '<command @rev -> observed result>'\n"
            "  Reading your own diff is not a test. Run something."
        )
    grade = grades.evidence_grade(args.test) if args.test.strip() else "none"
    if args.result == "pass" and not args.force and grade in ("noise", "none"):
        die(
            f"a passing self-check cannot carry {grade} evidence: {args.test.strip()!r}\n"
            "  An empty error log means nothing was reported, not that nothing went wrong,\n"
            "  and a tree that fails produces 'looks good' as easily as one that passes.\n"
            "  Rank what you accept: an exit code or a count ('-> 12 passed', 'exit 0',\n"
            "  '# issues: 0') is strong; a path:line or a @rev is medium; a command with\n"
            "  no result is weak. Record the command and its output.",
            2,
        )
    if args.result == "pass" and not args.force:
        supports, why = grades.evidence_supports_pass(args.test)
        if not supports:
            die(
                f"a passing self-check cannot carry a failing result: {args.test.strip()!r}\n"
                f"  {why}. A run that reports failures is evidence for --result fail, not "
                "for a pass.\n"
                "  Record the green run after the fix, or use --force <reason> only when the "
                "failure is expected and the note explains why.",
                2,
            )
    with lock(root / DIR_RUNTIME / DIR_LOCKS / f"role-{role}.lock"):
        tasks = parse_tasks(path)
        idx = find_task(tasks, args.handle)
        if idx is None:
            die(f"no task '{args.handle}' for {role}")
        t = tasks[idx]
        claimant = t.get("claimed_by") or ""
        if not claimant:
            t["claimed_by"] = actor
        elif pascal(claimant) != pascal(actor) and not args.force:
            die(
                f"{t['id']} is claimed by {claimant}; the instance doing the work "
                f"self-checks it (you passed {actor}). Use --force <reason> only to "
                "hand the work over deliberately.",
                2,
            )
        if t.get("review", "required") == "na":
            print(f"teamwork: {t['id']} is review=na; self-check not required")
            return 0
        if t["status"] in ("done", "dropped") and not args.force:
            die(
                f"refusing to self-check the closed task {t['id']} (status {t['status']}): "
                "reopen it through the review-fail path, or pass --force <reason> to "
                "reopen it deliberately",
                2,
            )
        if args.result == "pass" and t.get("kind") == "bug" and not args.force:
            if not t.get("repro"):
                die(
                    f"refusing to pass the self-check of {t['id']}: it is a bug task "
                    "and no repro proves the defect existed. Record the "
                    "fail -> pass transition first:\n"
                    f"  teamwork.py tests repro {t['id']} --by {actor} "
                    "--pre-rev <rev-before> --pre-evidence '<cmd> @<rev> -> 3 failed' "
                    "--post-rev <rev-after> --post-evidence '<cmd> @<rev> -> 12 passed'\n"
                    "  (--force <reason> only when the defect cannot be reproduced)",
                    2,
                )
        artifacts = artifact_digests(root, getattr(args, "artifact", None))
        undo_cls, undo_why = _task_undo_class(root, project_of(root), t)
        if undo_cls:
            t["undo"] = undo_cls
            t["undo_reason"] = undo_why
        if grade != "none":
            t["self_grade"] = grade
        note = f"[{args.result}] {args.note.strip()}"
        if args.test.strip():
            note += f" | test: {args.test.strip()}"
        if artifacts:
            note += f" | artifacts: {artifacts}"
        if (getattr(args, "baseline", "") or "").strip():
            note += f" | baseline: {args.baseline.strip()}"
        if (getattr(args, "replay", "") or "").strip():
            note += f" | replay: {args.replay.strip()}"
        preflight = run_preflight(
            root,
            role,
            t,
            run_gate=bool(_settings_string(root, PREFLIGHT_SETTINGS_KEY)),
            extra_text=note,
        )
        if args.result == "pass" and preflight.failed and not args.force:
            missing = "\n".join(
                f"  - {check.name}: {check.detail}"
                + (f"\n    fix: {check.fix}" if check.fix else "")
                for check in preflight.failed
            )
            die(
                f"refusing to submit {t['id']}: preflight is red at "
                f"@{preflight.short_revision}.\n{missing}\n"
                f"  run `teamwork.py preflight {role} {t['id']}` for the whole report, then\n"
                "  fix each line. --force <reason> records an honest exception on the\n"
                "  task and in the ledger when the miss is deliberate.",
                2,
            )
        note += (
            f" | preflight: PF-{preflight.digest} @{preflight.short_revision}"
            f" ({len(preflight.checks)} checks, {len(preflight.failed)} failed)"
        )
        prev = t.get("self_note", "")
        t["self_note"] = (prev + " || " + note).strip(" |") if prev else note
        if artifacts:
            t["self_artifacts"] = artifacts
        t["updated"] = today_iso()
        if args.result == "pass":
            t["self_check"] = "passed"
            t["status"] = "review"
        else:
            t["self_check"] = "failed"
            t["status"] = "doing"
        write_tasks(path, tasks, role)
    if args.force:
        notice = f"self-check by {actor}: {args.force}"
        if preflight.failed:
            notice = (
                "preflight red ("
                + ", ".join(check.name for check in preflight.failed)
                + f"): {args.force}"
            )
        t_forced = (t.get("forced", "") + f" | {notice}").strip(" |")
        with lock(root / DIR_RUNTIME / DIR_LOCKS / f"role-{role}.lock"):
            tasks2 = parse_tasks(path)
            i2 = find_task(tasks2, args.handle)
            if i2 is not None:
                tasks2[i2]["forced"] = t_forced
                write_tasks(path, tasks2, role)
    ledger_append(
        root,
        "selfcheck",
        actor,
        t["id"],
        f"{args.result}: {t.get('self_note', '')[:120]}"
        + f" | preflight PF-{preflight.digest} @{preflight.short_revision}"
        + (f" FORCED: {args.force}" if args.force else ""),
        "",
        role,
    )
    if args.result == "pass":
        print(f"teamwork: SELF-CHECK PASS {role} {t['id']} by {actor}: {t['title']}")
        print(f"          note: {t['self_note']}")
        print(
            "          -> submitted for independent review; the Reviewer will "
            "verify it and may still fail it."
        )
    else:
        print(f"teamwork: SELF-CHECK FAIL {role} {t['id']} by {actor}: {t['title']}")
        print(f"          note: {t['self_note']}")
        print("          -> task returned to doing; fix it and self-check again.")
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
        if args.by:
            actor, arole = validate_actor(root, args.by, "releaser")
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


def cmd_throughput(args) -> int:
    from ..engine import _print_throughput, json, project_root, throughput_report

    """`teamwork throughput [--json]` - the report's own reproducible reader."""

    root = project_root(args)
    report = throughput_report(root)
    if getattr(args, "json", False):
        print(json.dumps({"command": "throughput", **report}, indent=2, sort_keys=True))
    else:
        _print_throughput(report)
    return 0


def cmd_trace(args) -> int:
    from ..engine import (
        DEFAULT_BASE,
        branch_exists,
        criteria_path,
        disputes_path,
        is_git_repo,
        ledger_read,
        list_roles,
        parse_criteria,
        parse_disputes,
        parse_reviews,
        parse_tasks,
        parse_tests,
        project_root,
        reviews_path,
        run_git,
        task_file,
        tests_path,
        view_text,
        work_repo,
    )

    """Follow one handle through every record: the internal audit view."""
    root = project_root(args)
    full = bool(getattr(args, "full", False))
    handle = args.handle.strip()
    up = handle.upper()
    print(f"# Trace {handle} ({root})")
    found = False

    for role in list_roles(root):
        for t in parse_tasks(task_file(root, role)):
            if up not in (t["id"].upper(), t["pr"].upper()):
                continue
            found = True
            print(f"\n## task {t['id']} [{t['status']}] {t['title']}  ({role})")
            for field in (
                "claimed_by",
                "area",
                "branch",
                "worktree",
                "pr",
                "review",
                "self_check",
                "review_status",
                "reviewer",
                "merge_commit",
                "evidence",
                "review_evidence",
                "forced",
            ):
                if t.get(field):
                    print(f"- {field}: {view_text(t[field], full)}")
            if t.get("findings"):
                print(f"- findings: {view_text(t['findings'], full)}")
            if t.get("branch"):
                prj = work_repo(root)
                base = t.get("base") or DEFAULT_BASE
                if is_git_repo(prj) and branch_exists(prj, t["branch"]):
                    r = run_git(prj, "log", "--format=%h %an %s", f"{base}..{t['branch']}")
                    print("- commits on the branch:")
                    for line in (r.stdout.strip() or "(none)").splitlines():
                        print(f"    {line}")
    for c in parse_criteria(criteria_path(root)):
        if up == c["id"].upper():
            found = True
            print(f"\n## criterion {c['id']} [{c['status']}] {c['text']}")
            print(f"- owner: {c['owner']} | verified by: {c['verified_by']} {c['verified']}")
            print(f"- evidence: {view_text(c['evidence'], full)}")
    for r in parse_tests(tests_path(root)):
        if up == r["id"].upper() or up == r["area"].upper():
            found = True
            print(f"\n## test {r['id']} [{r['layer']}/{r['area']}] {r['status']}")
            print(f"- owner: {r['owner']} | run by: {r['by']} | cmd: {r['command']}")
            print(f"- evidence: {view_text(r['evidence'] or '-', full)}")
    for r in parse_reviews(reviews_path(root)):
        if up in (r["id"].upper(), r["task"].upper()):
            found = True
            print(f"\n## PR {r['id']} [{r['status']}] {r['title']}")
            print(
                f"- author: {r['author']} | branch: {r['branch']} -> {r['base']}"
                f" | reviewer: {r['reviewer'] or '-'} | merge: {r['merge_commit'] or '-'}"
            )
            for n in r["notes"]:
                print(f"    note: {view_text(n, full)}")
    for d in parse_disputes(disputes_path(root)):
        if up in (d["id"].upper(), (d["task"] or "").upper()):
            found = True
            print(f"\n## dispute {d['id']} [{d['status']}] {d['topic']}")
            print(
                f"- {d['raised_by']} -> {d['against']} | round {d['round']} | "
                f"escalated: {'yes' if d['escalated'] else 'no'}"
            )
            for r in d["rounds"]:
                print(f"    r{r['n']} {r['by']} {r['date']}: {view_text(r['text'], full)}")
            if d["decision"]:
                print(
                    f"- ruling: signed[{', '.join(d['signed'])}] {view_text(d['decision'], full)}"
                )

    events = [
        r
        for r in ledger_read(root)
        if up in str(r.get("target", "")).upper() or up in str(r.get("detail", "")).upper()
    ]
    if events:
        found = True
        print(f"\n## ledger events ({len(events)})")
        for r in events:
            print(
                f"- #{int(r.get('n') or 0):04d} {r.get('ts', '')} "
                f"{r.get('action', '?'):16s} {r.get('actor', '-'):16s} "
                f"{r.get('detail', '')}"
            )
    if not found:
        print(f"- nothing references {handle}")
        return 3
    print("\n# every record above is append-only; `ledger verify` proves the chain")
    return 0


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
