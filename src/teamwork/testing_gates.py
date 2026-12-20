"""Acceptance criteria, layered tests, artifact digests, link health, and completion gates."""

from __future__ import annotations

import datetime
import hashlib
import re
from pathlib import Path

from . import ctxepoch, grades
from .analytics import all_tasks, idle_test_roles
from .attention import authorization_count, open_attention, parse_attention
from .audit_checks import SKIP_DIRS
from .capacity import record_revision
from .config import (
    ALL_LAYERS_SENTINEL,
    DEFAULT_BASE,
    DEFAULT_REQUIRED_LAYERS,
    DIR_DOCS,
    DIR_LOCKS,
    DIR_RUNTIME,
    DIR_WORKTREES,
    F_GLOBAL,
    F_LONG,
    F_SHORT,
    F_TASKS,
    LAYER_CELL,
    LAYER_OWNER,
    LAYER_WHAT,
    MAX_ROUNDS,
    PRIORITY_ORDER,
    REVIEW_FAIL_LIMIT,
    TEST_LAYERS,
    TEST_STATUSES,
)
from .contexttree import strip_fences
from .io import die, lock
from .layout import (
    attention_path,
    criteria_path,
    disputes_path,
    docs_dir,
    global_dir,
    instances_of,
    list_roles,
    prompt_path,
    questions_path,
    role_dir,
    task_file,
    testplan_path,
    tests_path,
)
from .ledger import _cache_behind_locked, _ledger_valid, _try_ledger_lock, ledger_read
from .names import one_line, resolve_role
from .prompts import has_enhanced, latest_prompt, parse_prompt
from .questions import blocking_questions, parse_questions, question_line
from .records import (
    area_is_layer,
    area_is_test_dir,
    area_looks_like_path,
    days_since,
    find_criterion,
    find_task,
    find_test,
    new_criterion,
    new_test_record,
    parse_criteria,
    parse_disputes,
    parse_memory,
    parse_tasks,
    parse_testplan,
    parse_tests,
    today_iso,
    write_criteria,
    write_tasks,
    write_testplan,
    write_tests,
)


def _eng():
    from . import engine

    return engine


__all__ = [
    "ARCHIVE_ENTRY_LINE_RE",
    "BARE_URL_RE",
    "EXTERNAL_SCHEMES",
    "F_TESTPLAN",
    "F_TESTS",
    "INLINE_CODE_RE",
    "LINK_RE",
    "LOOP_CLIP_LIMIT",
    "MAX_ARTIFACT_BYTES",
    "PLACEHOLDER_RE",
    "QUOTED_EVIDENCE_FIELDS",
    "_criteria_mutate",
    "_document_text",
    "_inside",
    "_link_targets",
    "_read_text_arg",
    "_resolve",
    "_section",
    "_stage_now",
    "_task_exists",
    "_tests_list",
    "_tests_mutate",
    "_tree_label",
    "area_plan_note",
    "areas_in_use",
    "artifact_digest",
    "artifact_digests",
    "artifact_tree",
    "check_area",
    "gate_report",
    "is_archive_record_path",
    "iter_markdown",
    "link_report",
    "owner_for_layer",
    "project_trees",
    "require_ancestor",
    "required_layers_for",
    "staffed_layers",
    "strip_code",
    "strip_quoted_evidence",
    "test_gaps",
]


def _criteria_mutate(args, root: Path, path: Path, items: list) -> int:
    """add/verify/reopen/rm under criteria.lock, with a ledger record each."""
    if args.criteria_cmd == "add":
        import re as _re

        if not _re.fullmatch(r"AC-[A-Za-z0-9._-]+", (args.id or "").strip().upper()):
            die(
                f"criterion id '{args.id}' is not readable; use AC-<word> "
                "(letters, digits, dot, dash, underscore)"
            )
        if find_criterion(items, args.id) is not None:
            die(f"criterion {args.id} already exists")
        if not items and not has_enhanced(parse_prompt(prompt_path(root))):
            print(
                "teamwork: WARNING no enhanced prompt is recorded yet, so the request "
                "was not researched and improved before these criteria were frozen.\n"
                "  Record it: prompt record --original '<the user prompt verbatim>' "
                "--round '<what the research found>' --enhanced '<the improved prompt>' "
                "--by <you>\n"
                "  `loop` will not report STOP until it exists."
            )
        owner = args.owner or args.by or "ceo"
        owner, _r = _eng().validate_actor(root, owner, "criterion owner", must_exist=False)
        actor, _ar = _eng().validate_actor(root, args.by, "criterion author")
        items.append(new_criterion(args.id, args.text, owner))
        write_criteria(path, items)
        _eng().ledger_append(
            root, "criteria.add", actor, args.id.upper(), f"{args.text} (owner {owner})"
        )
        print(f"# added {args.id.upper()}: {args.text}")
        return 0
    if args.criteria_cmd == "verify":
        idx = find_criterion(items, args.id)
        if idx is None:
            die(f"no criterion '{args.id}'", 2)
        c = items[idx]
        who, wrole = _eng().validate_actor(root, args.by, "verifier")
        if args.test:
            idx_t = find_test(parse_tests(tests_path(root)), args.test)
            trecs = parse_tests(tests_path(root))
            if idx_t is None:
                die(f"no test record '{args.test}'")
            tr = trecs[idx_t]
            if tr["status"] != "passing":
                die(
                    f"{tr['id']} is {tr['status']}, not passing: a criterion cannot "
                    "cite a test that has not passed"
                )
            if resolve_role(tr["owner"]) == wrole:
                die(
                    f"{tr['id']} was run by the owning role ({tr['owner']}): "
                    "verification must be independent"
                )
            args.evidence = f"{tr['id']} ({tr['layer']}/{tr['area']}): {tr['evidence']}"
        if not (args.evidence or "").strip():
            die(
                "verification needs --evidence '<command> @<rev> -> <result>' or "
                "--test <TS-id> of a passing record"
            )
        if not c.get("owner"):
            die(
                f"{c['id']} has no owner role, so independence cannot be checked; "
                "re-add it with --owner <role>"
            )
        if resolve_role(c["owner"]) == wrole:
            die(
                f"{who} is from the owning role ({wrole}) and cannot verify "
                f"{c['id']}; an independent role must verify it"
            )
        c.update(
            {
                "status": "verified",
                "verified_by": who,
                "verified": today_iso(),
                "evidence": args.evidence.strip(),
                "rev": args.rev or "",
            }
        )
        write_criteria(path, items)
        _eng().ledger_append(
            root,
            "criteria.verify",
            who,
            c["id"],
            f"{c['evidence'][:140]} (owner {c['owner']})",
            args.rev or "",
        )
        print(f"# {c['id']} verified by {who}: {c['evidence']}")
        return 0
    if args.criteria_cmd == "reopen":
        idx = find_criterion(items, args.id)
        if idx is None:
            die(f"no criterion '{args.id}'", 2)
        actor, _r = _eng().validate_actor(root, args.by, "actor")
        items[idx].update(
            {"status": "open", "verified_by": "", "verified": "", "evidence": "", "rev": ""}
        )
        write_criteria(path, items)
        _eng().ledger_append(
            root,
            "criteria.reopen",
            actor,
            items[idx]["id"],
            f"verification cleared: {args.reason or '-'}",
        )
        print(f"# {items[idx]['id']} reopened")
        return 0
    idx = find_criterion(items, args.id)
    if idx is None:
        die(f"no criterion '{args.id}'", 2)
    actor, arole = _eng().validate_actor(root, args.by, "actor")
    if arole != "ceo":
        args.force = _eng().require_reason(
            args.force, "removing a criterion that is not yours to remove"
        )
    removed = items.pop(idx)
    write_criteria(path, items)
    _eng().ledger_append(
        root,
        "criteria.rm",
        actor,
        removed["id"],
        f"removed: {removed['text'][:100]}" + (f" FORCED: {args.force}" if args.force else ""),
    )
    print(f"# removed {removed['id']}")
    return 0


F_TESTS = "Tests.md"
F_TESTPLAN = "TestPlan.md"


def staffed_layers(root: Path) -> list:
    """Layers whose owning role actually has an instance."""
    return [ly for ly in TEST_LAYERS if instances_of(root, LAYER_OWNER[ly])]


def areas_in_use(root: Path) -> list:
    """Areas needing coverage: declared in the plan, in tests, or by finished task areas."""
    areas = set(parse_testplan(testplan_path(root)))
    areas |= {r["area"] for r in parse_tests(tests_path(root)) if r["area"]}
    for role in list_roles(root):
        for t in parse_tasks(task_file(root, role)):
            if t.get("area") and t["status"] in ("done", "review"):
                areas.add(t["area"])
    return sorted(a for a in areas if a)


def check_area(area: str, code: int = 1) -> str:
    """An area names the subject a layer covers: not a file path, not the layer itself.

    ``(layer, area)`` is a pair, so an area equal to a layer name makes the plan ask
    for that phantom area in every layer and reports a gap no lane can close. The
    repository directory the layers live in (``test``, ``tests``) is the same
    phantom by another spelling.
    """
    text = one_line(area).strip().lower()
    if area_looks_like_path(text):
        die(
            f"area '{text}' is a file path, not an area: name the subject the "
            "layer covers (e.g. 'ci-matrix'), not the test file",
            code,
        )
    if area_is_test_dir(text):
        die(
            f"area '{text}' is the tests directory, not an area: the pair is "
            "(layer, area), so name the subject the layer covers "
            "(e.g. 'ci-matrix')",
            code,
        )
    if area_is_layer(text):
        die(
            f"area '{text}' is a test layer, not an area: the pair is (layer, area), "
            "so name the subject the layer covers (e.g. 'merge-identity')",
            code,
        )
    return text


def required_layers_for(root: Path, area: str) -> list:
    """Required layers for an area.

    Default is the proportionate core set (unit + integration + acceptance),
    plus any layer whose role owns a deliverable in that area (declared with
    `tests require`). "Every staffed role must have at least one test record"
    is enforced once, globally, rather than per area.
    """
    plan = parse_testplan(testplan_path(root))
    if area in plan:
        declared = plan[area]
        if declared == [ALL_LAYERS_SENTINEL]:
            return list(staffed_layers(root)) or list(DEFAULT_REQUIRED_LAYERS)
        if declared:
            return declared
    staffed = staffed_layers(root)
    core = [ly for ly in DEFAULT_REQUIRED_LAYERS if ly in staffed]
    return core or staffed or list(DEFAULT_REQUIRED_LAYERS)


def area_plan_note(root: Path, area: str) -> str:
    """One line when ``area`` would open a test-plan gap, or ``""`` when it is covered.

    Measured on this project: a new area on a finished task makes `tests plan` require
    unit/integration/acceptance for it, and the gap blocks `loop` until a lane records
    the layers - three tasks paid a whole extra lane for it (K-0036). The note is
    printed where the area is chosen, so the author records the layers in the same
    task instead of discovering the gap at close.
    """
    if not area:
        return ""
    recorded = {
        record["layer"] for record in parse_tests(tests_path(root)) if record["area"] == area
    }
    required = required_layers_for(root, area)
    missing = [layer for layer in required if layer not in recorded]
    if not missing:
        return ""
    return (
        f"# note: area '{area}' has no test record for {', '.join(missing)}; once this "
        "task is done `tests plan` requires them. Record them in this task "
        f"(`tests add --layer <layer> --area {area}` then `tests run`), or reuse an "
        "existing area."
    )


def test_gaps(root: Path) -> list:
    """[(area, layer, reason)] for required layers that are not passing."""
    records = parse_tests(tests_path(root))
    by_key = {(r["layer"], r["area"]): r for r in records}
    gaps = []
    for area in areas_in_use(root):
        for layer in required_layers_for(root, area):
            owner = LAYER_OWNER.get(layer, "")
            staffed = bool(instances_of(root, owner))
            r = by_key.get((layer, area))
            if r is None:
                why = "missing"
                if not staffed:
                    why = (
                        f"missing: no {owner} instance exists (add one, or narrow "
                        f"it: tests require --area {area} --layers <...> --by ceo "
                        "--reason ...)"
                    )
                gaps.append((area, layer, why))
            elif r["status"] != "passing":
                gaps.append((area, layer, r["status"]))
    return gaps


def owner_for_layer(root: Path, layer: str) -> str:
    return LAYER_OWNER.get(layer, "")


def artifact_tree(root: Path, cwd: Path | None = None) -> Path:
    """The checkout a relative ``--artifact`` is read from: the invoker's own.

    A lane works in its own linked worktree, so the tree the command runs in is
    that worktree; from the base checkout it is the base checkout. Resolving
    against ``_eng().project_of(root)`` instead let a lane bind *main's* copy of a file
    it had changed, which made the digest prove nothing about the revision under
    review (R-22, T-0011).
    """
    return _eng().work_repo(root, cwd)


def project_trees(root: Path) -> list:
    """Every checkout of this project: the base checkout first, then its worktrees."""
    project = _eng().project_of(root)
    trees = [project.resolve()]
    if _eng().is_git_repo(project):
        for line in _eng().run_git(project, "worktree", "list", "--porcelain").stdout.splitlines():
            if line.startswith("worktree "):
                other = Path(line.split(" ", 1)[1].strip()).resolve()
                if other not in trees:
                    trees.append(other)
        return trees
    wt_root = root / DIR_RUNTIME / DIR_WORKTREES
    if wt_root.is_dir():
        for marker in sorted(wt_root.rglob(".git")):
            cand = marker.parent
            if cand.resolve() not in trees:
                trees.append(cand.resolve())
    return trees


def _tree_label(tree: Path, project: Path) -> str:
    """Name a checkout unambiguously: base and lane copies of a path read alike."""
    if tree.resolve() == project.resolve():
        return f"the base checkout ({project})"
    return f"the lane worktree {tree.name} ({tree})"


def _inside(path: Path, base: Path) -> bool:
    try:
        path.resolve().relative_to(base.resolve())
    except ValueError:
        return False
    return True


MAX_ARTIFACT_BYTES = 64 * 1024 * 1024


def artifact_digest(root: Path, raw: str, cwd: Path | None = None) -> str:
    """``rel:sha256[:16]:bytes`` for an evidence file that must exist right now.

    An evidence artifact is proof a later agent can re-open, so it has to live in
    the project and be bound to the revision: the digest is appended to the
    ledger, and changing the file after the fact breaks the match.

    A relative path is read from the tree the command runs in
    (:func:`artifact_tree`), never from the base checkout, and it may not resolve
    into a different checkout at all: a ``..`` climb, or a name only another tree
    has, is refused with both candidates named, because silently hashing the other
    tree's copy is the defect this rule closes. An absolute path is refused when
    your own tree has the same name - two candidate copies are exactly the silent
    choice this rule removes. A copy only one checkout has is unambiguous, so it
    binds: the team's shared ``.pi`` state and a lane's own new file are readable
    from anywhere.
    """
    project = _eng().project_of(root).resolve()
    tree = artifact_tree(root, cwd).resolve()
    given = Path(raw).expanduser()
    trees = project_trees(root)
    path = (given if given.is_absolute() else tree / given).resolve()
    candidates = [t for t in [tree, *trees] if _inside(path, t)]
    holder: Path | None = max(candidates, key=lambda p: len(p.parts)) if candidates else None
    outside = holder is not None and holder != tree
    twin: Path | None = None
    if holder is not None and outside:
        twin = (tree / path.relative_to(holder)).resolve()
    if holder is not None and outside and not given.is_absolute():
        die(
            f"artifact {raw} resolves to {path}, outside the tree this command "
            f"runs in ({tree}), in {_tree_label(holder, project)}. A relative "
            "--artifact is read from your own tree, so pass a path inside it - or "
            "an absolute path if you mean another checkout's copy."
        )
    if holder is not None and twin is not None and twin.is_file():
        die(
            f"artifact {raw} is {path}, in {_tree_label(holder, project)}, while "
            f"your own tree has the same name at {twin}. A lane binds its own "
            "copy: the two are different files under one name, and the record "
            "would read as if it were yours."
        )
    if not path.is_file():
        rival = None
        if not given.is_absolute():
            rival = next((t for t in trees if t != tree and (t / given).is_file()), None)
        if rival is not None:
            die(
                f"artifact {raw} is not in your tree ({path}), but the same name "
                f"exists in {_tree_label(rival, project)} at {(rival / given).resolve()}. "
                "A relative --artifact is read from your own tree so a lane cannot "
                "bind the base checkout's copy of a file it changed; pass the path "
                "that exists here, or an absolute path if you mean that copy."
            )
        die(f"artifact not found: {raw} - evidence must name a file that exists")
    try:
        rel = path.relative_to(holder or tree)
    except ValueError:
        die(f"artifact outside the project: {raw} - keep evidence inside the repository")
    with path.open("rb") as handle:
        data = handle.read(_eng().MAX_ARTIFACT_BYTES + 1)
    if len(data) > _eng().MAX_ARTIFACT_BYTES:
        die(
            f"artifact {raw} is larger than {_eng().MAX_ARTIFACT_BYTES} bytes; "
            "evidence must name a file a reviewer can read in full"
        )
    return f"{rel.as_posix()}:{hashlib.sha256(data).hexdigest()[:16]}:{len(data)}"


def artifact_digests(root: Path, raws, cwd: Path | None = None) -> str:
    """Hash every ``--artifact`` path; one line, empty when none was given."""
    return ", ".join(artifact_digest(root, r, cwd) for r in (raws or []))


def require_ancestor(project: Path, older: str, newer: str) -> None:
    """The failure must precede the fix: ``older`` has to be a real ancestor."""
    if not _eng().is_git_repo(project):
        return
    for label, rev in (("pre", older), ("post", newer)):
        r = _eng().run_git(project, "rev-parse", "--verify", "--quiet", f"{rev}^{{commit}}")
        if r.returncode != 0:
            die(f"--{label}-rev '{rev}' is not a commit in this repository")
    if _eng().run_git(project, "merge-base", "--is-ancestor", older, newer).returncode != 0:
        die(
            f"--pre-rev {older} is not an ancestor of --post-rev {newer}: "
            "the failing run must come before the fix"
        )


def _tests_mutate(args, root: Path, path: Path, plan_path: Path) -> int:
    records = parse_tests(path)
    plan = parse_testplan(plan_path)
    force = getattr(args, "force", "") or ""
    if force and not force.strip():
        force = _eng().require_reason(force, "overriding a test-layer rule")
    if args.tests_cmd == "add":
        layer = args.layer.lower()
        if layer not in TEST_LAYERS:
            die(f"unknown layer '{layer}'. Layers: {', '.join(TEST_LAYERS)}")
        area = check_area(args.area or args.task or "general")
        for r in records:
            if r["layer"] == layer and r["area"] == area:
                die(
                    f"{r['id']} already covers {layer}/{area}: one record per layer "
                    "and area. Update it with `tests run` instead of adding a twin."
                )
        if force:
            force = _eng().require_reason(force, "declaring another role's layer")
        owner = args.owner or ""
        if owner:
            owner, orole = _eng().validate_actor(root, owner, "test owner")
            want = owner_for_layer(root, layer)
            if orole != want and not force:
                die(
                    f"{layer} tests belong to the {want} role (you passed {owner}). "
                    f"{LAYER_WHAT.get(layer, '')}"
                )
            if orole != want and force:
                print(
                    f"# FORCED: {getattr(args, 'by', '') or owner} declares the "
                    f"{layer} layer for another role's owner: {force}"
                )
        elif not args.no_owner_check:
            inst = instances_of(root, owner_for_layer(root, layer))
            if not inst:
                die(
                    f"no {owner_for_layer(root, layer)} instance exists to own {layer} tests. "
                    f"Add one: init --agents ...,{owner_for_layer(root, layer)}"
                )
            owner = inst[0]
        dup = [r for r in records if args.command and r["command"].strip() == args.command.strip()]
        if dup and not force:
            die(
                f"the same command is already run by {dup[0]['id']} "
                f"({dup[0]['layer']}/{dup[0]['area']}): one command per thing tested. "
                "Cite that record with `review --credit` instead of recording it twice, "
                "or pass --force '<why this layer needs its own run>'.",
                2,
            )
        rec = new_test_record(layer, area, owner, args.command, args.task)
        records.append(rec)
        write_tests(path, records)
        _eng().ledger_append(
            root,
            "tests.add",
            owner,
            rec["id"],
            f"{layer}/{area}: {args.command or '-'}" + (f" FORCED: {force}" if force else ""),
        )
        print(f"# added {rec['id']} {layer}/{area} owner={owner}")
        if LAYER_WHAT.get(layer):
            print(f"#   {layer}: {LAYER_WHAT[layer]}")
        return 0

    if args.tests_cmd == "run":
        idx = find_test(records, args.id)
        if idx is None:
            die(f"no test record '{args.id}'", 2)
        rec = records[idx]
        actor, arole = _eng().validate_actor(root, args.by, "test runner")
        want = owner_for_layer(root, rec["layer"])
        if arole != want and not force:
            die(
                f"{rec['id']} is a {rec['layer']} record owned by the {want} role; "
                f"{actor} is {arole}. A layer is designed and run by its own role."
            )
        if force:
            force = _eng().require_reason(force, "running another role's layer")
        if not (args.evidence or "").strip():
            die("a run needs --evidence '<command> @<rev> -> <result>'")
        grade = grades.evidence_grade(args.evidence)
        if args.result == "pass" and not force and grade in ("noise", "none"):
            die(
                f"a passing test run cannot carry {grade} evidence: {args.evidence.strip()!r}\n"
                "  A self-assessment is produced by a failing tree just as easily as by a\n"
                "  passing one. Record a result a program produced ('-> 12 passed',\n"
                "  'exit 0', '# issues: 0'), a pointer ('path:line', '@<rev>', TS-nnnn),\n"
                "  or pass --force '<why this run deliberately carries noise>'.",
                2,
            )
        artifacts = artifact_digests(root, getattr(args, "artifact", None))
        rec["status"] = "passing" if args.result == "pass" else "failing"
        rec["evidence"] = args.evidence.strip()
        if artifacts:
            rec["artifacts"] = artifacts
        if (getattr(args, "baseline", "") or "").strip():
            rec["baseline"] = args.baseline.strip()
        if (getattr(args, "replay", "") or "").strip():
            rec["replay"] = args.replay.strip()
        rec["rev"] = args.rev or ""
        rec["epoch"] = ctxepoch.epoch()
        rec["by"] = actor
        rec["updated"] = today_iso()
        if args.command:
            rec["command"] = args.command.strip()
        if force:
            rec["forced"] = f"run by {actor} ({arole}) for {want}: {force}"
        write_tests(path, records)
        _eng().ledger_append(
            root,
            "tests.run",
            actor,
            rec["id"],
            f"{rec['layer']}/{rec['area']} {rec['status']}: "
            f"{rec['evidence'][:120]}"
            + (f" | artifacts: {artifacts}" if artifacts else "")
            + (f" FORCED: {force}" if force else ""),
            rec["rev"],
        )
        print(f"# {rec['id']} {rec['layer']}/{rec['area']} -> {rec['status']} by {actor}")
        if artifacts:
            print(f"#   artifacts: {artifacts}")
        if rec["status"] == "failing":
            print("#   the owning role must fix it; a failing layer blocks STOP")
        return 0

    if args.tests_cmd == "repro":
        hits = _eng().matching_tasks(root, args.id, (getattr(args, "role", "") or "").strip())
        if not hits:
            die(f"no task '{args.id}' in any role queue")
        if len(hits) > 1:
            die(
                f"'{args.id}' exists on {len(hits)} queues "
                f"({', '.join(h[2] for h in hits)}): task ids are unique per queue, "
                "so name the defect's owner with --role <role>"
            )
        t, tpath, role, tidx = hits[0]
        actor, _arole = _eng().validate_actor(root, args.by, "repro author")
        pre_rev = (args.pre_rev or "").strip()
        post_rev = (args.post_rev or "").strip()
        pre = (args.pre_evidence or "").strip()
        post = (args.post_evidence or "").strip()
        if not (pre_rev and post_rev and pre and post):
            die(
                "a repro needs both sides:\n"
                "  --pre-rev <rev> --pre-evidence '<cmd> @<rev> -> <n> failed'\n"
                "  --post-rev <rev> --post-evidence '<cmd> @<rev> -> <n> passed'"
            )
        if pre_rev == post_rev:
            die("the pre-fix and post-fix revisions must differ")
        if "fail" not in pre.lower():
            die("--pre-evidence must show the failing run ('-> 3 failed', 'FAIL', 'exit 1')")
        if "pass" not in post.lower():
            die("--post-evidence must show the passing run ('-> 12 passed', 'PASS', 'ok')")
        require_ancestor(_eng().project_of(root), pre_rev, post_rev)
        artifacts = artifact_digests(root, getattr(args, "artifact", None))
        with lock(root / DIR_RUNTIME / DIR_LOCKS / f"role-{role}.lock"):
            tasks = parse_tasks(tpath)
            tidx = find_task(tasks, args.id)
            if tidx is None:
                die(f"task '{args.id}' disappeared from {role} queue")
            t = tasks[tidx]
            t["repro"] = f"pre @{pre_rev} -> {pre} | post @{post_rev} -> {post}"
            if artifacts:
                t["repro_artifacts"] = artifacts
            t["repro_by"] = actor
            t["updated"] = today_iso()
            parts = [part for part in (t.get("forced", "") or "").split(" | ") if part]
            if force:
                t["forced"] = " | ".join(parts + [f"repro by {actor}: {force}"])
                dropped: list[str] = []
            else:
                dropped = [part for part in parts if part.startswith("repro by ")]
                t["forced"] = " | ".join(part for part in parts if not part.startswith("repro by "))
            write_tasks(tpath, tasks, role)
        _eng().ledger_append(
            root,
            "tests.repro",
            actor,
            t["id"],
            f"fail @{pre_rev} -> pass @{post_rev}"
            + (f" | artifacts: {artifacts}" if artifacts else "")
            + (f" FORCED: {force}" if force else ""),
            post_rev,
            role,
        )
        if dropped:
            _eng().ledger_append(
                root,
                "tests.repro.supersede",
                actor,
                t["id"],
                "a clean repro record supersedes the older override: " + " | ".join(dropped),
                post_rev,
                role,
            )
            print(
                f"# {t['id']} repro override cleared: fail -> pass now reproduces, "
                f"so the {len(dropped)} older note(s) are off the gate"
            )
        print(f"# {t['id']} repro proved by {actor}: fail @{pre_rev} -> pass @{post_rev}")
        return 0

    if args.tests_cmd == "require":
        area = check_area(args.area)
        layers = [x.strip().lower() for x in args.layers.split(",") if x.strip()]
        if not layers:
            die(
                "name at least one layer: --layers "
                + ",".join(staffed_layers(root) or list(TEST_LAYERS))
            )
        for ly in layers:
            if ly not in TEST_LAYERS:
                die(f"unknown layer '{ly}'. Layers: {', '.join(TEST_LAYERS)}")
        actor, arole = _eng().validate_actor(root, args.by, "actor")
        if arole not in ("architect", "ceo") and not force:
            die(
                f"only the Architect (with the CEO) declares required test layers "
                f"(you are {actor}). Use --force <reason> to override."
            )
        if force:
            force = _eng().require_reason(force, "declaring coverage from another role")
        if not (args.reason or "").strip() and not force:
            die(
                "declare coverage with --reason '<why these layers>': the decision is "
                "recorded and audited"
            )
        previous = ",".join(parse_testplan(plan_path).get(area, [])) or "(default)"
        plan[area] = layers
        write_testplan(plan_path, plan)
        _eng().ledger_append(
            root,
            "tests.require",
            actor,
            area,
            f"required layers {previous} -> {','.join(layers)}: "
            f"{args.reason or force}" + (f" FORCED: {force}" if force else ""),
        )
        print(f"# {area} must cover: {', '.join(layers)}")
        return 0

    if args.tests_cmd == "rm":
        idx = find_test(records, args.id)
        if idx is None:
            die(f"no test record '{args.id}'", 2)
        actor, arole = _eng().validate_actor(root, args.by, "actor")
        if arole != owner_for_layer(root, records[idx]["layer"]) and not force:
            die(
                f"only the {owner_for_layer(root, records[idx]['layer'])} role may "
                f"remove its own test record (you are {actor})"
            )
        removed = records.pop(idx)
        write_tests(path, records)
        _eng().ledger_append(
            root,
            "tests.rm",
            actor,
            removed["id"],
            f"removed {removed['layer']}/{removed['area']}"
            + (f" FORCED: {force}" if force else ""),
        )
        print(f"# removed {removed['id']} ({removed['layer']}/{removed['area']})")
        return 0

    if args.tests_cmd == "plan":
        print(f"# Test coverage plan ({root})")
        areas = areas_in_use(root)
        if not areas:
            print(
                "- no areas yet: declare requirements with "
                "'tests require --area <a> --layers unit,integration'"
            )
            return 3
        idx = {(r["layer"], r["area"]): r for r in records}
        cells = LAYER_CELL
        print(
            "# required per area: the core set ("
            + ",".join(DEFAULT_REQUIRED_LAYERS)
            + ") unless declared; every staffed role must also run its own layer "
            "at least once"
        )
        print("# " + "  ".join(f"{cells[ly]}={ly}" for ly in TEST_LAYERS))
        for area in areas:
            req = required_layers_for(root, area)
            row = []
            for layer in TEST_LAYERS:
                r = idx.get((layer, area))
                if r is None:
                    row.append(f"{cells[layer]}·" if layer not in req else f"{cells[layer]}?")
                else:
                    mark = {
                        "passing": "+",
                        "failing": "!",
                        "pending": ".",
                        "na": "-",
                    }.get(r["status"], "?")
                    row.append(f"{cells[layer]}{mark}")
            print(f"- {area:16s} " + " ".join(row))
        print("# marks: + passing   ! failing   . pending   ? missing   · not required")
        print()
        print("# role coverage (has the role designed, built and run any test?)")
        missing_roles = []
        for layer in TEST_LAYERS:
            owner = LAYER_OWNER[layer]
            if not instances_of(root, owner):
                continue
            mine = [r for r in records if r["layer"] == layer]
            passed = [r for r in mine if r["status"] == "passing"]
            print(
                f"- {owner:18s} {cells[layer]:5s} records={len(mine)} passing={len(passed)}"
                + ("   NO TESTS YET" if not mine else "")
            )
            if not mine:
                missing_roles.append(owner)
        if missing_roles:
            print(
                f"# ROLES WITHOUT TESTS: {', '.join(missing_roles)} - every agent "
                "must design, develop and run its own tests"
            )
        gaps = test_gaps(root)
        for area, layer, why in gaps:
            print(f"# GAP {area}/{layer}: {why}")
        return 1 if gaps else 0

    return _tests_list(args, root, records)


def _tests_list(args, root: Path, records: list) -> int:
    if not records:
        print(f"# no test records yet ({tests_path(root)})")
        print(
            "# each layer is added by its owning role: "
            "tests add --layer unit --area <a> --command '<cmd>'"
        )
        return 0
    if args.layer:
        records = [r for r in records if r["layer"] == args.layer]
    rev_filter = str(getattr(args, "rev", "") or "").strip().lower()
    if rev_filter:
        records = [r for r in records if record_revision(r).lower().startswith(rev_filter)]
    area_filter = str(getattr(args, "area", "") or "").strip().lower()
    if area_filter:
        records = [r for r in records if str(r.get("area") or "").strip().lower() == area_filter]
    full = bool(getattr(args, "full", False))
    print(f"# Tests ({root})")
    for r in records:
        rec_rev = record_revision(r) or "-"
        if full:
            print(
                f"- {r['id']} [{r['layer']}/{r['area']}] {r['status']:8s} "
                f"owner={r['owner'] or '-'} by={r['by'] or '-'}"
            )
            if r["command"]:
                print(f"    cmd: {r['command']}")
            if r["evidence"]:
                print(f"    evidence: {r['evidence']}")
            if r.get("repro"):
                print(f"    repro: {r['repro']}")
            if r.get("epoch"):
                print(f"    epoch: {r['epoch']}")
            if r.get("artifacts"):
                print(f"    artifacts: {r['artifacts']}")
        else:
            print(
                f"- {r['id']} [{r['layer']}/{r['area']}] {r['status']:8s} "
                f"rev={rec_rev} by={r['by'] or r['owner'] or '-'}"
            )
    gaps = test_gaps(root)
    if gaps:
        print(f"# {len(gaps)} coverage gap(s): see `tests plan`")
    return 0


LINK_RE = re.compile(r"\[([^\]]+)\]\(([^)]+)\)")
BARE_URL_RE = re.compile(r"(?<![(\"'])(https?://[^\s<>)\]]+)")
INLINE_CODE_RE = re.compile(r"`[^`\n]*`")
PLACEHOLDER_RE = re.compile(r"[<>{}\[\]]|full-url|example\.com|your-|\.\.\.")


def strip_code(text: str) -> str:
    """Drop fenced blocks and inline code so examples are not link-checked."""
    return INLINE_CODE_RE.sub(lambda m: " " * len(m.group(0)), strip_fences(text))


EXTERNAL_SCHEMES = ("http://", "https://", "mailto:", "doi:", "ftp://")


def iter_markdown(project: Path) -> list:
    """Every markdown file a human might read, excluding caches and dependencies.

    The skip test is relative to ``project``. Testing the absolute parts instead
    silently skipped every file when the project itself lives under ``.pi`` (a
    per-instance worktree), which made ``links`` pass vacuously there.
    """
    out = []
    for p in project.rglob("*.md"):
        try:
            parts = p.relative_to(project).parts
        except ValueError:
            parts = p.parts
        if any(part in SKIP_DIRS for part in parts):
            continue
        out.append(p)
    return sorted(out)


QUOTED_EVIDENCE_FIELDS = (
    "- self-check: ",
    "- author evidence: ",
    "- reviewer evidence: ",
    "- findings history: ",
)

ARCHIVE_ENTRY_LINE_RE = re.compile(
    r"^- (?:date|priority|owner|reviewer|task / issue|area|branch / merge): "
)


def is_archive_record_path(rel: str) -> bool:
    """True for `Archive.md` and its `docs/Team/Archive/<YYYY-MM>-<n>.md` shards.

    Every segment carries the same verbatim quotations as the index, so the link
    check must strip them there too or a moved entry fails a gate it never broke.
    """
    rel = rel.replace("\\", "/").lstrip("./")
    if rel.endswith("Archive.md"):
        return True
    prefix = "/".join(DIR_DOCS) + "/Archive/"
    if not rel.startswith(prefix):
        return False
    name = rel[len(prefix) :]
    return "/" not in name and bool(re.fullmatch(r"\d{4}-\d{2}-\d+\.md", name))


def strip_quoted_evidence(rel: str, text: str) -> str:
    """Drop quoted evidence lines: a quotation is not a link the team maintains.

    ``archive_append`` copies another agent's findings and evidence verbatim, so an
    entry can contain any markdown the original had - including a link whose target
    exists in the author's revision but not in this tree, or a bare URL inside a
    quoted changelog. Checking those as authored links is wrong twice over: it fails
    a revision for text it did not write, and the remedy (hand-backticking every
    quotation) is a manual tax that already cost T-0032 and T-0035 and broke again on
    the next entry. The authored text of the document - titles, sections, every other
    line - is still checked in full.

    A quoted field is not one line: an agent's note is often several paragraphs, so
    the field runs from its bullet to the next bullet or the next entry heading. A
    line-based match left every continuation line authored, which put a bare URL from
    a quoted ``FIDELITY:`` paragraph back into the check at each merge (T-0061).
    """
    if not is_archive_record_path(rel):
        return text
    kept, quoting = [], False
    for line in text.split("\n"):
        if line.startswith(QUOTED_EVIDENCE_FIELDS):
            quoting = True
            kept.append(line.split(":", 1)[0] + ":")
            continue
        if quoting and (
            not line.strip() or line.startswith("## ") or ARCHIVE_ENTRY_LINE_RE.match(line)
        ):
            quoting = False
        kept.append("" if quoting else line)
    return "\n".join(kept)


def _document_text(path: Path, rel: str) -> str:
    raw = path.read_text(encoding="utf-8", errors="replace")
    return strip_code(strip_quoted_evidence(rel, raw))


def _link_targets(path: Path, rel: str = ""):
    text = _document_text(path, rel or path.name)
    for m in LINK_RE.finditer(text):
        yield m.group(1).strip(), m.group(2).strip()


def _resolve(path: Path, target: str) -> Path:
    target = target.split("#", 1)[0].strip()
    return (path.parent / target).resolve()


def link_report(project: Path, root: Path) -> dict:
    """Broken internal links, malformed/bare external links, missing back-links."""
    broken, external_bad, bare = [], [], []
    graph = {}
    files = iter_markdown(project)
    for path in files:
        rel = path.relative_to(project).as_posix()
        text = _document_text(path, rel)
        outs = set()
        for label, target in _link_targets(path, rel):
            if target.startswith("#"):
                continue
            if target.startswith(EXTERNAL_SCHEMES):
                if PLACEHOLDER_RE.search(target):
                    continue
                host = re.sub(r"^[a-z]+://", "", target).split("/")[0]
                if "." not in host and "localhost" not in host:
                    external_bad.append((rel, label, target))
                continue
            if target.startswith(("www.", "doi:")) or target.startswith("//"):
                external_bad.append((rel, label, target))
                continue
            if target.startswith("/"):
                broken.append((rel, label, target, "absolute path - use a relative link"))
                continue
            resolved = _resolve(path, target)
            if not resolved.exists():
                broken.append((rel, label, target, "target does not exist"))
                continue
            if resolved.suffix == ".md":
                try:
                    outs.add(resolved.relative_to(project).as_posix())
                except ValueError:
                    pass
        graph[rel] = outs
        text_without_links = LINK_RE.sub("", text)
        for m in BARE_URL_RE.finditer(text_without_links):
            url = m.group(1).rstrip(".,;")
            bare.append((rel, url))

    committed = set()
    for path in files:
        rel = path.relative_to(project).as_posix()
        if rel.startswith("docs/") or rel == "AGENTS.md":
            committed.add(rel)
    missing_back = []
    for src, outs in graph.items():
        if src not in committed:
            continue
        for dst in outs:
            if dst in committed and src not in graph.get(dst, set()):
                missing_back.append((src, dst))

    return {
        "files": [f.relative_to(project).as_posix() for f in files],
        "broken": broken,
        "external_bad": external_bad,
        "bare": bare,
        "missing_back": sorted(set(missing_back)),
        "links": sum(len(v) for v in graph.values()),
    }


def _section(key: str, title: str):
    return {"key": key, "title": title, "lines": [], "blockers": []}


def _stage_now(raw: str) -> datetime.datetime:
    """The clock the stage table is read at (``--now`` makes the panel replayable)."""
    text = (raw or "").strip()
    if not text:
        return datetime.datetime.now()
    try:
        return datetime.datetime.fromisoformat(text)
    except ValueError:
        die(f"--now must be an ISO date or datetime, e.g. 2026-11-01 (got {text!r})")


def _task_exists(root: Path, task_id: str) -> bool:
    """True when some role queue holds this exact task id.

    An attention item that names a task is what releases that task in `stage`,
    so an id no queue holds would put a line on the panel that can never match.
    """
    wanted = task_id.upper()
    for role in list_roles(root):
        if any(t["id"].upper() == wanted for t in parse_tasks(role_dir(root, role) / F_TASKS)):
            return True
    return False


def _read_text_arg(inline: str, path: str) -> str:
    """The text from an inline argument, or from a file when a path is given."""
    if (path or "").strip():
        source = Path(path.strip())
        if not source.exists():
            die(f"--file path does not exist: {source}", 2)
        return source.read_text(encoding="utf-8")
    return inline


def gate_report(root: Path, stale_days: int = 2, full: bool = False) -> dict:
    """Every completion gate, with the detail a human needs to act on it.

    Evidence fields are clipped to ``VIEW_CLIP_LIMIT`` unless ``full`` is set: the
    records keep the whole value, and the gate only needs enough to decide.
    """

    def brief(value) -> str:
        return _eng().view_text(value, full)

    docs = docs_dir(root)
    sections = []
    names = list_roles(root)
    tasks = all_tasks(root)

    s = _section("prompt (researched and enhanced)", "the request the plan decomposes")
    prompt_records = parse_prompt(prompt_path(root))
    latest = latest_prompt(prompt_records)
    if latest is None:
        s["lines"].append("no prompt record: run the intake (`prompt record --original ...`)")
        if parse_criteria(criteria_path(root)):
            s["blockers"].append(
                "criteria are recorded but no prompt was researched and enhanced (`prompt record`)"
            )
    else:
        rounds = len(latest.get("rounds") or [])
        enhanced = bool((latest.get("enhanced") or "").strip())
        s["lines"].append(
            f"{latest['id']}: {rounds} research round(s); enhanced prompt "
            + ("recorded" if enhanced else "MISSING")
        )
        if not enhanced:
            s["blockers"].append(
                f"{latest['id']} has no enhanced prompt: research the request and record "
                "the improved prompt the plan decomposes"
            )
    sections.append(s)

    s = _section("questions (blocking)", "what the team must ask before it guesses")
    blocking = blocking_questions(parse_questions(questions_path(root)))
    if not blocking:
        s["lines"].append("none: no blocking question is open")
    for item in blocking:
        s["lines"].append(question_line(item))
        s["blockers"].append(
            f"blocking question {item['id']} is unanswered ({len(item['options'])} option(s)): "
            f"{one_line(item['text'])[:90]}"
        )
    sections.append(s)

    s = _section("criteria", "acceptance criteria (machine records)")
    criteria = parse_criteria(criteria_path(root))
    if not criteria:
        s["lines"].append(
            "NO CRITERIA RECORDED: the CEO writes them with "
            "`criteria add --id AC-1 --text '...' --owner <role> --by ceo`"
        )
        s["blockers"].append("no acceptance criteria recorded")
    else:
        done = 0
        for c in criteria:
            if c["status"] == "verified":
                done += 1
                s["lines"].append(
                    f"[x] {c['id']} {c['text']} "
                    f"({c['verified_by']} {c['verified']}: {brief(c['evidence'])})"
                )
            else:
                s["lines"].append(f"[ ] {c['id']} {c['text']} (status={c['status']})")
        if done != len(criteria):
            s["blockers"].append(f"{len(criteria) - done} acceptance criteria unverified")
    unchecked = []
    for fname in ("Project.md", "Plan.md"):
        fpath = docs / fname
        if not fpath.exists():
            continue
        for line in fpath.read_text(encoding="utf-8").splitlines():
            if line.strip().startswith(("- [ ]", "* [ ]")):
                unchecked.append(f"{fname}: {line.strip()[5:].strip()[:80]}")
    if unchecked:
        s["lines"].append(
            f"human view: {len(unchecked)} unchecked box(es) in the "
            "project docs (advisory; `criteria` is the gate)"
        )
    sections.append(s)

    s = _section("attention", "what needs a person")
    open_items = open_attention(parse_attention(attention_path(root)))
    for item in open_items:
        s["lines"].append(
            f"{item['id']} [{item['kind']}]"
            + (f" {item['task']}" if item["task"] else "")
            + f" {brief(item['text'])}"
        )
    if open_items:
        authorized = authorization_count(open_items)
        s["lines"].append(
            f"{len(open_items)} open attention item(s): {authorized} authorization, "
            f"{len(open_items) - authorized} informational"
        )
        if authorized:
            s["blockers"].append(
                f"{authorized} open attention item(s) need authorization: "
                + ", ".join(i["id"] for i in open_items if i["kind"] == "authorization")
            )
    else:
        s["lines"].append("none")
    sections.append(s)

    s = _section("tests", "test layers (each owned and run by its own role)")
    records = parse_tests(tests_path(root))
    if not records:
        s["lines"].append(
            "NO TEST RECORDS: each layer is added by its owning role: "
            "`tests add --layer <" + "|".join(TEST_LAYERS) + ">`"
        )
        s["blockers"].append("no layered test records")
    else:
        for r in records:
            mark = {"passing": "[x]", "failing": "[!]", "pending": "[ ]", "na": "[-]"}.get(
                r["status"], "[?]"
            )
            s["lines"].append(
                f"{mark} {r['id']} {r['layer']}/{r['area']} "
                f"owner={r['owner']} by={r['by'] or '-'}"
                + (f"  {brief(r['evidence'])}" if r["evidence"] else "")
            )
        failing = [r for r in records if r["status"] == "failing"]
        if failing:
            s["blockers"].append(f"{len(failing)} test layer(s) failing")
        unknown_tests = [r for r in records if r["status"] not in TEST_STATUSES]
        if unknown_tests:
            s["lines"].append("UNKNOWN TEST STATUS: " + ", ".join(r["id"] for r in unknown_tests))
            s["blockers"].append(f"{len(unknown_tests)} test record(s) have an unknown status")
    gaps = test_gaps(root)
    for area, layer, why in gaps:
        s["lines"].append(f"GAP {area}/{layer}: {why}")
    if gaps:
        s["blockers"].append(f"{len(gaps)} required test layer(s) missing or not passing")
    idle = idle_test_roles(root, records)
    has_work = bool(areas_in_use(root)) or bool(records)
    if idle and has_work:
        s["lines"].append(
            f"every staffed role must test its own layer; no tests yet from: {', '.join(idle)}"
        )
        s["blockers"].append(f"{len(idle)} role(s) have not designed or run any test")
    elif idle:
        s["lines"].append(
            f"{len(idle)} role(s) have no tests yet; nothing to test until work starts"
        )
    sections.append(s)

    s = _section("work", "work in flight")
    buckets: dict = {k: [] for k in ("todo", "doing", "paused", "selfcheck", "blocked", "review")}
    invalid = []
    for role, t in tasks:
        if t["status"] in buckets:
            buckets[t["status"]].append((role, t))
        elif t["status"] not in ("done", "dropped"):
            invalid.append((role, t))
    open_work = 0
    for status, items in buckets.items():
        open_work += len(items)
        s["lines"].append(f"{status}: {len(items)}")
        for role, t in sorted(items, key=lambda x: PRIORITY_ORDER.get(x[1]["priority"], 9))[:6]:
            s["lines"].append(f"    {role} {t['id']} [{t['priority']}] {t['title']}")
    if open_work:
        s["blockers"].append(f"{open_work} task(s) not finished")
    for role, t in invalid:
        s["lines"].append(f"INVALID STATUS {role} {t['id']} status={t['status']!r} {t['title']}")
    if invalid:
        s["blockers"].append(f"{len(invalid)} task(s) have an unknown status")
    sections.append(s)

    s = _section("review", "awaiting independent review")
    awaiting = [
        (r, t)
        for r, t in tasks
        if t.get("review", "required") != "na"
        and t.get("review_status") != "passed"
        and t["status"] in ("review", "done")
    ]
    if awaiting:
        for role, t in sorted(awaiting, key=lambda x: PRIORITY_ORDER.get(x[1]["priority"], 9)):
            s["lines"].append(
                f"{role} {t['id']} {t['title']} (review_status={t.get('review_status', 'pending')})"
            )
        s["blockers"].append(f"{len(awaiting)} deliverable(s) not review-passed")
    else:
        s["lines"].append("none")
    sections.append(s)

    s = _section("churn", "review churn")
    churn = [
        (r, t)
        for r, t in tasks
        if int(t.get("review_fails") or 0) >= REVIEW_FAIL_LIMIT
        and t["status"] not in ("done", "dropped")
    ]
    disputes = parse_disputes(disputes_path(root))
    for role, t in churn:
        escalated = any(
            d["task"] and d["task"].upper() == t["id"].upper() and d["status"] != "resolved"
            for d in disputes
        )
        s["lines"].append(
            f"{role} {t['id']} has failed review "
            f"{t['review_fails']}x ({t['title']})" + (" - dispute open" if escalated else "")
        )
        if not escalated:
            s["blockers"].append(
                f"{t['id']} failed review {t['review_fails']}x without a dispute: escalate it"
            )
    if not churn:
        s["lines"].append("none")
    sections.append(s)

    s = _section("branches", "branches (merge and retire)")
    project = _eng().project_of(root)
    unmerged, leftover = [], []
    if _eng().is_git_repo(project):
        refs = _eng().run_git(project, "for-each-ref", "--format=%(refname:short)", "refs/heads")
        local_branches = (
            {line.strip() for line in refs.stdout.splitlines() if line.strip()}
            if refs.returncode == 0
            else None
        )
        for role, t in tasks:
            b = t.get("branch")
            if not b or t["status"] == "dropped":
                continue
            if t.get("merge_commit"):
                exists = (
                    b in local_branches
                    if local_branches is not None
                    else _eng().branch_exists(project, b)
                )
                if exists:
                    leftover.append((role, t))
            else:
                unmerged.append((role, t))
        for role, t in unmerged[:8]:
            s["lines"].append(
                f"UNMERGED {role} {t['id']} [{t['status']}] {t['branch']} "
                f"pr={t.get('pr') or '-'} review={t.get('review_status')}"
            )
        for role, t in leftover[:8]:
            s["lines"].append(
                f"STILL OPEN {role} {t['id']} {t['branch']} merged at "
                f"{t['merge_commit']}: retire it "
                "(`pr merge --pr <id> --by <Reviewer> --delete-branch`)"
            )
        if unmerged:
            s["blockers"].append(f"{len(unmerged)} branch(es) not merged into {DEFAULT_BASE}")
        if leftover:
            s["blockers"].append(f"{len(leftover)} merged branch(es) not deleted")
    if not s["lines"]:
        s["lines"].append("none")
    sections.append(s)

    s = _section("integrity", "gate overrides, provenance and liveness")
    forced, unprovenanced, silent = [], [], []
    for role, t in tasks:
        if t.get("forced") and t["status"] not in ("done", "dropped"):
            forced.append(f"{t['id']} ({role}): {t['forced']}")
        if (
            t["status"] in ("doing", "selfcheck")
            and t.get("claimed_by")
            and days_since(t["updated"]) >= stale_days
        ):
            lease = _eng().find_slot_provider(root, t["claimed_by"])
            silent.append(
                f"{role} {t['id']} held by {t['claimed_by']} with no update "
                f"for {days_since(t['updated'])}d"
                + (f" (lease {lease})" if lease else " (no lease)")
                + f": reclaim with `task reclaim {role} {t['id']} --as "
                "<other> --reason ...`"
            )
    sources: list[tuple[str, Path, Path | None]] = [
        (role, role_dir(root, role) / F_SHORT, role_dir(root, role) / F_LONG) for role in names
    ]
    sources.append(("global", global_dir(root) / F_GLOBAL, None))
    for owner, short_p, long_p in sources:
        for f in (short_p, long_p):
            if f is None:
                continue
            for e in parse_memory(f):
                if e.get("body") and not e.get("by"):
                    unprovenanced.append(f"{owner}/{e.get('key') or e.get('id')}")
    for x in forced[:6]:
        s["lines"].append(f"FORCED {x}")
    if unprovenanced:
        s["lines"].append(
            f"{len(unprovenanced)} memory entr(y/ies) without `by` "
            f"provenance, e.g. {', '.join(unprovenanced[:3])}"
        )
    for x in silent[:6]:
        s["lines"].append(x)
    if forced:
        s["blockers"].append(f"{len(forced)} gate override(s) in force")
    if unprovenanced:
        s["blockers"].append(f"{len(unprovenanced)} memory entr(y/ies) lack provenance")
    if silent:
        s["lines"].append(
            f"{len(silent)} task(s) look abandoned; reclaim them or release the claim"
        )
    if not s["lines"]:
        s["lines"].append("none")
    sections.append(s)

    s = _section("disputes", "open disputes")
    open_disputes = [d for d in disputes if d["status"] != "resolved"]
    for d in open_disputes:
        s["lines"].append(
            f"{d['id']} round={d['round']}/{MAX_ROUNDS} "
            f"{'ESCALATED ' if d['escalated'] else ''}{d['topic']}"
        )
    if open_disputes:
        s["blockers"].append(f"{len(open_disputes)} unresolved dispute(s)")
        tribunal_needed = [d for d in open_disputes if d["escalated"] or d["round"] >= MAX_ROUNDS]
        if tribunal_needed:
            s["blockers"].append(
                f"{len(tribunal_needed)} dispute(s) need the "
                f"tribunal: {', '.join(_eng().required_tribunal(root))}"
            )
    else:
        s["lines"].append("none")
    sections.append(s)

    s = _section("roster", "roster gaps")
    for role in names:
        if not instances_of(root, role):
            s["lines"].append(
                f"the {role} role has state but no instance: add one or the layer stays untested"
            )
    if not s["lines"]:
        s["lines"].append("none")
    sections.append(s)

    s = _section("ledger", "audit trail")
    with _try_ledger_lock(root) as acquired:
        if acquired:
            records = ledger_read(root)
            behind = _cache_behind_locked(root, records)
            problems = _eng().ledger_verify(
                root, _locked=True, records=records, report_cache_lag=False
            )
        else:
            records = []
            behind = False
            problems = []
    if not acquired:
        s["lines"].append("NOTE not judged while a writer is appending")
        s["blockers"].append("audit trail not judged while a writer is appending")
    else:
        if behind:
            s["lines"].append(
                "NOTE the head cache lags the ledger (a crash artefact, not tampering); "
                "repair it with `teamwork.py ledger verify --reconcile` - mention it in "
                "the risk register if it recurs"
            )
        records_n = len(_ledger_valid(records))
        if problems or not records_n:
            for pb in problems or ["ledger is empty"]:
                s["lines"].append(f"PROBLEM {pb}")
            s["blockers"].append("the audit trail is missing or altered")
        else:
            s["lines"].append(f"{records_n} records, chain intact")
    sections.append(s)

    return {
        "sections": sections,
        "blockers": [b for sec in sections for b in sec["blockers"]],
        "forced": forced,
        "silent": silent,
        "unprovenanced": unprovenanced,
    }


LOOP_CLIP_LIMIT = 220
