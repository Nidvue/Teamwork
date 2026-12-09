"""The review command family: queue, claim, next, verdict and pass detail.

The bodies are byte-identical to the ones this module was extracted from; every
helper they call still lives in ``teamwork.engine`` and is imported from there.
"""

from __future__ import annotations

import time
from pathlib import Path

from ..engine import (
    DEFAULT_BASE,
    DIR_DOCS,
    DIR_LOCKS,
    DIR_RUNTIME,
    LEDGER_DETAIL_CHARS,
    PRIORITY_ORDER,
    REVIEW_FAIL_LIMIT,
    REVIEW_REACHABILITY_RULE,
    _claim_note,
    _conflict_note,
    _feature_gate,
    _feature_problem_lines,
    _review_tree_lines,  # noqa: F401
    _task_undo_class,
    archive_append,
    artifact_digests,
    authorized_reason,
    awaiting_review,
    bind_caller,
    boardlib,
    branch_exists,
    branch_worktree,
    claim_stamp,
    commit_records_entry,
    credit_refusal,
    creditable_tests,
    current_branch,
    days_since,
    detects_problem,
    die,
    expired_review_claims,
    find_pr,
    find_pr_exact,
    find_task,
    grades,
    held_review_items,
    instances_of,
    is_git_repo,
    ledger_append,
    ledger_key_hint,
    lock,
    merge_after_pass,
    merge_tree_blockers,
    merge_tree_probe,
    one_line,
    open_review_items,
    parse_reviews,
    parse_tasks,
    pascal,
    project_of,
    project_root,
    re,
    record_revision,
    require_reason,
    resolve_role,
    review_claim_state,
    review_is_held,
    review_lane_notes,
    review_lease_for_profile,
    review_mechanical,
    review_packet,
    review_profile_for,
    review_revision,
    reviews_path,
    run_git,
    stored_claim_lease,
    task_file,
    today_iso,
    validate_actor,
    view_text,
    write_reviews,
    write_tasks,
)


def _review_claim(root: Path, args) -> int:
    """Take a deliverable off the shared review queue, or hand it back.

    Reviews are independent by design, so several lanes may run at once. The
    queue is shared, so a lane must announce which deliverable it took: without
    that the lanes collide on one deliverable and leave the rest unreviewed.
    """
    claim, release = bool(args.claim), bool(args.release)
    renew = bool(getattr(args, "renew", False))
    if sum((claim, release, renew)) > 1:
        die("--claim, --release and --renew are mutually exclusive", 2)
    if not (args.agent and args.handle):
        die("usage: review <role> <T-id> --claim|--release|--renew --by <Reviewer instance>", 2)
    if args.result:
        die(
            f"--claim/--release/--renew do not take --result {args.result}; the verdict is separate",
            2,
        )
    role = resolve_role(args.agent)
    reviewer, rrole = validate_actor(root, args.by or "reviewer", "reviewer", allow_role=False)
    bind_caller(reviewer, "reviewer")
    if rrole != "reviewer":
        die(f"only the Reviewer role may hold a review (you passed {reviewer}).", 2)
    verb = "renew" if renew else ("claim" if claim else "release")
    path = task_file(root, role)
    with lock(root / DIR_RUNTIME / DIR_LOCKS / f"role-{role}.lock"):
        tasks = parse_tasks(path)
        idx = find_task(tasks, args.handle)
        if idx is None:
            die(f"no task '{args.handle}' for {role}")
        t = tasks[idx]
        if t.get("review", "required") == "na":
            print(f"teamwork: {role}/{t['id']} is review=na; nothing to {verb}")
            return 0
        if t.get("review_status") == "passed":
            die(f"{role}/{t['id']} already passed review; nothing to {verb}", 2)
        if t["status"] in ("todo", "dropped"):
            die(
                f"refusing to {verb} {role}/{t['id']}: status is {t['status']}, nothing is awaiting review",
                2,
            )
        if pascal(t.get("claimed_by") or "") == pascal(reviewer):
            die(
                f"{reviewer} produced {t['id']} and cannot review it; another lane must take it.", 2
            )
        lane, age, held = review_claim_state(t)
        profile, _reason = review_profile_for(root, role, t)
        lease = (
            (stored_claim_lease(t) or review_lease_for_profile(root, profile))
            if renew
            else review_lease_for_profile(root, profile)
        )
        if renew:
            if not lane:
                die(f"{role}/{t['id']} is not claimed; take it with --claim", 2)
            if pascal(lane) != pascal(reviewer):
                die(f"{role}/{t['id']} is held by {lane}; only that lane renews its lease", 2)
            t["review_claim_ts"] = claim_stamp()
            write_tasks(path, tasks, role)
            ledger_append(
                root,
                "review.renew",
                reviewer,
                t["id"],
                f"{role}/{t['id']} lease renewed for {lease}m",
                "",
                role,
            )
            print(f"teamwork: {reviewer} renewed {role}/{t['id']} for {lease} min")
            return 0
        if claim:
            if held and pascal(lane) != pascal(reviewer):
                die(
                    f"{role}/{t['id']} is held by {lane} ({age}m into the "
                    f"{lease}m lease): let it finish, renew it, or wait for the lease "
                    "to expire and take it over",
                    2,
                )
            took_over = (
                f" (took over {lane}'s expired claim after {age if age is not None else 0}m)"
                if lane and pascal(lane) != pascal(reviewer)
                else ""
            )
            t["review_claim"] = reviewer
            t["review_claim_ts"] = claim_stamp()
            t["review_claim_profile"] = profile
            t["review_claim_lease"] = str(lease)
            write_tasks(path, tasks, role)
            ledger_append(
                root,
                "review.claim",
                reviewer,
                t["id"],
                f"{role}/{t['id']} claimed for review ({profile} profile, lease {lease}m){took_over}",
                "",
                role,
            )
            print(
                f"teamwork: {reviewer} holds {role}/{t['id']} for {lease} min: "
                f"review {role} {t['id']} --by {reviewer} --result pass --evidence "
                "'<cmd @rev -> result>', renew with --renew, or hand it back with --release"
            )
            return 0
        if not lane:
            print(f"teamwork: {role}/{t['id']} is not claimed; nothing to release")
            return 0
        other = pascal(lane) != pascal(reviewer)
        if other and not args.force:
            die(
                f"{role}/{t['id']} is held by {lane}"
                + (f" ({age}m into its lease)" if held else "")
                + f": only that lane releases it, or force it with --force <reason> "
                f"(use it when {lane} is dead)",
                2,
            )
        forced = ""
        if other:
            args.force = require_reason(args.force, "another lane's claim")
            forced = f" forced by {reviewer}: {args.force}"
        t["review_claim"] = ""
        t["review_claim_ts"] = ""
        t["review_claim_profile"] = ""
        t["review_claim_lease"] = ""
        write_tasks(path, tasks, role)
        ledger_append(
            root,
            "review.release",
            reviewer,
            t["id"],
            f"{role}/{t['id']} released by {lane}{forced}",
            "",
            role,
        )
        print(f"teamwork: {role}/{t['id']} is back on the shared review queue")
        return 0


def review_claim_clear(root: Path, role: str, handle: str, by: str = "reconcile") -> bool:
    """Drop a review claim the holder can no longer act on. True when one was cleared.

    Only the claim fields change: the deliverable, its findings and its review
    status are untouched, so releasing a dead lane's claim returns the work to the
    shared queue exactly as the holder left it. A claim already empty is a no-op.
    """
    path = task_file(root, role)
    with lock(root / DIR_RUNTIME / DIR_LOCKS / f"role-{role}.lock"):
        tasks = parse_tasks(path)
        idx = find_task(tasks, handle)
        if idx is None:
            return False
        t = tasks[idx]
        if not str(t.get("review_claim") or "").strip():
            return False
        t["review_claim"] = ""
        t["review_claim_ts"] = ""
        t["review_claim_profile"] = ""
        t["review_claim_lease"] = ""
        write_tasks(path, tasks, role)
    ledger_append(
        root,
        "review.release",
        by,
        t["id"],
        f"{role}/{t['id']} released by reconcile: the holder has no live lane",
        "",
        role,
    )
    return True


def _review_next(root: Path, args) -> int:
    """Claim the highest-priority unclaimed deliverable and print its packet.

    One step instead of two (read the queue, then claim): the reviewer lane's
    setup cost is the thing that makes the queue the bottleneck. The claim is
    re-checked and written under the owner's role lock, so two lanes racing for
    the same item cannot both win it.
    """
    reviewer, rrole = validate_actor(root, args.by or "reviewer", "reviewer", allow_role=False)
    bind_caller(reviewer, "reviewer")
    if rrole != "reviewer":
        die(f"only the Reviewer role may claim a review (you passed {reviewer}).", 2)
    for _owner, t, lane, _age in held_review_items(root):
        if review_is_held(t) and pascal(lane) == pascal(reviewer):
            die(
                f"{reviewer} already holds {t['id']}. Finish it, --renew it, or "
                "--release it before taking another: a deep review is not divisible.",
                2,
            )
    for owner, t in open_review_items(root):
        if pascal(t.get("claimed_by") or "") == pascal(reviewer):
            continue
        path = task_file(root, owner)
        with lock(root / DIR_RUNTIME / DIR_LOCKS / f"role-{owner}.lock"):
            tasks = parse_tasks(path)
            idx = find_task(tasks, t["id"])
            if idx is None:
                continue
            fresh = tasks[idx]
            if (
                fresh.get("review_status") == "passed"
                or fresh["status"] not in ("review", "done")
                or review_is_held(fresh)
            ):
                continue
            profile, reason = review_profile_for(root, owner, fresh)
            lease = review_lease_for_profile(root, profile)
            fresh["review_claim"] = reviewer
            fresh["review_claim_ts"] = claim_stamp()
            fresh["review_claim_profile"] = profile
            fresh["review_claim_lease"] = str(lease)
            write_tasks(path, tasks, owner)
        ledger_append(
            root,
            "review.claim",
            reviewer,
            fresh["id"],
            f"{owner}/{fresh['id']} claimed by --next ({profile} profile, lease {lease}m)",
            "",
            owner,
        )
        print(
            f"# {reviewer} claims {owner}/{fresh['id']} "
            f"({profile} profile, lease {lease}m, reason: {reason})"
        )
        print()
        print(review_packet(root, owner, fresh, full=bool(getattr(args, "full", False))))
        return 0
    print("# nothing awaiting review: the queue is empty")
    return 3


def _release_sibling_reviews(root: Path, role: str, task_id: str, keeper: str) -> list[str]:
    """Stop every other live review lane on a deliverable whose verdict landed.

    Two Reviewers may work one deliverable; the second is a second opinion, not a
    duplicate queue entry. Once a verdict is recorded the other lanes have nothing
    left to verify, so each is stopped, its slot is handed back, and its instance is
    told why. The lane that recorded the verdict is never stopped by its own pass.
    """
    from .. import lanes as lane_runtime
    from .. import messages

    released: list[str] = []
    roster = instances_of(root, "reviewer")
    known = {pascal(name) for name in roster}
    for run in lane_runtime.load_runs(root):
        if str(run.get("state") or "") not in lane_runtime.LIVE:
            continue
        if pascal(str(run.get("review_owner") or "")) != pascal(role):
            continue
        if str(run.get("task") or "") != task_id:
            continue
        agent = str(run.get("agent") or "")
        if pascal(agent) == pascal(keeper):
            continue
        pid = int(run.get("pid") or 0)
        lane_runtime.terminate(pid)
        for _ in range(50):
            if not lane_runtime.pid_alive(pid):
                break
            time.sleep(0.02)
        now = time.strftime("%Y-%m-%dT%H:%M:%S")
        run["state"] = lane_runtime.STOPPED
        run["finished"] = now
        run["stopped_by"] = keeper
        run["reason"] = f"{role}/{task_id} passed review by {keeper}: this lane was released"
        lane_runtime.release_slot(root, str(run.get("provider") or ""), agent, time.time())
        lane_runtime.write_run(root, run)
        if pascal(agent) in known:
            try:
                messages.send(
                    root,
                    sender=keeper,
                    recipient=agent,
                    priority="high",
                    subject=f"{role}/{task_id} passed review: your lane was released",
                    body=(
                        f"{keeper} recorded the verdict for {role}/{task_id} at {now}. "
                        f"Your review lane {run.get('id')} was stopped because the deliverable "
                        "already passed; a second verdict would be refused as a duplicate."
                    ),
                    task=task_id,
                    roster=roster,
                )
            except (OSError, ValueError):
                pass
        ledger_append(
            root,
            "review.release",
            keeper,
            task_id,
            (
                f"{role}/{task_id} released lane {run.get('id')} ({agent}): "
                f"the verdict landed by {keeper}"
            ),
            "",
            role,
        )
        released.append(f"{agent} ({run.get('id')})")
    return released


def _review_pass_detail(t: dict, args, claim_note: str, probe_note: str) -> str:
    """The ``review.pass`` ledger detail, with any override in front of the evidence.

    The task queue is local and gitignored, so the hash-chained ledger is the only
    durable proof that a safety override happened - and it is what a reader consults
    long after the queue has moved on. So the override markers LEAD the detail and
    the cut is the ledger's own field width (``LEDGER_DETAIL_CHARS``): building
    ``evidence + markers`` and cutting the tail swallowed the whole override as soon
    as a Reviewer wrote the ~160-character evidence line a real review carries, which
    made the durable record disagree with the task's ``forced`` field.
    """
    override = f"FORCED: {args.force}" if getattr(args, "force", "") else ""
    if probe_note:
        marker = f"mergeability overridden: {probe_note}"
        override = f"{override} | {marker}" if override else marker
    tail = (t.get("review_evidence") or t.get("findings") or "")[:150] + claim_note
    detail = f"{override} | {tail}" if override else tail
    return detail[:LEDGER_DETAIL_CHARS]


def cmd_review(args) -> int:
    root = project_root(args)
    if getattr(args, "packet", False) and (
        args.claim
        or args.release
        or getattr(args, "renew", False)
        or getattr(args, "next", False)
        or args.result
    ):
        die("--packet is read-only; claim or verdict separately", 2)
    if getattr(args, "next", False):
        if args.queue or args.claim or args.release or getattr(args, "renew", False) or args.result:
            die("--next is its own mode; it claims one deliverable and prints its packet", 2)
        if args.agent or args.handle:
            die(
                "--next picks the highest-priority unclaimed deliverable itself; "
                "take a specific one with review <role> <T-id> --claim",
                2,
            )
        return _review_next(root, args)
    if args.queue:
        return _review_queue(
            root,
            full=bool(getattr(args, "full", False)),
            packet=bool(getattr(args, "packet", False)),
        )
    if getattr(args, "packet", False):
        if not (args.agent and args.handle):
            die("usage: review <role> <T-id> --packet [--full]", 2)
        role = resolve_role(args.agent)
        tasks = parse_tasks(task_file(root, role))
        idx = find_task(tasks, args.handle)
        if idx is None:
            die(f"no task '{args.handle}' for {role}", 2)
        print(review_packet(root, role, tasks[idx], full=bool(getattr(args, "full", False))))
        return 0
    if (
        getattr(args, "claim", False)
        or getattr(args, "release", False)
        or getattr(args, "renew", False)
    ):
        return _review_claim(root, args)
    if not (args.agent and args.handle):
        die("usage: review <role> <T-id> --by <Reviewer> --result pass|fail [--evidence ...]")
    role = resolve_role(args.agent)
    path = task_file(root, role)
    reviewer, rrole = validate_actor(root, args.by or "reviewer", "reviewer", allow_role=False)
    bind_caller(reviewer, "reviewer")
    if rrole != "reviewer":
        die(f"only the Reviewer role may review a deliverable (you passed {reviewer}).")
    if args.result not in ("pass", "fail"):
        die("--result must be pass or fail")
    if args.result == "fail" and not args.findings.strip():
        die("a fail needs --findings '<what is wrong, with evidence>'")
    if args.result == "fail":
        problem = detects_problem(args.detects, args.findings)
        if problem:
            die(
                "a fail needs --detects '<the specific failure this would catch>': "
                f"{REVIEW_REACHABILITY_RULE}.\n"
                f"  the --detects is {problem}."
            )
    if (getattr(args, "credit", "") or "").strip() and args.result != "pass":
        die("--credit belongs to a pass: it names the record a passing verdict cited", 2)
    if args.force:
        args.force = require_reason(args.force, "the review gate")
    review_grade = grades.evidence_grade(args.evidence)
    if args.result == "pass" and not (args.evidence or "").strip() and not args.force:
        die(
            "a pass needs the REVIEWER's own evidence:\n"
            "  --evidence '<verify command> @<rev> -> <result>'\n"
            "  The author's evidence is not independent verification."
        )
    if args.result == "pass" and not args.force and review_grade in ("noise", "none"):
        die(
            f"a pass cannot carry {review_grade} evidence: {args.evidence.strip()!r}\n"
            "  'Looks good', 'verified' and 'no errors' are the grades a failing tree\n"
            "  produces too. Record the command you ran and what it printed.",
            2,
        )
    if args.result == "pass" and not args.force:
        supports, why = grades.evidence_supports_pass(args.evidence)
        if not supports:
            die(
                f"a passing review cannot carry a failing result: {args.evidence.strip()!r}\n"
                f"  {why}. A red run is evidence for --result fail, not for a pass.\n"
                "  Record the green verification after the fix, or use --force <reason> only "
                "when the failure is expected and the findings explain why.",
                2,
            )

    with lock(root / DIR_RUNTIME / DIR_LOCKS / f"role-{role}.lock"):
        tasks = parse_tasks(path)
        idx = find_task(tasks, args.handle)
        if idx is None:
            die(f"no task '{args.handle}' for {role}")
        t = tasks[idx]
        if t.get("review", "required") == "na":
            print(f"teamwork: {t['id']} is review=na; nothing to review")
            return 0
        if pascal(t.get("claimed_by") or "") == pascal(reviewer):
            die(
                f"{reviewer} produced {t['id']} and cannot review it; "
                "an independent instance must review."
            )
        lane, age, held = review_claim_state(t)
        if lane and pascal(lane) != pascal(reviewer):
            print(
                f"teamwork: NOTE {role}/{t['id']} is held by {lane} "
                f"({'lease held' if held else 'lease expired'} {age or ''}m); {reviewer} "
                "reviewed it anyway - deliberate for a second opinion"
            )
        if args.result == "pass" and not args.force:
            if not t.get("claimed_by"):
                die(
                    f"refusing to pass {t['id']}: no author is recorded (claimed_by is "
                    "empty), so independence cannot be checked.",
                    2,
                )
            if t.get("pr"):
                with lock(root / DIR_RUNTIME / DIR_LOCKS / "reviews.lock"):
                    prs_now = parse_reviews(reviews_path(root))
                    pidx_now = find_pr_exact(prs_now, t["pr"], t.get("branch"))
                if pidx_now is not None and pascal(prs_now[pidx_now].get("author") or "") == pascal(
                    reviewer
                ):
                    die(
                        f"{reviewer} is the author of {prs_now[pidx_now]['id']} and cannot "
                        "pass its review; a different Reviewer must verify it.",
                        2,
                    )

        project = project_of(root)
        if args.result == "pass" and not args.force:
            if t.get("self_check") != "passed":
                die(
                    f"refusing to pass {t['id']}: the author's self-check is "
                    f"{t.get('self_check')}. A reviewer cannot replace the author's "
                    "own review.",
                    2,
                )
            if t.get("status") != "review":
                die(
                    f"refusing to pass {t['id']}: status is {t['status']}, not 'review'. "
                    "The author must submit it first.",
                    2,
                )
            if t.get("branch") and not t.get("pr"):
                die(
                    f"refusing to pass {t['id']}: it works on branch {t['branch']} but "
                    "has no PR, so the branch could never be merged. Ask the owner to "
                    f"run 'pr open --agent {t.get('claimed_by') or role} "
                    f"--task {t['id']}' first.",
                    2,
                )
            undo_cls, undo_why = _task_undo_class(root, project, t)
            if undo_cls:
                t["undo"] = undo_cls
                t["undo_reason"] = undo_why
            if undo_cls == "closed" and not authorized_reason(root, t):
                hint = ledger_key_hint()
                if hint:
                    die(
                        f"refusing to pass {t['id']}: this is a closed lane "
                        f"({undo_why}) and {hint}.\n"
                        "  A reviewing lane verifies the CEO's signature, so export "
                        "the key before the lane starts.",
                        2,
                    )
                die(
                    f"refusing to pass {t['id']}: this is a closed lane ({undo_why}).\n"
                    "  A closed lane has no score to lower, so it needs a person: the CEO\n"
                    "  records the authorization through the ledger first.\n"
                    f"  teamwork.py authorize {role} {t['id']} --reason "
                    "'<who said yes + evidence>' --by <CEO instance>",
                    2,
                )
            if is_git_repo(project) and t.get("branch"):
                if not branch_exists(project, t["branch"]):
                    die(f"refusing to pass: branch {t['branch']} no longer exists", 2)
                docs_prefix = "/".join(DIR_DOCS)
                review_root = branch_worktree(project, t["branch"])
                if review_root is None and current_branch(project) == t["branch"]:
                    review_root = project
                if review_root is not None:
                    dirty = [
                        ln[3:].strip()
                        for ln in run_git(review_root, "status", "--porcelain").stdout.splitlines()
                        if ln.strip()
                    ]
                    dirty = [
                        d
                        for d in dirty
                        if not (d == docs_prefix or d.startswith(docs_prefix + "/"))
                    ]
                    if dirty:
                        die(
                            "refusing to pass: the artifact is not committed on its "
                            "branch:\n  "
                            + "\n  ".join(dirty)
                            + "\n  Review binds to a revision; the author must commit.",
                            2,
                        )

        probe_note = ""
        if args.result == "pass" and is_git_repo(project) and t.get("branch"):
            probe_base = (t.get("base") or "").strip() or DEFAULT_BASE
            if branch_exists(project, t["branch"]):
                code, measured, paths, detail = merge_tree_probe(project, probe_base, t["branch"])
                if code != 0:
                    probe_note = _conflict_note(code, measured, paths, detail)
                    if not args.force:
                        die(
                            f"refusing to pass {t['id']}: {t['branch']} does not merge "
                            f"into {probe_base}:\n  {probe_note}\n"
                            "  No verdict was recorded, the PR is unchanged and the task "
                            "is still awaiting review. The owner must rebase, resolve "
                            "and re-submit:\n"
                            f"  git rebase {probe_base}   # then push/re-submit\n"
                            "  (--force <reason> records a deliberate override)",
                            2,
                        )
                feature_problems = _feature_gate(project, probe_base, t["branch"])
                if feature_problems and not args.force:
                    die(
                        f"refusing to pass {t['id']}: the feature records at the tree "
                        f"that would be landed have {len(feature_problems)} problem(s):\n"
                        + _feature_problem_lines(feature_problems)
                        + "\n  No verdict was recorded. Split the claim (or renumber the "
                        "arriving record) and re-submit; `teamwork.py feature check` "
                        "reports the same findings at your revision.",
                        2,
                    )
                blockers = merge_tree_blockers(root, project, probe_base)
                if blockers and not args.force:
                    die(
                        f"refusing to pass {t['id']}: the work tree that would take the "
                        f"merge into {probe_base} has uncommitted work that is not this "
                        "merge's own record, so git would refuse the merge after the "
                        "verdict was recorded:\n  "
                        + "\n  ".join(blockers)
                        + "\n  no verdict was recorded, the PR is unchanged and the task "
                        "is still awaiting review. Commit or stash it, then pass again:\n"
                        "  git -C <work tree> stash   # or commit it on its task branch\n"
                        "  (--force <reason> records a deliberate override)",
                        2,
                    )

        t["reviewer"] = reviewer
        t["updated"] = today_iso()
        claim_note = ""
        if (t.get("review_claim") or "").strip():
            claim_note = f" | claim by {t['review_claim']} released"
            t["review_claim"] = ""
            t["review_claim_ts"] = ""
            t["review_claim_profile"] = ""
            t["review_claim_lease"] = ""
        archived = None
        credited: list = []
        mechanical = ""
        mechanical_why = ""
        detects = ""
        if args.result == "pass":
            available, _stale, _context_stale = creditable_tests(root, role, t)
            for raw in [x.strip() for x in (getattr(args, "credit", "") or "").split(",")]:
                if not raw:
                    continue
                record = next((r for r in available if r["id"].upper() == raw.upper()), None)
                if record is None:
                    die(f"refusing --credit {raw}: {credit_refusal(root, role, t, raw)}")
                credited.append(
                    f"{record['id']} {record['layer']}/{record['area']} by "
                    f"{record.get('by') or record.get('owner') or '?'} "
                    f"@{record_revision(record)}"
                )
            artifacts = artifact_digests(root, getattr(args, "artifact", None))
            t["review_evidence"] = args.evidence.strip() + (
                f" | artifacts: {artifacts}" if artifacts else ""
            )
            if credited:
                t["review_evidence"] += " | credited: " + "; ".join(credited)
            if (getattr(args, "baseline", "") or "").strip():
                t["review_evidence"] += f" | baseline: {args.baseline.strip()}"
            if (getattr(args, "replay", "") or "").strip():
                t["review_evidence"] += f" | replay: {args.replay.strip()}"
            if artifacts:
                t["review_artifacts"] = artifacts
            t["review_status"] = "passed"
            t["review_grade"] = review_grade
            t["status"] = "done"
            t["review_fail_rev"] = ""
            if args.force:
                forced = f"review pass forced by {reviewer}: {args.force}"
                if probe_note:
                    forced += f" (mergeability overridden: {probe_note})"
                t["forced"] = (t.get("forced", "") + f" | {forced}").strip(" |")
        if args.result == "fail":
            failed_rev = review_revision(root, t) or (t.get("review_fail_rev") or "")
            mechanical, mechanical_why = review_mechanical(t, failed_rev)
            detects = one_line(args.detects)
            scope = one_line(getattr(args, "scope", "") or "")
            prev = t.get("findings", "")
            finding = f"detects: {detects} | {args.findings.strip()}"
            if scope:
                finding += f" | scope: {scope}"
            t["findings"] = f"{prev} | {finding}" if prev else finding
            t["review_detects"] = detects
            t["review_status"] = "failed"
            t["status"] = "todo"
            t["review_fails"] = int(t.get("review_fails") or 0) + 1
            t["review_mechanical"] = mechanical
            t["review_fail_rev"] = failed_rev
        write_tasks(path, tasks, role)
        if args.result == "pass":
            released = _release_sibling_reviews(root, role, t["id"], reviewer)
            if released:
                claim_note += f" | sibling lanes released: {', '.join(released)}"

        with lock(root / DIR_RUNTIME / DIR_LOCKS / "reviews.lock"):
            prs = parse_reviews(reviews_path(root))
            pidx = find_pr(prs, t.get("pr") or t["id"], t.get("branch")) if t.get("pr") else None
            if pidx is not None:
                prs[pidx]["status"] = "approved" if args.result == "pass" else "changes-requested"
                prs[pidx]["reviewer"] = reviewer
                prs[pidx]["updated"] = today_iso()
                prs[pidx]["notes"].append(
                    f"{args.result} by {reviewer}: "
                    + ((t.get("review_evidence") or "") if args.result == "pass" else args.findings)
                )
                write_reviews(reviews_path(root), prs)
        if args.result == "pass":
            archived = archive_append(root, role, t)
            if not (t.get("branch") or "").strip():
                print(commit_records_entry(root, t, reviewer))

    ledger_append(
        root,
        "review.pass" if args.result == "pass" else "review.fail",
        reviewer,
        t["id"],
        (
            _review_pass_detail(t, args, claim_note, probe_note)
            if args.result == "pass"
            else (
                f"mechanical: {mechanical} | round: {int(t.get('review_fails') or 0)} "
                f"| detects: {detects.replace('|', '/')} | {one_line(args.findings)[:150]}"
            )[:260]
        ),
        "",
        role,
    )
    if args.result == "fail" and t.get("merge_commit"):
        ledger_append(
            root,
            "review.reopen",
            reviewer,
            t["id"],
            f"reopens work merged at {t['merge_commit']}: {args.findings[:110]}",
        )
    if t.get("pr") and args.result == "fail":
        print(f"          PR {t['pr']}: changes requested - fix and re-submit")
    if args.result == "pass" and not credited:
        available, _stale, _context_stale = creditable_tests(root, role, t)
        if available:
            print(
                f"# note: {len(available)} creditable record(s) at "
                f"{review_revision(root, t)} were not cited; a re-submitted fix then pays "
                "for them again - `--credit TS-nnnn`, the packet lists them"
            )
    if args.result == "pass":
        print(
            f"teamwork: REVIEW PASS {role} {t['id']} by {reviewer}: {t['title']}"
            + (f" [work by {t['claimed_by']}]" if t.get("claimed_by") else "")
        )
        print(f"          reviewer evidence: {t.get('review_evidence')}")
        print(f"          archived to: {archived}")
        if t.get("pr") and not getattr(args, "no_merge", False):
            print(
                f"          merging {t['pr']} now (--keep-branch opts out of deleting the branch)"
            )
            merge_after_pass(
                root,
                role,
                t,
                reviewer,
                keep_branch=bool(getattr(args, "keep_branch", False)),
                force=args.force or "",
            )
        elif t.get("pr"):
            print(
                f"          PR {t['pr']}: approved, not merged (--no-merge). Land it with:\n"
                f"            teamwork.py pr merge --pr {t['pr']} --by {reviewer}"
            )
        else:
            merge_after_pass(root, role, t, reviewer)
    else:
        print(
            f"teamwork: REVIEW FAIL {role} {t['id']} by {reviewer}: {t['title']}"
            + (f" [work by {t['claimed_by']}]" if t.get("claimed_by") else "")
        )
        print(f"          detects: {t.get('review_detects') or '-'}")
        print(f"          findings: {t['findings']}")
        print(f"          mechanical: {mechanical} ({mechanical_why})")
        if t.get("merge_commit"):
            print(
                f"          !! this REOPENS work already merged at "
                f"{t['merge_commit']} ({t.get('pr')}): the fix needs a new branch, "
                "PR and review (logged as review.reopen)"
            )
        print(
            f"          -> contact {t.get('claimed_by') or role} now: fix the "
            "findings, self-check again, re-submit the PR, then request re-review."
        )
        if int(t.get("review_fails") or 0) >= REVIEW_FAIL_LIMIT:
            print(
                f"          !! failure #{t['review_fails']} for {t['id']}: the loop "
                "must not spin. Open a dispute so the tribunal decides:\n"
                f"             dispute open --by {reviewer} --against "
                f"{t.get('claimed_by') or role} --topic 'review loop on {t['id']}' "
                f"--evidence '{(args.findings or '')[:80]}' --task {t['id']}"
            )
    return 0


def _review_queue(root: Path, full: bool = False, packet: bool = False) -> int:
    rows = []
    for name, t in awaiting_review(root):
        rows.append((PRIORITY_ORDER.get(t["priority"], 9), t.get("created") or "", name, t))
    print(f"# Reviewer queue ({root})")
    if not rows:
        print("- nothing awaiting review")
        return 0
    rows.sort(key=lambda r: (r[0], r[1], r[2], r[3]["id"]))
    if packet:
        for _prio, _created, name, t in rows:
            print(review_packet(root, name, t, full))
            print()
        return 0
    for _prio, _created, name, t in rows:
        profile, _reason = review_profile_for(root, name, t)
        age = days_since(t.get("created") or "") if t.get("created") else 0
        print(
            f"- {name} {t['id']} [{t['priority']}/{t['status']}] {t['title']}"
            f"  profile={profile} lease={review_lease_for_profile(root, profile)}m aged={age}d"
            f" review_status={t.get('review_status', 'pending')}"
            f" claim: {_claim_note(t)}"
            f" self_check={t.get('self_check', 'pending')}"
            + (f" branch={t['branch']}" if t.get("branch") else "")
            + (f" pr={t['pr']}" if t.get("pr") else "")
        )
        if t.get("evidence"):
            print(f"    author evidence: {view_text(t['evidence'], full)}")
        if t.get("findings"):
            print(f"    findings so far: {view_text(t['findings'], full)}")
    print()
    lanes = review_lane_notes(root)
    lane_count = len(instances_of(root, "reviewer"))
    unclaimed = sum(1 for _prio, _created, _name, t in rows if not review_is_held(t))
    expired = len(expired_review_claims(root))
    oldest = max(
        (days_since(t.get("created") or "") for _p, _c, _n, t in rows if t.get("created")),
        default=0,
    )
    print(
        f"# {len(rows)} deliverable(s) to review ({unclaimed} unclaimed, {expired} expired "
        f"claim(s)), oldest {oldest}d"
    )
    print("# lanes: " + (", ".join(lanes) if lanes else "no Reviewer instance staffed"))
    print(
        "# capacity: "
        f"{lane_count} lane(s); add a Reviewer lane when unclaimed > {2 * max(lane_count, 1)}"
    )
    print(
        "# lease: "
        + ", ".join(
            f"{name} {review_lease_for_profile(root, name)}m"
            for name in ("fast", "standard", "deep")
        )
        + " (base ReviewLeaseMinutes x profile, capped by ReviewLeaseMaxMinutes)"
    )
    print("# a review is claimed work: one lane takes one deliverable, then verdicts it")
    print("#   review --next --by <Reviewer-instance>   # claim the top packet in one step")
    print("#   review <role> <T-id> --packet            # profile, diff, gates, checklist")
    print("#   review <role> <T-id> --claim --by <Reviewer-instance>   # pin it to your lane")
    print(
        "#   review <role> <T-id> --by <Reviewer-instance> --result pass --evidence '<cmd @rev -> result>'"
    )
    print(
        "#   review <role> <T-id> --by <Reviewer-instance> --result fail "
        "--findings '<defect + evidence>' --detects '<failure it catches>'"
    )
    print("#   review <role> <T-id> --renew --by <Reviewer-instance>   # extend a long review")
    print(
        "#   review <role> <T-id> --release --by <Reviewer-instance>   # hand it back "
        "(a claim lapses after its profile lease)"
    )
    return 0


PREFLIGHT_SETTINGS_KEY = "PreflightCommand"

PREFLIGHT_GATE_TIMEOUT = 3600

_RE_EVIDENCE_REV = re.compile(r"@([0-9a-fA-F]{7,40})(?![0-9a-zA-Z_])")
_RE_SUPERSEDED_REV = re.compile(
    r"@([0-9a-fA-F]{7,40})(?![0-9a-zA-Z_])[^@|]{0,40}?\bsuperseded\b"
    r"|\bsuperseded\b[^@|]{0,20}?@([0-9a-fA-F]{7,40})(?![0-9a-zA-Z_])"
)

_RE_PREFLIGHT_DIGEST = re.compile(r"preflight:\s*PF-[0-9a-f]+ @[0-9a-f]+[^|]*")

PREFLIGHT_BOARD_PATH = "/".join(DIR_DOCS + ("Board.md",))

BOARD_ANCHORS = (boardlib.TABLE_HEAD, boardlib.FLIGHT_HEAD, "## In flight")

PREFLIGHT_OK = "ok"
PREFLIGHT_WARN = "warn"
PREFLIGHT_FAIL = "fail"
PREFLIGHT_UNVERIFIED = "unverified"

PREFLIGHT_ORDER = (
    "branch",
    "identity",
    "evidence",
    "mergeable",
    "board",
    "features",
    "slice",
    "gateid",
    "commitstyle",
    "gate",
)

SLICE_BUDGETS = {
    "fast": (6, 300),
    "standard": (12, 600),
    "deep": (24, 1200),
}

PREFLIGHT_DIGEST_CHECKS = tuple(PREFLIGHT_ORDER)


class PreflightCheck:
    """One mechanical check: its verdict, the measured line, and the exact fix.

    ``status`` is a closed set. Only ``fail`` makes preflight red: ``warn`` is a
    real defect that does not stop a review (a two-commit branch is reviewable
    once squashed), and ``unverified`` is a check the author did not ask to run -
    reporting that as a failure would teach the lane to skip the command.
    """

    __slots__ = ("detail", "fix", "name", "status")

    def __init__(self, name: str, status: str, detail: str, fix: str = "") -> None:
        self.name = name
        self.status = status
        self.detail = detail
        self.fix = fix


class PreflightResult:
    """The whole mechanical answer for one task revision.

    Built without printing, so the command an author runs and the gate that blocks
    the self-check consume the same object and can never disagree.
    """

    __slots__ = ("base", "branch", "checks", "revision", "role", "task_id")

    def __init__(
        self,
        role: str,
        task_id: str,
        branch: str,
        base: str,
        revision: str,
        checks: list,
    ) -> None:
        self.role = role
        self.task_id = task_id
        self.branch = branch
        self.base = base
        self.revision = revision
        self.checks = checks

    @property
    def short_revision(self) -> str:
        return self.revision[:12] or "-"

    @property
    def failed(self) -> list:
        return [check for check in self.checks if check.status == PREFLIGHT_FAIL]

    @property
    def digest(self) -> str:
        """A stable fingerprint of the verdict for one revision.

        The revision alone is not enough: the same tree turns green once the
        evidence is re-pointed or the board re-rendered, and a digest that did not
        move would let a stale preflight ride a fixed branch. Every digestable
        check's name and status is folded in, in ``PREFLIGHT_ORDER``.
        """
        import hashlib

        payload = [self.revision] + [
            f"{check.name}={check.status}"
            for check in self.checks
            if check.name in PREFLIGHT_DIGEST_CHECKS
        ]
        return hashlib.sha256("\n".join(payload).encode("utf-8")).hexdigest()[:12]

    def summary(self) -> str:
        """`fail` if any check failed; `pass` names the checks it did not measure.

        The verdict stays `pass` when nothing failed - the shipped contract, and
        five tests pin the string - but a run that measured only part of the gate
        now says so on the same line (finding T-0012: a `pass` over six unmeasured
        checks is quoted as the mechanical gate). `--run` measures the gate; the
        line is what a review copies.
        """
        failing = ", ".join(check.name for check in self.failed)
        unmeasured = ", ".join(
            check.name for check in self.checks if check.status in ("unverified", "warn")
        )
        verdict = "fail" if failing else "pass"
        line = (
            f"PREFLIGHT {verdict} @{self.short_revision} :: {len(self.checks)} checks, "
            f"{len(self.failed)} failed"
        )
        if failing:
            return line + f" ({failing})"
        if unmeasured:
            return line + f" (not measured: {unmeasured})"
        return line

    def digest_line(self) -> str:
        return f"PREFLIGHT digest: PF-{self.digest} @{self.short_revision}"
