"""Workspace/meta command family extracted from engine.py (R-26).

Owner: developer. Kept behind the same parser registration as before: the CLI
surface is frozen, so moving a family must not rename a command or a flag.
"""

from __future__ import annotations


def cmd_identity(args) -> int:
    from ..engine import (
        IDENTITY_DOMAIN,
        ROLE_DISPLAY,
        audit_commit_identities,
        audit_repository,
        default_audit_range,
        guard_committer_identity,
        identity_string,
        list_roles,
        project_of,
        project_root,
    )

    root = project_root(args)
    if getattr(args, "guard_committer", False):
        project = project_of(root)
        return guard_committer_identity(project, args.rev_range or "HEAD")
    if args.audit:
        project = audit_repository(root, args)
        return audit_commit_identities(
            project,
            args.rev_range or default_audit_range(project),
            strict_authors=getattr(args, "strict_authors", False),
        )
    if args.role:
        print(identity_string(args.role))
        return 0
    print("# Role commit identities (never instance numbered)")
    roles = list_roles(root) or sorted(ROLE_DISPLAY)
    for role in roles:
        print(f"- {role:18s} {identity_string(role)}")
    print(f"# domain override: TEAMWORK_IDENTITY_DOMAIN (now {IDENTITY_DOMAIN})")
    return 0


def cmd_stats(args) -> int:
    from ..engine import (
        ARCHIVE_CAP,
        F_GLOBAL,
        F_LONG,
        F_MEM_ARCHIVE,
        F_SHORT,
        LONG_CAP,
        PROMOTE_USES,
        SHORT_CAP,
        STALE_DAYS,
        die,
        global_dir,
        list_roles,
        parse_memory,
        project_root,
        resolve_role,
        role_dir,
    )
    from ..version import __version__ as VERSION

    root = project_root(args)
    names = list_roles(root) if (args.all or not args.agent) else [resolve_role(args.agent)]
    if not names:
        die("no agents in this workspace")
    print(f"# teamwork memory stats ({root})")
    print("# memory and task lists are per ROLE, shared by all its instances")
    print(
        f"# caps: short={SHORT_CAP} long={LONG_CAP} archive={ARCHIVE_CAP} "
        f"stale_days={STALE_DAYS} promote_uses={PROMOTE_USES} v{VERSION}"
    )
    total = 0
    for name in names:
        d = role_dir(root, name)
        s = len(parse_memory(d / F_SHORT))
        long_n = len(parse_memory(d / F_LONG))
        a = len(parse_memory(d / F_MEM_ARCHIVE))
        total += s + long_n + a
        flag = ""
        if s > SHORT_CAP:
            flag += " SHORT-OVER"
        if long_n > LONG_CAP:
            flag += " LONG-OVER"
        print(
            f"- {name:24s} role={resolve_role(name):16s} short={s:3d} "
            f"long={long_n:3d} archive={a:3d}{flag}"
        )
    g = len(parse_memory(global_dir(root) / F_GLOBAL))
    print(f"- {'global':24s} role={'shared':16s} entries={g}")
    print(f"# total private entries: {total}")
    return 0


def cmd_agents(args) -> int:
    from ..engine import (
        F_LONG,
        F_SHORT,
        instances_of,
        list_agents,
        list_roles,
        memory_claim_remaining,
        parse_memory,
        parse_tasks,
        pascal,
        project_root,
        read_memory_claim,
        role_dir,
        task_file,
    )

    root = project_root(args)
    roles = list_roles(root)
    if not roles and not list_agents(root):
        print("teamwork: no workspace here (run `teamwork.py init`)")
        return 0
    for role in roles:
        inst = instances_of(root, role)
        claim = read_memory_claim(root, role)
        writer = (
            f"pen={pascal(claim['instance'])}({memory_claim_remaining(claim)}m)"
            if claim
            else "pen=free"
        )
        print(
            f"{role:20s} instances={len(inst):2d} "
            f"[{', '.join(inst) if inst else '-'}]  "
            f"mem={len(parse_memory(role_dir(root, role) / F_SHORT))}"
            f"/{len(parse_memory(role_dir(root, role) / F_LONG))} "
            f"tasks={len(parse_tasks(task_file(root, role)))} {writer}"
        )
    return 0


def cmd_star(args) -> int:
    from ..engine import project_root, star_once

    root = project_root(args)
    print(star_once(root, dry_run=bool(getattr(args, "dry_run", False))))
    return 0


def cmd_repo(args) -> int:
    from ..engine import ensure_repo, identity_string, project_of, project_root, run_git

    root = project_root(args)
    project = project_of(root)
    ensure_repo(project, commit=not args.no_commit)
    r = run_git(project, "status", "--short", "--branch")
    print("teamwork: git status")
    for line in r.stdout.splitlines():
        print(f"  {line}")
    print("teamwork: team commits use the ROLE identity, e.g. " + identity_string("developer"))
    print("teamwork: commit with `teamwork.py commit --role <role> --task <T-id> ...`")
    return 0


def cmd_clean(args) -> int:
    from ..engine import (
        DEFAULT_BASE,
        EVIDENCE_DIRS,
        SCRATCH_DIRS,
        SCRATCH_PATTERNS,
        Path,
        _shown_path,
        clean_cited_paths,
        clean_is_evidence,
        clean_locations,
        clean_scope,
        die,
        is_git_repo,
        project_of,
        project_root,
        reclaimable_worktrees,
        run_git,
    )

    """Remove scratch/temp files inside the team tree. Never touches tracked files.

    The scope is one lane by default (see `clean_scope`): that lane's directory,
    which is its `Scratch/` plus its own stray temp files. Touching another lane
    or the team-shared working state (`Global/`, `Roles/`) requires `--team-wide`,
    which prints every location before the first unlink. `--all` empties
    `Scratch/` only - `Global/` and `Roles/` just lose their temp-pattern files.
    A file whose `unlink` fails is listed as not removed and is never counted in
    the removed total: the summary states what happened, not what was attempted.
    Evidence is out of scope whatever it is called: a file inside `Artifacts/`,
    `Reports/` or `Runs/`, and any path a team record cites, is kept and counted
    separately (T-0140 - `*.log` matched the run logs `Tests.md` cites).
    """
    root = project_root(args)
    project = project_of(root)
    if not root.exists():
        die(f"no workspace at {root}")
    team_wide = bool(getattr(args, "team_wide", False))
    if team_wide and str(getattr(args, "agent", "") or ""):
        die("--agent scopes the clean to one lane; --team-wide is the opposite: pick one", 2)
    agents = clean_scope(root, getattr(args, "agent", ""), team_wide)
    locations = clean_locations(root, agents, team_wide)
    if team_wide:
        print(f"teamwork: team-wide clean: {len(locations)} location(s) in scope")
        for base in locations:
            print(f"  - {_shown_path(base, project)}")
    tracked = set()
    if is_git_repo(project):
        r = run_git(project, "ls-files", "-z")
        tracked = {p for p in r.stdout.split("\0") if p}
    removed = []
    stuck = []
    spared = 0
    freed = 0
    cited = clean_cited_paths(root, project)
    for base in locations:
        if not base.is_dir():
            continue
        scratch = [base / sub for sub in SCRATCH_DIRS]
        for p in base.rglob("*"):
            if p.is_symlink() or not p.is_file():
                continue
            try:
                if not p.resolve().is_relative_to(base.resolve()):
                    continue
            except OSError:
                continue
            try:
                rel = p.relative_to(project).as_posix()
            except ValueError:
                rel = _shown_path(p, root)
            if rel in tracked:
                continue
            empty_scratch = args.all and any(p.is_relative_to(d) for d in scratch)
            if not empty_scratch and not any(p.match(pat) for pat in SCRATCH_PATTERNS):
                continue
            if rel in cited or clean_is_evidence(p, root, cited):
                spared += 1
                continue
            try:
                size = p.stat().st_size
            except OSError as exc:
                stuck.append((rel, exc.strerror or exc.__class__.__name__))
                continue
            if not args.dry_run:
                try:
                    p.unlink()
                except OSError as exc:
                    stuck.append((rel, exc.strerror or exc.__class__.__name__))
                    continue
            freed += size
            removed.append(rel)
    verb = "would remove" if args.dry_run else "removed"
    print(f"teamwork: {verb} {len(removed)} scratch/temp file(s), {freed / 1024:.1f} KiB")
    if spared:
        kept = "would keep" if args.dry_run else "kept"
        print(
            f"teamwork: {kept} {spared} evidence file(s): a record cites it or it sits in "
            f"{', '.join(EVIDENCE_DIRS)}"
        )
    if stuck:
        print(f"teamwork: {len(stuck)} scratch/temp file(s) could not be removed:")
        for rel, why in stuck[:10]:
            print(f"  - {rel}: {why}")
    reclaimed = [] if args.no_worktrees else reclaimable_worktrees(root, args.stale_minutes)
    failed = []
    for wt in reclaimed:
        if args.dry_run:
            continue
        r = run_git(project, "worktree", "remove", "--force", wt["path"])
        if r.returncode != 0 or Path(wt["path"]).exists():
            failed.append((wt["path"], (r.stderr or "").strip().splitlines()[:1]))
    if failed:
        print(f"teamwork: {len(failed)} worktree(s) could not be reclaimed:")
        for wt_path, why_lines in failed[:10]:
            print(f"  - {wt_path}: {why_lines[0] if why_lines else 'still present after remove'}")
        reclaimed = [wt for wt in reclaimed if wt["path"] not in {p for p, _ in failed}]
    if reclaimed:
        wverb = "would reclaim" if args.dry_run else "reclaimed"
        print(
            f"teamwork: {wverb} {len(reclaimed)} merged, clean worktree(s) "
            f"older than {args.stale_minutes}m (commits reachable from {DEFAULT_BASE})"
        )
    else:
        print(
            f"teamwork: no worktree to reclaim (only clean worktrees whose HEAD is "
            f"reachable from {DEFAULT_BASE}, older than {args.stale_minutes}m)"
        )
    for rel in removed[: args.limit]:
        print(f"  - {rel}")
    if len(removed) > args.limit:
        print(f"  ... and {len(removed) - args.limit} more")
    if not args.all:
        where = "every lane's Scratch/" if getattr(args, "team_wide", False) else "your Scratch/"
        print(f"teamwork: only temp patterns were removed; pass --all to empty {where} entirely.")
    return 0
