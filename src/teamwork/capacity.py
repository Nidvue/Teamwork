"""Provider slots, pulse settings, review leases, credits, and roster scaling.

Extracted from ``teamwork.engine`` with zero module-scope import of ``engine``
or command modules.
"""

from __future__ import annotations

import argparse
import contextlib
import datetime
import os
import re
import time
from pathlib import Path

from . import ctxepoch, grades, memorypack
from .analytics import _ready_for_role, iter_tasks
from .config import (
    DEFAULT_BASE,
    DEFAULT_PROVIDER_LIMITS,
    DIR_LOCKS,
    DIR_RUNTIME,
    DIR_SLOTS,
    DREAM_BUDGET_SECONDS,
    F_SETTINGS,
    PRIORITY_ORDER,
    REVIEW_LEASE_MINUTES,
    SETTINGS_NON_PROVIDER,
    SLOT_TTL_MINUTES,
)
from .io import atomic_write, die, lock
from .layout import instances_of, list_agents, list_roles, task_file, tests_path
from .memory_lease import _collected
from .names import one_line, pascal, resolve_role, safe_component
from .records import days_since, find_task, parse_tasks, parse_tests, write_tasks

__all__ = [
    "CREDIT_REV_RE",
    "DEEP_REVIEW_MARKERS",
    "DEEP_REVIEW_PREFIXES",
    "DEEP_REVIEW_TAGS",
    "LANE_WIP",
    "PROFILE_LEASE_MULTIPLIER",
    "PROSE_REVIEW_FILES",
    "PROSE_REVIEW_PREFIXES",
    "PULSE_MODES",
    "PULSE_MODE_DEFAULT",
    "PULSE_MODE_KEY",
    "REVIEWER_SCALE_CAP",
    "REVIEW_LEASE_MAX_MINUTES",
    "REVIEW_MECHANICAL_NA",
    "REVIEW_MECHANICAL_NO",
    "REVIEW_MECHANICAL_UNKNOWN",
    "REVIEW_REACHABILITY_RULE",
    "SCALE_MAX_ADDS",
    "SCALE_PER_ROLE_CAP",
    "_RE_LEDGER_DETECTS",
    "_RE_PREFLIGHT_EVIDENCE",
    "_VAGUE_DETECT_RE",
    "_apply_scale",
    "_artifact_paths",
    "_claim_note",
    "_credit_label",
    "_is_deep_review_path",
    "_is_prose_review_path",
    "_load_settings",
    "_print_mode_refusals",
    "_pulse_review_claim",
    "_review_tree_lines",
    "_same_revision",
    "_scale_plan",
    "_slot_release",
    "_slot_renew",
    "_slot_rows",
    "actor_role",
    "awaiting_review",
    "busy_instances",
    "claim_age_minutes",
    "claim_stamp",
    "credit_artifact_note",
    "credit_refusal",
    "creditable_tests",
    "detects_problem",
    "ensure_team_identity",
    "expired_review_claims",
    "find_slot_provider",
    "held_review_items",
    "idle_instances",
    "ledger_detects",
    "load_providers",
    "load_pulse_minutes",
    "load_pulse_mode",
    "memory_dream_line",
    "open_review_items",
    "providers_path",
    "reap_slots",
    "record_revision",
    "review_claim_state",
    "review_gate_hint",
    "review_is_held",
    "review_lane_notes",
    "review_lease_for_profile",
    "review_lease_minutes",
    "review_mechanical",
    "review_packet",
    "review_profile_for",
    "review_revision",
    "set_pulse_minutes",
    "settings_lock_path",
    "slot_file",
    "slot_renewed",
    "slots_dir",
    "stale_claims",
    "stored_claim_lease",
    "task_is_inferred",
    "team_identity",
    "uncovered_layers",
    "used_slots",
]


def providers_path(root: Path) -> Path:
    return root / F_SETTINGS


def load_providers(root: Path) -> dict:
    limits = dict(DEFAULT_PROVIDER_LIMITS)
    path = providers_path(root)
    if path.exists():
        try:
            import json

            data = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                for k, v in data.items():
                    if str(k) in SETTINGS_NON_PROVIDER:
                        continue
                    try:
                        limits[str(k)] = int(v)
                    except (TypeError, ValueError):
                        pass
        except (ValueError, OSError):
            pass
    env = os.environ.get("TEAMWORK_PROVIDER_LIMITS", "")
    for pair in env.split(","):
        if "=" in pair:
            k, v = pair.split("=", 1)
            try:
                limits[k.strip()] = int(v.strip())
            except ValueError:
                pass
    return limits


def slots_dir(root: Path, provider: str) -> Path:
    return root / DIR_RUNTIME / DIR_SLOTS / safe_component(provider)


def slot_file(root: Path, provider: str, agent: str) -> Path:
    return slots_dir(root, provider) / f"{safe_component(pascal(agent))}.slot"


def slot_renewed(root: Path, provider: str, agent: str) -> float:
    f = slot_file(root, provider, agent)
    if not f.exists():
        return 0.0
    try:
        parts = f.read_text(encoding="utf-8").strip().split("|")
        return float(parts[2]) if len(parts) > 2 else 0.0
    except (OSError, ValueError):
        return 0.0


def reap_slots(root: Path, provider: str = "", *, _locked: bool = False) -> list:
    """Expire leases: the holder stopped renewing (died, crashed or finished
    without releasing). A slot is a lease with a TTL, not a process lock, so the
    budget stays honest across many short-lived CLI calls."""
    reaped: list = []
    base = root / DIR_RUNTIME / DIR_SLOTS
    if not base.is_dir():
        return reaped
    providers = [provider] if provider else sorted(p.name for p in base.iterdir() if p.is_dir())
    for prov in providers:
        ctx = (
            contextlib.nullcontext()
            if _locked
            else lock(root / DIR_RUNTIME / DIR_LOCKS / f"slots-{prov}.lock")
        )
        with ctx:
            for f in slots_dir(root, prov).glob("*.slot"):
                try:
                    parts = f.read_text(encoding="utf-8").strip().split("|")
                    renewed = float(parts[2]) if len(parts) > 2 else 0.0
                except (OSError, ValueError):
                    renewed = 0.0
                age_min = (time.time() - renewed) / 60 if renewed else 1e9
                if age_min > SLOT_TTL_MINUTES:
                    try:
                        f.unlink(missing_ok=True)
                        reaped.append(f"{prov}/{f.stem}")
                    except OSError:
                        pass
    return reaped


def used_slots(root: Path, provider: str) -> list:
    d = slots_dir(root, provider)
    return sorted(f.stem for f in d.glob("*.slot")) if d.is_dir() else []


def _slot_rows(root: Path, provider: str, limit: int = 6) -> str:
    agents = used_slots(root, provider)
    rows = []
    for agent in agents[:limit]:
        age = (time.time() - slot_renewed(root, provider, agent)) / 60
        rows.append(f"{agent}({age:.0f}m)")
    if len(agents) > limit:
        rows.append(f"+{len(agents) - limit} more")
    return ", ".join(rows)


def find_slot_provider(root: Path, agent: str) -> str:
    """Which provider currently leases a slot to this agent (if any)."""
    base = root / DIR_RUNTIME / DIR_SLOTS
    if not base.is_dir():
        return ""
    wanted = {safe_component(agent).lower(), safe_component(pascal(agent)).lower()}
    for prov in sorted(p.name for p in base.iterdir() if p.is_dir()):
        if any(name.lower() in wanted for name in used_slots(root, prov)):
            return prov
    return ""


def _slot_release(args, root: Path, provider: str, cap: int) -> int:
    f = slot_file(root, provider, args.agent)
    if not f.exists() and not args.force:
        print(f"# {args.agent} holds no {provider} slot")
        return 0
    try:
        f.unlink(missing_ok=True)
    except OSError as exc:
        die(f"could not release {f}: {exc}")
    print(
        f"# released {provider} slot for {args.agent}"
        f" ({len(used_slots(root, provider))}/{cap} used)"
    )
    return 0


def _slot_renew(args, root: Path, provider: str) -> int:
    f = slot_file(root, provider, args.agent)
    if not f.exists():
        die(f"{args.agent} holds no {provider} slot (acquire first)")
    parts = f.read_text(encoding="utf-8").strip().split("|")
    while len(parts) < 4:
        parts.append("-")
    parts[2] = f"{time.time():.3f}"
    atomic_write(f, "|".join(parts) + "\n")
    print(f"# renewed {provider} slot for {args.agent} (TTL {SLOT_TTL_MINUTES}m)")
    return 0


def claim_stamp() -> str:
    """Timestamp a review claim at minute granularity, like the slot leases."""
    return datetime.datetime.now().isoformat(timespec="minutes")


def claim_age_minutes(value: str) -> int | None:
    """Whole minutes since a claim was taken; None when the stamp is unusable.

    Both sides are normalised to UTC first: an aware stamp is converted and a
    naive one is read as local time, which is how ``claim_stamp`` writes it, so a
    mixed pair never raises a naive/aware subtraction error.
    """
    raw = (value or "").strip()
    if not raw:
        return None
    try:
        taken = datetime.datetime.fromisoformat(raw)
    except ValueError:
        return None
    now = datetime.datetime.now().astimezone(datetime.UTC)
    return max(int((now - taken.astimezone(datetime.UTC)).total_seconds() // 60), 0)


def review_lease_minutes(root: Path) -> int:
    """The base review lease; a claim is scaled by its review profile below."""
    try:
        return max(int(_load_settings(root).get("ReviewLeaseMinutes", REVIEW_LEASE_MINUTES)), 1)
    except (TypeError, ValueError):
        return REVIEW_LEASE_MINUTES


PROFILE_LEASE_MULTIPLIER = {"fast": 1, "standard": 2, "deep": 4}
REVIEW_LEASE_MAX_MINUTES = 240


def review_lease_for_profile(root: Path, profile: str) -> int:
    """The lease a claim of this profile is granted, stored on the claim itself."""
    factor = PROFILE_LEASE_MULTIPLIER.get(profile, PROFILE_LEASE_MULTIPLIER["standard"])
    try:
        cap = max(
            int(_load_settings(root).get("ReviewLeaseMaxMinutes", REVIEW_LEASE_MAX_MINUTES)), 1
        )
    except (TypeError, ValueError):
        cap = REVIEW_LEASE_MAX_MINUTES
    return min(review_lease_minutes(root) * factor, cap)


def stored_claim_lease(t: dict) -> int | None:
    """The lease written on a claim, when one was; old claims carry no profile."""
    raw = str(t.get("review_claim_lease") or "").strip()
    if raw.isdigit() and int(raw) > 0:
        return int(raw)
    return None


PROSE_REVIEW_PREFIXES = ("docs/", "assets/", "references/")
PROSE_REVIEW_FILES = (
    "README.md",
    "CHANGELOG.md",
    "CONTRIBUTING.md",
    "SECURITY.md",
    "CODE_OF_CONDUCT.md",
    "CITATION.cff",
    "LICENSE",
    "AGENTS.md",
    "mkdocs.yml",
)
DEEP_REVIEW_TAGS = {"security", "migration", "auth", "crypto", "release", "ci", "infra", "data"}
DEEP_REVIEW_PREFIXES = (".github/workflows/", ".github/actions/", "migrations/")
DEEP_REVIEW_MARKERS = ("security", "auth", "crypto", "migration", "release")


def _is_prose_review_path(path: str) -> bool:
    return path in PROSE_REVIEW_FILES or path.startswith(PROSE_REVIEW_PREFIXES)


def _is_deep_review_path(path: str) -> bool:
    low = path.lower()
    return path.startswith(DEEP_REVIEW_PREFIXES) or any(
        marker in low for marker in DEEP_REVIEW_MARKERS
    )


def review_profile_for(root: Path, role: str, task: dict) -> tuple:
    """(profile, reason): fast for prose-only, deep for security/runtime, else standard."""
    from . import engine as _engine

    explicit = (task.get("review_profile") or "").strip().lower()
    if explicit in ("fast", "standard", "deep"):
        return explicit, "explicitly set"
    preset = _engine._selected_preset(root)
    if preset:
        from . import presets

        path = (task.get("path") or task.get("area") or role).strip()
        return presets.review_profile_for(preset, path), "preset"
    tags = {t.strip().lower() for t in (task.get("tags") or "").split(",") if t.strip()}
    deep_tags = sorted(tags & DEEP_REVIEW_TAGS)
    if deep_tags:
        return "deep", "tag(s): " + ", ".join(deep_tags)
    area = (task.get("area") or "").lower()
    if any(marker in area for marker in ("security", "migration", "auth", "release", "ci")):
        return "deep", f"area: {area}"
    branch = (task.get("branch") or "").strip()
    project = _engine.project_of(root)
    if branch and _engine.is_git_repo(project) and _engine.branch_exists(project, branch):
        base = task.get("base") or DEFAULT_BASE
        diff = _engine.run_git(project, "diff", "--no-renames", "--name-only", f"{base}...{branch}")
        files = [line.strip() for line in diff.stdout.splitlines() if line.strip()]
        if files:
            from . import policy

            policy_path = policy.repo_policy_path(project)
            if policy.has_active_policy(project):
                try:
                    loaded = policy.load_for(project)
                except (OSError, UnicodeError, ValueError):
                    return "deep", "repository policy is unreadable"
                label = policy_path.name if policy_path is not None else "organization policy"
                return (
                    policy.review_profile_for_paths(loaded, files),
                    f"repository policy ({label})",
                )
            if all(_is_prose_review_path(path) for path in files):
                return "fast", f"{len(files)} prose file(s)"
            deep = [p for p in files if _is_deep_review_path(p)]
            if deep:
                return "deep", f"{len(deep)} security/release/workflow file(s)"
            return "standard", f"{len(files)} file(s)"
    return "standard", "no diff profile available"


def review_gate_hint(profile: str) -> str:
    if profile == "fast":
        return (
            "link check, docs/contract tests and the tree privacy scan; the full code "
            "matrix is not needed for a prose-only diff"
        )
    if profile == "deep":
        return (
            "the full suite, lint/typecheck, privacy over tree and history, and the "
            "security scan; this is a security/release/data/workflow change"
        )
    return "the full test suite, lint and type-check; a green CI run on the branch SHA may be cited"


CREDIT_REV_RE = re.compile(r"@([0-9a-f]{7,40})\b")


def review_revision(root: Path, task: dict) -> str:
    """The short SHA under review: the head of the task's branch, '' if unknown."""
    from . import engine as _engine

    project = _engine.project_of(root)
    branch = (task.get("branch") or "").strip()
    if not (branch and _engine.is_git_repo(project) and _engine.branch_exists(project, branch)):
        return ""
    return _engine.run_git(project, "rev-parse", "--short", branch).stdout.strip()


def _same_revision(left: str, right: str) -> bool:
    """Two short/full SHAs name the same commit when one is a prefix of the other."""
    a, b = (left or "").strip().lower(), (right or "").strip().lower()
    if not a or not b:
        return False
    return a.startswith(b) or b.startswith(a)


_RE_PREFLIGHT_EVIDENCE = re.compile(
    r"preflight:?\s+PF-[0-9a-f]+\s+@([0-9a-f]{7,40})\s*\(\s*\d+\s+checks?,\s*(\d+)\s+failed"
)

REVIEW_MECHANICAL_NO = "no"
REVIEW_MECHANICAL_UNKNOWN = "unknown"
REVIEW_MECHANICAL_NA = "n/a"


def review_mechanical(task: dict, revision: str) -> tuple:
    """Was the AUTHOR's preflight green at ``revision``? ``(value, why)``.

    Reads the same evidence the reviewer reads (`self_note`), not a second channel,
    and matches on the revision prefix because the preflight line stores the
    12-character form while `rev-parse --short` may be shorter or longer.
    """
    if not (revision or "").strip():
        return (
            REVIEW_MECHANICAL_NA,
            "no revision under review, so there is nothing to preflight",
        )
    for match in _RE_PREFLIGHT_EVIDENCE.finditer(task.get("self_note") or ""):
        sha, failed = match.group(1), int(match.group(2))
        if failed == 0 and _same_revision(sha, revision):
            return (
                REVIEW_MECHANICAL_NO,
                f"the self-check holds a green preflight for @{sha}, so this is a"
                " judgement finding",
            )
    return (
        REVIEW_MECHANICAL_UNKNOWN,
        f"no green preflight is recorded for @{revision[:12]}: the author did not run"
        " the mechanical gate",
    )


REVIEW_REACHABILITY_RULE = (
    "a finding must be reachable in this project's supported use - its documented "
    "inputs, published interface or real data - and constructible in principle is "
    "not enough"
)

_VAGUE_DETECT_RE = re.compile(
    r"^(?:"
    r"(?:(?:an?|the|this|that|some) )?"
    r"(?:(?:typical|classic|strange|weird|unusual|common|rare|obscure|nasty|tricky|possible"
    r"|potential) )?"
    r"(?:rare|obscure|possible|potential|edge|corner|similar) cases?"
    r"|(?:it )?(?:could|might|may|can)(?: also)?(?: still)? "
    r"(?:break|fail|go wrong|be wrong|regress)"
    r"|there (?:could|might|may) be (?:a )?(?:bugs?|problems?|issues?|failures?)"
    r"|(?:not|never|isn'?t) (?:tested|covered|verified|checked)"
    r"|(?:no|lacks?|lack of|missing) tests?"
    r"|(?:some |a )?(?:bugs?|errors?|issues?|regressions?|problems?)"
    r"|(?:general|overall|potential|possible) (?:risks?|issues?|problems?|failures?)"
    r"|(?:unknown|unclear|none|n/?a|maybe|probably|various|misc)"
    r")[.!]*$"
)


def detects_problem(detects: str, findings: str = "") -> str:
    """Why a ``--detects`` fails the reachability test; ``''`` when it passes.

    Two shapes are refused: an empty answer, and a canned phrase that names no
    failure at all ("edge case", "it could break", "not tested"). A detector that
    merely repeats the defect is refused too - it says the work is wrong, not what
    would have caught it.
    """
    text = one_line(detects)
    if not text:
        return "missing"
    if _VAGUE_DETECT_RE.match(text.lower()):
        return f"a restatement: {text!r} names a worry, not a failure"
    if findings and one_line(findings).lower().rstrip(".") == text.lower().rstrip("."):
        return (
            f"a restatement of the defect: {text!r} repeats the finding instead of "
            "naming the failure it would catch"
        )
    return ""


_RE_LEDGER_DETECTS = re.compile(
    r"^mechanical: [^|]*? \| (?:round: \d+ \| )?detects: (.*?)(?: \| |$)"
)


def ledger_detects(detail: str) -> str | None:
    """The detector on a ``review.fail`` ledger line; ``None`` when none is recorded.

    None is the legacy shape - every fail recorded before the field existed - and
    the audit counts those rather than treating them as a defect in the record.
    """
    if not detail or "detects:" not in detail:
        return None
    match = _RE_LEDGER_DETECTS.search(detail)
    return match.group(1).strip() if match else None


def record_revision(record: dict) -> str:
    """A test record's revision: its `rev`, else the ``@sha`` its evidence quotes."""
    rev = (record.get("rev") or "").strip()
    if rev:
        return rev
    match = CREDIT_REV_RE.search(record.get("evidence") or "")
    return match.group(1) if match else ""


def actor_role(root: Path, name: str) -> str:
    """The role an instance name belongs to; a role name resolves to itself."""
    want = pascal(name)
    if not want:
        return ""
    for role in list_roles(root):
        if pascal(role) == want:
            return role
        for inst in instances_of(root, role):
            if pascal(inst) == want:
                return role
    return resolve_role(name) if want else ""


def _credit_author_denied(
    root: Path,
    role: str,
    task: dict,
    record: dict,
    *,
    reviewer: str = "",
) -> str:
    by_raw = str(record.get("by") or record.get("owner") or "").strip()
    by_role = actor_role(root, by_raw)
    by_inst = pascal(by_raw) if by_raw else ""
    claimant_raw = str(task.get("claimed_by") or "").strip()
    claimant = pascal(claimant_raw) if claimant_raw else ""
    author_role = actor_role(root, claimant_raw) or resolve_role(role)
    if not by_role:
        return "unknown"
    if claimant and by_inst == claimant:
        return "author"
    if by_role == author_role and not claimant:
        return "author"
    return ""


def _tail_clip(value: str, full: bool, limit: int = 600) -> str:
    text = str(value or "")
    if full or len(text) <= limit:
        return text
    if " || " not in text:
        return "..." + text[-(limit - 3) :]
    parts = text.split(" || ")
    kept: list[str] = []
    used = 0
    for part in reversed(parts):
        cost = len(part) + (4 if kept else 0)
        if kept and used + cost + 7 > limit:
            break
        kept.append(part)
        used += cost
    kept.reverse()
    joined = " || ".join(kept)
    if len(kept) < len(parts):
        joined = "... || " + joined
    if len(joined) > limit:
        return "..." + joined[-(limit - 3) :]
    return joined


def creditable_tests(
    root: Path,
    role: str,
    task: dict,
    *,
    reviewer: str = "",
    _rev: str = "",
    _head_full: str = "",
    _repo_ok: bool | None = None,
) -> tuple:
    """(credits, stale, context_stale): passing records another role or sibling ran at the
    revision under review.

    Reviewer runs are never creditable. A sibling instance in the author's role may
    provide a credit when it is distinct from ``claimed_by``.
    """
    from . import engine as _engine

    rev = _rev or review_revision(root, task)
    if not rev:
        return [], 0, 0
    project = _engine.project_of(root)
    base = (task.get("base") or DEFAULT_BASE).strip() or DEFAULT_BASE
    branch = (task.get("branch") or "").strip()
    repo_ok = _engine.is_git_repo(project) if _repo_ok is None else _repo_ok
    if _head_full:
        head_full = _head_full
    elif branch and repo_ok and _engine.branch_exists(project, branch):
        head_full = _engine.run_git(project, "rev-parse", branch).stdout.strip()
    else:
        head_full = rev
    live = ctxepoch.epoch()
    records = parse_tests(tests_path(root))
    candidate_revs = list(
        dict.fromkeys(
            record_revision(record)
            for record in records
            if record.get("status") == "passing"
            and record_revision(record)
            and not _same_revision(record_revision(record), rev)
        )
    )
    same_patch = (
        _engine._same_patch_revs(project, base, candidate_revs, head_full)
        if candidate_revs and repo_ok
        else set()
    )
    credits, stale, context_stale = [], 0, 0
    for record in records:
        if record.get("status") != "passing":
            continue
        if grades.evidence_grade(record.get("evidence") or "") in ("noise", "none"):
            continue
        denied = _credit_author_denied(root, role, task, record, reviewer=reviewer)
        if denied == "author":
            continue
        rec_rev = record_revision(record)
        if not _same_revision(rec_rev, rev) and rec_rev not in same_patch:
            stale += 1
            continue
        if denied:
            continue
        if ctxepoch.stale(record.get("epoch", ""), live):
            context_stale += 1
            continue
        credits.append(record)
    return credits, stale, context_stale


def uncovered_layers(root: Path, task: dict, credits: list) -> list:
    """Required layers for the task's area that no creditable record covers."""
    from . import engine as _engine

    area = (task.get("area") or "").strip().lower()
    if not area:
        return []
    covered = {record["layer"] for record in credits}
    return [layer for layer in _engine.required_layers_for(root, area) if layer not in covered]


def credit_artifact_note(root: Path, record: dict) -> str:
    """', artifact gone' when a cited record's evidence file is no longer on disk."""
    from . import engine as _engine

    project = _engine.project_of(root)
    for rel in _artifact_paths(record.get("artifacts") or ""):
        if not (project / rel).exists():
            return ", artifact gone - sample this one"
    return ""


def _artifact_paths(raw: str) -> list:
    return [item.split(":")[0].strip() for item in (raw or "").split(",") if item.strip()]


def _credit_label(record: dict) -> str:
    """One packet line: id, layer/area, who ran it, and the recorded command."""
    by = record.get("by") or record.get("owner") or "?"
    return (
        f"{record['id']} {record['layer']}/{record['area']} by {by}: "
        f"{record.get('command') or record.get('evidence') or '-'}"
    )


def credit_refusal(root: Path, role: str, task: dict, handle: str, *, reviewer: str = "") -> str:
    """Why `--credit <handle>` is not allowed here, in the reviewer's own words."""
    from . import engine as _engine

    rev = review_revision(root, task)
    want = (handle or "").strip().upper()
    record = next((r for r in parse_tests(tests_path(root)) if r["id"].upper() == want), None)
    if record is None:
        return f"no test record {handle} (see `teamwork.py tests list`)"
    if record.get("status") != "passing":
        return f"{record['id']} is {record.get('status') or 'pending'}, not passing"
    grade = grades.evidence_grade(record.get("evidence") or "")
    if grade in ("noise", "none"):
        return (
            f"{record['id']} carries {grade} evidence: {record.get('evidence') or '-'} - "
            "an opinion is not a result; re-run the command and record what it produced"
        )
    denied = _credit_author_denied(root, role, task, record, reviewer=reviewer)
    if denied == "author":
        by_role = actor_role(root, record.get("by") or record.get("owner") or "")
        return (
            f"{record['id']} was run by {record.get('by') or by_role}, the author - "
            "the author's own run is never a credit (that is the check the review exists to make)"
        )
    rec_rev = record_revision(record)
    if ctxepoch.stale(record.get("epoch", ""), ctxepoch.epoch()):
        return (
            f"{record['id']} ran at {rec_rev or 'an unrecorded revision'} in context "
            f"{record.get('epoch') or 'no recorded context'} and this lane is at "
            f"{ctxepoch.epoch() or 'unknown'} - a credit dies when the session compacts: "
            "the output you remember is a summary, not a run you hold; re-run the command "
            "and record it with `teamwork.py tests run --rev`"
        )
    project = _engine.project_of(root)
    base = (task.get("base") or DEFAULT_BASE).strip() or DEFAULT_BASE
    same_patch = (
        _engine._same_patch_revs(project, base, [rec_rev], rev)
        if rev and rec_rev and _engine.is_git_repo(project)
        else set()
    )
    if not (rev and (_same_revision(rec_rev, rev) or rec_rev in same_patch)):
        return (
            f"{record['id']} ran at {rec_rev or 'an unrecorded revision'} and the review is at "
            f"{rev or 'no known revision'} - a credit dies when the tree moves; re-run it or "
            "record a fresh result with `tests run --rev`"
        )
    return f"{record['id']} is not creditable"


def _review_tree_lines(root: Path, project: Path, task: dict, branch: str, base: str) -> list:
    """Where the gates must run: the tree that holds the branch, never the base.

    A review lane executes the base checkout, but the deliverable lives on a branch,
    so a gate run "here" measures a tree without the change. Three findings in one
    session came from exactly that: a `grades.py` fix judged by main's unfixed copy, a
    companion skill's links checked in the checkout instead of the install, and a test
    count that read 2 on main and 3 on the branch. The packet names the tree, and says
    what the wrong tree looks like, so the Reviewer cannot measure the wrong one by
    accident.
    """
    from . import engine as _engine

    tree = _engine.task_worktree(root, task)
    if tree is not None and Path(tree).is_dir():
        where = str(tree)
        how = f"cd {where}"
    else:
        where = f"a worktree of {branch}"
        how = f"git -C {project} worktree add <path> {branch}   # then cd <path>"
    return [
        "- **run every gate in the tree under review, not in the base checkout**:",
        f"  - tree: {where}",
        f"  - {how}",
        "  - the base checkout does not contain this change: a test count, a link or a",
        f"    module read there measures {base} without it, and the mismatch reads as a",
        "    finding against the author when it is a measurement of the wrong tree",
        f"  - if that tree is gone, `git -C {project} worktree add <path> {branch}`",
    ]


def _preflight_summary_line(root: Path, role: str, task: dict) -> str:
    import re

    from . import preflight as _preflight

    cached = _preflight.cached_preflight_line(root, role, str(task.get("id") or ""))
    if cached:
        return cached
    note = str(task.get("self_note") or "")
    match = re.search(r"preflight:\s*(PF-[0-9a-f]+\s*@[0-9a-f]+[^\n|]*)", note, re.IGNORECASE)
    return match.group(1).strip() if match else ""


def review_packet(root: Path, role: str, task: dict, full: bool = False) -> str:
    """Everything a Reviewer needs to start, in one screen."""
    from . import engine as _engine

    profile, reason = review_profile_for(root, role, task)
    lease = review_lease_for_profile(root, profile)
    fails = int(task.get("review_fails") or 0)
    base = (task.get("base") or DEFAULT_BASE).strip() or DEFAULT_BASE
    lines = [
        f"# Review packet: {role}/{task['id']} - {task['title']}",
        f"- priority: {task['priority']} | status: {task['status']} | "
        f"self_check: {task.get('self_check')} | review: {task.get('review_status')}",
        f"- profile: {profile} ({reason})",
        f"- author: {task.get('claimed_by') or '-'} | branch: {task.get('branch') or '-'} "
        f"| base: {base} | pr: {task.get('pr') or '-'}",
        f"- gates: {review_gate_hint(profile)}",
    ]
    pf_line = _preflight_summary_line(root, role, task)
    if pf_line:
        lines.append(f"- preflight: {pf_line}")
    project = _engine.project_of(root)
    branch = (task.get("branch") or "").strip()
    repo_ok = _engine.is_git_repo(project)
    head_full = ""
    if branch and repo_ok:
        rev_proc = _engine.run_git(
            project, "rev-parse", "--verify", "--quiet", f"{branch}^{{commit}}"
        )
        if rev_proc.returncode == 0:
            head_full = rev_proc.stdout.strip()
    changed_paths: list[str] = []
    if head_full:
        names = _engine.run_git(
            project, "diff", "--no-renames", "--name-only", f"{base}...{branch}"
        )
        changed_paths = [line.strip() for line in names.stdout.splitlines() if line.strip()]
        if changed_paths:
            if fails >= 1 and profile != "deep" and not full:
                lines.append(
                    f"- changed files: {len(changed_paths)} file(s) (collapsed for round {fails + 1} delta review)"
                )
            else:
                lines.append("- changed files:")
                lines += [f"  - {path}" for path in changed_paths[:20]]
        stat = _engine.run_git(
            project, "diff", "--no-renames", "--shortstat", f"{base}...{branch}"
        ).stdout.strip()
        if stat:
            lines.append(f"- diffstat: {one_line(stat.splitlines()[-1])}")
        lines += _review_tree_lines(root, project, task, branch, base)
    for label, field in (
        ("self-check note", "self_note"),
        ("self-check test", "self_test"),
        ("author evidence", "evidence"),
        ("self-check artifacts", "self_artifacts"),
    ):
        value = (task.get(field) or "").strip()
        if value:
            if field in ("self_note", "self_test"):
                lines.append(f"- {label}: {_tail_clip(value, full)}")
            else:
                lines.append(f"- {label}: {_engine.view_text(value, full)}")
    rev = head_full[:7] if head_full else (review_revision(root, task) if not branch else "")
    credits, stale, context_stale = (
        creditable_tests(root, role, task, _rev=rev, _head_full=head_full, _repo_ok=repo_ok)
        if rev
        else ([], 0, 0)
    )
    if fails:
        lines.append(f"- review round: {fails + 1} ({fails} previous fail)")
        findings = (task.get("findings") or "").strip()
        if findings:
            lines.append(f"- previous findings: {_engine.view_text(findings, full)}")
        fail_rev = (task.get("review_fail_rev") or "").strip()
        if fail_rev and rev and _same_revision(fail_rev, rev):
            lines.append(
                f"- delta since {fail_rev}: none - this is the revision that failed; "
                "re-reviewing it unchanged buys nothing, send it back with the same finding"
            )
        elif fail_rev and rev and repo_ok:
            delta = _engine.run_git(
                project, "diff", "--no-renames", "--name-only", f"{fail_rev}..{rev}"
            )
            files = [path.strip() for path in delta.stdout.splitlines() if path.strip()]
            if delta.returncode != 0:
                lines.append(
                    f"- delta since {fail_rev}: not diffable - that revision is not in this "
                    "repository, so re-review the deliverable against the findings above"
                )
            elif files:
                shown = ", ".join(files[:12]) + (" ..." if len(files) > 12 else "")
                lines.append(f"- delta since {fail_rev} ({len(files)} file(s)): {shown}")
                lines.append(
                    "- re-review the delta and the findings above, not the whole "
                    "deliverable; a full re-review is for a changed contract"
                )
            else:
                lines.append(f"- delta since {fail_rev}: nothing changed - no fix to verify")
    if rev:
        lines.append(f"- credits at {rev}: another role's passing record, cite with --credit")
        if credits:
            for record in credits[:12]:
                lines.append(f"  - {_credit_label(record)}{credit_artifact_note(root, record)}")
            if len(credits) > 12:
                lines.append(f"  - ... {len(credits) - 12} more (`teamwork.py tests list`)")
        else:
            lines.append(
                "  - none: no other role recorded a passing result at this revision, "
                "so these gates are yours to run"
            )
        missing = uncovered_layers(root, task, credits)
        if missing:
            lines.append("- uncovered layers for this area: " + ", ".join(missing))
        if stale:
            lines.append(
                f"- stale: {stale} passing record(s) at another revision - a credit "
                "dies when the tree moves, so do not cite them"
            )
        if context_stale:
            lines.append(
                f"- stale context: {context_stale} passing record(s) at this revision "
                "written before this session compacted - re-run them, do not cite them "
                "(`teamwork.py tests list` shows each record's `epoch:`)"
            )
    if fails >= 1:
        lines.append(
            f"- verdict: review {role} {task['id']} --by <lane> --result pass|fail "
            "--evidence '<cmd @rev -> result>' [--credit TS-nnnn]"
        )
    else:
        lines += [
            "- rule: one run per fact per revision - cite a credit instead of repeating its",
            "  command; record your own run for the acceptance layer, the uncovered criteria",
            "  and one sampled credit; a deterministic gate already green here is read, not",
            "  re-executed",
            "- checklist: delivery/conformance; fidelity; internal consistency; "
            "operational fitness; finish; evidence reproduces",
            f"- claim: review {role} {task['id']} --claim --by <lane>  "
            f"({profile} profile, lease {lease}m; --renew to extend)",
            f"- verdict: review {role} {task['id']} --by <lane> --result pass "
            "--evidence '<cmd @rev -> result>' [--credit TS-nnnn]",
        ]
    return "\n".join(lines)


def review_claim_state(t: dict, minutes: int | None = None) -> tuple:
    """Return (lane, age_minutes, held) for a deliverable's review claim.

    A claim is a lease, not a lock: an undated or unreadable stamp counts as
    expired, so a lane that died holding a deliverable cannot freeze it forever.
    The lease length is the one the claim was granted for its profile; ``minutes``
    overrides it for a caller that asks about a specific limit (the tests do).
    """
    lane = (t.get("review_claim") or "").strip()
    if not lane:
        return "", None, False
    age = claim_age_minutes(t.get("review_claim_ts") or "")
    if age is None:
        return lane, None, False
    limit = minutes if minutes is not None else (stored_claim_lease(t) or REVIEW_LEASE_MINUTES)
    return lane, age, age <= limit


def review_is_held(t: dict, minutes: int | None = None) -> bool:
    """True while a live claim pins a deliverable to one Reviewer lane."""
    return review_claim_state(t, minutes)[2]


def _claim_note(t: dict, minutes: int | None = None) -> str:
    """One line of claim state for the pulse and queue listings."""
    limit = minutes if minutes is not None else (stored_claim_lease(t) or REVIEW_LEASE_MINUTES)
    lane, age, held = review_claim_state(t, limit)
    if not lane:
        return "unclaimed"
    if held:
        return f"held by {lane} ({age}m into the {limit}m lease, {limit - age}m left)"
    return f"claim by {lane} expired ({'undated' if age is None else f'{age}m'}) - take it over"


def busy_instances(root: Path) -> set:
    """Instances that are working: they hold a slot or an active task."""
    busy = set()
    for role in list_roles(root):
        for t in parse_tasks(task_file(root, role)):
            if t["status"] in ("doing", "selfcheck") and t.get("claimed_by"):
                busy.add(pascal(t["claimed_by"]))
    providers = set(load_providers(root))
    slots_root = root / DIR_RUNTIME / DIR_SLOTS
    if slots_root.is_dir():
        providers |= {p.name for p in slots_root.iterdir() if p.is_dir()}
    for prov in providers:
        if prov == "default":
            continue
        for agent in used_slots(root, prov):
            busy.add(pascal(agent))
    for _role, t in iter_tasks(root):
        if review_is_held(t):
            busy.add(pascal(t["review_claim"]))
    return busy


def idle_instances(root: Path) -> list:
    busy = busy_instances(root)
    return [a for a in list_agents(root) if pascal(a) not in busy]


def awaiting_review(root: Path) -> list:
    out = []
    for name in list_roles(root):
        for t in parse_tasks(task_file(root, name)):
            if (
                t.get("review", "required") != "na"
                and t.get("review_status") != "passed"
                and t["status"] in ("review", "done")
            ):
                out.append((name, t))
    return out


def open_review_items(root: Path) -> list:
    """Deliverables awaiting review that no Reviewer lane currently holds.

    Highest priority first, then oldest: a P0 prose fix must not wait behind a
    P2 code review just because its role sorts later.
    """
    items = [(name, t) for name, t in awaiting_review(root) if not review_is_held(t)]
    items.sort(
        key=lambda item: (
            PRIORITY_ORDER.get(item[1]["priority"], 9),
            item[1]["created"],
            item[0],
            item[1]["id"],
        )
    )
    return items


def review_lane_notes(root: Path) -> list:
    """Each staffed Reviewer lane with what it is holding, for the queue header."""
    claims: dict = {}
    for _name, t, lane, _age in held_review_items(root):
        claims.setdefault(pascal(lane), []).append(t["id"])
    busy = busy_instances(root)
    notes = []
    for inst in instances_of(root, "reviewer"):
        held = claims.get(pascal(inst))
        if held:
            state = f"holds {', '.join(held)}"
        elif pascal(inst) in busy:
            state = "busy"
        else:
            state = "idle"
        notes.append(f"{inst} ({state})")
    return notes


def _pulse_review_claim(root: Path, owner: str, handle: str, lane: str) -> bool:
    """Record a pulse-dispatched review claim in the owner's queue.

    Re-reads the task under the owner's role lock: between the plan and the
    commit the lane may have claimed the deliverable itself, or another lane may
    have taken it, and a claim must not be written onto a verdict that landed.
    """
    from . import engine as _engine

    path = task_file(root, owner)
    with lock(root / DIR_RUNTIME / DIR_LOCKS / f"role-{owner}.lock"):
        tasks = parse_tasks(path)
        idx = find_task(tasks, handle)
        if idx is None:
            return False
        t = tasks[idx]
        if (
            t.get("review", "required") == "na"
            or t.get("review_status") == "passed"
            or t["status"] not in ("review", "done")
            or review_is_held(t)
            or pascal(t.get("claimed_by") or "") == pascal(lane)
        ):
            return False
        profile, _reason = review_profile_for(root, owner, t)
        lease = review_lease_for_profile(root, profile)
        t["review_claim"] = lane
        t["review_claim_ts"] = claim_stamp()
        t["review_claim_profile"] = profile
        t["review_claim_lease"] = str(lease)
        write_tasks(path, tasks, owner)
    _engine.ledger_append(
        root,
        "review.claim",
        lane,
        handle,
        f"pulse dispatch: {owner}/{handle} ({profile} profile, lease {lease}m)",
        "",
        owner,
    )
    return True


def held_review_items(root: Path) -> list:
    """Every claim on the board, live or expired: (owner_role, task, lane, age)."""
    out = []
    for name, t in awaiting_review(root):
        lane, age, _held = review_claim_state(t)
        if lane:
            out.append((name, t, lane, age))
    return out


def expired_review_claims(root: Path) -> list:
    """Claims whose lease ran out: a lane died, or the lease is still too short."""
    return [
        (name, t, lane, age)
        for name, t, lane, age in held_review_items(root)
        if not review_is_held(t)
    ]


def team_identity(root: Path) -> str:
    """The random id of this workspace instance, if it has one."""
    return str(_load_settings(root).get("TeamId") or "")


def settings_lock_path(root: Path) -> Path:
    return root / DIR_RUNTIME / DIR_LOCKS / "settings.lock"


def ensure_team_identity(root: Path) -> str:
    """Create the workspace id once. A re-created workspace gets a new id so an
    old committed audit manifest cannot be mistaken for this ledger's history."""
    import json
    import uuid

    from . import engine as _engine

    with _engine.lock(settings_lock_path(root)):
        data = dict(_load_settings(root))
        if not data.get("TeamId"):
            data["TeamId"] = uuid.uuid4().hex
            atomic_write(providers_path(root), json.dumps(data, indent=2, sort_keys=True) + "\n")
        return str(data["TeamId"])


def _load_settings(root: Path) -> dict:
    path = providers_path(root)
    if not path.exists():
        return {}
    try:
        import json

        data = json.loads(path.read_text(encoding="utf-8"))
    except (ValueError, OSError):
        return {}
    return data if isinstance(data, dict) else {}


def load_pulse_minutes(root: Path) -> int:
    try:
        return int(_load_settings(root).get("PulseMinutes", 5))
    except (TypeError, ValueError):
        return 5


def set_pulse_minutes(root: Path, minutes: int) -> None:
    import json

    from . import engine as _engine

    with _engine.lock(settings_lock_path(root)):
        data = dict(_load_settings(root))
        data["PulseMinutes"] = minutes
        atomic_write(providers_path(root), json.dumps(data, indent=2) + "\n")


PULSE_MODE_KEY = "PulseMode"
PULSE_MODES = ("off", "observe", "auto")
PULSE_MODE_DEFAULT = "auto"


def load_pulse_mode(root: Path, override: str = "") -> tuple[str, str]:
    """The effective accept mode, and where it came from.

    ``override`` is a one-run ``pulse --mode``; otherwise the team
    ``Settings.json`` decides. An unrecognised value reads as ``observe``: a typo
    must neither authorise proactive work nor silence the report, so it lands in
    the middle mode and names itself as the source.
    """
    if override:
        return override.strip().lower(), "--mode"
    settings = _load_settings(root)
    if PULSE_MODE_KEY not in settings:
        return PULSE_MODE_DEFAULT, f"default: no {PULSE_MODE_KEY} in Settings.json"
    raw = settings[PULSE_MODE_KEY]
    mode = raw.strip().lower() if isinstance(raw, str) else ""
    if mode in PULSE_MODES:
        return mode, f"Settings.json {PULSE_MODE_KEY}"
    return (
        "observe",
        f"Settings.json {PULSE_MODE_KEY} {raw!r} is not one of "
        f"{'/'.join(PULSE_MODES)} - read as observe",
    )


def task_is_inferred(t: dict) -> bool:
    """A task the team inferred rather than one a person asked for.

    The field arrives with the intake change (T-0013); a queue written before it
    has no ``mandate`` and reads as explicit, which is the backward-compatible
    default.
    """
    return t.get("mandate") == "inferred"


def _print_mode_refusals(refused: list, mode: str, source: str) -> None:
    for t in refused:
        basis = t.get("mandate_basis") or "(no basis recorded)"
        print(
            f"- refused {t['id']} [inferred]: accept mode is {mode} ({source}) - "
            f"taking inferred work needs auto; basis: {basis}"
        )


def stale_claims(root: Path, minutes: int | None = None) -> list:
    """Claims whose owner has no live lease and has not updated for the TTL.

    A task's ``updated`` field has day granularity, so it cannot express a
    90-minute lease. Comparing a midnight-based age against the slot TTL made
    every task updated earlier today look abandoned after 01:30; this compares
    whole days instead and stays conservative.
    """
    limit = minutes if minutes is not None else SLOT_TTL_MINUTES
    limit_days = max(1, (max(limit, 0) + 1439) // 1440)
    out = []
    for role, t in iter_tasks(root, statuses=("doing", "selfcheck")):
        if not t.get("claimed_by"):
            continue
        age_days = days_since(t["updated"]) if t.get("updated") else 0
        if find_slot_provider(root, t["claimed_by"]):
            continue
        if age_days >= limit_days:
            out.append((role, t, age_days * 1440))
    return out


LANE_WIP = 2


def _dream_stores_fingerprint(root: Path) -> str:
    import hashlib

    digest = hashlib.sha256()
    watched = {"ShortTerm.md", "LongTerm.md", "MemoryArchive.md", "Lessons.md"}
    paths: list[Path] = []
    knowledge = root / "Knowledge.md"
    if knowledge.exists():
        paths.append(knowledge)
    global_dir = root / "Global"
    if global_dir.is_dir():
        paths.extend(sorted(global_dir.glob("*.md")))
    roles_root = root / "Roles"
    if roles_root.is_dir():
        paths.extend(sorted(p for p in roles_root.glob("*/*.md") if p.name in watched))
    for path in sorted(paths):
        try:
            st = path.stat()
            digest.update(f"{path}:{st.st_ino}:{st.st_mtime_ns}:{st.st_size}\n".encode())
        except OSError:
            continue
    return digest.hexdigest()


def memory_dream_line(root: Path) -> str:
    """One line a pulse or a swarm prints: what the maintenance pass would do.

    The article's "dreaming" is maintenance off the hot path, and a pass nobody
    schedules never runs. This makes the trigger structural - every pulse and every
    swarm wave reports the findings - while the mutation stays explicit
    (`memory dream --apply --by <you>`), so no background process writes the stores.
    """
    import hashlib
    import json

    from . import engine as _engine

    budget_s = getattr(_engine, "DREAM_BUDGET_SECONDS", DREAM_BUDGET_SECONDS)
    tree = _engine.project_of(root)
    head_sha = ""
    if _engine.is_git_repo(tree):
        proc = _engine.run_git(tree, "rev-parse", "--verify", "--quiet", "HEAD")
        if proc.returncode == 0:
            head_sha = proc.stdout.strip()
    today = datetime.date.today().isoformat()
    stores_fp = _dream_stores_fingerprint(root)
    cache_key = hashlib.sha256(f"{head_sha}|{stores_fp}|{today}|{budget_s!r}".encode()).hexdigest()
    cache_path = root / DIR_RUNTIME / "DreamLineCache.json"
    if cache_path.is_file():
        try:
            cached = json.loads(cache_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            cached = None
        if isinstance(cached, dict) and cached.get("key") == cache_key:
            line = cached.get("line")
            if isinstance(line, str) and line:
                return line
    role = ""
    items = _collected(root, role)
    fallback = root if tree.resolve() != root.resolve() else None
    proposals = memorypack.dream(
        items,
        datetime.datetime.now(),
        tree,
        budget_seconds=budget_s,
        fallback_root=fallback,
    )
    duplicates = len(proposals.get("duplicate") or [])
    stale = len(proposals.get("stale") or [])
    contradictions = len(proposals.get("contradiction") or [])
    no_evidence = len(proposals.get("no_evidence") or [])
    deferred = int(proposals.get("deferred") or 0)
    if not (duplicates or stale or contradictions or no_evidence or deferred):
        line = (
            f"# memory: {len(items)} record(s), nothing to consolidate (dream --dry-run is clean)"
        )
    else:
        line = (
            f"# memory: {len(items)} record(s) -> {duplicates} duplicate(s), {stale} stale, "
            f"{contradictions} contradiction(s), {no_evidence} without evidence"
        )
        if deferred:
            line += f", deferred {deferred} by DREAM_BUDGET_SECONDS={budget_s}"
        line += "; `memory dream --apply --by <you>` acts, nothing was written"
    with contextlib.suppress(OSError):
        cache_path.parent.mkdir(parents=True, exist_ok=True)
        atomic_write(cache_path, json.dumps({"key": cache_key, "line": line}, indent=2) + "\n")
    return line


REVIEWER_SCALE_CAP = 8
SCALE_MAX_ADDS = 6
SCALE_PER_ROLE_CAP = 4


def _scale_plan(root: Path) -> list:
    """``(role, count)`` additions that make the WORK bound the wave, not the roster.

    One lane carries ``LANE_WIP`` units, so a role needs ``ceil(ready / LANE_WIP)``
    instances; the review queue is the exception, because one Reviewer lane takes
    one deliverable at a time and cannot be split. The plan is bounded three ways:
    ``SCALE_PER_ROLE_CAP`` per role, ``SCALE_MAX_ADDS`` per wake, and the free
    provider slots (a new lane with no slot would only wait).
    """
    ready = {role: len(_ready_for_role(root, role)) for role in list_roles(root)}
    open_reviews = len(open_review_items(root))
    plan = []
    for role, count in sorted(ready.items()):
        if not count or role == "reviewer":
            continue
        desired = min(max(1, -(-count // LANE_WIP)), SCALE_PER_ROLE_CAP)
        want = desired - len(instances_of(root, role))
        if want > 0:
            plan.append((role, want))
    if open_reviews:
        desired = min(open_reviews, REVIEWER_SCALE_CAP)
        want = desired - len(instances_of(root, "reviewer"))
        if want > 0:
            plan.append(("reviewer", want))
    limits = load_providers(root)
    providers = [prov for prov in limits if prov != "default"]
    if providers:
        free = sum(
            max(cap - len(used_slots(root, prov)), 0)
            for prov, cap in limits.items()
            if prov != "default"
        )
        budget = min(SCALE_MAX_ADDS, free)
    else:
        budget = SCALE_MAX_ADDS
    capped = []
    for role, want in plan:
        take = min(want, budget)
        if take > 0:
            capped.append((role, take))
            budget -= take
        if budget <= 0:
            break
    return capped


def _apply_scale(root: Path, plan: list, by: str) -> list:
    """Add the planned instances through the same path `instance add` uses.

    The added names are the set difference, not the tail of a sorted list: with
    ten or more instances the lexical order puts `Developer-10` before
    `Developer-2`, so a slice would report the wrong lanes.
    """
    from . import engine as _engine

    added: list[str] = []
    for role, count in plan:
        before = set(instances_of(root, role))
        args = argparse.Namespace(
            role=role,
            count=count,
            name="",
            new_role=False,
            under="",
            by=by,
            json=False,
        )
        try:
            _engine._instance_add(root, args)
        except SystemExit:
            print(f"# scale: could not add {count} {role} instance(s); the roster is unchanged")
            continue
        added.extend(name for name in instances_of(root, role) if name not in before)
    return added
