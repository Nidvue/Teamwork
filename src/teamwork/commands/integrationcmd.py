"""Branch, code-scanning, and commit CLI handlers extracted from engine_commands.py."""

from __future__ import annotations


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
    import os

    from ..engine import bind_caller, caller_agent

    env_actor = os.environ.get("TEAMWORK_AGENT") or os.environ.get("TEAMWORK_LANE_AGENT") or ""
    wt_actor = caller_agent(root)
    if env_actor.strip() or wt_actor.strip():
        bound = bind_caller(env_actor.strip() or wt_actor.strip(), "branch owner")
        if pascal(bound) != pascal(actor) and resolve_role(bound) != "ceo":
            die(
                f"branch owner: this process runs as {bound}, not {actor}.",
                2,
            )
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
        if idx is None:
            die(f"task '{task['id']}' disappeared from the {task_role} queue")
        if (
            tasks[idx].get("claimed_by")
            and pascal(tasks[idx]["claimed_by"]) != pascal(actor)
            and pascal(actor) != pascal(task_role)
        ):
            die(
                f"{tasks[idx]['id']} is already claimed by {tasks[idx]['claimed_by']}; "
                f"{actor} cannot start a branch for it."
            )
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
        role = scan_owner(path, project)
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
        _sign_args,
        _signing_hint,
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
        task_commit_identity,
        task_file,
        task_worktree,
        today_iso,
        work_repo,
        write_tasks,
    )
    from ..gitutil import is_binary_bytes, staged_blob_meta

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
        if (
            recorded_tree is not None
            and recorded_tree.is_dir()
            and project.resolve() != recorded_tree.resolve()
        ):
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
        add_argvs: list[tuple[str, ...]] = [("add", "--", p) for p in paths]
    elif args.all:
        add_argvs = [("add", "-A")]
    else:
        die("pass --paths a,b or --all to stage the change-set")

    if args.dry_run:
        print(f"# identity: {name} <{email}>")
        print(f"# staging: git -C {project} {' '.join(add_argvs[0])}")
        print("--- commit message ---")
        print(message.rstrip())
        return 0

    for argv in add_argvs:
        r = run_git(project, *argv, timeout=git_timeout())
        if r.returncode != 0:
            die(f"git add failed: {r.stderr.strip()}")
    staged_files = [
        item
        for item in run_git(project, "diff", "--cached", "--name-only", "-z").stdout.split("\0")
        if item
    ]
    if not staged_files:
        print("teamwork: nothing staged; nothing to commit")
        return 0
    if args.check_lfs:
        big = []
        for line in staged_files:
            if lfs_tracked(project, line):
                continue
            meta_blob = staged_blob_meta(project, line)
            if meta_blob is not None:
                size_bytes, head = meta_blob
                if size_bytes > args.lfs_threshold and is_binary_bytes(head):
                    big.append(f"{line} ({size_bytes // 1024} KiB)")
                continue
            fp = project / line
            try:
                if (
                    fp.is_file()
                    and fp.stat().st_size > args.lfs_threshold
                    and is_binary_content(fp)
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
        mismatched = [line for line in staged_files if lfs_text_mismatch(project, line)]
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
        *_sign_args(project, root),
        "commit",
        "-F",
        "-",
        timeout=git_timeout(),
        env=identity_env,
        stdin_text=message,
    )
    if r.returncode != 0:
        die(f"git commit failed: {r.stderr.strip()}" + _signing_hint(project, root))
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
    print(f"          files: {len(staged_files)}")
    note = area_plan_note(root, area)
    if note:
        print(note)

    detail = f"{message.splitlines()[0]} | {len(staged_files)} file(s) {sha}"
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
