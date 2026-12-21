"""Worktree lifecycle, branch hygiene, repository bootstrap, and scratch cleanup."""

from __future__ import annotations

import os
import re
import time
from fnmatch import fnmatch
from pathlib import Path

from .commit_identity import build_commit_message
from .config import (
    DEFAULT_BASE,
    DIR_DOCS,
    DIR_RUNTIME,
    DIR_SLOTS,
    DIR_WORKTREES,
    EVIDENCE_DIRS,
    F_TASKS,
    GITIGNORE_LINES,
    LEGACY_TEAM_ROOT_DIR,
    TEAM_ROOT_DIR,
)
from .gitutil import (
    branch_worktree,
    current_branch,
    ensure_lfs,
    ensure_longpaths,
    git_timeout,
)
from .io import atomic_write, die, lock, write_lf
from .layout import (
    agent_dir,
    global_dir,
    list_agents,
    list_roles,
    role_dir,
    roles_dir,
)
from .names import (
    git_identity_args,
    git_identity_env,
    pascal,
    preset_identity,
    role_identity,
    safe_component,
)
from .records import parse_tasks, task_graph_problems


def _eng():
    from . import engine

    return engine


__all__ = [
    "CITED_PATH",
    "_ignore_toolchain",
    "_link_toolchain",
    "_rebase_branch_onto_base",
    "_safe_ref",
    "_shown_path",
    "_worktree_branch",
    "_worktree_is_busy",
    "_worktree_locked",
    "_worktree_recently_written",
    "_worktree_reclaimable",
    "_worktree_registered",
    "caller_agent",
    "clean_cited_paths",
    "clean_is_evidence",
    "clean_locations",
    "clean_scope",
    "ensure_gitignore",
    "ensure_repo",
    "lane_worktree",
    "reclaimable_worktrees",
    "require_runnable_task_graph",
    "resolve_team_relative",
    "retire_branch",
    "retire_worktree",
    "task_worktree",
    "team_relative",
]


def lane_worktree(root: Path, agent: str, task_id: str) -> Path:
    """The one worktree a (instance, task) lane owns.

    Keyed by task as well as instance: handing a second task of one instance
    back the checkout a first task is still using makes two lanes share one
    writable tree, so the second commit lands on the first task's branch and
    `commit` refuses (one task, one branch) - A-0003.
    """
    base = root / DIR_RUNTIME / DIR_WORKTREES / safe_component(pascal(agent))
    return base / safe_component(str(task_id))


def team_relative(root: Path, path: Path) -> str:
    """A path as a store records it: relative to the team root, portable (K-0008).

    A record is read on another host and by a mask that redacts a high-entropy
    segment, so an absolute host path either breaks or points at nothing. The
    reader joins the stored form onto the team root (`resolve_team_relative`).
    """
    return path.relative_to(root).as_posix()


def resolve_team_relative(root: Path, value: str) -> Path:
    """The tree a stored path names, absolute on this host."""
    p = Path(value)
    return p if p.is_absolute() else root / p


def _ignore_toolchain(project: Path, names: tuple[str, ...]) -> None:
    """Make git ignore the toolchain links, in the shared exclude file.

    A `.venv/` or `venv/` rule matches a directory only, and a link is a file to
    git, so the link showed as untracked in the lane's `git status` and the review
    gate refused the branch as uncommitted work (T-0064). The exclude file lives in
    the common git dir, so one write covers every worktree, and it is local: no
    branch carries it.
    """
    raw = _eng().run_git(project, "rev-parse", "--git-common-dir").stdout.strip()
    if not raw:
        return
    common = Path(raw)
    path = (common if common.is_absolute() else project / common) / "info" / "exclude"
    path.parent.mkdir(parents=True, exist_ok=True)
    with lock(path.parent / "git-exclude.lock"):
        existing = path.read_text(encoding="utf-8").splitlines() if path.exists() else []
        seen = {line.strip() for line in existing}
        missing = [f"/{name}" for name in names if f"/{name}" not in seen]
        if not missing:
            return
        base = "\n".join(existing).rstrip()
        atomic_write(path, (base + "\n" if base else "") + "\n".join(missing) + "\n")


def _link_toolchain(project: Path, worktree: Path) -> None:
    """Point a fresh worktree at the project's toolchain, so the gate command works.

    A worktree carries only tracked files, so `.venv/` (gitignored) is absent and a
    `PreflightCommand` written as `.venv/bin/ruff ...` cannot start there - which is
    how a lane ends up running the gate by hand with absolute paths. A link is
    enough, and a failure is not fatal: the gate check reports the missing program
    with its fix.
    """
    names = (".venv", "venv")
    for name in names:
        source = project / name
        target = worktree / name
        if not source.is_dir() or target.exists() or target.is_symlink():
            continue
        try:
            target.symlink_to(source, target_is_directory=True)
        except OSError:
            return
    _ignore_toolchain(project, tuple(n for n in names if (worktree / n).is_symlink()))


def task_worktree(root: Path, task: dict) -> Path | None:
    """The worktree a task records, resolved against the team root.

    The queue stores it **relative to the team root** on purpose: an absolute host
    path is disclosure to every lane that reads memory (the audit's F1) and the
    record mask can rewrite a directory path that looks high-entropy, which
    silently points the record at a tree that does not exist. An older record that
    still carries an absolute path is honoured, so no record is rewritten.
    """
    recorded = str(task.get("worktree") or "").strip()
    if not recorded:
        return None
    path = Path(recorded)
    return path if path.is_absolute() else root / path


def retire_branch(root: Path, here: Path, branch: str, force: bool = False) -> bool:
    """Delete a merged branch, retiring the worktree that holds it if needed."""
    flag = "-D" if force else "-d"
    r = _eng().run_git(here, "branch", flag, branch)
    if r.returncode != 0 and "used by worktree" in (r.stderr + r.stdout):
        target = branch_worktree(here, branch)
        wt_root = (root / DIR_RUNTIME / DIR_WORKTREES).resolve()
        if target is not None and target.resolve().is_relative_to(wt_root):
            _eng().run_git(here, "worktree", "remove", "--force", str(target))
            r = _eng().run_git(here, "branch", flag, branch)
    if r.returncode == 0:
        print(f"# deleted branch {branch}" + (" (squashed, so forced)" if force else ""))
        return True
    print(f"# could not delete branch {branch}: {r.stderr.strip() or r.stdout.strip()}")
    print(
        f"#   remove its worktree first: git worktree remove --force <path>, then "
        f"git branch -D {branch}"
    )
    return False


def retire_worktree(root: Path, project: Path, task: dict | None = None, branch: str = "") -> bool:
    """Remove the worktree a merged task owns, so nothing of it survives the merge.

    ``retire_branch`` removes a worktree only when git refuses to delete the branch
    because that tree holds it, so a worktree whose branch is already merged or gone
    stayed on disk as a stale checkout of a task nobody owns (D-20261117-CEO-2 c).
    The task record is the authority and only a path inside ``Runtime/Worktrees`` is
    ever removed.
    """
    tree = task_worktree(root, task) if task else None
    if tree is None and branch:
        tree = branch_worktree(project, branch)
    if tree is None:
        return False
    wt_root = (root / DIR_RUNTIME / DIR_WORKTREES).resolve()
    if not tree.resolve().is_relative_to(wt_root):
        return False
    if not tree.exists() and not _worktree_registered(project, tree):
        return False
    r = _eng().run_git(project, "worktree", "remove", "--force", str(tree))
    if r.returncode != 0:
        _eng().run_git(project, "worktree", "prune")
        if tree.exists():
            print(
                f"# could not remove the worktree {tree.name}: "
                f"{r.stderr.strip() or r.stdout.strip()}"
            )
            return False
    print(f"# retired worktree {team_relative(root, tree)}")
    return True


def _rebase_branch_onto_base(
    root: Path, project: Path, here: Path, base: str, branch: str, task: dict, producer: str = ""
) -> tuple[bool, str]:
    """Rebase the task branch onto the base it is about to join; (moved, error).

    ``pr merge`` lands by rebasing the branch onto the current base and
    fast-forwarding, so the base stays linear and the task is its one commit
    (D-20261117-CEO-2 b). The rebase runs in the worktree that holds the branch,
    because git refuses to check one branch out twice; when no tree holds it the
    merge refuses and names the rebase instead of rewriting a tree under another
    lane.
    """
    if _eng().run_git(project, "merge-base", "--is-ancestor", base, branch).returncode == 0:
        return False, ""
    tree = task_worktree(root, task) if task else None
    where = tree if tree is not None and tree.is_dir() else None
    if where is None and current_branch(here) == branch:
        where = here
    if where is None:
        return False, f"no worktree holds {branch}, so the rebase is the owner's step"
    r = _eng().run_git(
        where, "rebase", base, branch, env=_eng()._merge_commit_env(where, producer or "reviewer")
    )
    if r.returncode != 0:
        _eng().run_git(where, "rebase", "--abort")
        return False, (r.stderr.strip() or r.stdout.strip() or "git rebase failed")
    return True, ""


def _safe_ref(project: Path, ref: str) -> str:
    """A ref from a record, validated before git sees it (S-9).

    A task's ``branch`` field is written by the engine but a record file can be
    edited by hand, and ``git checkout``/``branch``/``worktree add`` accept a value
    that starts with ``-`` as an option. ``git check-ref-format`` on the fully
    qualified ref is git's own answer to "is this a branch name", so the gate is
    git's rule, not a second implementation of it, and it needs no repository.
    """
    value = (ref or "").strip()
    if not value or value.startswith("-"):
        die(f"refusing a branch name from a record: {ref!r} is empty or looks like an option")
    check = _eng().run_git(project, "check-ref-format", f"refs/heads/{value}")
    if check.returncode != 0:
        die(f"refusing a branch name from a record: {value!r} is not a valid branch name")
    return value


def ensure_gitignore(project: Path) -> list:
    """Add the teamwork entries that are missing. Never removes lines.

    An entry counts as present when an existing pattern already covers it, so a
    repository whose `.gitignore` has `.env.*` does not gain a redundant
    `.env.local`. A section header is only appended together with an entry it
    introduces, never on its own.
    """
    path = project / ".gitignore"
    existing = path.read_text(encoding="utf-8").splitlines() if path.exists() else []
    patterns = [
        line.strip() for line in existing if line.strip() and not line.strip().startswith("#")
    ]

    def covered(entry: str) -> bool:
        target = entry.rstrip("/")
        return any(
            pattern in (entry, target) or fnmatch(entry, pattern) or fnmatch(target, pattern)
            for pattern in patterns
        )

    sections: list[tuple[list, list]] = []
    for line in GITIGNORE_LINES:
        if line.strip().startswith("#"):
            sections.append(([line], []))
        else:
            if not sections:
                sections.append(([], []))
            sections[-1][1].append(line)

    added = []
    for headers, entries in sections:
        missing = [line for line in entries if not covered(line.strip())]
        if missing:
            added.extend(headers)
            added.extend(missing)
    if added:
        base = "\n".join(existing).rstrip()
        text = (base + "\n\n" if base else "") + "\n".join(added) + "\n"
        write_lf(path, text)
    return added


def ensure_repo(project: Path, commit: bool = True, quiet: bool = False) -> int:
    created = False
    if not _eng().is_git_repo(project):
        project.mkdir(parents=True, exist_ok=True)
        r = _eng().run_git(project, "init", "-b", "main")
        if r.returncode != 0:
            r = _eng().run_git(project, "init")
        if r.returncode != 0:
            die(f"git init failed: {r.stderr.strip()}")
        created = True
        if not quiet:
            print(f"teamwork: created git repository at {project}")
    else:
        if not quiet:
            print(f"teamwork: git repository already present at {project}")

    added = ensure_gitignore(project)
    if added and not quiet:
        print(f"teamwork: added {len(added)} rule(s) to .gitignore")

    ensure_longpaths(project)
    ensure_lfs(project, quiet=quiet)
    toplevel = _eng().run_git(project, "rev-parse", "--show-toplevel").stdout.strip()
    at_toplevel = bool(toplevel) and Path(toplevel).resolve() == project.resolve()
    if at_toplevel:
        local_email = _eng().run_git(project, "config", "--local", "user.email").stdout.strip()
        local_name = _eng().run_git(project, "config", "--local", "user.name").stdout.strip()
        if preset_identity(project) is None:
            name, email = role_identity("ceo")
            if not local_email:
                _eng().run_git(project, "config", "--local", "user.email", email)
            if not local_name:
                _eng().run_git(project, "config", "--local", "user.name", name)
    elif not quiet:
        print(
            f"teamwork: NOTE {project} is inside the git worktree {toplevel}; "
            "the team uses that repository and will not rewrite its local identity."
        )
    has_identity = True

    if commit and not created and _eng().is_git_repo(project):
        head = _eng().run_git(project, "rev-parse", "--verify", "--quiet", "HEAD")
        if head.returncode != 0:
            created = True
            if not quiet:
                print("teamwork: empty repository detected: making the initial commit")
    if commit and created and has_identity:
        _eng().run_git(project, "add", "-A")
        msg = build_commit_message(
            "ceo",
            {
                "type": "chore",
                "area": "repo",
                "task": "-",
                "producers": "CEO",
                "goal": "give the team a repository to archive staged project updates",
                "deliverable": "git repository, .gitignore, .gitattributes (Git LFS rules)",
                "why": "staged project output must be versioned and large binaries stored via LFS",
                "status": "initialised",
                "result": "git init + initial commit @HEAD",
            },
        )
        r = _eng().run_git(
            project,
            *_eng()._sign_args(project),
            *git_identity_args("ceo", project),
            "commit",
            "-q",
            "-F",
            "-",
            timeout=git_timeout(),
            env=dict(os.environ, **git_identity_env("ceo", project)),
            stdin_text=msg,
        )
        if r.returncode == 0 and not quiet:
            sha = _eng().run_git(project, "rev-parse", "--short", "HEAD").stdout.strip()
            print(f"teamwork: initial commit {sha}")
        elif r.returncode != 0 and not quiet:
            print(f"teamwork: initial commit skipped: {r.stderr.strip().splitlines()[:1]}")
    return 0


def _worktree_is_busy(root: Path, path: str) -> bool:
    """True when a lane is working here: a live slot lease or a claimed task.

    Liveness outranks every other signal. A lane that took a slot and is mid-task
    may hold nothing but an uncommitted file in a subdirectory, so the only honest
    test is "is an agent still attached to this worktree".
    """
    here = Path(path)
    rel = here.name
    wt_root = (root / DIR_RUNTIME / DIR_WORKTREES).resolve()
    parent_name = ""
    try:
        if here.parent.resolve() != wt_root:
            parent_name = here.parent.name
    except OSError:
        parent_name = here.parent.name
    names = {rel.casefold(), safe_component(rel).casefold()}
    parent_names = (
        {parent_name.casefold(), safe_component(parent_name).casefold()} if parent_name else set()
    )
    try:
        here_resolved = here.resolve()
    except OSError:
        here_resolved = here
    from . import lanes as lane_runtime

    for run in lane_runtime.live_runs(root):
        run_wt = str(run.get("worktree") or "").strip()
        if run_wt:
            try:
                if Path(run_wt).resolve() == here_resolved:
                    return True
            except OSError:
                if run_wt == path:
                    return True
        run_agent = str(run.get("agent") or "").strip()
        run_task = str(run.get("task") or "").strip()
        if run_agent and run_agent.casefold() in names:
            return True
        if (
            run_agent
            and run_agent.casefold() in parent_names
            and run_task
            and run_task.casefold() in names
        ):
            return True
    slots = root / DIR_RUNTIME / DIR_SLOTS
    for provider_dir in slots.glob("*") if slots.is_dir() else []:
        for slot in provider_dir.glob("*.slot"):
            stem_cf = slot.stem.casefold()
            if stem_cf in names:
                return True
            try:
                body = slot.read_text(encoding="utf-8")
            except OSError:
                continue
            body_cf = body.casefold()
            if rel and rel.casefold() in body_cf:
                return True
            if stem_cf in parent_names:
                parts = [p.strip() for p in body.split("|")]
                slot_task = parts[3] if len(parts) > 3 else ""
                if not slot_task or slot_task == "-" or slot_task.casefold() in names:
                    return True
    wt_branch = _worktree_branch(root, path)
    for role in list_roles(root):
        path_q = role_dir(root, role) / F_TASKS
        for task in parse_tasks(path_q):
            if task.get("status") not in ("doing", "selfcheck"):
                continue
            claimed = str(task.get("claimed_by") or "")
            if claimed and claimed.casefold() in names:
                return True
            task_id = str(task.get("id") or "")
            if claimed and claimed.casefold() in parent_names and task_id.casefold() in names:
                return True
            recorded_wt = str(task.get("worktree") or "").strip()
            if recorded_wt:
                wt_cand = Path(recorded_wt)
                wt_cand = wt_cand if wt_cand.is_absolute() else root / wt_cand
                try:
                    if wt_cand.resolve() == here_resolved:
                        return True
                except OSError:
                    pass
            branch = str(task.get("branch") or "")
            if branch and wt_branch and branch == wt_branch:
                return True
    return False


def _worktree_recently_written(here: Path, now: float, stale_minutes: int) -> bool:
    """True when anything inside the worktree changed within the stale window.

    The top directory's mtime only moves when an entry is added or removed, so a
    lane that keeps editing files inside `build/` (often gitignored) looks idle.
    Walk a bounded sample of the tree and take the newest mtime instead: a live
    lane is by definition writing, and reclaiming a busy lane destroys work that
    no commit can restore.
    """
    newest = here.stat().st_mtime
    seen = 0
    for child in here.rglob("*"):
        seen += 1
        if seen > 5000:
            break
        try:
            newest = max(newest, child.stat().st_mtime)
        except OSError:
            continue
        if (now - newest) / 60 < stale_minutes:
            return True
    return (now - newest) / 60 < stale_minutes


def _worktree_registered(project: Path, path: Path) -> bool:
    """True when this exact path is a registered worktree of the repository.

    `git worktree list --porcelain` prints one `worktree <path>` record per
    checkout, so testing the whole listing for the path as a substring matches a
    sibling whose name merely starts with ours (`Developer-1` inside
    `Developer-10`) and skips the `git worktree add` the task then records as done.
    """
    wanted = {str(path), str(path.resolve())}
    listing = _eng().run_git(project, "worktree", "list", "--porcelain").stdout.splitlines()
    for line in listing:
        if not line.startswith("worktree "):
            continue
        raw = line[len("worktree ") :].strip()
        if raw in wanted or str(Path(raw).resolve()) in wanted:
            return True
    return False


def _same_worktree_path(left: str, right: str) -> bool:
    if not left or not right:
        return False
    if left == right:
        return True
    try:
        return Path(left).resolve() == Path(right).resolve()
    except OSError:
        return False


def _worktree_locked(project: Path, path: str) -> bool:
    """True when `git worktree lock` marks this worktree as pinned."""
    listing = _eng().run_git(project, "worktree", "list", "--porcelain").stdout.splitlines()
    current = ""
    for line in listing:
        if line.startswith("worktree "):
            current = line[len("worktree ") :].strip()
        elif line.startswith("locked") and _same_worktree_path(current, path):
            return True
    return False


def _worktree_branch(root: Path, path: str) -> str:
    """The branch a worktree has checked out, or '' when detached."""
    project = _eng().project_of(root)
    listing = _eng().run_git(project, "worktree", "list", "--porcelain").stdout.splitlines()
    current = ""
    for line in listing:
        if line.startswith("worktree "):
            current = line[len("worktree ") :].strip()
        elif line.startswith("branch ") and _same_worktree_path(current, path):
            return line[len("branch ") :].strip().removeprefix("refs/heads/")
    return ""


def reclaimable_worktrees(root: Path, stale_minutes: int) -> list:
    """Worktrees under our own runtime/scratch dirs that hold nothing anyone needs.

    A worktree is reclaimable when it is ours (under `.tw/` or legacy `.pi/`), NOT the main checkout,
    has a clean `git status`, and its HEAD is already reachable from main - so
    removing it cannot lose a commit. Age only decides when we look; reachability
    and a clean tree are what make the removal safe.
    """
    project = _eng().project_of(root)
    if not _eng().is_git_repo(project):
        return []
    now = time.time()
    out = []
    listing = _eng().run_git(project, "worktree", "list", "--porcelain").stdout.splitlines()
    path = ""
    head = ""
    branch = ""
    for line in listing + ["worktree "]:
        if line.startswith("worktree "):
            if path and _worktree_reclaimable(root, path, head, branch, now, stale_minutes):
                out.append({"path": path, "head": head, "branch": branch})
            path = line[len("worktree ") :].strip()
            head = branch = ""
        elif line.startswith("HEAD "):
            head = line[len("HEAD ") :].strip()
        elif line.startswith("branch "):
            branch = line[len("branch ") :].strip().removeprefix("refs/heads/")
    return out


def _worktree_reclaimable(
    root: Path, path: str, head: str, branch: str, now: float, stale_minutes: int
) -> bool:
    project = _eng().project_of(root)
    here = Path(path)
    if not here.is_dir() or here.resolve() == project.resolve():
        return False
    allowed_roots = (
        (project / TEAM_ROOT_DIR.split("/")[0]).resolve(),
        (project / LEGACY_TEAM_ROOT_DIR.split("/")[0]).resolve(),
    )
    try:
        resolved = here.resolve()
        if not any(resolved.is_relative_to(base) for base in allowed_roots):
            return False
    except OSError:
        return False
    try:
        if _worktree_recently_written(here, now, stale_minutes):
            return False
    except OSError:
        return False
    status = _eng().run_git(here, "status", "--porcelain", "--ignored")
    if status.returncode != 0 or status.stdout.strip():
        return False
    if not head:
        return False
    if _worktree_is_busy(root, path):
        return False
    if _worktree_locked(project, path):
        return False
    return (
        _eng().run_git(project, "merge-base", "--is-ancestor", head, DEFAULT_BASE).returncode == 0
    )


def caller_agent(root: Path) -> str:
    """The lane that invoked the command, named by the worktree holding the cwd.

    A lane works inside `Runtime/Worktrees/<Agent>`, so that worktree's name is
    the caller. From the main checkout no single agent owns the tree and the
    result is empty - the caller then has to name its scope explicitly.
    """
    wt_root = (root / DIR_RUNTIME / DIR_WORKTREES).resolve()
    try:
        rel = Path.cwd().resolve().relative_to(wt_root)
    except (OSError, ValueError):
        return ""
    return rel.parts[0] if rel.parts else ""


def clean_scope(root: Path, agent: str = "", team_wide: bool = False) -> list:
    """Which lanes a clean may touch. Never more than was asked for.

    Scratch is one lane's private workspace, so the default scope is the caller
    alone and every unlink - the `--all` emptying and the `*.tmp`/`*.temp` pass -
    stays inside that lane's directory. `--team-wide` is the only way to reach
    every lane, and the locations it will touch are printed before the first
    unlink. There is no "guess and sweep" fallback: an unresolvable caller is
    refused, because the alternative is exactly the T-0005 defect - one lane's
    janitor run unlinking a peer's in-flight files, irreversibly.
    """
    agents = list_agents(root)
    if team_wide:
        return agents
    if agent:
        wanted = pascal(agent)
        for known in agents:
            if pascal(known) == wanted:
                return [known]
        die(f"no agent directory at {agent_dir(root, agent)}: check `teamwork agents`", 2)
    caller = caller_agent(root)
    if caller:
        for known in agents:
            if pascal(known) == pascal(caller):
                return [known]
    die(
        "clean needs a scope: run it from your lane worktree "
        f"({root / DIR_RUNTIME / DIR_WORKTREES}/<agent>), or pass --agent <name> to "
        "clean your own Scratch, or --team-wide to sweep every lane plus Global/ and "
        "Roles/ (the locations are printed before anything is removed)",
        2,
    )


def _shown_path(path: Path, project: Path) -> str:
    """A path as the operator sees it: relative to the project when it is inside."""
    try:
        return path.relative_to(project).as_posix()
    except ValueError:
        return str(path)


def clean_locations(root: Path, agents: list, team_wide: bool = False) -> list:
    """The directories one clean may unlink from: the lanes in scope and nothing else.

    An agent scope covers that lane's directory - its `Scratch/` plus its own
    stray temp files - and no other. `--team-wide` adds the team-shared working
    state, `Global/` and `Roles/`, where a temp file belongs to no lane in
    particular; `--all` still empties only `Scratch/`. Stray files sitting
    directly in `Agents/` belong to no lane and are left alone.
    """
    locations = [agent_dir(root, agent) for agent in agents]
    if team_wide:
        locations += [global_dir(root), roles_dir(root)]
    return locations


CITED_PATH = re.compile(r"[A-Za-z0-9_.\-/]+\.[A-Za-z0-9]+")


def clean_cited_paths(root: Path, project: Path) -> set[str]:
    """Every path token the team's own records cite: a cited path is evidence.

    A `tests run --artifact`, a `Tests.md` row, a task evidence line and a run log
    all name files inside the tree. Those names are the only durable trace that a
    file matters, so the janitor reads them before it unlinks anything: a path a
    record cites is never scratch, whatever it is called. Records live in the team
    root (`Agents/<X>/Runs/*.md`, `Roles/*/*.md`, `Knowledge.md`) and in the
    committed `docs/Team/` set, so both are read.
    """
    records = sorted(root.rglob("*.md"))
    docs = project.joinpath(*DIR_DOCS)
    if docs.is_dir():
        records += sorted(docs.glob("*.md"))
    cited: set[str] = set()
    for record in records:
        try:
            cited.update(CITED_PATH.findall(record.read_text(encoding="utf-8", errors="replace")))
        except OSError:
            continue
    return cited


def clean_is_evidence(path: Path, root: Path, cited: set[str]) -> bool:
    """Whether a path is evidence: inside `Artifacts/`, `Reports/`, `Runs/`, or cited."""
    rel = path.relative_to(root).as_posix()
    if any(part in EVIDENCE_DIRS for part in path.relative_to(root).parts[:-1]):
        return True
    return rel in cited


def require_runnable_task_graph(root: Path, role: str, tasks: list) -> None:
    """Refuse a write that would leave the task graph unrunnable.

    A dangling dep, a self-dependency or a cycle deadlocks the queue: `task next`
    then reports "no unclaimed executable task" as if the workload were empty,
    with no hint that the graph is the cause. The write is the only moment the
    operator still has the ids in hand, so the refusal happens there and names
    the offending task - for a cycle, its whole path.
    """
    problems = task_graph_problems(root, role, tasks)
    if not problems:
        return
    die(
        "refusing to write an unrunnable task graph:\n"
        + "\n".join(f"  - {problem}" for problem in problems)
        + "\n  fix a dependency with `task set <agent> <T-id> --deps ...`; "
        "`task check` reports the same problems for the whole team.",
        2,
    )
