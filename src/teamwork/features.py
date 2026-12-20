"""Feature (``F-nnnn``) lifecycle, slice visibility, squad membership, and independence gates."""

from __future__ import annotations

import json
import re
from collections.abc import Callable
from pathlib import Path
from typing import Any

from .config import (
    DIR_DOCS,
    DIR_LOCKS,
    DIR_RUNTIME,
    F_FEATURES,
    F_TEAM,
    FEATURE_OPEN_STATES,
    FEATURE_SQUAD_ROLES,
    FEATURE_STATES,
    FEATURE_TEAM_LEADER,
    FEATURE_TERMINAL_STATES,
    INDEPENDENT_LANES,
    ROLE_PARENT,
    ROLE_REPORT_ORDER,
)
from .gitutil import is_git_repo, run_git
from .io import atomic_write, die, lock
from .layout import (
    agent_dir,
    instances_of,
    list_agents,
    list_roles,
    task_file,
    work_docs_dir,
    work_repo,
)
from .names import ROLE_DISPLAY, one_line, pascal, resolve_role
from .records import (
    candidate_problems,
    check_records,
    feature_as_json,
    find_feature,
    new_feature,
    next_feature_id,
    open_records,
    parse_features,
    parse_features_text,
    parse_tasks,
    today_iso,
    write_features,
)

__all__ = [
    "_anchor_slug",
    "_feature_add",
    "_feature_check",
    "_feature_gate",
    "_feature_list",
    "_feature_problem_lines",
    "_feature_protection",
    "_feature_refusal",
    "_feature_rel",
    "_feature_set",
    "_feature_state_name",
    "_feature_unknown_state",
    "_features_text_at",
    "_interface_targets",
    "_pulse_feature_teams",
    "_short_rev",
    "_transition_refusal",
    "attached_squad",
    "feature_executable_by",
    "feature_record_path",
    "feature_records_visible",
    "features_carrying",
    "instance_under",
    "interface_resolves",
    "leader_feature",
    "merged_feature_records",
    "read_feature_records",
    "reporting_children",
    "reporting_tree_lines",
    "unattached_squad",
    "visible_feature_records",
    "write_instance_team",
]


def _resolve_validate_actor(
    validate_actor_fn: Callable[..., tuple] | None,
) -> Callable[..., tuple]:
    if validate_actor_fn is not None:
        return validate_actor_fn
    from .engine import validate_actor

    return validate_actor


def _resolve_ledger_append(
    ledger_append_fn: Callable[..., Any] | None,
) -> Callable[..., Any]:
    if ledger_append_fn is not None:
        return ledger_append_fn
    from .engine import ledger_append

    return ledger_append


def feature_record_path(root: Path) -> Path:
    """The records file in the checkout this command acts on (the caller's)."""
    return work_docs_dir(root) / F_FEATURES


def _feature_rel() -> str:
    return "/".join(DIR_DOCS + (F_FEATURES,))


def _short_rev(project: Path, rev: str = "HEAD") -> str:
    out = run_git(project, "rev-parse", "--short=7", rev).stdout.strip()
    return out or "-"


def _features_text_at(project: Path, rev: str) -> str:
    """The records file at one revision, or "" when that revision has none."""
    proc = run_git(project, "show", f"{rev}:{_feature_rel()}")
    return proc.stdout if proc.returncode == 0 else ""


def feature_records_visible(root: Path) -> tuple:
    """(records, revision token, whether any copy exists) at the caller's revision.

    The caller's working copy when it has one, else `git show HEAD:<file>` (13.1).
    The token is `worktree` when that copy carries an uncommitted row or edit - a
    row that is at no revision must not be dated to a commit that lacks it - and
    the short sha of the revision the bytes came from when it does not. A checkout
    with no git history has no revision to name, so the token is `worktree`.
    """
    project = work_repo(root)
    path = feature_record_path(root)
    if path.exists():
        dirty = True
        if is_git_repo(project):
            status = run_git(project, "status", "--porcelain", "--", _feature_rel())
            dirty = bool(status.stdout.strip()) or status.returncode != 0
        return (
            parse_features(path),
            "worktree" if dirty else _short_rev(project),
            True,
        )
    if is_git_repo(project):
        text = _features_text_at(project, "HEAD")
        if text:
            return parse_features_text(text), _short_rev(project), True
    return [], "worktree", False


def read_feature_records(root: Path) -> tuple:
    """The records a READ verb answers from, and the token they are dated at (13.1).

    `feature list` and `feature check` answer from the records visible at the
    caller's revision, and exit `1` - `die`'s I/O code - when neither copy exists:
    there is nothing to answer from, which is not the same as an empty record set.
    """
    records, rev, present = feature_records_visible(root)
    if not present:
        die(
            f"no feature records: {_feature_rel()} is neither in this checkout nor at HEAD\n"
            "  file the first slice with `teamwork.py feature add <statement> --owner "
            "<team-leader> --paths <p[,p...]> --by <team-leader>`"
        )
    return records, rev


def visible_feature_records(root: Path) -> list:
    """The records visible at this revision, or [] when the file does not exist yet.

    The tolerant twin of `read_feature_records` for the callers that gate work
    rather than print an answer: a team that has filed no feature has no records,
    and every gate over an empty set is green.
    """
    path = feature_record_path(root)
    if path.exists():
        return parse_features(path)
    project = work_repo(root)
    if is_git_repo(project):
        return parse_features_text(_features_text_at(project, "HEAD"))
    return []


def instance_under(root: Path, instance: str) -> str:
    """The team leader an instance is attached to, or "" when it has none.

    The attachment is one private file, `Agents/<Instance>/Team.md` (13.2): a fact
    about the instance, not a reporting line - `ROLE_PARENT` is the line - so
    `map` prints it as the team a leader leads and `instance list` prints it as
    the instance's manager, and neither changes the tree the role sits in.
    """
    path = agent_dir(root, instance) / F_TEAM
    if not path.exists():
        return ""
    for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
        m = re.match(r"^\s*-\s+under:\s*([^\s(]+)", line)
        if m:
            return m.group(1).strip()
    return ""


def write_instance_team(root: Path, instance: str, owner: str) -> Path:
    """Write `Agents/<Instance>/Team.md` - the only place an `under:` line lives."""
    path = agent_dir(root, instance) / F_TEAM
    path.parent.mkdir(parents=True, exist_ok=True)
    body = (
        f"# Team - {pascal(instance)} ({resolve_role(instance)})\n\n"
        f"- under: {pascal(owner)} ({FEATURE_TEAM_LEADER})\n"
        f"- since: {today_iso()}\n"
    )
    atomic_write(path, body)
    return path


def feature_executable_by(root: Path, instance: str, task: dict, records: list) -> bool:
    """Whether `instance` may take `task`, honouring the feature's team (13.2).

    Total and offline: a task carrying `feature: F-nnnn` is executable by an
    instance iff the record's owner is that instance, or the instance's `Team.md`
    names that owner - and the record is `active`. A `ready` feature's tasks are
    queued and held. An instance with no `under:` never executes a feature task,
    and a leader executes only its own. A task with no `feature` field belongs to
    no team and is executable by any instance of its role.
    """
    fid = (task.get("feature") or "").strip().upper()
    if not fid:
        return True
    idx = find_feature(records, fid)
    if idx is None:
        return False
    record = records[idx]
    if record.get("state") != "active":
        return False
    mine = pascal(instance)
    if pascal(record.get("owner") or "") == mine:
        return True
    return bool(instance_under(root, instance)) and pascal(
        instance_under(root, instance)
    ) == pascal(record.get("owner") or "")


def features_carrying(root: Path, fid: str) -> list:
    """Every (role, task) that carries `feature: F-nnnn`, in role then id order."""
    fid = (fid or "").strip().upper()
    out = []
    for role in list_roles(root):
        for task in parse_tasks(task_file(root, role)):
            if (task.get("feature") or "").strip().upper() == fid:
                out.append((role, task))
    return out


def merged_feature_records(project: Path, base: str, branch: str) -> tuple:
    """The records at the tree that would be landed, and whether any copy existed.

    The independence rule is a predicate over all open features at once, and a lane
    whose branch predates another record cannot see it - so the merge path, which is
    the one place that sees both, evaluates what a document merge would leave.

    The fork point is what tells an edit from a collision: a row the fork already
    carried is the same feature edited on one side (the arriving copy wins, because
    the record already reachable from the base keeps its identity), while an id
    that is on **both** sides and not at the fork was allocated twice - allocation
    is max+1 per revision (13.1) - and both rows are kept so rule 5 names it.
    """
    base_text = _features_text_at(project, base) if base else ""
    branch_text = _features_text_at(project, branch) if branch else ""
    if not base_text and not branch_text:
        return [], False
    fork = ""
    if base and branch:
        fork = run_git(project, "merge-base", base, branch).stdout.strip()
    shared = {
        record["id"]: record
        for record in parse_features_text(_features_text_at(project, fork) if fork else "")
    }
    merged: list = []
    index: dict = {}

    def put(record: dict) -> None:
        if record["id"] in index:
            merged[index[record["id"]]] = record
        else:
            index[record["id"]] = len(merged)
            merged.append(record)

    for record in shared.values():
        put(record)
    arriving = parse_features_text(branch_text)
    on_base = {record["id"] for record in parse_features_text(base_text)}
    for record in parse_features_text(base_text):
        put(record)
    for record in arriving:
        if record["id"] in shared or record["id"] not in on_base:
            put(record)
            continue
        merged.append(record)
    return merged, True


def _feature_gate(project: Path, base: str, branch: str) -> list:
    """The independence findings for the tree that would be landed."""
    records, seen = merged_feature_records(project, base, branch)
    if not seen:
        return []
    return check_records(records)


def _feature_problem_lines(problems: list, indent: str = "  - ") -> str:
    return "\n".join(f"{indent}{problem.message}" for problem in problems)


def _interface_targets(root: Path) -> Path:
    """`Architecture.md` in the same checkout the record is written to: a lane's
    own worktree, so a freeze is read from the tree the lane will land."""
    return work_docs_dir(root) / "Architecture.md"


def _anchor_slug(text: str) -> str:
    """GitHub's heading anchor: lowercase, punctuation dropped, spaces to `-`."""
    slug = re.sub(r"[^\w\s-]", "", str(text or "").strip().casefold())
    return re.sub(r"\s+", "-", slug).strip("-")


def interface_resolves(root: Path, reference: str) -> bool:
    """Whether a frozen-interface reference resolves (13.1, `interface`).

    Two shapes only: an anchor in `docs/Team/Architecture.md`
    (`Architecture.md#13`) or a decision id (`D-20261029-Architect-2`). An anchor
    matches a heading whose slug is the anchor or begins with `anchor-`, because
    `#13` is how a reader cites a section rather than its whole title.
    """
    ref = (reference or "").strip()
    if not ref or ref == "-":
        return False
    docs = work_docs_dir(root)
    if ref.startswith("D-"):
        path = docs / "Decisions.md"
        heading_re = re.compile(rf"^##\s+{re.escape(ref)}(?:\s|$|:|-|·)")
        if path.exists():
            if any(
                heading_re.match(line)
                for line in path.read_text(encoding="utf-8", errors="replace").splitlines()
            ):
                return True
        from .decisions_shard import resolve_decision

        return resolve_decision(ref, docs / "Decisions") is not None
    if "#" not in ref:
        return False
    name, anchor = ref.split("#", 1)
    name = Path(name.strip()).name or "Architecture.md"
    if name != "Architecture.md":
        return False
    path = _interface_targets(root)
    if not path.exists():
        return False
    wanted = _anchor_slug(anchor)
    if not wanted:
        return False
    for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
        m = re.match(r"^(#{1,6})\s+(.*)$", line)
        if not m:
            continue
        slug = _anchor_slug(m.group(2))
        if slug == wanted or slug.startswith(wanted + "-"):
            return True
    return False


def _transition_refusal(record: dict, target: str, actor: str, arole: str) -> str:
    """The frozen refusal for one state change, or "" when the change is legal."""
    current = record.get("state") or "proposed"
    owner = record.get("owner") or "-"
    if target == current:
        return ""
    if current in FEATURE_TERMINAL_STATES:
        return f"a record in [{current}] is terminal; open a new feature"
    if target == "ready":
        if arole != "architect":
            return (
                "ready is the Architect's freeze: --by must name an architect "
                f"instance (you are {actor})"
            )
        if (record.get("interface") or "-") == "-":
            return "ready needs a frozen interface: --interface <anchor-or-decision>"
    if target in ("active", "done", "dropped") and pascal(owner) != pascal(actor):
        return f"{target} is the record owner's transition: --by must be {owner} (you are {actor})"
    if target == "done" and current == "active":
        return ""
    allowed = {
        ("proposed", "ready"),
        ("ready", "active"),
        ("active", "done"),
        ("proposed", "dropped"),
        ("ready", "dropped"),
        ("active", "dropped"),
    }
    if (current, target) not in allowed:
        return "a state cannot be skipped forward (proposed -> ready -> active -> done)"
    return ""


def _feature_refusal(verb: str, record: dict | None, reason: str, as_json: bool, rev: str) -> int:
    """One shape per verb: `no feature added: ...` / `F-0003 stays [state]: ...`."""
    if as_json:
        if verb == "add":
            payload = {
                "id": None,
                "state": None,
                "changed": False,
                "reason": reason,
                "rev": rev,
            }
        else:
            payload = {
                "id": (record or {}).get("id"),
                "state": (record or {}).get("state"),
                "changed": False,
                "reason": reason,
                "rev": rev,
            }
        print(json.dumps(payload, indent=2, ensure_ascii=False))
        return 2
    if verb == "add":
        print(f"teamwork: no feature added: {reason}")
        return 2
    state = (record or {}).get("state") or "-"
    print(f"teamwork: {(record or {}).get('id') or 'F-????'} stays [{state}]: {reason}")
    return 2


def _feature_state_name(value: str) -> str:
    """`--state` as written, lowercased, or "" when it is not a state."""
    text = (value or "").strip().lower()
    return text if text in FEATURE_STATES else ""


def _feature_unknown_state(value: str) -> str:
    return f"unknown state '{value}' ({', '.join(FEATURE_STATES)})"


def _feature_add(
    root: Path,
    args,
    *,
    validate_actor_fn: Callable[..., tuple] | None = None,
    ledger_append_fn: Callable[..., Any] | None = None,
) -> int:
    validate_actor = _resolve_validate_actor(validate_actor_fn)
    ledger_append = _resolve_ledger_append(ledger_append_fn)

    as_json = bool(getattr(args, "json", False))
    records, rev, _present = feature_records_visible(root)
    actor, arole = validate_actor(root, args.by, "actor", allow_role=False, code=2)
    statement = one_line(args.statement)
    if not statement:
        return _feature_refusal(
            "add",
            None,
            "a feature needs a statement: what ships, as a user-visible result",
            as_json,
            rev,
        )
    owner, orole = validate_actor(root, args.owner, "owner", allow_role=False, must_exist=False)
    if orole != FEATURE_TEAM_LEADER:
        return _feature_refusal(
            "add",
            None,
            f"the owner must be one {FEATURE_TEAM_LEADER} instance: '{owner}' is a {orole}",
            as_json,
            rev,
        )
    if pascal(owner) not in {pascal(i) for i in instances_of(root, FEATURE_TEAM_LEADER)}:
        return _feature_refusal(
            "add",
            None,
            f"the owner must be one {FEATURE_TEAM_LEADER} instance: "
            f"'{args.owner}' has no instance in this team",
            as_json,
            rev,
        )
    if pascal(owner) != pascal(actor):
        return _feature_refusal(
            "add",
            None,
            f"the owner must be the caller: --by {actor} cannot file a record owned by {owner}",
            as_json,
            rev,
        )
    for record in records:
        if record["statement"].strip().casefold() == statement.casefold():
            if as_json:
                print(
                    json.dumps(
                        {
                            "id": record["id"],
                            "changed": False,
                            "reason": "duplicate statement",
                            "rev": rev,
                        },
                        indent=2,
                        ensure_ascii=False,
                    )
                )
            else:
                print(f"teamwork: {record['id']} already records that statement - not duplicated")
            return 0
    paths = [p.strip() for p in (args.paths or "").split(",") if p.strip()]
    if not paths:
        return _feature_refusal(
            "add",
            None,
            "paths is required and non-empty: a feature that owns no path cannot be "
            "independent of anything",
            as_json,
            rev,
        )
    interface = (args.interface or "-").strip() or "-"
    if interface != "-":
        if arole != "architect":
            return _feature_refusal(
                "add",
                None,
                "interface is the Architect's freeze: --by must name an architect "
                f"instance (you are {actor})",
                as_json,
                rev,
            )
        if not interface_resolves(root, interface):
            return _feature_refusal(
                "add",
                None,
                f"interface does not resolve: '{interface}' is not an anchor in "
                "Architecture.md or a decision id",
                as_json,
                rev,
            )
    deps = [
        d.strip().upper()
        for d in (args.depends_on or "").split(",")
        if d.strip() and d.strip() != "-"
    ]
    candidate = new_feature(statement, owner, paths, interface, deps)
    candidate["id"] = next_feature_id(records)
    for dep in deps:
        if dep == candidate["id"]:
            return _feature_refusal(
                "add",
                None,
                f"a feature cannot depend on itself: {dep}",
                as_json,
                rev,
            )
        if find_feature(records, dep) is None:
            return _feature_refusal("add", None, f"unknown feature {dep}", as_json, rev)
    problems = candidate_problems(records, candidate)
    if problems:
        return _feature_refusal("add", None, problems[0].message, as_json, rev)
    with lock(root / DIR_RUNTIME / DIR_LOCKS / "features.lock"):
        current, rev, _present = feature_records_visible(root)
        for existing in current:
            if existing["statement"].strip().casefold() == statement.casefold():
                if as_json:
                    print(
                        json.dumps(
                            {
                                "id": existing["id"],
                                "changed": False,
                                "reason": "duplicate statement",
                                "rev": rev,
                            },
                            indent=2,
                            ensure_ascii=False,
                        )
                    )
                else:
                    print(
                        f"teamwork: {existing['id']} already records that statement - not duplicated"
                    )
                return 0
        candidate["id"] = next_feature_id(current)
        for dep in deps:
            if dep == candidate["id"]:
                return _feature_refusal(
                    "add",
                    None,
                    f"a feature cannot depend on itself: {dep}",
                    as_json,
                    rev,
                )
            if find_feature(current, dep) is None:
                return _feature_refusal("add", None, f"unknown feature {dep}", as_json, rev)
        problems = candidate_problems(current, candidate)
        if problems:
            return _feature_refusal("add", None, problems[0].message, as_json, rev)
        disk_current = parse_features(feature_record_path(root)) or list(current)
        candidate["id"] = next_feature_id(disk_current)
        disk_current.append(candidate)
        write_features(feature_record_path(root), disk_current)
    ledger_append(
        root,
        "feature.add",
        actor,
        candidate["id"],
        f"[proposed] {statement} owner={owner} paths={len(paths)}",
    )
    if as_json:
        print(
            json.dumps(
                {"id": candidate["id"], "state": candidate["state"], "changed": True, "rev": rev},
                indent=2,
                ensure_ascii=False,
            )
        )
        return 0
    print(
        f"teamwork: features + {candidate['id']} [{candidate['state']}] {statement}"
        f"  owner={owner} paths={len(paths)}"
    )
    return 0


def _feature_set(
    root: Path,
    args,
    *,
    validate_actor_fn: Callable[..., tuple] | None = None,
    ledger_append_fn: Callable[..., Any] | None = None,
) -> int:
    validate_actor = _resolve_validate_actor(validate_actor_fn)
    ledger_append = _resolve_ledger_append(ledger_append_fn)

    as_json = bool(getattr(args, "json", False))
    records, rev, _present = feature_records_visible(root)
    idx = find_feature(records, args.handle)
    if idx is None:
        return _feature_refusal("set", None, f"unknown feature {args.handle}", as_json, rev)
    record = records[idx]
    target = _feature_state_name(args.state)
    if not target:
        return _feature_refusal("set", record, _feature_unknown_state(args.state), as_json, rev)
    actor, arole = validate_actor(root, args.by, "actor", allow_role=False, code=2)
    edited = dict(record)
    changed: list = []
    if args.interface is not None:
        interface = (args.interface or "-").strip() or "-"
        if arole != "architect":
            return _feature_refusal(
                "set",
                record,
                "interface is the Architect's freeze: --by must name an architect "
                f"instance (you are {actor})",
                as_json,
                rev,
            )
        if interface != "-" and not interface_resolves(root, interface):
            return _feature_refusal(
                "set",
                record,
                f"interface does not resolve: '{interface}' is not an anchor in "
                "Architecture.md or a decision id",
                as_json,
                rev,
            )
        if interface != record.get("interface"):
            edited["interface"] = interface
            changed.append(("interface", interface))
    if args.paths is not None:
        if pascal(record.get("owner") or "") != pascal(actor):
            return _feature_refusal(
                "set",
                record,
                f"paths is the record owner's field: --by must be {record.get('owner')} "
                f"(you are {actor})",
                as_json,
                rev,
            )
        if record.get("state") == "active":
            return _feature_refusal(
                "set",
                record,
                "paths cannot change from [active]: the claim is final when the work starts",
                as_json,
                rev,
            )
        paths = [p.strip() for p in (args.paths or "").split(",") if p.strip()]
        if not paths:
            return _feature_refusal(
                "set",
                record,
                "paths is required and non-empty: a feature that owns no path cannot be "
                "independent of anything",
                as_json,
                rev,
            )
        edited["paths"] = paths
        changed.append(("paths", str(len(paths))))
    if args.depends_on is not None:
        if pascal(record.get("owner") or "") != pascal(actor):
            return _feature_refusal(
                "set",
                record,
                "depends-on is the record owner's field: --by must be "
                f"{record.get('owner')} (you are {actor})",
                as_json,
                rev,
            )
        deps = [
            d.strip().upper()
            for d in (args.depends_on or "").split(",")
            if d.strip() and d.strip() != "-"
        ]
        for dep in deps:
            if dep == record["id"]:
                return _feature_refusal(
                    "set", record, f"a feature cannot depend on itself: {dep}", as_json, rev
                )
            if find_feature(records, dep) is None:
                return _feature_refusal("set", record, f"unknown feature {dep}", as_json, rev)
        edited["depends_on"] = deps
        changed.append(("depends-on", ",".join(deps) or "-"))
    refusal = _transition_refusal(edited, target, actor, arole)
    if refusal:
        return _feature_refusal("set", record, refusal, as_json, rev)
    edited["id"] = record["id"]
    problems = candidate_problems(records, edited, previous=record)
    if problems:
        return _feature_refusal("set", record, problems[0].message, as_json, rev)
    if target != record.get("state"):
        if target == "done":
            open_tasks = [
                (role, task)
                for role, task in features_carrying(root, record["id"])
                if task["status"] != "done"
            ]
            if open_tasks:
                ids = ", ".join(task["id"] for _role, task in open_tasks)
                return _feature_refusal(
                    "set",
                    record,
                    f"done while {len(open_tasks)} task(s) carrying feature: "
                    f"{record['id']} are not done ({ids})",
                    as_json,
                    rev,
                )
        if target == "dropped" and record.get("state") == "active":
            live = [
                (role, task)
                for role, task in features_carrying(root, record["id"])
                if task["status"] not in FEATURE_TERMINAL_STATES
            ]
            if live:
                ids = ", ".join(task["id"] for _role, task in live)
                return _feature_refusal(
                    "set",
                    record,
                    f"dropped from [active] needs every task carrying feature: "
                    f"{record['id']} terminal (open: {ids})",
                    as_json,
                    rev,
                )
    edited["state"] = target
    edited["updated"] = today_iso()
    with lock(root / DIR_RUNTIME / DIR_LOCKS / "features.lock"):
        visible_now, rev, _present = feature_records_visible(root)
        v_idx = find_feature(visible_now, record["id"])
        if v_idx is None:
            return _feature_refusal("set", None, f"unknown feature {record['id']}", as_json, rev)
        fresh = visible_now[v_idx]
        if pascal(fresh.get("owner") or "") != pascal(actor) and (
            args.paths is not None or args.depends_on is not None
        ):
            return _feature_refusal(
                "set",
                fresh,
                f"field belongs to {fresh.get('owner')} (you are {actor})",
                as_json,
                rev,
            )
        re_problems = candidate_problems(visible_now, edited, previous=fresh)
        if re_problems:
            return _feature_refusal("set", fresh, re_problems[0].message, as_json, rev)
        current = parse_features(feature_record_path(root))
        at = find_feature(current, record["id"])
        if at is None:
            return _feature_refusal("set", None, f"unknown feature {record['id']}", as_json, rev)
        current[at] = edited
        write_features(feature_record_path(root), current)
    detail = f"[{record.get('state')}] -> [{target}]" + "".join(
        f" {field}={value}" for field, value in changed
    )
    ledger_append(root, "feature.set", actor, record["id"], detail)
    if as_json:
        print(
            json.dumps(
                {"id": edited["id"], "state": edited["state"], "changed": True, "rev": rev},
                indent=2,
                ensure_ascii=False,
            )
        )
        return 0
    suffix = "".join(f" {field}={value}" for field, value in changed)
    print(
        f"teamwork: features ~ {edited['id']} [{record.get('state')}] -> "
        f"[{edited['state']}]{suffix}"
    )
    return 0


def _feature_list(root: Path, args) -> int:
    as_json = bool(getattr(args, "json", False))
    records, rev = read_feature_records(root)
    wanted = ""
    if args.state:
        wanted = _feature_state_name(args.state)
        if not wanted:
            reason = _feature_unknown_state(args.state)
            if as_json:
                print(json.dumps({"rev": rev, "error": reason}, indent=2, ensure_ascii=False))
            else:
                print(f"teamwork: feature list: {reason}")
            return 2
    shown = [r for r in records if not wanted or r["state"] == wanted]
    opened = len(open_records(shown)) if wanted else len(open_records(records))
    if wanted:
        opened = len(shown)
    if as_json:
        print(
            json.dumps(
                {
                    "rev": rev,
                    "open": opened,
                    "total": len(shown),
                    "features": [feature_as_json(r) for r in shown],
                },
                indent=2,
                ensure_ascii=False,
            )
        )
        return 3 if (wanted and not shown) else 0
    print(f"# Features ({opened} open / {len(shown)} total) @ {rev}")
    for record in shown:
        print(f"- {record['id']} [{record['state']}] {record['statement']}")
        print(f"    owner={record['owner']} interface={record['interface']}")
        print(f"    paths={','.join(record.get('paths') or [])}")
        print(f"    depends-on={','.join(record.get('depends_on') or []) or '-'}")
    if wanted and not shown:
        return 3
    return 0


def _feature_check(root: Path, args) -> int:
    as_json = bool(getattr(args, "json", False))
    records, rev = read_feature_records(root)
    named = [h.strip().upper() for h in (args.handle or []) if h.strip()]
    for handle in named:
        if find_feature(records, handle) is None:
            if as_json:
                print(
                    json.dumps(
                        {"rev": rev, "error": f"unknown feature {handle}"},
                        indent=2,
                        ensure_ascii=False,
                    )
                )
            else:
                print(f"teamwork: feature check: unknown feature {handle}")
            return 2
    problems = check_records(records, named)
    scope = [r for r in records if not named or r["id"] in set(named)]
    opened = len(open_records(scope))
    if as_json:
        print(
            json.dumps(
                {
                    "rev": rev,
                    "ok": not problems,
                    "features": opened,
                    "problems": [
                        {"feature": p.feature, "rule": p.rule, "message": p.message}
                        for p in problems
                    ],
                },
                indent=2,
                ensure_ascii=False,
            )
        )
        return 2 if problems else 0
    if not problems:
        print(f"# feature check: {opened} open feature(s), 0 problem(s) @ {rev}")
        return 0
    print(
        f"teamwork: feature check: {len(problems)} problem(s) in {opened} open feature(s) @ {rev}:"
    )
    for problem in problems:
        print(f"  - {problem.message}")
    print(
        "  one open feature per squad and no two open features owning one path is the "
        "whole rule (throughput rule 6): rebase before you check, and read the @ revision."
    )
    print(
        "  then split the claim, or set the record to dropped, and re-run "
        "`teamwork.py feature check`."
    )
    return 2


def _pulse_feature_teams(root: Path, records: list) -> None:
    """`## feature teams` and the shared-services line (Architecture.md 13.2).

    One line per open feature and one shared-services line for the whole team: the
    review queue, the board and the dependency view are printed once already, and
    a per-team copy of a shared print is what 13.5 forbids.
    """
    if not records:
        return
    opened = open_records(records)
    print(f"## feature teams ({len(opened)})")
    for record in opened:
        fid = record["id"]
        carrying = features_carrying(root, fid)
        squad = [
            instance
            for instance in list_agents(root)
            if pascal(instance_under(root, instance) or "") == pascal(record["owner"] or "")
        ]
        ready = sum(1 for _role, task in carrying if task["status"] == "todo")
        doing = sum(
            1 for _role, task in carrying if task["status"] in ("doing", "selfcheck", "review")
        )
        print(
            f"- {fid} [{record['state']}] {record['owner']}: "
            f"squad={','.join(squad) or '-'}  ready={ready} doing={doing}"
        )
    if not opened:
        print("- none (no open feature)")
    waiting = sum(1 for record in records if (record.get("interface") or "-") == "-")
    print(
        f"# shared services: architect {len(instances_of(root, 'architect'))} lane(s), "
        f"{waiting} feature(s) waiting on an interface freeze"
    )
    print()


def _feature_protection(root: Path, name: str) -> str:
    """The open feature that protects a seat from folding, or "" when none does.

    A seat is protected while it owns a feature in `FEATURE_OPEN_STATES`, and while
    the leader it is attached to under `Team.md` does - the reporting chain the user
    asked for collapses otherwise, minutes after the squad is built (T-0099).
    """
    records = parse_features(feature_record_path(root))
    open_by_owner = {
        pascal(str(record.get("owner") or "")): record
        for record in records
        if record.get("state") in FEATURE_OPEN_STATES
    }
    own = open_by_owner.get(pascal(name))
    if own:
        return f"it owns open feature {own['id']} ({own['state']})"
    leader = pascal(instance_under(root, name))
    led = open_by_owner.get(leader) if leader else None
    if led:
        return f"its leader {leader} owns open feature {led['id']} ({led['state']})"
    return ""


def reporting_children(parent: str) -> list[str]:
    """Direct reports of ``parent``, in reporting order."""
    return [r for r in ROLE_REPORT_ORDER if ROLE_PARENT.get(r) == parent]


def leader_feature(root: Path, leader: str) -> dict | None:
    """The record a leader's line carries: its open feature, else the last it owns.

    A leader owns one open feature (independence rule 3), so the open record is
    the one the team is building; a leader between features still shows the last
    record it owned, with its state, rather than looking unassigned.
    """
    wanted = pascal(leader)
    owned = [
        r
        for r in parse_features(feature_record_path(root))
        if pascal(r.get("owner") or "") == wanted
    ]
    if not owned:
        return None
    open_list = [r for r in owned if r.get("state") in FEATURE_OPEN_STATES]
    return open_list[0] if open_list else owned[-1]


def attached_squad(root: Path, leader: str) -> list[str]:
    """Squad instances whose one private ``Team.md`` names ``leader``, by name."""
    attached = []
    for role in FEATURE_SQUAD_ROLES:
        for name in instances_of(root, role):
            if pascal(instance_under(root, name)) == pascal(leader):
                attached.append(name)
    return sorted(attached)


def unattached_squad(root: Path) -> list[str]:
    """The pool on the CTO's line: squad instances no leader owns.

    Only the CTO's own line pools: an attachable role whose ``ROLE_PARENT`` is
    another manager (a Designer or Technical Writer under the Product Manager) is
    that manager's line, not a pool member, or the same seat would appear on two
    lines. Only instances with no ``under:`` belong here as well - an attached
    instance prints under its leader and nowhere else.
    """
    pool: list[str] = []
    for role in FEATURE_SQUAD_ROLES:
        if ROLE_PARENT.get(role) != "cto":
            continue
        pool.extend(sorted(n for n in instances_of(root, role) if not instance_under(root, n)))
    return pool


def reporting_tree_lines(root: Path) -> list[str]:
    """The live reporting tree: the line, plus the team each leader actually has.

    ``ROLE_PARENT`` is the reporting line and it does not change when a squad is
    attached (13.2); what changes is the team a leader leads, so the tree prints
    the leader's own instances with the feature they own and the squad attached
    to them, the squad the CTO holds as a pool, and the three independent lanes
    with the reason they serve features without joining a team.
    """
    lines: list[str] = []

    def emit(depth: int, text: str) -> None:
        lines.append("  " + "  " * depth + text)

    def staffed(role: str) -> str:
        names = [n for n in instances_of(root, role) if not instance_under(root, n)]
        return (
            f"{ROLE_DISPLAY.get(role, role)}: {', '.join(names)}"
            if names
            else ROLE_DISPLAY.get(role, role)
        )

    def under_ceo(depth: int) -> None:
        for kid in reporting_children("ceo"):
            if kid == "cto":
                emit(depth, staffed("cto"))
                under_cto(depth + 1)
            elif kid in INDEPENDENT_LANES:
                emit(depth, staffed(kid))
            else:
                emit(depth, staffed(kid))
                role_children(kid, depth + 1)
        emit(
            depth,
            "note: the Reviewer, the Security Auditor and the CFO serve every feature "
            "without reporting to a Team Leader - a verdict under the reviewed is not a verdict.",
        )

    def role_children(role: str, depth: int) -> None:
        for kid in reporting_children(role):
            emit(depth, staffed(kid))
            role_children(kid, depth + 1)

    def under_cto(depth: int) -> None:
        leaders = instances_of(root, FEATURE_TEAM_LEADER)
        if not leaders:
            emit(depth, f"{ROLE_DISPLAY[FEATURE_TEAM_LEADER]}: no instance")
        for leader in leaders:
            record = leader_feature(root, leader)
            label = f"feature={record['id']} ({record['state']})" if record else "feature=none"
            emit(depth, f"{ROLE_DISPLAY[FEATURE_TEAM_LEADER]}: {leader}  {label}")
            for member in attached_squad(root, leader):
                emit(depth + 1, f"{member}  (under:{leader})")
        pool = unattached_squad(root)
        emit(depth, "(squad pool - no leader attached)")
        for unit in pool:
            emit(depth, unit)
        for kid in reporting_children("cto"):
            if kid == FEATURE_TEAM_LEADER:
                continue
            if kid in FEATURE_SQUAD_ROLES and instances_of(root, kid):
                continue
            emit(depth, staffed(kid))
            role_children(kid, depth + 1)

    emit(0, ROLE_DISPLAY["ceo"])
    under_ceo(1)
    return lines
