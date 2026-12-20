"""Roster tiers, role/instance scaffolding, retirement, and seat folding.

Extracted from ``teamwork.engine`` with zero module-scope import of ``engine``
or command modules.
"""

from __future__ import annotations

import datetime
import hashlib
import json
import re
import shutil
from pathlib import Path

from . import memorypack
from . import resources as _resources
from .analytics import _ready_for_role, iter_tasks
from .config import (
    DEFAULT_ROSTER_TIER,
    DIR_AGENTS,
    DIR_ARTIFACTS,
    DIR_LOCKS,
    DIR_REPORTS,
    DIR_RUNTIME,
    DIR_SCRATCH,
    DIR_SLOTS,
    F_GLOBAL,
    F_INBOX,
    F_LONG,
    F_MEM_ARCHIVE,
    F_ROLE,
    F_SHORT,
    F_START,
    F_TASKS,
    F_TEAM,
    F_WORKLOG,
    FEATURE_SHARED_ROLES,
    FEATURE_SQUAD_ROLES,
    FEATURE_TEAM_LEADER,
    MAX_ROUNDS,
    ROLE_PARENT,
    ROLES_DIR,
    ROSTER_INSTANCE_COUNT,
    ROSTER_REQUIRED,
    ROSTER_TIERS,
)
from .features import _feature_protection, instance_under, write_instance_team
from .io import atomic_write, die, lock, write_lf
from .layout import (
    agent_dir,
    disputes_path,
    docs_dir,
    global_dir,
    instances_of,
    link_fields,
    list_agents,
    list_roles,
    project_of,
    retired_dir,
    role_dir,
    task_file,
)
from .memory_lease import _collected, memory_claim_remaining, read_memory_claim
from .names import ROLE_DISPLAY, pascal, resolve_role, safe_component
from .records import (
    AGENT_LINKS,
    merge_entries,
    merge_tasks,
    parse_memory,
    parse_tasks,
    write_memory,
    write_tasks,
)

__all__ = [
    "_RosterArgs",
    "_check_under",
    "_foldable_instances",
    "_idle_reasons",
    "_instance_add",
    "_instance_apply",
    "_instance_busy_reasons",
    "_instance_list",
    "_instance_prune",
    "_instance_retire",
    "_move_to_retired",
    "_repoint_lane_records",
    "_retire_destination",
    "charter_reports_line",
    "expand_roster",
    "fold_charter_reports",
    "fold_finished_seats",
    "known_roles",
    "loadable_role",
    "memory_injected_layer",
    "migrate_instance_memory",
    "next_instance_name",
    "refresh_unmodified_scaffolds",
    "resolve_manager",
    "roster_for",
    "scaffold_instance",
    "scaffold_role",
    "start_here",
    "unknown_role_message",
]


def expand_roster(tier: str) -> dict:
    """Instances, roles and the gates a tier leaves uncovered.

    A tier is the supported way to staff a project: listing fifteen roles by hand
    was the default, and each one costs a charter copy, a shared queue, two memory
    files and the startup read. The expansion states what the tier gives up so the
    CEO records the omission instead of discovering it in `tests plan`.
    """
    roles = list(ROSTER_TIERS.get(tier, ROSTER_TIERS[DEFAULT_ROSTER_TIER]))
    instances = []
    for role in roles:
        count = ROSTER_INSTANCE_COUNT.get(role, 1)
        for n in range(1, count + 1):
            instances.append(role if count == 1 else f"{role}-{n}")
    missing = [r for r in ROSTER_REQUIRED if r not in roles]
    folded = {
        "product-manager": "requirements ride with the CEO",
        "project-manager": "plan and board ride with the CEO",
        "release-engineer": "release and CI ride with the CEO",
        "designer": "ui layer unstaffed",
        "technical-writer": "docs layer unstaffed",
        "data-engineer": "data layer unstaffed",
        "security-auditor": "security layer unstaffed",
        "cto": "tech layer unstaffed",
        "coo": "process layer unstaffed",
        "cfo": "cost layer unstaffed",
    }
    return {
        "tier": tier,
        "roles": roles,
        "instances": instances,
        "missing_required": missing,
        "unstaffed": [r for r in folded if r not in roles],
    }


def roster_for(names: list) -> dict:
    """Describe an explicit roster the same way a tier is described."""
    roles = []
    for name in names:
        role = resolve_role(name)
        if role not in roles:
            roles.append(role)
    missing = [r for r in ROSTER_REQUIRED if r not in roles]
    return {"tier": "explicit", "roles": roles, "instances": names, "missing_required": missing}


LEGACY_CHARTER_SHA256: dict[str, tuple[str, ...]] = {
    "architect": (
        "5bf5cae92f105ef92fd9a002f29b80907ca1609565e39df0d5ec90cddc1d722c",
        "abdc7d91bdcf323f0eef875f81d6367f5c1a463b193c9f45924c9eb076844bc7",
    ),
    "ceo": (
        "a6b273307ba84a116f2f5a22913a84c732f7e773be555fd60c016b96eee71930",
        "039980c685b28b5dc4852370389bfd0008a60350f9bb48d907bd8cfe17ce48b8",
    ),
    "cfo": (
        "b2e78f45f6b2bdc489c368ece349dca46ff5007550e19a32a00af47f6c523fb0",
        "624e1f035d629c395634b8f5a03a5532dc1173f5a2e862aaf7bce4ad02066483",
    ),
    "coo": (
        "fe742f2167ebd65294038a36725aace750e886c0926c5ae2643606d070b0c4ab",
        "2b799f8094b8bff9d7ccd538683b2e01617abe7e6d632337c84f1affa03545e1",
    ),
    "cto": (
        "bf7ce247f48d2b96e8809af5bbb9703081e6753d0e6e114678fada68580ddc75",
        "a6da8d634f32adf9e6cf2bd300b8523f3dbaecbf90718abfaaf1b0f8d7fd03ee",
    ),
    "data-engineer": ("fa623f5a8edac86553f51637ff5d94e105243e0502a7f03a4b895e0853a7779b",),
    "designer": (
        "9962d6ab74267f4b732d930914a35b9673531e207fac52669275a5a46a5abf0c",
        "dee3d93de347f803cdd78afb35e997db0cd87167c138cf6435eb36e65936f1d3",
    ),
    "developer": (
        "d9b5051ed2079e2a4254c936f113b9c4b1b2cb9740f294eb26fb1d046c7aa858",
        "2e85b2bc4cda0ae1a7b31d1d0ffb9afc01b1ac239fceced8bd902267a7409fc1",
    ),
    "product-manager": (
        "aeeadb4f3e5a35cdd7cb0064dad22cc3d8e79820b54d4d94c9fbfa9c5e855af2",
        "5e4d73667baa974e49e8d75d5b6b1aa3c93c9287e0d773692e4a1132881a9a39",
    ),
    "project-manager": (
        "c60d8914689a71cdd2a01bd69d7852bb20c624e91a22e3a6c607e45e9e4fc13f",
        "dc7e848875ada1371eb88449e0f4601b8847763f71f6d43d7ea241be54e028ae",
    ),
    "release-engineer": (
        "33ed41ef3b056c18ebf2a130b8ab2271a95ad43d0e4e3d9a8b73347e232fe9d7",
        "99bbb205ed08e1571b39dc91d1a5c974d481ec4408ffb58018db8493ad423222",
    ),
    "reviewer": (
        "bc4dcdbed61001ab46e1b355e746a9b3098690cab837012fe5397737adc0a7d2",
        "ec289176b0ef1bbaf492b3ef6c443eb786c2c6dc06af6ed4390debeef6c6f75e",
    ),
    "security-auditor": (
        "9fd2219ff32d221ed22b73d3a5241c7066cfc1493ed21d728053bf319b831fb3",
        "d651aa7d1bcbb1783ab8e5171aeeabd66959be27ad578c1157e98b4374e11152",
    ),
    "team-leader": (
        "c5c082af76183658728e2d3b5d2ca6315c73a854a6cddc3374622c4c9968119f",
        "8d76147d89508788996722d3d7ac9f316c2178066c691f64f8ed4f695e0a9218",
    ),
    "technical-writer": ("8b203fa74a1e341fd994c7346fc849722acc0f7935cfaedb1586354484975393",),
    "tester": (
        "7873c7015f4243699f1cb556c893a0b0dfe123361ae17c0042ee33972e4295d3",
        "1408c1c88d44b6edc43154680bc9f355b7836d0e7afbd2e8eb92a9ba9ccc551b",
    ),
}


def _refresh_role_charter(
    root: Path, role: str, staffed: set | None = None, force: bool = False
) -> Path | None:
    role = resolve_role(role)
    rd = role_dir(root, role)
    role_file = ROLES_DIR / f"{role}.md"
    shared_charter = rd / F_ROLE
    if role_file.exists():
        body = role_file.read_text(encoding="utf-8").replace("{references}", "references")
        folded = charter_reports_line(role, staffed)
        if folded:
            body = fold_charter_reports(body, folded)
        stamped = _stamp_charter(body)
        if force or not shared_charter.exists():
            write_lf(shared_charter, stamped)
            return shared_charter
        existing = shared_charter.read_text(encoding="utf-8")
        if _charter_is_unmodified(existing, role=role, staffed=staffed) and existing != stamped:
            write_lf(shared_charter, stamped)
            return shared_charter
    elif not shared_charter.exists():
        write_lf(
            shared_charter,
            f"# Role: {role}\n\n"
            f"No bundled charter found for '{role}'. Derive your duties from the\n"
            f"task packet, report blockers to the CEO, and keep to your lane.\n",
        )
        return shared_charter
    return None


def scaffold_role(root: Path, role: str, staffed: set | None = None, force: bool = False) -> Path:
    """Role scope: one shared memory set, queue and charter for every instance.

    Idempotent and non-destructive: existing files are never rewritten unless
    ``force`` names the charter. Called by `init` and by `instance add`, so a role
    that gains a fifth instance does not gain a second memory file.
    """
    role = resolve_role(role)
    rd = role_dir(root, role)
    rd.mkdir(parents=True, exist_ok=True)
    for filename in (F_SHORT, F_LONG, F_MEM_ARCHIVE):
        p = rd / filename
        if not p.exists():
            write_memory(p, [], filename, role)
    tp = rd / F_TASKS
    if not tp.exists():
        write_tasks(tp, [], role)
    _refresh_role_charter(root, role, staffed=staffed, force=force)
    return rd


def _stamp_charter(body: str) -> str:
    clean = body.rstrip("\n") + "\n"
    digest = hashlib.sha256(clean.encode("utf-8")).hexdigest()
    return f"{clean}\n<!-- charter-sha256: {digest} -->\n"


def _charter_is_unmodified(text: str, role: str = "", staffed: set | None = None) -> bool:
    match = re.search(r"\n?<!-- charter-sha256: ([0-9a-f]{64}) -->\s*$", text)
    if match:
        body = text[: match.start()].rstrip("\n") + "\n"
        return hashlib.sha256(body.encode("utf-8")).hexdigest() == match.group(1)
    if not role:
        return False
    norm_role = resolve_role(role)
    clean = text.replace("\r\n", "\n").rstrip("\n") + "\n"
    digest = hashlib.sha256(clean.encode("utf-8")).hexdigest()
    if digest in LEGACY_CHARTER_SHA256.get(norm_role, ()):
        return True
    role_file = ROLES_DIR / f"{norm_role}.md"
    if role_file.exists():
        base = (
            role_file.read_text(encoding="utf-8")
            .replace("\r\n", "\n")
            .replace("{references}", "references")
        )
        if clean == base.rstrip("\n") + "\n":
            return True
        folded = charter_reports_line(norm_role, staffed)
        if folded and clean == fold_charter_reports(base, folded).rstrip("\n") + "\n":
            return True
    return False


def _stamp_starthere(body: str) -> str:
    clean = body.rstrip("\n") + "\n"
    digest = hashlib.sha256(clean.encode("utf-8")).hexdigest()
    return f"{clean}\n<!-- starthere-sha256: {digest} -->\n"


def _starthere_is_unmodified(
    text: str,
    name: str = "",
    role: str = "",
    root: Path | None = None,
    docs: Path | None = None,
    staffed: set | None = None,
) -> bool:
    match = re.search(r"\n?<!-- starthere-sha256: ([0-9a-f]{64}) -->\s*$", text)
    if match:
        body = text[: match.start()].rstrip("\n") + "\n"
        return hashlib.sha256(body.encode("utf-8")).hexdigest() == match.group(1)
    if not (name and role and root is not None and docs is not None):
        return False
    clean = text.replace("\r\n", "\n").rstrip("\n") + "\n"
    actual = hashlib.sha256(clean.encode("utf-8")).hexdigest()
    for candidate_staffed in (staffed, None):
        legacy = _legacy_start_here(name, role, root, docs, staffed=candidate_staffed)
        if (
            actual
            == hashlib.sha256(
                (legacy.replace("\r\n", "\n").rstrip("\n") + "\n").encode("utf-8")
            ).hexdigest()
        ):
            return True
        current = _start_here_body(name, role, root, docs, staffed=candidate_staffed)
        if (
            actual
            == hashlib.sha256(
                (current.replace("\r\n", "\n").rstrip("\n") + "\n").encode("utf-8")
            ).hexdigest()
        ):
            return True
    return False


def _refresh_instance_starthere(
    root: Path, name: str, role: str, staffed: set | None = None, force: bool = False
) -> Path | None:
    d = agent_dir(root, name)
    brief = d / F_START
    docs = docs_dir(root)
    fresh = start_here(name, role, root, docs, staffed=staffed)
    if force or not brief.exists():
        write_lf(brief, fresh)
        return brief
    existing = brief.read_text(encoding="utf-8")
    if (
        _starthere_is_unmodified(existing, name, role, root, docs, staffed=staffed)
        and existing != fresh
    ):
        write_lf(brief, fresh)
        return brief
    return None


def refresh_unmodified_scaffolds(root: Path, instance: str = "") -> list[str]:
    """Upgrade unmodified Role.md and StartHere.md scaffolds without touching edited files."""
    roles = list_roles(root)
    staffed = set(roles)
    if instance:
        wanted = pascal(instance)
        agents = [a for a in list_agents(root) if pascal(a) == wanted]
        target_roles = (
            {resolve_role(instance)} if agents or resolve_role(instance) in roles else set()
        )
    else:
        agents = list_agents(root)
        target_roles = set(roles)
    updated: list[str] = []
    for role in sorted(target_roles):
        changed = _refresh_role_charter(root, role, staffed=staffed, force=False)
        if changed is not None:
            updated.append(changed.relative_to(root).as_posix())
    for agent in sorted(agents):
        changed = _refresh_instance_starthere(
            root, agent, resolve_role(agent), staffed=staffed, force=False
        )
        if changed is not None:
            updated.append(changed.relative_to(root).as_posix())
    return updated


def scaffold_instance(
    root: Path, name: str, role: str, staffed: set | None = None, force: bool = False
) -> Path:
    """Instance scope: private brief, worklog, inbox, artifacts, scratch, reports."""
    d = agent_dir(root, name)
    for sub in (DIR_ARTIFACTS, DIR_SCRATCH, DIR_REPORTS):
        (d / sub).mkdir(parents=True, exist_ok=True)
    _refresh_instance_starthere(root, name, role, staffed=staffed, force=force)
    for extra in (F_WORKLOG, F_INBOX):
        p = d / extra
        if p.exists():
            continue
        write_lf(
            p,
            f"# {extra[:-3]} - {name} ({role})\n\n"
            f"> Private to this instance. The {role} memory and task queue\n"
            f"> are shared with every other {role} instance, and only one instance\n"
            f"> of the role revises that memory at a time (`memory claim {role}`).\n\n"
            + AGENT_LINKS.format(**link_fields(d / extra, name))
            + "\n",
        )
    migrate_instance_memory(root, name, role)
    return d


def next_instance_name(root: Path, role: str) -> str:
    """The next free instance name for a role: `role-N`, or `role` when it is alone.

    A bare role name is the role's first instance, so a role that already has one
    gains `-2` rather than reusing a name or renaming a lane that records already
    name (`claimed_by`, branches, ledger entries).
    """
    role_p = pascal(role)
    taken = {pascal(i) for i in instances_of(root, role)}
    if not taken:
        return role_p
    n = 2 if role_p in taken else 1
    while f"{role_p}-{n}" in taken:
        n += 1
    return f"{role_p}-{n}"


def _check_under(root: Path, role: str, under: str) -> None:
    """Refuse an `--under` attachment that would give a specialist two managers.

    Frozen by `Architecture.md` 13.2 and `D-20261029-Architect-2`: the shared
    services and the independent lanes are never attached, the Security Auditor
    permanently (it audits the lane above and the team it would join), a team
    leader's only manager is the CTO, and everything else is a squad specialist.
    """
    role = resolve_role(role)
    if role == FEATURE_TEAM_LEADER:
        die(
            f"a {FEATURE_TEAM_LEADER}'s only manager is the CTO: `instance add "
            f"{FEATURE_TEAM_LEADER}` with no --under puts a new leader on the CTO's "
            "line where it belongs",
            2,
        )
    if role == "security-auditor":
        die(
            "the Security Auditor audits the lane above and the team it would be "
            "attached to: attaching it is review under the reviewed, so it is never "
            "attached and serves every feature without reporting to a team leader "
            "(D-20261021-SecurityAuditor's independence)",
            2,
        )
    if role in FEATURE_SHARED_ROLES:
        die(
            f"the {pascal(role)} holds a standard that spans teams: it is a shared "
            "service or an independent lane, never a squad member, and an `under:` "
            "edge would be a second manager (D-20261029-Architect-2)",
            2,
        )
    if role not in FEATURE_SQUAD_ROLES:
        die(
            f"{pascal(role)} is not a squad specialist: --under attaches a "
            + ", ".join(pascal(r) for r in FEATURE_SQUAD_ROLES)
            + " to the team leader it works for",
            2,
        )
    target = (under or "").strip()
    if resolve_role(target) != FEATURE_TEAM_LEADER:
        die(
            f"--under must name a {FEATURE_TEAM_LEADER} instance: '{target}' is a "
            f"{resolve_role(target)}",
            2,
        )
    known = {pascal(i) for i in instances_of(root, FEATURE_TEAM_LEADER)}
    if pascal(target) not in known:
        die(
            f"--under must name an existing {FEATURE_TEAM_LEADER} instance: '{target}' "
            "has no instance in this team"
            + (f" (leaders here: {', '.join(sorted(known))})" if known else ""),
            2,
        )


def _instance_add(root: Path, args) -> int:
    import json

    from . import engine as _engine

    role = resolve_role(args.role)
    count = max(int(args.count or 1), 1)
    names = list_roles(root)
    if role not in names and names and not args.new_role:
        die(
            f"the {role} role has no seat in this team. Staffed roles: {', '.join(names)}.\n"
            f"  Add it anyway with `--new-role` (it gets the shared memory set and a "
            f"charter copy like any other role), or fix the spelling."
        )
    by = (args.by or "ceo").strip()
    under = (getattr(args, "under", "") or "").strip()
    if under:
        _check_under(root, role, under)
    staffed = set(names) | {role}
    if args.name and count > 1:
        die("--name names ONE instance; drop --count or add them one at a time", 2)
    created = []
    for _ in range(count):
        if args.name:
            if resolve_role(args.name) != role:
                die(
                    f"'{args.name}' resolves to the {resolve_role(args.name)} role, "
                    f"not {role}. An instance name must belong to the role it serves.",
                    2,
                )
            name = safe_component(pascal(args.name))
            if name != pascal(args.name):
                die(
                    f"'{args.name}' is not a legal instance name: it would become the "
                    f"directory '{name}' and leave {DIR_AGENTS}/. Use letters, digits, "
                    "'-', '_' and '.' - Developer-1, ProductManager.",
                    2,
                )
            if agent_dir(root, name).is_dir():
                die(f"instance '{name}' already exists", 2)
        else:
            name = next_instance_name(root, role)
        scaffold_role(root, role, staffed=staffed)
        scaffold_instance(root, name, role, staffed=staffed)
        if under:
            write_instance_team(root, name, under)
        created.append(name)
        _engine.ledger_append(
            root,
            "instance.add",
            by,
            name,
            f"{role} instance {name}; shared memory Roles/{pascal(role)}"
            + (f"; under {pascal(under)} ({FEATURE_TEAM_LEADER})" if under else ""),
            "",
            role,
        )
    if args.json:
        payload = {"role": role, "created": created}
        if under:
            payload["under"] = pascal(under)
        print(json.dumps(payload, indent=2))
        return 0
    inst = instances_of(root, role)
    print(f"teamwork: added {len(created)} {role} instance(s): {', '.join(created)}")
    if under:
        print(
            f"#   attached under {pascal(under)} ({FEATURE_TEAM_LEADER}): "
            f"Agents/{safe_component(pascal(created[0]))}/{F_TEAM}"
        )
    print(f"#   shared memory (ONE reviser at a time): {role_dir(root, role)}")
    print(f"#   {role} instances now: {', '.join(inst)}")
    print(
        f"#   start one with: teamwork.py load {created[0]} && teamwork.py task next {created[0]}"
    )
    print(f"#   the role's memory pen: teamwork.py memory claim {role} --by {created[0]}")
    if len(inst) > 1:
        print(
            f"#   WARNING {len(inst)} {role} instances share one queue and one memory. "
            "Two of them editing the memory at once is impossible (`memory claim` "
            "leases it), but each lane still needs its own branch: "
            f"`branch start --agent {created[0]} --task <T-id>`."
        )
    return 0


def _instance_list(root: Path, as_json: bool) -> int:
    import json

    rows = []
    for role in list_roles(root):
        claim = read_memory_claim(root, role)
        inst = instances_of(root, role)
        rows.append(
            {
                "role": role,
                "instances": inst,
                "under": {
                    name: pascal(instance_under(root, name))
                    for name in inst
                    if instance_under(root, name)
                },
                "manager": {
                    name: (
                        f"under:{pascal(instance_under(root, name))}"
                        if instance_under(root, name)
                        else f"reports:{pascal(ROLE_PARENT.get(role) or 'user')}"
                    )
                    for name in inst
                },
                "memory_writer": pascal(claim["instance"]) if claim else "",
                "minutes_left": memory_claim_remaining(claim) if claim else 0,
                "tasks": len(parse_tasks(task_file(root, role))),
            }
        )
    if as_json:
        print(json.dumps({"roles": rows}, indent=2))
        return 0
    if not rows:
        print("teamwork: no role in this workspace yet")
        return 0
    for row in rows:
        holder = (
            f"memory-writer: {row['memory_writer']} ({row['minutes_left']}m)"
            if row["memory_writer"]
            else "memory free"
        )
        shown = [f"{name} ({row['manager'][name]})" for name in row["instances"]]
        print(
            f"{row['role']:20s} instances={len(row['instances']):2d} "
            f"[{', '.join(shown) or '-'}]  tasks={row['tasks']:3d}  {holder}"
        )
    return 0


def _retire_destination(root: Path, name: str) -> Path:
    """A path under ``Runtime/Retired`` that does not exist yet.

    Retirement is move-only: the lane's Artifacts/, Reports/ and WorkLog.md are
    evidence a ledger record or Archive entry may still cite, so a second
    retirement of the same name gets a timestamped sibling instead of replacing
    the first directory.
    """
    base = retired_dir(root) / safe_component(pascal(name))
    if not base.exists():
        return base
    stamp = datetime.datetime.now().strftime("%Y%m%d%H%M%S")
    candidate = base.with_name(f"{base.name}-{stamp}")
    suffix = 1
    while candidate.exists():
        candidate = base.with_name(f"{base.name}-{stamp}-{suffix}")
        suffix += 1
    return candidate


def _instance_retire(root: Path, args) -> int:
    """Retire an idle lane by MOVING its directory, never by deleting it.

    The instance directory holds Artifacts/, Reports/ and WorkLog.md, which the
    ledger and docs/Team/Archive.md may cite as evidence. A failed move is a hard
    error; there is deliberately no fallback to `rmtree`.
    """
    from . import engine as _engine

    name, role = _engine.validate_actor(root, args.name, "instance")
    d = agent_dir(root, name)
    if not d.is_dir():
        hint = (
            " The bare role name is only an instance when `Agents/<Role>/` exists - "
            f"this team's {role} lanes are: {', '.join(instances_of(root, role)) or 'none'}."
        )
        die(f"no instance directory for '{name}'.{hint}")
    by = (args.by or "ceo").strip()
    blockers = _instance_busy_reasons(root, role, name)
    if blockers and not args.reason:
        die("--reason is required to retire an instance", 2)
    if blockers and not args.force:
        die(
            f"{name} is not idle: {'; '.join(blockers)}.\n"
            f"  Reclaim or finish that work, then retire it, or pass "
            f'`--force "<why>"` so the record says what was abandoned.',
            2,
        )
    shown = _move_to_retired(root, name, d, role, by, args.reason or "no reason given", blockers)
    print(f"teamwork: retired {name} -> {shown}; the {role} memory and queue stay in place")
    if not instances_of(root, role):
        print(
            f"#   WARNING no {role} instance left: that lane owns work nobody can take. "
            f"Add one with `instance add {role}`."
        )
    return 0


def _move_to_retired(
    root: Path,
    name: str,
    source: Path,
    role: str,
    by: str,
    reason: str,
    blockers: list,
    record: bool = True,
) -> str:
    """Move one instance directory to ``Runtime/Retired`` and record why.

    Retirement is move-only: Artifacts/, Reports/ and WorkLog.md are evidence the
    ledger or docs/Team/Archive.md may cite, so nothing is deleted and a failed
    move is a hard error with no fallback.
    """
    from . import engine as _engine

    destination = _retire_destination(root, name)
    destination.parent.mkdir(parents=True, exist_ok=True)
    try:
        shutil.move(str(source), str(destination))
    except OSError as exc:
        die(
            f"could not move {name} to {destination}: {exc}. The command did not fall "
            "back to deleting it; inspect both paths, fix the cause and retry.",
            1,
        )
    try:
        shown = destination.relative_to(project_of(root)).as_posix()
    except ValueError:
        shown = str(destination)
    _repoint_lane_records(root, source, destination)
    if not record:
        return shown
    _engine.ledger_append(
        root,
        "instance.retire",
        by,
        name,
        reason
        + (f" | forced past: {'; '.join(blockers)}" if blockers else "")
        + f" | moved to {shown}; {role} memory kept at Roles/{pascal(role)}",
        "",
        role,
    )
    return shown


def _repoint_lane_records(root: Path, source: Path, destination: Path) -> int:
    """Rewrite the lane records whose packet/log moved with the instance.

    A lane record under ``Runtime/Lanes/`` names the packet and the log under
    ``Agents/<Instance>/Runs/``. Retirement moves that directory, so without this
    the record points at a path that no longer exists and ``lane logs`` fails for
    a lane that is still the evidence for a verdict. Only the two path fields
    change; the record is otherwise untouched.
    """
    from . import lanes as lane_runtime

    moved = 0
    base = lane_runtime.lanes_dir(root)
    if not base.is_dir():
        return 0
    old_norm = str(source).replace("\\", "/").rstrip("/")
    new_norm = str(destination).replace("\\", "/").rstrip("/")
    for path in sorted(base.glob("L-*.json")):
        try:
            record = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        changed = False
        for field in ("packet", "log"):
            value = str(record.get(field) or "")
            val_norm = value.replace("\\", "/")
            if val_norm.startswith(old_norm + "/"):
                sep = "\\" if "\\" in value and "/" not in value else "/"
                suffix = val_norm[len(old_norm) :]
                record[field] = (
                    (new_norm + suffix).replace("/", sep) if sep == "\\" else new_norm + suffix
                )
                changed = True
        if changed:
            atomic_write(path, json.dumps(record, indent=2, sort_keys=True) + "\n")
            moved += 1
    return moved


def _idle_reasons(
    root: Path,
    role: str,
    name: str,
    *,
    _live_runs: list | None = None,
    _all_tasks: list | None = None,
) -> list:
    """Why this instance is NOT idle; an empty list means it holds nothing.

    A lane is idle only when it has no claimed task, no memory pen, no provider
    slot, no live lane record and no review claim. Anything else is work in
    flight, and work in flight is never folded.
    """
    return _instance_busy_reasons(root, role, name, _live_runs=_live_runs, _all_tasks=_all_tasks)


def _foldable_instances(root: Path, keep_required: bool, mutate: bool = True) -> tuple:
    """``(fold, keep)`` for every instance: ``fold`` is idle with nothing to take.

    The CEO is never folded - it is the only voice to the user. ``keep_required``
    keeps one instance of each gate-critical role so an automatic fold can never
    strand the gate; an operator running `instance prune` without it drains every
    idle lane. ``mutate=False`` is the report path: it reads the same board and
    releases no claim, so a report-only wake changes nothing (T-0089).
    """
    from . import engine as _engine
    from . import lanes as lane_runtime

    lane_runtime.settle(root)
    if mutate:
        lane_runtime.reconcile_stalled(root)
        lane_runtime.release_dead_review_claims(root)
    _engine.reap_slots(root)
    live_runs = lane_runtime.live_runs(root)
    all_tasks = list(iter_tasks(root))
    ready_by_role = {role: _ready_for_role(root, role) for role in list_roles(root)}
    open_reviews = _engine.open_review_items(root)
    fold, keep = [], []
    for role in list_roles(root):
        for name in instances_of(root, role):
            reasons = _idle_reasons(root, role, name, _live_runs=live_runs, _all_tasks=all_tasks)
            if reasons:
                keep.append((name, role, "; ".join(reasons)))
                continue
            if role == "ceo":
                keep.append((name, role, "the CEO is the only voice to the user"))
                continue
            if ready_by_role.get(role):
                keep.append((name, role, f"{len(ready_by_role[role])} ready task(s) for {role}"))
                continue
            if role == "reviewer" and open_reviews:
                keep.append((name, role, f"{len(open_reviews)} unclaimed review(s)"))
                continue
            protected = _feature_protection(root, name)
            if protected:
                keep.append((name, role, protected))
                continue
            if keep_required and role in ROSTER_REQUIRED and not any(k[1] == role for k in keep):
                keep.append((name, role, f"one {role} stays for the gate"))
                continue
            fold.append((name, role))
    leaders = {pascal(instance_under(root, name)) for name, _role in fold}
    fold.sort(key=lambda seat: 0 if pascal(seat[0]) in leaders else 1)
    return fold, keep


def fold_finished_seats(root: Path, by: str = "reconcile") -> list:
    """Fold every finished seat at a reconcile: the roster follows the work.

    Reuses `instance prune`'s move-only path - the directory moves under
    Runtime/Retired, the role's memory and queue stay - and appends ONE ledger
    event naming every seat this batch folded. A second reconcile with nothing
    foldable moves nothing and appends nothing; the CEO is never folded.
    """
    from . import engine as _engine

    fold, _keep = _foldable_instances(root, keep_required=False)
    folded: list = []
    for name, role in fold:
        source = agent_dir(root, name)
        if not source.is_dir():
            continue
        shown = _move_to_retired(
            root,
            name,
            source,
            role,
            by,
            "finished: its lane ended and it holds no task, pen, slot, lane or review claim",
            [],
            record=False,
        )
        folded.append(f"{name} ({role}) -> {shown}")
    if folded:
        _engine.ledger_append(
            root,
            "instance.retire",
            by,
            f"{len(folded)} finished seat(s)",
            "; ".join(folded),
            "",
            "",
        )
        names = ", ".join(folded)
        print(f"# reconcile: folded {len(folded)} finished seat(s): {names}")
    return folded


class _RosterArgs:
    """The attributes `_instance_add` and `_instance_retire` read, for `roster apply`.

    Both verbs take an argparse namespace; reusing them from a plan needs the same
    shape and nothing else, so one small holder beats duplicating either body.
    """

    def __init__(self, **kwargs) -> None:
        self.reason = ""
        self.force = False
        self.__dict__.update(kwargs)


def _instance_apply(root: Path, args) -> int:
    """Make the live roster match a tier: add what it needs, fold what it drops.

    A tier is read only by `init`, so an existing tree keeps the roster it was born
    with: changing `ROSTER_TIERS` changed the recipe and nothing about the running
    team, and a role the recipe drops kept its queue and its test layer forever. This
    is the missing half of the recipe - the same expansion `init` uses, applied to a
    tree that already exists.

    Retirement is move-only (`Runtime/Retired/<Instance>/`), a role is only added
    when it has no instance, and a fold is refused while the seat holds work. The
    CEO is never folded: it is the user interface, not a lane.
    """
    from . import engine as _engine

    tier = args.tier
    plan = expand_roster(tier)
    wanted = {resolve_role(name) for name in plan["instances"]}
    dry = bool(getattr(args, "dry_run", False))
    by = (getattr(args, "by", "") or "ceo").strip()
    live = set(list_roles(root))
    print(f"# Roster apply ({root})")
    print(f"# tier: {tier} -> {', '.join(sorted(wanted))}")
    added = retired = refused = 0
    for role in sorted(wanted):
        if role in live:
            continue
        print(f"+ add  {role}")
        added += 1
        if not dry:
            _instance_add(
                root,
                _RosterArgs(
                    role=role, count=1, name="", new_role=True, under="", by=by, json=False
                ),
            )
    for role in sorted(live - wanted):
        if role == "ceo":
            print(f"- keep {role}: the user interface, never folded")
            continue
        holders = instances_of(root, role)
        busy = [n for n in holders if _instance_busy_reasons(root, role, n)]
        if busy:
            print(f"- keep {role}: {', '.join(busy)} holds work")
            refused += 1
            continue
        print(f"- fold {role}: {', '.join(holders) or 'no instance'}")
        retired += 1
        if dry:
            continue
        for name in holders:
            _instance_retire(
                root,
                _RosterArgs(
                    role=role, count=1, name=name, new_role=False, under="", by=by, json=False
                ),
            )
    print(f"# {added} added, {retired} folded, {refused} kept while holding work")
    if not dry:
        _engine.ledger_append(
            root,
            "instance.apply",
            by,
            f"roster:{tier}",
            f"roster apply --tier {tier}: {added} added, {retired} folded, {refused} kept busy",
            "",
            "",
        )
    return 0


def _instance_prune(root: Path, args) -> int:
    fold, keep = _foldable_instances(root, bool(getattr(args, "keep_required", False)))
    dry = bool(getattr(args, "dry_run", False))
    print(f"# Prune ({root})")
    print(f"# idle and foldable: {len(fold)}  kept: {len(keep)}")
    for name, role in fold:
        print(f"- fold {name:16s} ({role})")
    for name, role, why in keep:
        print(f"- keep {name:16s} ({role}): {why}")
    if not fold:
        print("# nothing to fold: no idle instance holds zero work")
        return 0
    if dry:
        print("# dry run: nothing was moved")
        return 0
    by = (args.by or "ceo").strip()
    reason = (args.reason or "idle: no task, pen, slot, lane or review claim").strip()
    folded = []
    for name, role in fold:
        source = agent_dir(root, name)
        if not source.is_dir():
            continue
        shown = _move_to_retired(root, name, source, role, by, reason, [])
        folded.append(f"{name} -> {shown}")
    print(f"# folded {len(folded)} instance(s): {', '.join(folded) if folded else 'none'}")
    print("# resources released: no task claim, no memory pen, no provider slot, no live lane")
    print("# add one back on demand with `instance add <role>`; role memory and queue stay")
    return 0


def _instance_busy_reasons(
    root: Path,
    role: str,
    name: str,
    *,
    _live_runs: list | None = None,
    _all_tasks: list | None = None,
) -> list:
    from . import engine as _engine
    from . import lanes as lane_runtime

    reasons = []
    mine = pascal(name)
    norm_role = resolve_role(role)
    tasks_source = _all_tasks if _all_tasks is not None else list(iter_tasks(root))
    for owner_role, t in tasks_source:
        if (
            resolve_role(owner_role) == norm_role
            and pascal(t.get("claimed_by") or "") == mine
            and t.get("status") in ("doing", "selfcheck", "review")
        ):
            reasons.append(f"{t['id']} is {t.get('status')} by {t.get('claimed_by')}")
        if _engine.review_is_held(t) and pascal(t.get("review_claim") or "") == mine:
            reasons.append(f"it holds the review claim on {t['id']}")
    claim = read_memory_claim(root, role)
    if claim and pascal(claim["instance"]) == mine:
        reasons.append(f"it holds the {role} memory pen ({memory_claim_remaining(claim)} min left)")
    slots = root / DIR_RUNTIME / DIR_SLOTS
    if slots.is_dir():
        for slot in slots.glob(f"*/{safe_component(mine)}.slot"):
            reasons.append(f"a provider slot is leased ({slot.parent.name})")
    runs = _live_runs if _live_runs is not None else lane_runtime.live_runs(root)
    for run in runs:
        if pascal(str(run.get("agent") or "")) == mine:
            reasons.append(f"live lane {run.get('id')} ({run.get('state')})")
    return reasons


def resolve_manager(role: str, staffed: set[str] | None = None) -> tuple:
    """Resolve who a role reports to on THIS roster.

    ``ROLE_PARENT`` is the designed tree; a slim roster does not staff every
    lane in it, so the brief and the charter must name the manager that is
    actually there. Returns ``(reachable_parent, vacancy)`` where ``vacancy``
    lists the unstaffed ancestors that were skipped. An unbundled role gets
    ``(None, [])`` so no caller can mistake it for the CEO.
    """
    if role not in ROLE_PARENT:
        return None, []
    parent = ROLE_PARENT[role]
    if parent is None or staffed is None:
        return parent, []
    reachable = parent
    vacancy: list = []
    while reachable != "ceo" and reachable not in staffed:
        vacancy.append(reachable)
        reachable = ROLE_PARENT.get(reachable) or "ceo"
    return reachable, vacancy


def fold_charter_reports(body: str, folded: str) -> str:
    """Replace the manager paragraph under ``## Reports to`` with ``folded``."""
    lines = body.splitlines()
    try:
        start = next(i for i, ln in enumerate(lines) if ln.strip() == "## Reports to")
    except StopIteration:
        return body
    end = next(
        (i for i in range(start + 1, len(lines)) if lines[i].startswith("## ")),
        len(lines),
    )
    keeps = [ln for ln in lines[start + 1 : end] if ln.startswith("Manages:")]
    mid = ["", *folded.splitlines()]
    if keeps:
        mid += ["", *keeps]
    return "\n".join(lines[: start + 1] + mid + [""] + lines[end:]) + (
        "" if body.endswith("\n") else "\n"
    )


def charter_reports_line(role: str, staffed: set[str] | None) -> str | None:
    """The one-line manager statement to substitute into a charter, or None.

    The bundled charters are a designed tree too; on a roster that does not
    staff the parent they would tell a lane to escalate to a seat nobody holds.
    Returns None when the charter's own text is already true.
    """
    if role not in ROLE_PARENT:
        return None
    reachable, vacancy = resolve_manager(role, staffed)
    if not vacancy:
        return None
    vac = ", ".join(ROLE_DISPLAY.get(r, r) for r in vacancy)
    name = ROLE_DISPLAY.get(reachable, reachable)
    return (
        f"**{name}** - your line runs through the {vac}, which this team does not\n"
        f"staff, so it folds to the {name} until a {vac} instance exists. Escalate\n"
        f"up that line; the user talks only to the CEO."
    )


def migrate_instance_memory(root: Path, name: str, role: str) -> int:
    """Fold legacy per-instance memory/tasks into the shared role directory."""
    moved = 0
    inst = agent_dir(root, name)
    rd = role_dir(root, role)
    norm_role = resolve_role(role)
    has_legacy = any(
        (inst / fn).exists() for fn in (F_ROLE, F_SHORT, F_LONG, F_MEM_ARCHIVE, F_TASKS)
    )
    if not has_legacy:
        return 0
    lock_path = root / DIR_RUNTIME / DIR_LOCKS / f"role-{safe_component(norm_role)}.lock"
    with lock(lock_path):
        legacy_charter = inst / F_ROLE
        if legacy_charter.exists():
            if not (rd / F_ROLE).exists():
                shutil.move(str(legacy_charter), str(rd / F_ROLE))
            else:
                legacy_charter.unlink()
        for filename in (F_SHORT, F_LONG, F_MEM_ARCHIVE):
            src = inst / filename
            if not src.exists():
                continue
            entries = parse_memory(src)
            dst = rd / filename
            if entries:
                merged, _, _ = merge_entries(parse_memory(dst), entries)
                write_memory(dst, merged, filename, role)
                moved += len(entries)
            src.unlink()
        src_tasks = inst / F_TASKS
        if src_tasks.exists():
            tasks = parse_tasks(src_tasks)
            if tasks:
                dst = rd / F_TASKS
                merged, added = merge_tasks(parse_tasks(dst), tasks)
                write_tasks(dst, merged, role)
                moved += added
            src_tasks.unlink()
    return moved


def _legacy_start_here(
    name: str, role: str, root: Path, docs: Path, staffed: set | None = None
) -> str:
    global_mem = global_dir(root) / F_GLOBAL
    agents_md = project_of(root) / "AGENTS.md"
    script = _resources.self_invocation()
    disputes = disputes_path(root)
    charter = role_dir(root, role) / F_ROLE
    parent = ROLE_PARENT.get(role)
    if role == "ceo":
        line = (
            f"You are the **{role}** of an autonomous team. You are the only lane that "
            f"reaches the user. Talk to your direct reports, and to any peer when a "
            f"fact or interface needs them."
        )
        report_line = "Report to the user"
    elif parent is None:
        line = (
            f"You are the **{role}** of an autonomous team. You have no line in the "
            f"reporting tree (this team bundles no charter for '{role}'), so you report "
            f"to the **CEO** and keep to the lane your task packet defines. The user "
            f"talks only to the CEO."
        )
        report_line = "Report to the CEO"
    else:
        reachable, vacancy = resolve_manager(role, staffed)
        parent_name = ROLE_DISPLAY.get(reachable, reachable)
        if vacancy:
            vacant = ", ".join(ROLE_DISPLAY.get(r, r) for r in vacancy)
            line = (
                f"You are the **{role}** of an autonomous team. Your line runs through "
                f"the {vacant}, which this team does not staff, so it folds to the "
                f"**{parent_name}** - report there until a {vacant} instance exists. "
                f"Escalate to the CEO only for a red line, a goal or scope change, or a "
                f"decision that binds the whole team. The user talks only to the CEO."
            )
            report_line = f"Report to the {parent_name} ({vacant} not staffed here)"
        elif reachable == "ceo":
            line = (
                f"You are the **{role}** of an autonomous team. You report to the "
                f"**CEO**. Escalate to the CEO only for a red line, a goal or scope "
                f"change, or a decision that binds the whole team - never for work you "
                f"can resolve inside your own lane. The user talks only to the CEO."
            )
            report_line = "Report to the CEO"
        else:
            line = (
                f"You are the **{role}** of an autonomous team. You report to the "
                f"**{parent_name}**; escalate up that line, not to the CEO (the user talks "
                f"only to the CEO). Talk to your manager, to the roles below you, and to "
                f"peers when a fact or interface needs them."
            )
            report_line = f"Report to the {parent_name}"
    return f"""# START HERE - {name} ({role})

{line}

## Startup routine (every time you are activated)

1. Read the project constitution: `{agents_md}` (team rules, red lines,
   evidence gate) and your shared role charter (one copy for every {role}
   instance): `{charter}`.
2. Your memory is already in your lane packet: the task-ranked pack and your
   open lessons are injected there, so do not re-read them. Run
   `{script} load {name}` only when you need the full shared {role} memory
   (every entry, not the task-ranked pack).
3. `{script} task next {name}` - atomically claims the highest-priority
   unblocked task from the shared {role} queue for you, and marks it as yours.
   Do not wait for peers; do not take a task another instance has claimed.
4. Before asking anyone, check shared memory:
   `{script} recall "<topic>" --global` (file: `{global_mem}`).
5. Skim `{docs}/Plan.md` and `{docs}/Board.md` for your lane; open disputes are
   recorded in `{disputes}`.

## While working

- **Take a concurrency slot before starting a model-heavy task**, and release it
  when the task ends. Never exceed the provider cap.
  `{script} slot acquire --agent {name} --provider ollama-cloud --task <T-id>`
  `{script} slot renew --agent {name}` (every ~60 min on a long task)
  `{script} slot release --agent {name}`
  At the cap, do work needing no slot or fan out on another provider - never block.
  Check availability with `{script} parallel`.
- **Reuse before you recompute**: read global/long-term memory, the shared docs
  and existing artifacts first. Cite a verified result on the same revision
  instead of re-running it. Hand the next task to an already-running lane rather
  than spawning a new one.
- One writer per file. Stay inside your component/interface boundary.
- **Evidence or UNVERIFIED.** Cite command + revision + observed result for
  every claim. Never invent test results, paths, flags, approvals or facts.
- Red lines (destructive commands, secrets, external/irreversible actions,
  test weakening, scope violations): STOP and escalate to the CEO. See
  `{agents_md}`.
- Your **memory and task queue are shared by every {role} instance** - write
  facts once, for the whole role: `{script} remember {name} "<fact>" --key <slug>`.
  Only `Artifacts/`, `Reports/`, `WorkLog.md` and `Scratch/` are private to you.
- Keep the shared queue current: `{script} task add/set/next {name}`; check what
  peers hold with `{script} task list {role}` before starting something new.
- **Decide independently on evidence**, never on deference or imagination. If a
  design or decision looks unreasonable, challenge its owner with counter-data
  instead of silently complying or working around it:
  `{script} dispute open --by {name} --against <owner> --topic "..." --evidence "..."`.
  At most {{max_rounds}} rounds, then the dispute goes to the CEO + CTO + CFO
  tribunal, whose ruling is final and binding.
- Never ask the user anything. Put it in `Inbox.md` or the team mailbox and keep
  working elsewhere.

## Finishing a task: commit, self-check, then review

Three steps, in order. You cannot skip any of them.

1. Work on your OWN branch and commit there. Never commit on `main` (the tool
   refuses it), and never leave the deliverable uncommitted - a reviewer cannot
   pass work that is not on a revision.
   `{script} branch start --agent {name} --task <T-id>`
   `{script} commit --role {role} --type <feat|fix|test|docs|design|research|refactor|chore> \\
       --task <T-id> --area <area> --goal "<what was asked>" \\
       --deliverable "<what you produced>" --why "<why this change>" \\
       --status "<actual state>" --result "<command @rev -> observed result>" --all`
   Then clean your `scratch/` (`{script} clean --all` from your lane worktree, or
   `{script} clean --agent {name} --all`).
2. **Your own review and test.** Re-read your diff, check edge cases, error
   paths, regressions and docs, and actually *run* something.
   You also own a test layer: make sure there is a `tests` record for the `{role}`
   layer and that it passes (`{script} tests list --layer <your layer>`), because
   `loop` will not let the team finish without it. If the layer is missing, add your
   own record and run it:
   `{script} tests add --layer <your layer> --area <area> --owner {name}`
   `{script} tests run <TS-id> --by {name} --result pass --evidence "<cmd @rev -> result>"`
   `{script} task set {name} <T-id> --status selfcheck`
   then
   `{script} selfcheck {name} <T-id> --by {name} \\
       --note "<what you re-read and why it is sound>" \\
       --test "<self-test command @rev -> observed result>"`
   If your own check finds a problem, use `--result fail` - the task returns to
   `doing`. A pass records the self-check and submits the task for review.
3. **Independent review by a Reviewer instance** (ask the CEO which one is
   assigned to you), who verifies what no independent lane verified at your
   revision, cites the passing records you recorded instead of re-running them
   (`--packet` lists them, `--credit TS-nnnn` cites one), and re-reviews a fix as
   a delta against the failed revision:
   `{script} review {role} <T-id> --by <Reviewer instance> --result pass|fail ...`
   A fail comes back to you with findings; fix, self-check and re-submit. Failures
   are counted: at 3 the Reviewer must open a dispute and the tribunal rules, so do
   not loop silently - escalate when you and the Reviewer genuinely disagree.
   On a pass the result is archived to `{docs}/Archive.md`, and a *different*
   Reviewer merges it into `main`.
4. `{script} consolidate --agent {name}`
5. {report_line}: task id, status, artifact path, evidence, blockers, next.
   The report goes to your manager; the CEO reads the board, not your inbox.
6. Immediately run `task next {name}` and start the next executable task. Stop
   only when no executable task exists for your role.
""".replace("{max_rounds}", str(MAX_ROUNDS))


def _start_here_body(
    name: str, role: str, root: Path, docs: Path, staffed: set | None = None
) -> str:
    script = _resources.self_invocation()
    role_cap = pascal(role)
    parent = ROLE_PARENT.get(role)
    if role == "ceo":
        line = f"You are the **{role}** of an autonomous team. You are the only lane that reaches the user."
        report_line = "Report to the user"
    elif parent is None:
        line = f"You are the **{role}** of an autonomous team. You report to the **CEO**; the user talks only to the CEO."
        report_line = "Report to the CEO"
    else:
        reachable, vacancy = resolve_manager(role, staffed)
        parent_name = ROLE_DISPLAY.get(reachable, reachable)
        if vacancy:
            vacant = ", ".join(ROLE_DISPLAY.get(r, r) for r in vacancy)
            line = (
                f"You are the **{role}** of an autonomous team. Line via "
                f"{vacant}, which this team does not staff, folds to **{parent_name}**."
            )
            report_line = f"Report to the {parent_name} ({vacant} not staffed here)"
        else:
            line = f"You are the **{role}** of an autonomous team. You report to the **{parent_name}**."
            report_line = f"Report to the {parent_name}"
    return (
        f"# START HERE - {name} ({role})\n\n"
        f"{line}\n\n"
        "## Startup\n"
        f"1. Read `AGENTS.md` and `Roles/{role_cap}/{F_ROLE}`.\n"
        f"2. Packet memory/lessons are injected; do not re-read them. Run "
        f"`{script} load {name}` only when you need the full shared {role} memory.\n"
        f"3. `{script} task next {name}` claims work; check "
        f'`{script} recall "<topic>" --global` first.\n'
        "4. One writer per file; check `Board.md` and `Disputes.md`.\n\n"
        "## Rules\n"
        f"- Lease slot for heavy work (`slot acquire/release --agent {name}`).\n"
        "- Evidence: `<cmd> @<sha> -> <result>`; no guesses or red lines.\n"
        f"- Shared memory (`remember {name}`); private `Agents/{name}/`.\n"
        f"- Disputes: `dispute open --by {name}` (max {MAX_ROUNDS} rounds).\n\n"
        "## Finish\n"
        f"1. `branch start --agent {name} --task <T-id>`, `commit --role {role} --task <T-id>`.\n"
        f"2. `tests run`, `selfcheck {name} <T-id> --by {name} --note .. --test ..`, `pr open --agent {name} --task <T-id> --title ..`.\n"
        "3. Credit another role/sibling `--credit TS-nnnn`; never your own or the author's. Reviewer merges & archives.\n"
        f"4. {report_line}: id, status, artifact, evidence, blockers. "
        "End with `LANE-RESULT: <ok|blocked|failed> <sentence>`.\n"
    )


def start_here(name: str, role: str, root: Path, docs: Path, staffed: set | None = None) -> str:
    return _stamp_starthere(_start_here_body(name, role, root, docs, staffed=staffed))


def known_roles(root: Path) -> list:
    """The role slugs a refusal may name: canonical ones this team actually has.

    `list_roles` is a directory listing, and a directory under `Roles/` is not
    proof of a role: `remember` created one for any spelling (T-0027), so the raw
    listing can hold the very typo the refusal is about - that is how `load nope`
    came to advertise `nope` as known in its own refusal (T-0003). Only a
    canonical slug counts, from a role directory or from a registered instance.
    """
    return sorted(
        {
            role
            for role in [*list_roles(root), *(resolve_role(inst) for inst in list_agents(root))]
            if role in ROLE_DISPLAY
        }
    )


def unknown_role_message(root: Path, name: str, role: str) -> str:
    """The refusal for a name that is neither a registered role nor an instance.

    `load` reads a role's shared memory, so a name it cannot resolve is a typo or a
    role this team never staffed: writing `Roles/<Name>/` there would invent a role
    and make the typo look staffed, which is what `cmd_load` used to do (T-0003).
    The message names what the team knows so the name can be corrected without a
    second command.
    """
    known = known_roles(root)
    return (
        f"unknown role '{name}': no {role} instance is registered in this team, so"
        " nothing was created. Known roles: "
        + (", ".join(known) if known else "(none initialised - run `teamwork.py init`)")
    )


def loadable_role(root: Path, role: str) -> bool:
    """True when `load` may print memory for `role` in this team.

    A registered instance always qualifies. So does a known role that still owns a
    memory set with no instance left (every instance retired). A directory on its
    own does not: the old guard trusted `Agents/` existing (always true after
    `init`), and `Roles/Nope/` is exactly what that wrote, so a stray directory may
    not keep itself alive (T-0003).
    """
    if instances_of(root, role):
        return True
    return role in ROLE_DISPLAY and role_dir(root, role).is_dir()


def memory_injected_layer(
    root: Path,
    role: str,
    task: str,
    budget: int = 0,
    touch_by: str = "",
    *,
    exclude_ids: set[str] | frozenset[str] = frozenset(),
    filter_zero_overlap: bool = False,
) -> tuple[str, str]:
    """The short block and the pack as one injected layer: ``(short, pack)``.

    The index, the short block and the pack are one layer, so the pack only gets
    what the other two left of ``PACK_BUDGET_BYTES``: ``index + short + pack``
    stays at or under the budget however full the store is (AC-M22-4).

    One ``touch_used`` call covers both blocks, because Memory.md 15.2 counts an
    injected record once per call and appends one ``memory.pack`` event: a note the
    short block and the pack both inject is a single use, not two.
    """
    limit = budget or memorypack.PACK_BUDGET_BYTES
    query = memorypack.task_query(root, role, task)
    short_items = memorypack.short_entries(root, role, task, memorypack.SHORT_INJECT_BYTES)
    items = memorypack.pack(
        _collected(root, role),
        query,
        limit,
        datetime.datetime.now(),
        exclude_ids=exclude_ids,
        filter_zero_overlap=filter_zero_overlap,
    )
    if touch_by:
        memorypack.touch_used(root, [*short_items, *items], touch_by)
    short = memorypack.short_block(root, role, task, memorypack.SHORT_INJECT_BYTES)
    pack = memorypack.render_pack(items, memorypack.rendered_bytes(items), limit).rstrip("\n")
    return short, pack
