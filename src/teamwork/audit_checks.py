"""Workspace audit section predicates and append-only/evidence integrity checks."""

from __future__ import annotations

import json
import re
import subprocess
from collections.abc import Callable
from pathlib import Path
from typing import Any

from . import evolution, harness
from .analytics import all_tasks, duplicate_task_pairs, idle_test_roles
from .config import (
    DEFAULT_BASE,
    DIR_RUNTIME,
    DIR_WORKTREES,
    F_LONG,
    F_MANIFEST,
    F_REDLINES,
    F_SHORT,
    LFS_MAX_BYTES,
    MAX_ROUNDS,
)
from .gitutil import (
    current_branch,
    git_timeout,
    ignored_files,
    is_binary_content,
    is_git_repo,
    lfs_text_mismatch,
    lfs_tracked,
    run_git,
)
from .layout import (
    disputes_path,
    docs_dir,
    global_dir,
    instances_of,
    known_instances,
    list_roles,
    project_of,
    reviews_path,
    role_dir,
    skill_file,
    skills_path,
    task_file,
    tests_path,
    work_docs_dir,
    work_repo,
)
from .names import pascal
from .records import (
    days_since,
    parse_disputes,
    parse_memory,
    parse_reviews,
    parse_skills,
    parse_tasks,
    parse_tests,
)

__all__ = [
    "SKIP_DIRS",
    "_audit_audit_trail_append_only_hash_chained",
    "_audit_blocked_tasks",
    "_audit_branch_pr_flow",
    "_audit_bug_fixes_without_a_repro_record",
    "_audit_completion_gates_shared_with_loop",
    "_audit_deliverables_awaiting_independent_review",
    "_audit_done_without_evidence_fabricated_complet",
    "_audit_dropped_under_a_live_claim",
    "_audit_evolution_framework",
    "_audit_forced_gate_overrides",
    "_audit_git_archival_lfs_large_files",
    "_audit_git_leftovers_merged_worktrees_and_stale_re",
    "_audit_layered_tests",
    "_audit_markdown_link_health_broken_malformed_ba",
    "_audit_memory_caps",
    "_audit_merged_branches_still_open",
    "_audit_open_disputes_design_decision_challenges",
    "_audit_ownership_sanity_phantom_agents_silent_o",
    "_audit_possible_duplicate_tasks_across_agents",
    "_audit_premium_lane_without_explicit_allow",
    "_audit_red_lines",
    "_audit_review_fails_without_a_reachable_detect",
    "_audit_roster_gaps_roles_with_no_instance",
    "_audit_section",
    "_audit_stale_in_progress",
    "_audit_startup_read_over_the_cap",
    "_audit_submitted_for_review_without_a_self_chec",
    "_audit_team_skills",
    "_audit_unsigned_commits_on_the_reviewed_range",
    "_is_base_checkout",
    "_local_branches",
    "_role_has_open_work",
    "_stale_remote_refs",
    "_task_has_execution_evidence",
    "_worktree_branches",
    "redlines_path",
]

SKIP_DIRS = {
    ".git",
    ".tw",
    ".pi",
    "node_modules",
    "target",
    "dist",
    "build",
    "site",
    "htmlcov",
    ".tox",
    ".nox",
    ".eggs",
    ".venv",
    "venv",
    "__pycache__",
    ".pytest_cache",
    ".mypy_cache",
    ".ruff_cache",
}


def _resolve_engine_attr(name: str, explicit: Any = None) -> Any:
    if explicit is not None:
        return explicit
    from . import engine

    return getattr(engine, name)


def redlines_path(root: Path) -> Path:
    return global_dir(root) / F_REDLINES


def _task_has_execution_evidence(t: dict) -> bool:
    """True when the task record carries proof that something was executed.

    A review pass writes review_evidence and a self-check writes self_note; a task
    closed by hand writes evidence. The audit's question is "was this verified?",
    not "was the evidence field used?", so all three count.
    """
    return any((t.get(key) or "").strip() for key in ("evidence", "review_evidence", "self_note"))


def _role_has_open_work(root: Path, role: str) -> bool:
    """True when the role's queue holds a task that is neither done nor dropped."""
    return any(
        t.get("status") not in ("done", "dropped") for t in parse_tasks(task_file(root, role))
    )


def _is_base_checkout(project: Path) -> bool:
    """True when the command runs in the base checkout, not in a lane worktree.

    The uncommitted-work rule is about the checkout that holds the default branch:
    a lane runs ``audit`` from its own worktree and must not be charged with a
    peer's uncommitted files, which it has no authority over and cannot commit.
    """
    here = run_git(Path.cwd(), "rev-parse", "--show-toplevel").stdout.strip()
    return not here or Path(here).resolve() == project.resolve()


def _local_branches(project: Path) -> list[str]:
    r = run_git(project, "for-each-ref", "--format=%(refname:short)", "refs/heads")
    return [line.strip() for line in r.stdout.splitlines() if line.strip()]


def _worktree_branches(project: Path) -> list[tuple[Path, str]]:
    """(path, branch) per registered worktree; branch is '' on a detached HEAD."""
    found: list[tuple[Path, str]] = []
    path = ""
    branch = ""
    listing = run_git(project, "worktree", "list", "--porcelain").stdout.splitlines()
    for line in listing + [""]:
        if line.startswith("worktree "):
            path = line[len("worktree ") :].strip()
            branch = ""
        elif line.startswith("branch "):
            branch = line[len("branch ") :].strip().removeprefix("refs/heads/")
        elif not line.strip() and path:
            found.append((Path(path), branch))
            path = ""
    return found


def _stale_remote_refs(project: Path) -> list[str]:
    """Tracking refs git's own prune would delete: the remote no longer has them."""
    from .archive_board import _is_offline

    if _is_offline():
        return []
    stale: list[str] = []
    remotes = [line.strip() for line in run_git(project, "remote").stdout.splitlines()]
    for remote in [name for name in remotes if name]:
        r = run_git(project, "remote", "prune", "--dry-run", remote)
        if r.returncode != 0:
            continue
        for line in (r.stdout + r.stderr).splitlines():
            if "would prune" not in line:
                continue
            ref = line.split("[would prune]", 1)[1].strip()
            if ref:
                stale.append(ref)
    return stale


def _audit_unsigned_commits_on_the_reviewed_range(
    root,
    names,
    args,
    *,
    sign_args_fn: Callable[[Path], list] | None = None,
    rev_commit_exists_fn: Callable[[Path, str], bool] | None = None,
) -> int:
    """A high finding when signing is required here and a reviewed commit is unsigned.

    The range is ``main..HEAD`` of the checkout: the commits a project would have
    had to exempt from its signature rule. Signing is never made mandatory, so a
    repository that configures no signing reports nothing and this gate only
    catches what it exists for - a commit made unsigned while the repository asked
    for a signature.
    """
    from .config import DEFAULT_BASE
    from .layout import work_repo

    sign_args = _resolve_engine_attr("_sign_args", sign_args_fn)
    rev_exists = _resolve_engine_attr("_rev_commit_exists", rev_commit_exists_fn)
    repo = Path(root) if (Path(root) / ".git").exists() else work_repo(root)
    signed = sign_args_fn(repo) if sign_args_fn is not None else sign_args(repo, root)
    if not signed:
        return 0
    if not rev_exists(repo, DEFAULT_BASE):
        return 0
    listing = run_git(repo, "log", "--format=%G?", f"{DEFAULT_BASE}..HEAD")
    if listing.returncode != 0:
        return 0
    marks = [line.strip() for line in listing.stdout.splitlines() if line.strip()]
    unsigned = [mark for mark in marks if mark in {"N", "B"}]
    if not unsigned:
        return 0
    print(
        f"- HIGH signing: {len(unsigned)} of {len(marks)} commit(s) on {DEFAULT_BASE}..HEAD are "
        "unsigned while this repository requires a signature (Settings.json "
        "SignCommits or git config commit.gpgsign); an engine commit is signed "
        "through sign_args, so an unsigned one was made outside the engine"
    )
    return len(unsigned)


def _audit_section(root: Path, names: list, args) -> int:
    hits = 0
    print(f"# Teamwork audit ({root})")
    print()
    return hits


def _audit_submitted_for_review_without_a_self_chec(root: Path, names: list, args) -> int:
    print("## submitted for review without a self-check (skipped their own test)")
    hits = 0
    for name in names:
        for t in parse_tasks(task_file(root, name)):
            if (
                t.get("review", "required") != "na"
                and t.get("self_check") not in ("passed", "na")
                and t["status"] in ("review", "done")
                and not (t.get("forced") or "").strip()
            ):
                print(
                    f"- {name} {t['id']} [{t['status']}] {t['title']} "
                    f"self_check={t.get('self_check', 'pending')}"
                )
                hits += 1
    if not hits:
        print("- none")
    return hits


def _audit_done_without_evidence_fabricated_complet(
    root: Path,
    names: list,
    args,
    *,
    archived_evidence_fn: Callable[[Path, str, dict], bool] | None = None,
) -> int:
    archived_evidence = _resolve_engine_attr("_archived_evidence", archived_evidence_fn)
    print("## done without evidence (fabricated-completion risk)")
    hits = 0
    for name in names:
        for t in parse_tasks(task_file(root, name)):
            if (
                t["status"] == "done"
                and not _task_has_execution_evidence(t)
                and not archived_evidence(root, name, t)
            ):
                print(f"- {name} {t['id']} {t['title']}")
                hits += 1
    if not hits:
        print("- none")
    print()
    return hits


def _audit_stale_in_progress(root: Path, names: list, args) -> int:
    print(f"## in progress with no update for >= {args.stale_days} days")
    hits = 0
    for name in names:
        for t in parse_tasks(task_file(root, name)):
            if (
                t["status"] in ("doing", "blocked", "review")
                and days_since(t["updated"]) >= args.stale_days
            ):
                print(
                    f"- {name} {t['id']} [{t['status']}] {t['title']} "
                    f"(updated {t['updated']}, {days_since(t['updated'])}d)"
                )
                hits += 1
    if not hits:
        print("- none")
    print()
    return hits


def _audit_possible_duplicate_tasks_across_agents(
    root: Path,
    names: list,
    args,
    *,
    duplicate_pairs_fn: Callable[[Path], list] | None = None,
) -> int:
    find_pairs = duplicate_pairs_fn or duplicate_task_pairs
    print("## possible duplicate tasks across agents")
    pairs = find_pairs(root)
    for pct, name1, task1, name2, task2 in pairs:
        print(
            f"- {pct}% similar: {name1}:{task1['id']} "
            f"{task1['title']!r}  <->  {name2}:{task2['id']} {task2['title']!r}"
        )
    if not pairs:
        print("- none")
    print()
    return len(pairs)


def _audit_memory_caps(
    root: Path,
    names: list,
    args,
    *,
    short_cap: int | None = None,
    long_cap: int | None = None,
) -> int:
    s_cap = int(_resolve_engine_attr("SHORT_CAP", short_cap))
    l_cap = int(_resolve_engine_attr("LONG_CAP", long_cap))
    print("## memory caps")
    hits = 0
    for name in names:
        d = role_dir(root, name)
        s = len(parse_memory(d / F_SHORT))
        long_n = len(parse_memory(d / F_LONG))
        if s > s_cap or long_n > l_cap:
            print(
                f"- {name} short={s}/{s_cap} long={long_n}/{l_cap} (run: consolidate --agent {name})"
            )
            hits += 1
    if not hits:
        print("- none")
    print()
    return hits


def _audit_premium_lane_without_explicit_allow(
    root: Path,
    names: list,
    args,
    *,
    premium_violations_fn: Callable[[Path], list] | None = None,
) -> int:
    from . import orchestrator as _orchestrator

    get_violations = _resolve_engine_attr("premium_lane_violations", premium_violations_fn)
    print("## cost policy (premium model on a lane)")
    violations = list(get_violations(root))
    orch_cfg = _orchestrator.load_orchestrator_config(root)
    exec_spec = str(orch_cfg.get("executor") or "").strip()
    if exec_spec and not bool(orch_cfg.get("allow_expensive", False)):
        exec_prov, exec_model = _orchestrator.split_model_spec(
            exec_spec, host=str(orch_cfg.get("host") or "")
        )
        if _orchestrator.classify_model_cost(exec_model or exec_spec, exec_prov) == "expensive":
            violations.append(
                {
                    "lane": "orchestrator-executor",
                    "scope": "orchestrator",
                    "provider": exec_prov,
                    "model": exec_model or exec_spec,
                    "reason": "expensive-executor-without-allow",
                }
            )
    for v in violations:
        print(
            f"- {v['lane']} ({v['scope']}) runs {v['provider'] or '-'}/"
            f"{v['model'] or '-'}: {v['reason']} - a premium model needs an explicit "
            "demand (D-20261117-CEO-4): set allow_premium on that lane, or move it "
            "to an economy model"
        )
    if not violations:
        print("- none")
    print()
    return len(violations)


def _audit_blocked_tasks(root: Path, names: list, args) -> int:
    print("## blocked tasks")
    hits = 0
    for name in names:
        for t in parse_tasks(task_file(root, name)):
            if t["status"] == "blocked":
                print(f"- {name} {t['id']} {t['title']} deps={t['deps'] or '-'}")
                hits += 1
    if not hits:
        print("- none")
    print()
    return hits


def _audit_deliverables_awaiting_independent_review(root: Path, names: list, args) -> int:
    """List the queue and return 0: waiting for a reviewer is not a defect.

    Charging the count to the problem total made one peer's open deliverable turn
    every other lane's `make ci-fast` red, so the informational sections report
    without gating (T-0036). The gate is the review itself.
    """
    print("## deliverables awaiting independent review")
    hits = 0
    for name in names:
        for t in parse_tasks(task_file(root, name)):
            if (
                t.get("review", "required") != "na"
                and t.get("review_status") != "passed"
                and t["status"] in ("review", "done")
            ):
                print(
                    f"- {name} {t['id']} [{t['status']}] {t['title']} "
                    f"review_status={t.get('review_status', 'pending')}"
                )
                hits += 1
    if not hits:
        print("- none")
    else:
        print(
            f"- non-blocking: {hits} deliverable(s) await an independent review; "
            "the gate is the review, not this count"
        )
    print()
    return 0


def _audit_open_disputes_design_decision_challenges(root: Path, names: list, args) -> int:
    print("## open disputes (design/decision challenges)")
    disputes = parse_disputes(disputes_path(root))
    open_d = [d for d in disputes if d["status"] != "resolved"]
    hits = 0
    for d in open_d:
        flag = ""
        if d["escalated"] or d["round"] >= MAX_ROUNDS:
            flag = "  <-- TRIBUNAL REQUIRED (CEO+CTO+CFO)"
        stale = days_since(d["updated"]) >= args.stale_days
        print(
            f"- {d['id']} round={d['round']}/{MAX_ROUNDS} "
            f"{d['raised_by']} -> {d['against']}: {d['topic']}"
            + (f" (no update {days_since(d['updated'])}d)" if stale else "")
            + flag
        )
        hits += 1
    if not hits:
        print("- none")
    print()
    return hits


def _audit_bug_fixes_without_a_repro_record(
    root: Path,
    names: list,
    args,
    *,
    archived_repro_fn: Callable[[Path, str, dict], bool] | None = None,
) -> int:
    print("## defect fixes without a fail -> pass repro record")
    hits = 0
    for name in names:
        for t in parse_tasks(task_file(root, name)):
            if t.get("kind") != "bug" or t["status"] not in ("done", "review"):
                continue
            if t.get("repro"):
                continue
            if archived_repro_fn is not None:
                has_repro = archived_repro_fn(root, name, t)
            else:
                from .commands.task import _archived_repro

                has_repro = _archived_repro(root, name, t)
            if has_repro:
                continue
            print(
                f"- {name} {t['id']}: {t['title']} ({t['status']}) has no "
                "`tests repro` record: the defect was never shown to fail first"
            )
            hits += 1
    if not hits:
        print("- none")
    return hits


def _audit_forced_gate_overrides(root: Path, names: list, args) -> int:
    print("## forced gate overrides")
    hits = 0
    for name in names:
        for t in parse_tasks(task_file(root, name)):
            if t.get("forced") and t["status"] not in ("done", "dropped"):
                print(f"- {name} {t['id']}: {t['forced']}")
                hits += 1
    if not hits:
        print("- none")
    return hits


def _audit_startup_read_over_the_cap(root: Path, names: list, args) -> int:
    """An instance whose always-on read exceeds the cap is a defect, not a metric.

    `harness budget` reports the same numbers, but a budget nobody runs is not
    enforced; the audit is where the team looks, so the overage is a problem here.
    """
    print("## startup read over the cap")
    over = harness.over_budget_rows(harness.repo_root(args), root)
    for row in over:
        print(f"- {row.instance}: {row.always_on} bytes against a cap of {row.budget}")
    if not over:
        print("- none")
    print()
    return len(over)


def _audit_dropped_under_a_live_claim(root: Path, names: list, args) -> int:
    """A drop forced past a live claim must stay visible after the task closes.

    A sweep can only erase work if nobody can see it happened. The task records the
    blockers, so this section is the audit-side half of the guard (T-0047). It is
    visible, not counted: the marker is permanent by design, so charging it to the
    problem count made the count unreachable at 0 and taught readers to ignore it.
    The house precedent is `_audit_review_fails_without_a_reachable_detect`.
    """
    print("## dropped under a live claim")
    hits = 0
    for name in names:
        for t in parse_tasks(task_file(root, name)):
            if t.get("dropped_under_live"):
                print(
                    f"- {name} {t['id']}: {t['dropped_under_live']} "
                    f"| forced: {t.get('forced') or '-'}"
                )
                hits += 1
    if not hits:
        print("- none")
    else:
        print(
            f"- non-blocking: {hits} drop(s) forced past a live claim, each carrying its "
            "reason; the marker is permanent so it stays visible, not counted"
        )
    print()
    return 0


def _audit_review_fails_without_a_reachable_detect(
    root: Path,
    names: list,
    args,
    *,
    ledger_read_fn: Callable[[Path], list] | None = None,
    ledger_detects_fn: Callable[[str], str | None] | None = None,
    detects_problem_fn: Callable[..., str] | None = None,
) -> int:
    """Count review fails with no reachable detector; never a problem, always a count.

    HERO's reachability test is adopted as a required field, but the gate can only
    police fails recorded after it: every earlier `review.fail` in the trail has no
    detector, and a record is a fact about what happened, not something to fail the
    team for later. So the section reports the rate and returns 0 - the number is
    the measurement, and `preflight`/`review` keep the gate itself.
    """
    read_ledger = _resolve_engine_attr("ledger_read", ledger_read_fn)
    get_detects = _resolve_engine_attr("ledger_detects", ledger_detects_fn)
    check_detects = _resolve_engine_attr("detects_problem", detects_problem_fn)

    print("## review fails without a reachable --detects (proportionality)")
    records = [r for r in read_ledger(root) if r.get("action") == "review.fail"]
    if not records:
        print("- no review fails recorded")
        print()
        return 0
    missing, vague = [], []
    for record in records:
        detects = get_detects(record.get("detail") or "")
        if detects is None or not detects.strip():
            missing.append(record)
            continue
        problem = check_detects(detects)
        if problem:
            vague.append((record, detects, problem))
    ok = len(records) - len(missing) - len(vague)
    print(
        f"- {len(records)} review fail(s): {ok} reachable, {len(missing)} no detector "
        f"recorded, {len(vague)} a restatement"
    )
    for record in missing[:5]:
        print(
            f"  - {record.get('ts') or '?'} {record.get('target') or '-'}: "
            "no --detects on record (legacy fail, before the field was required)"
        )
    for _record, detects, problem in vague[:5]:
        print(f"  - {detects!r}: {problem}")
    print("- non-blocking: the count is a health metric, not a gate (the gate is review)")
    print()
    return 0


def _audit_roster_gaps_roles_with_no_instance(root: Path, names: list, args) -> int:
    """A role with no instance is a gap only when work is waiting for it.

    This section used to count every role that kept its memory and queue but no
    seat, so a team between engagements could never reach 0 problems and the count
    stopped meaning anything. The section's own advice is "add an instance or
    accept that the layer is not required"; this implements the second half by
    measuring it instead of asking a reader to remember it: an unstaffed role with
    an open task is starved and is counted, an unstaffed role with an empty queue
    is printed and is not.
    """
    print("## roster gaps (roles with no instance)")
    starved = idle = 0
    for role in list_roles(root):
        if instances_of(root, role):
            continue
        if _role_has_open_work(root, role):
            print(
                f"- the {role} role has open work and no instance: its queue is starved "
                "and its layer cannot be run (add an instance in the task that needs it)"
            )
            starved += 1
        else:
            print(
                f"- the {role} role keeps its memory and queue with no instance and no "
                "open work: not counted"
            )
            idle += 1
    if not starved and not idle:
        print("- none")
    if idle:
        print(
            f"- non-blocking: {idle} unstaffed role(s) with an empty queue; the seat is "
            "added by the task that needs it, so no idle lane is paid for"
        )
    print()
    return starved


def _audit_ownership_sanity_phantom_agents_silent_o(
    root: Path,
    names: list,
    args,
    *,
    ledger_read_fn: Callable[[Path], list] | None = None,
    find_slot_provider_fn: Callable[[Path, str], str] | None = None,
) -> int:
    read_ledger = _resolve_engine_attr("ledger_read", ledger_read_fn)
    slot_provider = _resolve_engine_attr("find_slot_provider", find_slot_provider_fn)

    print("## ownership sanity (phantom agents, silent owners)")
    hits = 0
    active = {pascal(i) for i in known_instances(root)}
    retired = {
        pascal(r.get("target", ""))
        for r in read_ledger(root)
        if r.get("action") == "instance.retire" and r.get("target")
    }
    for name in names:
        for t in parse_tasks(task_file(root, name)):
            cb = t.get("claimed_by")
            if not cb:
                continue
            who = pascal(cb)
            if who in active:
                continue
            if pascal(cb) == pascal(name) and instances_of(root, name):
                continue
            if who in retired:
                if t["status"] in ("todo", "doing", "selfcheck", "review"):
                    print(
                        f"- {name} {t['id']} is {t['status']} but claimed by retired "
                        f"agent '{cb}'; reclaim or reassign it"
                    )
                    hits += 1
                continue
            print(
                f"- {name} {t['id']} claimed by unknown agent '{cb}' "
                "(no such instance; fix with 'task reclaim' or reassign)"
            )
            hits += 1
            if (
                t["status"] in ("doing", "selfcheck")
                and cb
                and days_since(t["updated"]) >= args.stale_days
            ):
                lease = slot_provider(root, cb)
                print(
                    f"- {name} {t['id']} held by {cb} with no update for "
                    f"{days_since(t['updated'])}d"
                    + (f" (lease: {lease})" if lease else " (no lease)")
                    + f": reclaim with 'task reclaim {name} {t['id']} --as <other> "
                    "--reason ...'"
                )
                hits += 1
    if not hits:
        print("- none")
    return hits


def _audit_branch_pr_flow(root: Path, names: list, args) -> int:
    print("## branch / PR flow")
    project_a = project_of(root)
    hits = 0
    if is_git_repo(project_a):
        prs = parse_reviews(reviews_path(root))
        for role in names:
            for t in parse_tasks(task_file(root, role)):
                if t.get("branch") and t["status"] in ("review", "done") and not t.get("pr"):
                    print(
                        f"- {role} {t['id']} is {t['status']} on branch {t['branch']} "
                        "with no PR: run `pr open`"
                    )
                    hits += 1
                if t.get("pr") and t["status"] == "done" and not t.get("merge_commit"):
                    print(f"- {role} {t['id']} PR {t['pr']} approved but not merged")
                    hits += 1
        for pr in prs:
            if pr["status"] == "approved" and days_since(pr["updated"]) >= args.stale_days:
                print(f"- {pr['id']} approved {days_since(pr['updated'])}d ago, not merged")
                hits += 1
            if pr["status"] == "open" and days_since(pr["updated"]) >= args.stale_days:
                print(f"- {pr['id']} open {days_since(pr['updated'])}d with no verdict")
                hits += 1
        bootstrap = {"AGENTS.md", ".gitignore", ".gitattributes"}
        pending = []
        for ln in run_git(project_a, "status", "--porcelain").stdout.splitlines():
            if not ln.strip():
                continue
            path = ln[3:].strip().strip('"')
            if ln.startswith("??") and path in bootstrap:
                continue
            pending.append(path)
        if current_branch(project_a) == DEFAULT_BASE and pending and _is_base_checkout(project_a):
            print(
                f"- uncommitted changes on {DEFAULT_BASE}: work belongs on a task branch "
                f"({', '.join(pending[:3])})"
            )
            hits += 1
    else:
        print("- no git repository: run `teamwork.py repo`")
        hits += 1
    if not hits:
        print("- none")
    return hits


def _audit_red_lines(root: Path, names: list, args) -> int:
    print("## red lines")
    rl = redlines_path(root)
    hits = 0
    if rl.exists():
        for block in re.split(r"^## ", rl.read_text(encoding="utf-8"), flags=re.M)[1:]:
            head = block.splitlines()[0].strip()
            if "[closed by" in head or "<" in head:
                continue
            reason = next(
                (
                    ln.split(":", 1)[1].strip()
                    for ln in block.splitlines()
                    if ln.startswith("- why it is a red line:")
                ),
                "",
            )
            print(f"- UNRESOLVED {head}: {reason[:70]}")
            hits += 1
    if not rl.exists():
        print("- none recorded (good: nothing has hit a red line)")
    if not hits:
        print("- no unresolved refusals")
    return hits


def _audit_team_skills(root: Path, names: list, args) -> int:
    print("## team skills")
    hits = 0
    skill_items = parse_skills(skills_path(root))
    for s in skill_items:
        fp = skill_file(root, s["path"]) if s["path"] else None
        if fp is None or not fp.exists():
            print(
                f"- {s['id']} '{s['name']}' is registered but its file is missing "
                f"({s['path'] or 'no path'})"
            )
            hits += 1
        elif s["status"] == "draft":
            print(
                f"- '{s['name']}' is still a draft: share it so peers reuse it "
                f"(skill share {s['name']} --by <you>)"
            )
            hits += 1
    if not skill_items:
        roles_with_areas: dict = {}
        for role in names:
            for t in parse_tasks(task_file(root, role)):
                if t.get("area") and t["status"] in ("done", "review"):
                    roles_with_areas.setdefault((role, t["area"]), 0)
                    roles_with_areas[(role, t["area"])] += 1
        hot = [k for k, v in roles_with_areas.items() if v >= 3]
        if hot:
            print(
                f"- {len(hot)} repeated flow(s) look worth extracting, e.g. "
                + ", ".join(f"{r}/{a} ({roles_with_areas[(r, a)]} tasks)" for r, a in hot[:3])
            )
            print("    teamwork.py skill candidates")
    if not hits:
        print("- ok")
    print()
    return hits


def _audit_completion_gates_shared_with_loop(
    root: Path,
    names: list,
    args,
    *,
    gate_report_fn: Callable[..., dict] | None = None,
) -> int:
    run_gate_report = _resolve_engine_attr("gate_report", gate_report_fn)
    hits = 0
    print("## completion gates (shared with `loop`)")
    gates = run_gate_report(root, stale_days=args.stale_days)
    if gates["blockers"] and all_tasks(root):
        for b in gates["blockers"]:
            print(f"- BLOCKER {b}")
        hits += len(gates["blockers"])
    elif gates["blockers"]:
        print(
            f"- {len(gates['blockers'])} gate(s) open, but no work has started yet: "
            + "; ".join(gates["blockers"])
        )
    else:
        print("- none: the team may stop")
    print()
    return hits


def _audit_audit_trail_append_only_hash_chained(
    root: Path,
    names: list,
    args,
    *,
    ledger_cache_behind_fn: Callable[[Path], bool] | None = None,
    ledger_verify_fn: Callable[..., list] | None = None,
    ledger_read_fn: Callable[[Path], list] | None = None,
    team_identity_fn: Callable[[Path], str] | None = None,
) -> int:
    cache_behind = _resolve_engine_attr("ledger_cache_behind", ledger_cache_behind_fn)
    verify_ledger = _resolve_engine_attr("ledger_verify", ledger_verify_fn)
    read_ledger = _resolve_engine_attr("ledger_read", ledger_read_fn)
    get_team_id = _resolve_engine_attr("team_identity", team_identity_fn)

    print("## audit trail (append-only, hash-chained)")
    hits = 0
    if cache_behind(root):
        print("- NOTE the head cache lagged the ledger (a crash artefact); it was repaired")
        verify_ledger(root, reconcile=True)
    problems_ledger = verify_ledger(root, reconcile=True)
    records = read_ledger(root)
    if not records:
        print("- no ledger records: initialise with `init` (or the trail was deleted)")
        hits += 1
    for pb in problems_ledger:
        print(f"- PROBLEM {pb}")
        hits += 1
    if records and not problems_ledger:
        print(f"- {len(records)} records, chain intact, head {records[-1]['hash'][:16]}")
    manifest = work_docs_dir(root) / F_MANIFEST
    if manifest.exists():
        try:
            mdata = json.loads(manifest.read_text(encoding="utf-8"))
            recorded = int(mdata.get("ledger", {}).get("records", 0))
            manifest_team = str(mdata.get("team_id") or "")
            current_team = get_team_id(root)
            if manifest_team and manifest_team == current_team and recorded > len(records):
                print(
                    f"- the ledger has FEWER records ({len(records)}) than the last "
                    f"audit export recorded ({recorded}): it was truncated"
                )
                hits += 1
        except (ValueError, OSError, TypeError, AttributeError):
            print(
                f"- the audit manifest ({F_MANIFEST}) is unreadable: the "
                "truncation check cannot run"
            )
            hits += 1
    unprovenanced = [
        r
        for role in names
        for r in parse_memory(role_dir(root, role) / F_SHORT)
        + parse_memory(role_dir(root, role) / F_LONG)
        if r.get("body") and not r.get("by")
    ]
    if unprovenanced:
        print(
            f"- {len(unprovenanced)} memory entr(y/ies) have no `by` provenance "
            "(who recorded it); record provenance with "
            "`remember --by <instance> --src <task> --rev <sha>`"
        )
        hits += 1
    decisions = docs_dir(root) / "Decisions.md"
    if decisions.exists():
        body = decisions.read_text(encoding="utf-8")
        blocks = re.split(r"^## ", body, flags=re.M)[1:]
        bad = []
        for b in blocks:
            head = b.splitlines()[0].strip()
            if "<" in head or head.lower().startswith("sources"):
                continue
            if "- evidence:" not in b or b.split("- evidence:", 1)[1].splitlines()[0].strip() in (
                "",
                "-",
            ):
                bad.append(head[:60])
        if bad:
            print(f"- {len(bad)} decision(s) without evidence: {', '.join(bad[:3])}")
            hits += 1
    if not hits:
        print("- ok")
    return hits


def _audit_evolution_framework(root: Path, names: list, args) -> int:
    """The Evolution page's four books: a missing table fails the audit, not skips it."""
    print("## self-evolution ledger (tables, overdue known issues, verdicts, levels)")
    result = evolution.check(root)
    for violation in result.violations:
        print(f"- {violation.code} {violation.where}: {violation.detail}")
    if not result.violations:
        print("- none")
    print()
    return result.problems


def _audit_layered_tests(
    root: Path,
    names: list,
    args,
    *,
    test_gaps_fn: Callable[[Path], list] | None = None,
    areas_in_use_fn: Callable[[Path], list] | None = None,
) -> int:
    find_test_gaps = _resolve_engine_attr("test_gaps", test_gaps_fn)
    find_areas = _resolve_engine_attr("areas_in_use", areas_in_use_fn)

    print("## layered tests")
    hits = 0
    records = parse_tests(tests_path(root))
    for r in records:
        if r["status"] == "failing":
            print(
                f"- {r['id']} {r['layer']}/{r['area']} FAILING (owner {r['owner']}): "
                f"{r['evidence']}"
            )
            hits += 1
    cmds: dict = {}
    for r in records:
        if r["command"]:
            cmds.setdefault(r["command"].strip(), []).append(r)
    for cmd, rs in cmds.items():
        if len(rs) > 1:
            who = ", ".join(f"{x['id']}({x['layer']})" for x in rs)
            print(
                f"- the same command runs in several layers: {who} -> '{cmd[:60]}' "
                "(duplicate testing; keep one)"
            )
            hits += 1
    for area, layer, why in find_test_gaps(root):
        print(f"- coverage gap {area}/{layer}: {why}")
        hits += 1
    has_work = bool(find_areas(root)) or records
    idle = idle_test_roles(root, records)
    if idle and has_work:
        for who in idle:
            print(
                f"- the {who} role has designed no tests; every agent owns and runs its own layer"
            )
            hits += 1
    elif idle:
        print(
            f"- informational: {len(idle)} role(s) have no tests yet "
            f"({', '.join(idle)}); nothing to test until work starts"
        )
    if not hits:
        print("- none")
    return hits


def _audit_git_leftovers_merged_worktrees_and_stale_re(root: Path, names: list, args) -> int:
    """Branches and worktrees a finished task left behind, never a live lane's.

    ``branch start`` creates the branch at the base tip, so before the first
    commit ``merge-base --is-ancestor`` answers "merged" for a lane that is
    actively working. Charging that to the audit failed every sibling lane's
    ``make ci-fast`` (T-0036), so a branch whose task is ``doing``, ``selfcheck``
    or ``review`` is skipped; a ``done``/``dropped`` task with the branch (or its
    worktree) still present is the real leftover and stays flagged.
    """
    print("## git leftovers: merged branches, worktrees on a dead branch, stale remote refs")
    hits = 0
    project = project_of(root)
    if is_git_repo(project):
        live_branches = {
            t["branch"]
            for name in names
            for t in parse_tasks(task_file(root, name))
            if t.get("branch") and t["status"] in ("doing", "selfcheck", "review")
        }
        local_branches = set(_local_branches(project))
        base = DEFAULT_BASE if DEFAULT_BASE in local_branches else ""
        merged_branches: set[str] = set()
        if base:
            merged_res = run_git(project, "branch", "--merged", base, "--format=%(refname:short)")
            if merged_res.returncode == 0:
                merged_branches = {
                    line.strip() for line in merged_res.stdout.splitlines() if line.strip()
                }
            for branch in sorted(local_branches):
                if branch == base or branch in live_branches:
                    continue
                if branch in merged_branches:
                    print(f"- branch {branch} is merged into {base} and still exists; delete it")
                    hits += 1
        wt_root = (root / DIR_RUNTIME / DIR_WORKTREES).resolve()
        for path, branch in _worktree_branches(project):
            if not path.resolve().is_relative_to(wt_root):
                continue
            if not branch:
                print(f"- worktree {path.name} is on a detached HEAD; remove it")
                hits += 1
            elif branch in live_branches:
                continue
            elif branch not in local_branches:
                print(f"- worktree {path.name} is on {branch}, which no longer exists; remove it")
                hits += 1
            elif base and branch in merged_branches:
                print(f"- worktree {path.name} is on merged branch {branch}; remove it")
                hits += 1
        for ref in _stale_remote_refs(project):
            print(f"- stale remote-tracking ref {ref}; run git remote prune <remote>")
            hits += 1
    if not hits:
        print("- none")
    return hits


def _audit_merged_branches_still_open(root: Path, names: list, args) -> int:
    print("## merged branches still open")
    hits = 0
    project = project_of(root)
    if is_git_repo(project):
        local_branches = set(_local_branches(project))
        for name in names:
            for t in parse_tasks(task_file(root, name)):
                b = t.get("branch")
                if b and t.get("merge_commit") and b in local_branches:
                    print(
                        f"- {name} {t['id']} {b} merged at {t['merge_commit']} but the "
                        "branch still exists; delete it"
                    )
                    hits += 1
    if not hits:
        print("- none")
    return hits


def _workspace_non_ignored_binaries(project: Path) -> tuple[list[str], list[str], list[str]]:
    all_files: list[str] = []
    for p_ in project.rglob("*"):
        try:
            rel_parts = p_.relative_to(project).parts
        except ValueError:
            rel_parts = p_.parts
        if not p_.is_file() or any(
            part in {".git", ".tw", ".pi"} | SKIP_DIRS for part in rel_parts
        ):
            continue
        all_files.append(p_.relative_to(project).as_posix())
    big: list[str] = []
    for rel in all_files:
        try:
            if (project / rel).stat().st_size > LFS_MAX_BYTES:
                big.append(rel)
        except OSError:
            pass
    ignored = ignored_files(project)
    big = [rel for rel in big if rel not in ignored]
    binaries = [b for b in big if is_binary_content(project / b)]
    return all_files, big, binaries


def _audit_git_archival_lfs_large_files(root: Path, names: list, args) -> int:
    print("## git archival (LFS + large files)")
    project = project_of(root)
    hits = 0
    if is_git_repo(project):
        attrs = project / ".gitattributes"
        if not attrs.exists() or "filter=lfs" not in attrs.read_text(encoding="utf-8"):
            try:
                probe = subprocess.run(
                    ["git", "lfs", "version"],
                    capture_output=True,
                    text=True,
                    encoding="utf-8",
                    errors="replace",
                    timeout=git_timeout(),
                )
                lfs_installed = probe.returncode == 0
            except (OSError, subprocess.TimeoutExpired):
                lfs_installed = False
            if lfs_installed:
                print("- .gitattributes has no Git LFS rules: run `teamwork.py repo`")
                hits += 1
            else:
                _all_files, _big, binaries = _workspace_non_ignored_binaries(project)
                if len(binaries) > 0:
                    print(
                        "- .gitattributes has no Git LFS rules and git-lfs is not installed: "
                        f"{len(binaries)} large binary file(s) present"
                    )
                    hits += 1
                else:
                    print(
                        "- informational: git-lfs is not installed; 0 large binary file(s) present"
                    )
        else:
            all_files, big, binaries = _workspace_non_ignored_binaries(project)
            mismatched = [rel for rel in all_files if lfs_text_mismatch(project, rel)]
            if mismatched:
                print(
                    f"- {len(mismatched)} text file(s) routed into Git LFS by a "
                    ".gitattributes pattern, e.g. "
                    + ", ".join(mismatched[:3])
                    + "\n  LFS is for binaries: a document in LFS is a pointer for "
                    "every reader without an LFS client. Drop the pattern from "
                    ".gitattributes, or make the content binary."
                )
                hits += 1
            untracked = [b for b in binaries if not lfs_tracked(project, b)]
            if untracked:
                print(
                    f"- {len(untracked)} large binary file(s) not LFS-tracked, e.g. "
                    + ", ".join(untracked[:3])
                )
                hits += 1
            if not untracked:
                text = len(big) - len(binaries)
                note = f"; {text} large text record(s) exempt from the threshold" if text else ""
                print(
                    f"- LFS rules present; {len(binaries)} large binary file(s), "
                    f"all LFS-tracked{note}"
                )
    else:
        print("- no git repository yet: run `teamwork.py repo`")
        hits += 1
    if not hits:
        print("- ok")
    return hits


def _audit_markdown_link_health_broken_malformed_ba(
    root: Path,
    names: list,
    args,
    *,
    link_report_fn: Callable[[Path, Path], dict] | None = None,
) -> int:
    run_link_report = _resolve_engine_attr("link_report", link_report_fn)
    hits = 0
    print("## markdown link health (broken / malformed / bare / missing back-links)")
    rep = run_link_report(work_repo(root), root)
    link_issues = (
        len(rep["broken"]) + len(rep["external_bad"]) + len(rep["bare"]) + len(rep["missing_back"])
    )
    if link_issues:
        print(f"- {link_issues} issue(s); run `teamwork.py links` for the list")
    else:
        print("- none")
    hits += link_issues
    print()
    return hits
