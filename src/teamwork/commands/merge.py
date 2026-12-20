"""The pr/merge command family extracted from the engine."""

from __future__ import annotations

import argparse
import os
import re
from pathlib import Path

from ..engine import (
    DEFAULT_BASE,
    DIR_DOCS,
    DIR_LOCKS,
    DIR_RUNTIME,
    _conflict_note,
    _feature_gate,
    _feature_problem_lines,
    _rebase_branch_onto_base,
    _settings_string,
    archive_ensure_entry,
    bind_caller,
    branch_exists,
    branch_worktree,
    build_commit_message,
    commit_archive_merge_sha,
    current_branch,
    die,
    find_pr,
    find_pr_exact,
    find_task,
    git_identity_args,
    git_timeout,
    is_git_repo,
    ledger_append,
    list_roles,
    lock,
    merge_tree_probe,
    new_pr,
    one_line,
    parse_reviews,
    parse_tasks,
    pascal,
    project_of,
    project_root,
    render_board_at_merge,
    require_reason,
    resolve_role,
    retire_branch,
    retire_worktree,
    review_profile_for,
    reviews_path,
    run_git,
    task_commit_identity,
    task_file,
    today_iso,
    validate_actor,
    work_repo,
    write_reviews,
    write_tasks,
)
from ..gitutil import sign_args


def cmd_pr(args) -> int:
    root = project_root(args)
    project = project_of(root)
    here = work_repo(root)
    path = reviews_path(root)

    if args.pr_cmd == "list":
        prs = parse_reviews(path)
        if args.open:
            prs = [p for p in prs if p["status"] in ("open", "approved", "changes-requested")]
        if not prs:
            print("# no PRs" + (" open" if args.open else ""))
            return 0
        print(f"# Reviews ({path})")
        for pr in sorted(prs, key=lambda x: x["id"]):
            print(
                f"- {pr['id']} [{pr['status']}] {pr['task']} {pr['branch']} "
                f"author={pr['author']} reviewer={pr['reviewer'] or '-'} "
                f"merge={pr['merge_commit'] or '-'}"
            )
            if pr["summary"]:
                print(f"    {pr['summary']}")
        return 0

    if args.pr_cmd == "merge":
        return _pr_merge(args, root, project, here, path)

    if args.pr_cmd == "set":
        return _pr_set(args, root, project, path)

    actor, role = validate_actor(root, args.agent, "PR author", allow_role=False)
    args.agent = actor
    with lock(root / DIR_RUNTIME / DIR_LOCKS / "merge.lock"):
        return _pr_open(args, root, project, here, path, role)


def _require_landed_revision(project: Path, rev: str, pr_id: str) -> None:
    """Refuse a landing revision that is not a full sha of a commit in ``project``.

    The repair exists to record the fact that the work landed, so the revision it
    writes into the record and into the ledger must name that fact and nothing
    else. An abbreviated sha, a ref name (``main``, ``HEAD``) and an object this
    clone does not carry all fail that: the first is ambiguous, the second moves,
    and the third is unverifiable. Only a full 40-hex sha that resolves to a
    commit here is accepted.
    """
    if not re.fullmatch(r"[0-9a-f]{40}", rev):
        die(
            f"--merge-commit '{rev}' is not a full commit sha: pass the 40-hex sha "
            "of the commit that landed (git rev-parse <rev>), never an abbreviated "
            "sha, a ref name or a word from a merge note.",
            2,
        )
    if not is_git_repo(project) or (
        run_git(project, "rev-parse", "--verify", "--quiet", f"{rev}^{{commit}}").returncode != 0
    ):
        die(
            f"{rev} does not resolve to a commit in {project}: {pr_id} may only be "
            "repaired with the full sha of a commit this repository carries.",
            2,
        )


def _pr_set(args, root: Path, project: Path, path: Path) -> int:
    """Correct a PR record's status by hand, with the old state kept in the ledger.

    A PR whose work landed but whose record never left ``approved`` makes
    ``audit`` report an abandoned PR on every run, and ``pr merge`` cannot fix
    it: the branch the merge would read is already gone. The repair is
    deliberately narrow - the review must have passed, a reason is mandatory,
    the recorded merge revision must be the full sha of a commit this repository
    carries, and the ledger keeps the old and the new status so the correction is
    auditable.
    """
    from ..engine import caller_agent

    actor, _arole = validate_actor(root, args.by, "repairer", allow_role=False)
    wt_actor = caller_agent(root)
    if wt_actor and pascal(wt_actor) != pascal(actor):
        bind_caller(wt_actor, "repairer")
    status = args.status
    with lock(root / DIR_RUNTIME / DIR_LOCKS / "reviews.lock"):
        prs = parse_reviews(path)
        idx = find_pr_exact(prs, args.pr)
        if idx is None:
            die(f"no PR '{args.pr}'")
        pr = prs[idx]
    old = pr["status"] or "(none)"
    req_merge = (args.merge_commit or "").strip().lower()
    if req_merge and status == "merged":
        _require_landed_revision(project, req_merge, pr["id"])
    existing = (pr.get("merge_commit") or "").strip().lower()
    if old == status and (
        not req_merge
        or req_merge == existing
        or (len(existing) >= 7 and req_merge.startswith(existing))
    ):
        if status == "merged" and (req_merge or pr.get("merge_commit")):
            _sync_task_after_repair(
                root,
                pr,
                str(req_merge or pr["merge_commit"]).strip().lower(),
                actor,
                "the PR was already merged and the task record had not caught up",
            )
        print(f"# {pr['id']} is already {status}; nothing to repair")
        return 0
    role = resolve_role(pr["role"] or pr["author"])
    if not role:
        die(f"{pr['id']} has no role or author: the PR record is incomplete")
    tpath = task_file(root, role)
    with lock(root / DIR_RUNTIME / DIR_LOCKS / f"role-{role}.lock"):
        tasks = parse_tasks(tpath)
        tidx = find_task(tasks, pr["task"]) if pr["task"] else None
        review_status = tasks[tidx].get("review_status") if tidx is not None else ""
    if review_status != "passed":
        die(
            f"refusing to set {pr['id']} to {status}: review_status="
            f"{review_status or '(no task)'}. Only a passing review may be repaired "
            "into a terminal state; an open PR is closed by its verdict.",
            2,
        )
    reason = require_reason(args.force, f"repairing {pr['id']} from {old} to {status}")
    merge_commit = (args.merge_commit or "").strip().lower()
    if status == "merged" and not merge_commit:
        die(
            f"refusing to mark {pr['id']} merged without --merge-commit <sha>: the "
            "revision that landed is the fact the repair records.",
            2,
        )
    if merge_commit:
        _require_landed_revision(project, merge_commit, pr["id"])
    with lock(root / DIR_RUNTIME / DIR_LOCKS / "reviews.lock"):
        fresh = parse_reviews(path)
        pidx = find_pr_exact(fresh, pr["id"], pr.get("branch"))
        if pidx is None:
            die(f"{pr['id']} disappeared from {path} during the repair")
        fresh[pidx]["status"] = status
        fresh[pidx]["updated"] = today_iso()
        if merge_commit:
            fresh[pidx]["merge_commit"] = merge_commit
        fresh[pidx]["notes"].append(
            f"status repaired {old} -> {status} by {actor}"
            + (f" at {merge_commit}" if merge_commit else "")
            + f": {reason}"
        )
        write_reviews(path, fresh)
    if status == "merged":
        _sync_task_after_repair(root, pr, merge_commit, actor, reason)
    ledger_append(
        root,
        "pr.repair",
        actor,
        pr["task"],
        f"{pr['id']} {old} -> {status}"
        + (f" at {merge_commit}" if merge_commit else "")
        + f": {reason}",
        merge_commit,
    )
    print(
        f"# repaired {pr['id']}: {old} -> {status}"
        + (f" at {merge_commit}" if merge_commit else "")
    )
    return 0


def _sync_task_after_repair(root: Path, pr: dict, sha: str, actor: str, reason: str) -> None:
    """Carry a repaired `merged` status onto the task that owns the PR.

    `pr merge` writes both records; a repair wrote only the PR, so `audit` kept
    reporting a merged PR as unmerged because it reads `task.merge_commit`. Two
    records that disagree about one fact are worse than no repair, so the repair
    moves the task to `done` with the same revision it just wrote to the PR.
    """
    role = resolve_role(str(pr.get("role") or pr.get("author") or ""))
    if not role:
        return
    tpath = task_file(root, role)
    if not tpath.is_file():
        return
    with lock(root / DIR_RUNTIME / DIR_LOCKS / f"role-{role}.lock"):
        tasks = parse_tasks(tpath)
        tidx = find_task(tasks, pr["task"])
        if tidx is None:
            return
        tasks[tidx]["merge_commit"] = sha
        tasks[tidx]["status"] = "done"
        tasks[tidx]["updated"] = today_iso()
        tasks[tidx]["forced"] = (
            tasks[tidx].get("forced", "") + f" | merged by repair at {sha} by {actor}: {reason}"
        ).strip(" |")
        write_tasks(tpath, tasks, role)


def _merge_branch_hint(root: Path, handle: str) -> str:
    """The branch of the task a merge names, or "" when ``handle`` is a PR id.

    ``--pr`` accepts a PR id or a task id, and a task that was reworked after
    an earlier merge still has the old (merged) PR record next to the new one,
    so an id/task match alone can return the record whose branch already sits
    in the base. The task's current branch narrows the lookup to the live record.

    The task is read under its role lock and the reviews file is read later
    under ``reviews.lock``, so the role -> reviews order that ``cmd_review``
    uses is never inverted here.
    """
    hits = []
    for role in list_roles(root):
        with lock(root / DIR_RUNTIME / DIR_LOCKS / f"role-{role}.lock"):
            tasks = parse_tasks(task_file(root, role))
        tidx = find_task(tasks, handle)
        if tidx is not None:
            branch = tasks[tidx].get("branch") or ""
            if branch:
                hits.append(branch)
    return hits[0] if len(set(hits)) == 1 else ""


def _merge_base_branch(project: Path, raw: str, pr: dict) -> str:
    """The local branch ``pr`` merges into.

    A base is normally a branch name, but a record can hold a commit sha instead
    (``branch start --base <rev>``, a hand-edited task, an older record).
    ``git checkout <sha>`` detaches HEAD, so the merge commit is created
    off-branch and the base branch never moves - the merged work is published
    nowhere and the next ``git switch <base>`` still shows the pre-merge tip.
    A branch is the only thing a merge can advance, so a raw revision is mapped
    back to the branch pointing at it (the default base first) and anything else
    is refused before git has touched the tree.
    """
    handle = (raw or "").strip() or DEFAULT_BASE
    if branch_exists(project, handle):
        return handle
    resolved = run_git(project, "rev-parse", "--verify", "--quiet", f"{handle}^{{commit}}")
    commit = resolved.stdout.strip()
    tips: list = []
    if resolved.returncode == 0 and commit:
        refs = run_git(project, "for-each-ref", "--format=%(refname:short)", "refs/heads/")
        for name in refs.stdout.split():
            tip = run_git(project, "rev-parse", "--verify", "--quiet", name).stdout.strip()
            if tip == commit:
                tips.append(name)
        if DEFAULT_BASE in tips:
            return DEFAULT_BASE
        if len(tips) == 1:
            return tips[0]
    die(
        f"{pr['id']} merges into '{handle}', which is not a local branch in {project}. "
        "Only a branch can be advanced by a merge; a bare revision would leave "
        "the merge commit on a detached HEAD and the base branch behind.\n"
        + (
            f"  branches at that commit: {', '.join(tips)}\n"
            if tips
            else "  no local branch points at it\n"
        )
        + "  re-point the base at a live branch at merge time (the approved "
        "status is kept):\n"
        f"  teamwork.py pr merge --pr {pr['id']} --by <Reviewer> --base {DEFAULT_BASE}",
        2,
    )


def _merge_touched_paths(here: Path, base: str, branch: str) -> set | None:
    """Every path the merge will write, so an uncommitted file can be proved safe.

    The dirty-tree refusal exists so a merge never stashes, reverts or overwrites a
    peer's work. A blanket refusal also blocks a merge whose paths are disjoint from
    everything uncommitted, which is the ordinary case when two lanes run at once -
    and the only sanctioned way out was to commit another lane's half-finished work.
    So the two sets are intersected instead of guessed about: only an overlap refuses.

    ``None`` means the set could not be measured, and the caller refuses: an
    unreadable diff must never read as "nothing overlaps".
    """
    diff = run_git(here, "diff", "--no-renames", "--name-only", f"{base}...{branch}")
    if diff.returncode != 0:
        return None
    return {line.strip() for line in diff.stdout.splitlines() if line.strip()}


def _merge_work_repo(project: Path, here: Path, base: str) -> Path:
    """The work tree a merge must run in: the one holding ``base``, else ``here``.

    ``git checkout`` switches only the work tree it runs in, and git refuses to
    check the same branch out twice. In the per-instance layout the base branch
    usually sits in a different work tree than the one the command ran in, so the
    merge - and the records commit that precedes it - has to run there. Merging
    in ``here`` would either fail outright or, worse, advance a work tree nobody
    expects to be on the base.
    """
    wt = branch_worktree(project, base)
    return wt if wt is not None else here


def merge_tree_blockers(root: Path, project: Path, base: str) -> list[str]:
    """Uncommitted paths that would refuse a merge into ``base``, one per record.

    A merge runs in the work tree holding ``base``, and git refuses to check that
    branch out over uncommitted work. The reviewed records under ``docs/`` are the
    merge's own to commit; anything else belongs to the lane that wrote it. Left to
    ``_pr_merge`` this is discovered *after* the verdict is recorded, which is how a
    pass becomes approved-but-unmerged work, so both callers ask first.
    """
    here = _merge_work_repo(project, work_repo(root), base)
    docs_prefix = "/".join(DIR_DOCS)
    return [
        rel
        for rel in _uncommitted_paths(here)
        if not (rel == docs_prefix or rel.startswith(docs_prefix + "/"))
    ]


MERGE_RECORD_NAMES = ("Archive.md",)
ARCHIVE_DIR_NAME = "Archive"
ARCHIVE_SEGMENT_RE = re.compile(r"^\d{4}-\d{2}-\d+\.md$")


def archive_segment_for_task(root: Path, task_id: str) -> str:
    """Project-relative shard holding ``task_id``'s archive entry, or ``""``.

    Record ids repeat across entries, so the index alone cannot name the file a
    merge must stage: the shard is found by its entry heading.
    """
    want = (task_id or "").strip()
    if not want:
        return ""
    folder = root.joinpath(*DIR_DOCS, ARCHIVE_DIR_NAME)
    if not folder.is_dir():
        return ""
    head_re = re.compile(rf"^##\s+{re.escape(want)}(?:\s|$)", re.M)
    from ..records_shard import shard_sort_key

    candidates = sorted(
        (path for path in folder.glob("*.md") if ARCHIVE_SEGMENT_RE.fullmatch(path.name)),
        key=lambda path: shard_sort_key(path.name),
        reverse=True,
    )
    for path in candidates:
        try:
            text = path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        if head_re.search(text):
            return "/".join(DIR_DOCS) + f"/{ARCHIVE_DIR_NAME}/{path.name}"
    return ""


def merge_record_paths(root: Path | None = None, task_id: str = "") -> list[str]:
    """Project-relative paths a merge's records commit owns.

    Ownership is "this pass wrote it", never "it happens to be dirty": an
    uncommitted file under ``docs/`` belongs to the lane that wrote it and stays
    that lane's to commit. With a root and a task id the index is joined by the
    shard that holds that task's entry, so a merge stages both.
    """
    docs = "/".join(DIR_DOCS)
    owned = [f"{docs}/{name}" for name in MERGE_RECORD_NAMES]
    segment = archive_segment_for_task(root, task_id) if root is not None else ""
    if segment and segment not in owned:
        owned.append(segment)
    return owned


def _merge_owned_paths(root: Path, task_id: str) -> list[str]:
    """Zero-arg-safe call form: test doubles replace ``merge_record_paths``."""
    owned = list(merge_record_paths())
    segment = archive_segment_for_task(root, task_id)
    if segment and segment not in owned:
        owned.append(segment)
    return owned


def _merge_pr_index(prs: list, handle: str, branch: str = "") -> int | None:
    """Index of the PR a merge names, preferring the live record on ``branch``.

    A PR id is globally unique, so it resolves exactly. A *task* id is unique only
    per role queue, so it must never resolve through a dead record: a lane whose
    sibling already merged would otherwise be told "already merged" and its own
    approved PR would never land (measured: P-0001 merged, P-0002 approved, bare
    ``pr merge --pr T-0001`` answered ``already merged`` and exited 0).
    """
    if branch:
        idx = find_pr_exact(prs, handle, branch)
        if idx is not None:
            return idx
    live = [i for i, pr in enumerate(prs) if _handle_matches(pr, handle) and _pr_is_live(pr)]
    if not live:
        return find_pr_exact(prs, handle)
    if len(live) == 1:
        return live[0]
    die(
        f"'{handle}' names more than one open PR ("
        + ", ".join(
            f"{prs[i]['id']} [{prs[i].get('status') or '-'}] {prs[i].get('branch') or '-'}"
            for i in live
        )
        + "); pass the PR id: pr merge --pr P-000x"
    )
    return None


def _handle_matches(pr: dict, handle: str) -> bool:
    want = (handle or "").strip().upper()
    return bool(want) and (pr["id"].upper() == want or pr["task"].upper() == want)


def _pr_is_live(pr: dict) -> bool:
    """False once a PR is merged or closed - the two states a merge must skip."""
    return (pr.get("status") or "") not in ("merged", "closed")


def _handle_is_ambiguous(prs: list, handle: str) -> bool:
    """True when a bare task id names live PRs on more than one branch."""
    branches = {
        pr.get("branch") or "" for pr in prs if _handle_matches(pr, handle) and _pr_is_live(pr)
    }
    return len(branches) > 1


def _uncommitted_paths(here: Path, *pathspec: str) -> list[str]:
    """Every path git reports as uncommitted, one path per record.

    ``-z`` is what makes a rename two records (``new`` then ``old``) instead of
    the single ``old -> new`` token plain porcelain prints: that token is a
    pathspec that matches nothing, so a staged rename was neither guarded nor
    lifted, ``git merge`` then refused the dirty index, and the run blamed the
    branch owner for a rebase that was never needed.
    """
    fields = run_git(here, "status", "--porcelain", "-z", "--", *pathspec).stdout.split("\0")
    paths: list[str] = []
    i = 0
    while i < len(fields):
        entry = fields[i]
        i += 1
        if len(entry) < 4:
            continue
        paths.append(entry[3:])
        if entry[0] in "RC" and i < len(fields):
            paths.append(fields[i])
            i += 1
    return list(dict.fromkeys(p for p in paths if p))


def _staged_paths(here: Path, paths: list[str]) -> list[str]:
    """The subset of ``paths`` whose index entry differs from HEAD."""
    return [
        rel for rel in paths if run_git(here, "diff", "--cached", "--quiet", "--", rel).returncode
    ]


def _lift_staged_entries(
    here: Path, paths: list[str]
) -> tuple[list[tuple[str, str, str]], list[str]]:
    """Take another lane's staged index entries out of the index for a merge.

    ``git merge`` refuses to run while the index differs from HEAD, so a record a
    peer had already staged blocked the merge even though the merge never touched
    it. Each entry is captured as (mode, blob, path) so a partial staging is
    restored byte for byte rather than re-staged from the work tree, and the work
    tree is never touched. A staged deletion has no entry to capture, only a path
    to unstage the same way; a staged rename arrives as its two ends (see
    ``_uncommitted_paths``), so the old one is a path to remove again and the new
    one an entry to capture. ``_return_staged_entries`` puts it all back.
    """
    staged = _staged_paths(here, paths)
    if not staged:
        return [], []
    rows = []
    for line in run_git(here, "ls-files", "-s", "--", *staged).stdout.splitlines():
        meta, _, rel = line.partition("\t")
        mode, sha, stage = meta.split()
        if rel and stage == "0":
            rows.append((mode, sha, rel))
    present = {rel for _, _, rel in rows}
    deleted = [rel for rel in staged if rel not in present]
    lifted = run_git(here, "reset", "-q", "--", *staged)
    if lifted.returncode != 0:
        die(
            "could not lift another lane's staged records out of the index for "
            "the merge, so nothing was merged:\n  "
            + (lifted.stderr.strip() or lifted.stdout.strip() or "(no output)")
        )
    return rows, deleted


def _return_staged_entries(
    here: Path, rows: list[tuple[str, str, str]], deleted: list[str]
) -> None:
    """Put another lane's staged entries back after the merge, as they were.

    A failure here is reported rather than fatal: the merge (or its rollback) is
    the outcome the caller must still hear about, and the work tree was never
    touched, so the peer only has to ``git add`` the paths again.
    """
    for mode, sha, rel in rows:
        restored = run_git(here, "update-index", "--add", "--cacheinfo", f"{mode},{sha},{rel}")
        if restored.returncode != 0:
            print(
                f"# WARNING could not restore another lane's staged {rel} to the "
                "index; the work tree is unchanged, so re-stage it:\n  "
                + (restored.stderr.strip() or restored.stdout.strip() or "(no output)")
            )
    if deleted:
        removed = run_git(here, "update-index", "--force-remove", "--", *deleted)
        if removed.returncode != 0:
            print(
                "# WARNING could not restore another lane's staged deletion of "
                + ", ".join(deleted)
                + "; re-stage it:\n  "
                + (removed.stderr.strip() or removed.stdout.strip() or "(no output)")
            )


def _producer_commit_identity(t: dict | None = None, pr: dict | None = None) -> tuple:
    """(role, note) the commit that lands or records a task is authored by.

    The log records the original author, so the producer's role mailbox authors the
    commit and its ``Role`` field, never the reviewer's (D-20261117-CEO-14). The
    note is non-empty only when nothing names a producer, so the body records that
    the reviewer authored it instead of the commit inventing a role.
    """
    for name in (
        (t or {}).get("role"),
        (pr or {}).get("role"),
        (t or {}).get("claimed_by"),
        (pr or {}).get("author"),
    ):
        role = resolve_role(name or "")
        if role:
            return role, ""
    return "reviewer", " (no producer role recorded; the reviewer authored it)"


def _sign_args(root: Path, team_root: Path | None = None) -> list:
    """The signature arguments every engine-made commit passes, from one resolver.

    ``SignCommits`` in the team ``Settings.json`` decides when it names a boolean;
    otherwise the repository's ``commit.gpgsign`` does. A team setting that cannot
    be read is not a reason to refuse a commit, so the repository decides then.
    """
    settings_root = team_root if team_root is not None else root
    try:
        setting = _settings_string(settings_root, "SignCommits")
    except (OSError, KeyError, TypeError, ValueError):
        setting = ""
    return sign_args(root, setting)


def _signing_hint(root: Path, team_root: Path | None = None) -> str:
    """The clause a refused commit carries when that commit asked to be signed."""
    if not _sign_args(root, team_root):
        return ""
    return (
        "; signing is required here (Settings.json SignCommits or git config "
        "commit.gpgsign), so a missing or unusable signing key is the cause - "
        "check git config --get user.signingkey"
    )


def _merge_commit_env(project=None, role: str = "reviewer") -> dict:
    """The environment a merge's own commit runs in.

    The R1 pre-commit hook refuses a commit on the default branch so no lane can
    land work there directly. A merge's records, board render and archive rewrite
    are the one exception the rule names, so they carry the marker explicitly
    instead of depending on whoever ran the command to export it.

    The identity is pinned here using ``task_commit_identity(role, project)``
    (the role mailbox unless ``TEAMWORK_COMMIT_IDENTITY=ambient`` is explicitly
    requested) so an exported ``GIT_AUTHOR_NAME`` left by a rebase, a forge
    runner or a wrapper shell cannot override it, and a merge never lands
    authored by the operator's ambient pair.
    """
    name, email = task_commit_identity(role, project)
    return dict(
        os.environ,
        TEAMWORK_ALLOW_MAIN="1",
        GIT_AUTHOR_NAME=name,
        GIT_AUTHOR_EMAIL=email,
        GIT_COMMITTER_NAME=name,
        GIT_COMMITTER_EMAIL=email,
    )


def _pr_merge(args, root: Path, project: Path, here: Path, path: Path) -> int:
    with lock(root / DIR_RUNTIME / DIR_LOCKS / "merge.lock"):
        hint = _merge_branch_hint(root, args.pr)
        with lock(root / DIR_RUNTIME / DIR_LOCKS / "reviews.lock"):
            prs = parse_reviews(path)
            idx = _merge_pr_index(prs, args.pr, hint)
            if idx is None:
                die(f"no PR '{args.pr}'")
            pr = prs[idx]
        merger, mrole = validate_actor(root, args.by or "reviewer", "merger", allow_role=False)
        bind_caller(merger, "merger")
        if mrole != "reviewer":
            die(
                f"only the Reviewer may merge into {pr['base']} (you passed "
                f"{merger}). A branch is merged after its review passed; the author "
                "never merges their own work."
            )
        if pascal(pr.get("author") or "") == pascal(merger):
            die(
                f"{merger} authored {pr['id']} and cannot merge it; a different "
                "instance must review and merge."
            )
        if pr["status"] == "merged":
            print(f"# {pr['id']} already merged at {pr['merge_commit']}")
            if not args.delete_branch:
                print("# kept the branch and its worktree (--keep-branch)")
            elif branch_exists(project, pr["branch"]):
                retire_worktree(root, project, branch=pr["branch"])
                retire_branch(root, here, pr["branch"], force=True)
            return 0
        if pr["status"] != "approved" and not args.force:
            die(
                f"refusing to merge {pr['id']}: PR status is {pr['status']}, not "
                "'approved'. The Reviewer must pass the review first.",
                2,
            )
        if args.force:
            args.force = require_reason(args.force, "merging without a passing review")
        role = resolve_role(pr["role"] or pr["author"])
        if not role:
            die(f"{pr['id']} has no role or author: the PR record is incomplete")
        tpath = task_file(root, role)
        with lock(root / DIR_RUNTIME / DIR_LOCKS / f"role-{role}.lock"):
            tasks = parse_tasks(tpath)
            tidx = find_task(tasks, pr["task"]) if pr["task"] else None
            t = tasks[tidx] if tidx is not None else None
        if t is None:
            die(f"task {pr['task']} not found on the {role} queue")
        if t.get("review_status") != "passed" and not args.force:
            die(
                f"refusing to merge {pr['id']}: review_status={t.get('review_status')}.\n"
                "  The Reviewer must pass it first:\n"
                f"  teamwork.py review {role} {pr['task']} --by <Reviewer instance> "
                "--result pass --evidence '<verify cmd @rev -> result>'",
                2,
            )
        requested = (getattr(args, "base", "") or "").strip()
        recorded = pr["base"] or DEFAULT_BASE
        if requested and requested != recorded:
            if branch_exists(project, recorded):
                die(
                    f"refusing to re-point {pr['id']}: its recorded base "
                    f"'{recorded}' is still a local branch, so nothing needs "
                    "re-pointing. --base repairs a base that was deleted (A-0033); "
                    "merging into a different live branch is a new PR, not a "
                    "re-point.",
                    2,
                )
            base = _merge_base_branch(project, requested, pr)
            ledger_append(
                root,
                "pr.base.repoint",
                merger,
                pr["task"],
                f"{pr['id']} base {recorded} -> {base}: the recorded base is no "
                f"longer a local branch, the approved status is kept",
            )
            print(f"# re-pointed {pr['id']} base {recorded} -> {base}")
        else:
            base = _merge_base_branch(project, recorded, pr)
        pr["base"] = base
        branch = pr["branch"]
        if not branch_exists(project, branch):
            die(f"branch {branch} no longer exists")
        if pascal(branch) == pascal(base):
            die(
                f"{pr['id']} merges {branch} into itself: the base and the PR branch "
                "are the same branch, so there is nothing to integrate.",
                2,
            )
        code, measured, paths, detail = merge_tree_probe(project, base, branch)
        forced_note = ""
        if code != 0:
            forced_note = _conflict_note(code, measured, paths, detail)
            if not args.force:
                die(
                    f"refusing to merge {pr['id']}: {branch} does not merge into "
                    f"{base}:\n  {forced_note}\n"
                    f"  Nothing was merged and {base} is unchanged. The owner must "
                    "rebase, resolve and re-submit:\n"
                    f"  git rebase {base}   # then re-submit\n"
                    "  (--force <reason> records a deliberate override)",
                    2,
                )
        feature_problems = _feature_gate(project, base, branch)
        if feature_problems and not args.force:
            die(
                f"refusing to merge {pr['id']}: the feature records at the merged tree "
                f"have {len(feature_problems)} problem(s):\n"
                + _feature_problem_lines(feature_problems)
                + f"\n  Nothing was merged and {base} is unchanged. The record already "
                "reachable from the base keeps its id, and the arriving record is "
                "renumbered before it lands (Architecture.md 13.3 rule 5); a shared "
                "path is split between the two squads.",
                2,
            )
        if args.force:
            ledger_append(
                root,
                "pr.merge.forced",
                merger,
                pr["task"],
                f"{pr['id']} merged with review_status={t.get('review_status')}"
                + (f"; mergeability overridden: {forced_note}" if forced_note else "")
                + f": {args.force}",
            )
        here = _merge_work_repo(project, here, base)
        docs_prefix = "/".join(DIR_DOCS)
        dirty = _uncommitted_paths(here)
        dirty_docs = [d for d in dirty if d == docs_prefix or d.startswith(docs_prefix + "/")]
        outside = [d for d in dirty if d not in dirty_docs]
        if outside:
            touched = _merge_touched_paths(here, base, branch)
            overlap = outside if touched is None else [d for d in outside if d in touched]
            if overlap:
                die(
                    "working tree has uncommitted work the merge would overwrite:\n  "
                    + "\n  ".join(overlap)
                    + "\n  commit it on its task branch first (branch start + commit)"
                )
            merged_paths = len(touched) if touched is not None else 0
            print(
                "# uncommitted work outside docs/ is disjoint from every merged path: "
                + ", ".join(outside[:3])
                + (" and more" if len(outside) > 3 else "")
                + " - preserved untouched"
            )
            ledger_append(
                root,
                "pr.merge.dirty_disjoint",
                merger,
                pr["task"],
                f"{pr['id']} merged over uncommitted work disjoint from its own paths: "
                + ", ".join(outside[:5])
                + f" (merged paths: {merged_paths})",
            )
        was_on = current_branch(here)
        owned = _merge_owned_paths(here, pr["task"])
        rendered = [rel for rel in owned if rel in dirty]
        if was_on != base and rendered:
            blocked = (
                run_git(here, "diff", "--quiet", was_on or "HEAD", base, "--", *rendered).returncode
                != 0
            )
            if blocked:
                run_git(here, "checkout", "--", *rendered)
                print(
                    "# discarded this pass's uncommitted render of "
                    + ", ".join(rendered)
                    + f"; it is re-rendered on {base}"
                )
        base_sha = run_git(here, "rev-parse", base).stdout.strip()
        r = run_git(here, "checkout", base)
        if r.returncode != 0:
            die(f"could not switch to {base} in {here}: {r.stderr.strip()}")
        if current_branch(here) != base:
            if was_on:
                run_git(here, "checkout", was_on)
            die(
                f"could not put {here} on {base} (it ended up on "
                f"{current_branch(here) or 'a detached HEAD'}); nothing was merged.",
                2,
            )
        print(archive_ensure_entry(root, role, t, repo=here))
        dirty_docs = _uncommitted_paths(here, docs_prefix)
        records = [rel for rel in owned if rel in dirty_docs]
        foreign = [rel for rel in dirty_docs if rel not in owned]
        if foreign:
            print(
                "# left "
                + ", ".join(foreign)
                + " uncommitted: another lane's record is not part of this merge's commit"
            )
        producer, fallback_note = _producer_commit_identity(t, pr)
        if records:
            run_git(here, "add", "--", *records)
            rec_msg = build_commit_message(
                producer,
                {
                    "type": "chore",
                    "area": "records",
                    "task": pr["task"],
                    "producers": pr["author"],
                    "goal": f"record the accepted result of {pr['id']}",
                    "deliverable": ", ".join(records),
                    "why": "the evidence ledger and plan must match the merged revision",
                    "status": "recorded",
                    "result": f"review {t.get('review_status')} by {t.get('reviewer') or merger}"
                    + fallback_note,
                },
            )
            rr = run_git(
                here,
                *git_identity_args(producer, here),
                *_sign_args(here, root),
                "commit",
                "-q",
                "-F",
                "-",
                "--",
                *records,
                timeout=git_timeout(),
                env=_merge_commit_env(here, producer),
                stdin_text=rec_msg,
            )
            if rr.returncode != 0:
                run_git(here, "reset", "-q", "--", *records)
                die(
                    "could not commit the generated records (a hook or config "
                    "blocked it)"
                    + _signing_hint(here, root)
                    + "; nothing was merged and the records stay staged "
                    "for a retry:\n  "
                    + (rr.stderr.strip() or rr.stdout.strip() or "(no output)").replace(
                        "\n", "\n  "
                    )
                )
            print(f"# recorded {len(records)} team record(s) on {base} before merging")
            base_sha = run_git(here, "rev-parse", base).stdout.strip()
        message = build_commit_message(
            producer,
            {
                "type": "chore",
                "area": "merge",
                "task": pr["task"],
                "producers": pr["author"],
                "goal": f"integrate {pr['id']} into {base}",
                "deliverable": f"merge of {branch}",
                "why": f"review passed: {t.get('evidence') or 'see task evidence'}",
                "status": f"merged into {base}",
                "result": f"review by {t.get('reviewer') or args.by} ({t.get('review_status')})"
                + fallback_note,
            },
        )
        lifted = _lift_staged_entries(here, foreign)
        try:
            if args.squash:
                r = run_git(here, "merge", "--squash", branch)
                if r.returncode == 0:
                    r = run_git(
                        here,
                        *git_identity_args(producer, here),
                        *_sign_args(here, root),
                        "commit",
                        "-q",
                        "-F",
                        "-",
                        timeout=git_timeout(),
                        env=_merge_commit_env(here, producer),
                        stdin_text=message,
                    )
                merged = r
            else:
                moved, why = _rebase_branch_onto_base(
                    root, project, here, base, branch, t, producer
                )
                if why:
                    die(
                        f"refusing to merge {pr['id']}: {base} has moved and {branch} "
                        f"cannot be rebased onto it:\n  {why}\n"
                        "  Nothing was merged and the base is unchanged. The owner "
                        "rebases and re-submits:\n"
                        f"  git -C <the task's worktree> rebase {base}",
                        2,
                    )
                if moved:
                    print(
                        f"# rebased {branch} onto {base}: the task lands as its one "
                        "commit on a linear history"
                    )
                merged = run_git(here, "merge", "--ff-only", branch)
            if merged.returncode != 0:
                run_git(here, "merge", "--abort")
                if args.squash:
                    run_git(here, "reset", "--hard", base_sha or "HEAD")
                die(
                    "merge conflict or failure on "
                    f"{branch}; nothing was merged and {base} is back at "
                    f"{base_sha[:7] if base_sha else 'HEAD'}. The owner must rebase:\n"
                    f"{merged.stderr.strip() or merged.stdout.strip()}"
                )
            if (
                args.squash
                and base_sha
                and run_git(here, "diff", "--quiet", f"{base_sha}..HEAD").returncode == 0
            ):
                run_git(here, "reset", "--hard", base_sha)
                die("squash merge produced no change; nothing merged")
        finally:
            _return_staged_entries(here, *lifted)
        sha = run_git(here, "rev-parse", "--short", "HEAD").stdout.strip()
        with lock(root / DIR_RUNTIME / DIR_LOCKS / f"role-{role}.lock"):
            tasks = parse_tasks(tpath)
            tidx = find_task(tasks, pr["task"])
            if tidx is not None and tasks[tidx].get("review_status") != "passed" and not args.force:
                run_git(here, "reset", "--hard", base_sha)
                die(
                    f"review of {pr['task']} changed during the merge; the merge was "
                    "rolled back and nothing was integrated.",
                    2,
                )
            if tidx is not None:
                tasks[tidx]["merge_commit"] = sha
                tasks[tidx]["status"] = "done"
                tasks[tidx]["base"] = base
                tasks[tidx]["updated"] = today_iso()
                write_tasks(tpath, tasks, role)
            with lock(root / DIR_RUNTIME / DIR_LOCKS / "reviews.lock"):
                fresh_prs = parse_reviews(path)
                pidx = find_pr_exact(fresh_prs, pr["id"], pr.get("branch"))
                if pidx is not None:
                    fresh_prs[pidx]["status"] = "merged"
                    fresh_prs[pidx]["reviewer"] = merger
                    fresh_prs[pidx]["merge_commit"] = sha
                    fresh_prs[pidx]["base"] = base
                    fresh_prs[pidx]["updated"] = today_iso()
                    fresh_prs[pidx]["notes"].append(f"merged into {base} at {sha} by {merger}")
                    if args.force:
                        fresh_prs[pidx]["notes"].append(f"FORCED merge by {merger}: {args.force}")
                    write_reviews(path, fresh_prs)
        ledger_append(
            root, "pr.merge", merger, pr["task"], f"{pr['id']} {branch} -> {base} at {sha}", sha
        )
        print(f"# merged {pr['id']} {branch} -> {base} at {sha} by {merger}")
        print(render_board_at_merge(root, here, pr))
        print(commit_archive_merge_sha(root, here, branch, sha, pr, merger))
        if not args.keep_branch:
            retire_worktree(root, project, t, branch)
            if retire_branch(root, here, branch, force=args.squash):
                ledger_append(
                    root,
                    "branch.retire",
                    merger,
                    pr["task"],
                    f"deleted {branch} after {pr['id']} merged",
                    sha,
                )
        else:
            print("# kept the branch and its worktree (--keep-branch)")
        if was_on and was_on != base and branch_exists(here, was_on):
            r = run_git(here, "checkout", was_on)
            if r.returncode == 0:
                print(f"# restored {was_on} in {here}")
            else:
                print(
                    f"# WARNING could not restore {was_on} in {here}: "
                    f"{r.stderr.strip() or r.stdout.strip()}"
                )
        return 0


def _merge_args(
    pr_id: str, reviewer: str, *, keep_branch: bool = False, force: str = ""
) -> argparse.Namespace:
    """The ``pr merge`` argument set a passing review triggers.

    A pass is the merge trigger, so the two-stage gate collapses into one
    command: the Reviewer that verified the revision also lands it, and the
    branch is deleted. The defaults match ``pr merge`` exactly - no squash, no
    forced gate, branch retired - so the recorded merge is the one a human
    would have produced by hand.
    """
    return argparse.Namespace(
        pr=pr_id,
        by=reviewer,
        base="",
        squash=False,
        keep_branch=keep_branch,
        delete_branch=not keep_branch,
        force=force,
    )


def merge_after_pass(
    root: Path,
    role: str,
    t: dict,
    reviewer: str,
    *,
    keep_branch: bool = False,
    force: str = "",
) -> bool:
    """Merge the reviewed PR now that it passed, and close its branch.

    Returning ``True`` means the work is in the base branch. A ``False`` return
    never loses the verdict: the pass, its evidence and the archive entry are
    already recorded, so the merge can be re-run by hand and the review is not
    submitted twice.

    The merge is skipped - not failed - when the deliverable has no PR, when
    there is no git repository, or when the branch is already gone (a re-review
    of merged work). A real git failure is reported as a merge defect, because a
    passing review that cannot land is exactly the bottleneck this removes.

    ``force`` is the pass's own ``--force`` reason, forwarded so a deliberate
    override of the mergeability probe is the same recorded decision at the merge
    as it was at the verdict instead of a second, silent refusal.
    """
    pr_id = t.get("pr") or ""
    if not pr_id:
        print(
            "# no PR to merge: the deliverable is review-passed and done "
            f"('pr open --agent {t.get('claimed_by') or role} --task {t['id']}' "
            "opens one if it ships a branch)"
        )
        return False
    project = project_of(root)
    if not is_git_repo(project):
        print("# no git repository: nothing to merge, the verdict stands")
        return False
    path = reviews_path(root)
    prs = parse_reviews(path)
    idx = _merge_pr_index(prs, pr_id, t.get("branch") or "")
    if idx is None:
        print(f"# PR {pr_id} is not in {path.name}: nothing to merge")
        return False
    pr = prs[idx]
    if pr.get("status") == "merged":
        print(f"# {pr['id']} already merged at {pr.get('merge_commit') or 'an earlier revision'}")
        return True
    branch = pr.get("branch") or ""
    if branch and not branch_exists(project, branch):
        print(f"# branch {branch} no longer exists; nothing to merge")
        return False
    blockers = merge_tree_blockers(root, project, pr.get("base") or DEFAULT_BASE)
    if blockers:
        print(
            "# the pass is recorded but the merge cannot land: the work tree on "
            f"{pr.get('base') or DEFAULT_BASE} has uncommitted work that is not this "
            "merge's own record:\n  "
            + "\n  ".join(blockers)
            + "\n# commit or stash it, then land it with:\n"
            f"#   teamwork.py pr merge --pr {pr['id']} --by {reviewer}"
        )
        return False
    try:
        _pr_merge(
            _merge_args(pr["id"], reviewer, keep_branch=keep_branch, force=force),
            root,
            project,
            work_repo(root),
            path,
        )
    except SystemExit as exc:
        code = exc.code if isinstance(exc.code, int) else 1
        print(
            f"# the pass is recorded but the merge did not run (exit {code}). The work "
            "is NOT in the base branch yet; fix the cause and land it with:\n"
            f"#   teamwork.py pr merge --pr {pr['id']} --by {reviewer}"
        )
        return False
    return True


def _pr_open(args, root: Path, project: Path, here: Path, path: Path, role: str) -> int:
    tpath = task_file(root, role)
    lock_path = root / DIR_RUNTIME / DIR_LOCKS / f"role-{role}.lock"
    with lock(lock_path):
        tasks = parse_tasks(tpath)
        tidx = find_task(tasks, args.task)
        if tidx is None:
            die(f"no task '{args.task}' on the {role} queue")
        t = tasks[tidx]
    if t.get("review", "required") != "na" and t.get("self_check") != "passed":
        die(
            f"run your own self-check before opening a PR on {t['id']}:\n"
            f"  1) task set {role} {t['id']} --status selfcheck\n"
            f"  2) selfcheck {role} {t['id']} --by {args.agent} --note '...' "
            "--test '<cmd @rev -> result>'",
            2,
        )
    if not t.get("branch"):
        die(
            f"{t['id']} has no branch; start one: "
            f"teamwork.py branch start --agent {args.agent} --task {t['id']}"
        )
    with lock(root / DIR_RUNTIME / DIR_LOCKS / "reviews.lock"):
        prs = parse_reviews(path)
        existing = find_pr(prs, t["id"], t.get("branch"))
        if existing is not None:
            pr = prs[existing]
            pr["status"] = "open"
            pr["updated"] = today_iso()
            if args.summary:
                pr["summary"] = one_line(args.summary)
            pr["notes"].append(f"re-submitted by {args.agent} after rework")
        else:
            pr = new_pr(
                args.title or t["title"],
                task=t["id"],
                role=role,
                author=args.agent,
                branch=t["branch"],
                base=args.base or t.get("base") or DEFAULT_BASE,
                summary=args.summary or t.get("self_note", ""),
            )
            pr["notes"].append(f"opened by {args.agent}")
            prs.append(pr)
        write_reviews(path, prs)
    with lock(lock_path):
        fresh = parse_tasks(tpath)
        idx = find_task(fresh, t["id"])
        if idx is None:
            die(f"task {t['id']} disappeared while the PR was being opened")
        fresh[idx]["pr"] = pr["id"]
        fresh[idx]["status"] = "review"
        fresh[idx]["updated"] = today_iso()
        t = fresh[idx]
        write_tasks(tpath, fresh, role)

    pushed = ""
    if args.push:
        remote = run_git(here, "remote").stdout.split()
        if not remote:
            pushed = "no remote configured; PR record stays local"
        else:
            r = run_git(here, "push", "-u", remote[0], t["branch"])
            pushed = (
                f"pushed {t['branch']} to {remote[0]}"
                if r.returncode == 0
                else f"push failed: {r.stderr.strip()}"
            )
    ledger_append(
        root, "pr.open", args.agent, t["id"], f"{pr['id']} {pr['branch']} -> {pr['base']}", "", role
    )
    print(f"# {pr['id']} open: {pr['title']}")
    print(f"#   branch {pr['branch']} -> {pr['base']}   author {pr['author']}")
    profile, reason = review_profile_for(root, role, t)
    print(f"#   review profile: {profile} ({reason})   (packet: review {role} {t['id']} --packet)")
    if pushed:
        print(f"#   {pushed}")
    print(
        f"#   Reviewer: teamwork.py review {role} {t['id']} --by <Reviewer instance> "
        "--result pass|fail ..."
    )
    print(
        f"#   a passing review merges it: teamwork.py review {role} {t['id']} "
        f"--by <Reviewer instance> --result pass --evidence ..."
    )
    return 0
