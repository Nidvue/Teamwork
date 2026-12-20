"""Commit identity auditing, message shaping, and primary-checkout dirtiness checks."""

from __future__ import annotations

import re
import subprocess
import textwrap
from collections.abc import Callable
from pathlib import Path

from . import config as _config
from .gitutil import git_timeout, run_git
from .layout import project_of, project_path, work_repo
from .names import (
    ROLE_DISPLAY,
    declared_identity,
    forge_identity,
    malformed_mailbox,
    one_line,
    preset_identity,
    resolve_role,
    role_identity,
)

__all__ = [
    "BOT_IDENTITIES",
    "COMMIT_FIELDS",
    "COMMIT_TYPES",
    "FORGE_BOT_IDENTITIES",
    "GENERATED_PRIMARY_PATHS",
    "LEGACY_AUTHOR_EXEMPT",
    "LEGACY_IDENTITY_BEFORE",
    "LEGACY_IDENTITY_CUTOFF",
    "LEGACY_IDENTITY_REASON",
    "LEGACY_MESSAGE_EXEMPT",
    "_commit_field",
    "_commit_field_value",
    "_git_author",
    "_matches_role_display",
    "_primary_checkout_dirty",
    "_producer_roles",
    "audit_commit_identities",
    "audit_repository",
    "bot_identity",
    "build_commit_message",
    "canonical_identities",
    "commit_style_problem",
    "default_audit_range",
    "forge_committer",
    "guard_committer_identity",
    "legacy_identity_commits",
    "outside_project_domain",
    "rewrite_safe_range",
]

COMMIT_TYPES = (
    "feat",
    "fix",
    "test",
    "docs",
    "design",
    "research",
    "refactor",
    "perf",
    "build",
    "ci",
    "chore",
    "revert",
)

BOT_IDENTITIES = {"dependabot[bot]", "github-actions[bot]", "renovate[bot]"}
FORGE_BOT_IDENTITIES = BOT_IDENTITIES
_RE_BOT_EMAIL = re.compile(
    r"^(?:[0-9]+\+)?(?:dependabot|github-actions|renovate)\[bot\]@users\.noreply\.github\.com$"
)
_RE_FORGE_MERGE_SUBJECT = re.compile(r"^Merge [0-9a-f]{40} into [0-9a-f]{40}$")
_RE_ACTING_ROLE = re.compile(r"^Acting role:\s*(.+?)\s*$", re.MULTILINE)
_RE_ROLE_FIELD = re.compile(r"^Role:\s*(.+?)\s*$", re.MULTILINE)
LEGACY_MESSAGE_EXEMPT: dict[str, str] = {
    "4ea9ef563ad59b7e3699390f1cd7855414bbab88": "published P-0178 archive record with a Developer Role field under the CEO mailbox; on protected main and unrewritable",
    "fdd42a0c968d5298b383d60eb60674a4915e389e": "published P-0178 board render with a Developer Role field under the CEO mailbox; on protected main and unrewritable",
    "8f1439a3317b94842def60816dddaac472715530": "published P29-W0 privacy fix with a Developer Role field under the CEO mailbox; on protected main and unrewritable",
    "e73ae4521817f4f1be93fbbe4aafb03bf43c4cf9": "published P-0178 acceptance record with a Developer Role field under the CEO mailbox; on protected main and unrewritable",
}
LEGACY_AUTHOR_EXEMPT: dict[str, str] = {}

LEGACY_IDENTITY_BEFORE = "36171b884824ed7ef43476fee01343bf9d4a807e"
LEGACY_IDENTITY_CUTOFF = LEGACY_IDENTITY_BEFORE

LEGACY_IDENTITY_REASON = (
    "published before the merge-identity fix; the commits are ancestors of "
    f"{LEGACY_IDENTITY_BEFORE[:12]} on the protected default branch, so they are "
    "not rewritten - every commit after that revision must be a role mailbox"
)

_RE_MERGE_SUBJECT = re.compile(
    r"^(?:"
    r"chore\(merge\):"
    r"|Merge branch '[^']+'(?: into [^\s]+)?"
    r"|Merge commit '[0-9a-f]{7,40}'"
    r")",
    re.IGNORECASE,
)
_RE_FORGE_COMMITTER_EMAIL = re.compile(r"^(?:noreply@github\.com|noreply@gitlab\.com)$")

COMMIT_FIELDS = ("Role", "Producers", "Goal", "Deliverable", "Why", "Status", "Result")
_RE_COMMIT_SUBJECT = re.compile("^(?:" + "|".join(COMMIT_TYPES) + r")\([a-z0-9-]+\): \S")

GENERATED_PRIMARY_PATHS = frozenset(
    {
        "docs/Team/Board.md",
        "docs/Team/Archive.md",
        "docs/Team/AuditManifest.json",
        "docs/Team/AuditManifest.md",
    }
)


def legacy_identity_commits(project: Path, *, before: str | None = None) -> set[str]:
    """Every commit the published boundary exempts, resolved in one git call."""
    boundary = (LEGACY_IDENTITY_BEFORE if before is None else before or "").strip()
    if not boundary:
        return set()
    result = run_git(project, "rev-list", boundary)
    if result.returncode != 0:
        return set()
    return {line.strip() for line in result.stdout.splitlines() if line.strip()}


def bot_identity(name: str, email: str) -> bool:
    """True when the pair is an allowlisted dependency-update bot."""
    return name in BOT_IDENTITIES and _RE_BOT_EMAIL.match(email) is not None


def forge_committer(email: str) -> bool:
    """True when the address is a forge host's own noreply committer stamp."""
    return _RE_FORGE_COMMITTER_EMAIL.match(email) is not None


def outside_project_domain(email: str) -> bool:
    """True when ``email`` is not on the role-mailbox domain or its parent."""
    domain = email.rsplit("@", 1)[-1].strip().lower()
    role_domain = _config.IDENTITY_DOMAIN.strip().lower()
    parent = role_domain.split(".", 1)[-1]
    return domain != role_domain and domain != parent and not domain.endswith("." + parent)


def canonical_identities(project=None) -> dict:
    """email -> display name for every identity the team may commit as."""
    out = {role_identity(role)[1]: role_identity(role)[0] for role in ROLE_DISPLAY}
    preset = preset_identity(project) if project else preset_identity()
    if preset and outside_project_domain(preset[1]):
        out[preset[1]] = preset[0]
    return out


def guard_committer_identity(
    project: Path,
    rev_range: str = "HEAD",
    *,
    legacy_author_exempt: dict[str, str] | None = None,
    legacy_before: str | None = None,
) -> int:
    """Fail when a commit on the default branch carries a non-role committer."""
    author_exempt = LEGACY_AUTHOR_EXEMPT if legacy_author_exempt is None else legacy_author_exempt
    canonical = canonical_identities(project)
    configured = {pair for pair in (declared_identity(project), preset_identity(project)) if pair}
    legacy = legacy_identity_commits(project, before=legacy_before)
    proc = run_git(
        project, "log", "--format=%H%x1f%an%x1f%ae%x1f%cn%x1f%ce%x1f%P%x1f%B%x1e", rev_range
    )
    if proc.returncode != 0:
        tip = rev_range.split("..", 1)[1].strip() if ".." in rev_range else rev_range
        print(
            f"# {rev_range} cannot be read ({proc.stderr.strip()}); "
            f"auditing the tip commit only, the span before it is unmeasurable"
        )
        proc = run_git(
            project,
            "log",
            "--format=%H%x1f%an%x1f%ae%x1f%cn%x1f%ce%x1f%P%x1f%B%x1e",
            "--max-count=1",
            tip or "HEAD",
        )
        rev_range = tip or "HEAD"
        if proc.returncode != 0:
            print(f"teamwork: cannot read {rev_range}: {proc.stderr.strip()}")
            return 2
    problems = []
    seen = 0
    for record in proc.stdout.split("\x1e"):
        record = record.strip("\n")
        if not record:
            continue
        parts = record.split("\x1f")
        if len(parts) < 5:
            continue
        sha, an, ae, cn, ce = parts[0], parts[1], parts[2], parts[3], parts[4]
        subject = parts[6].splitlines()[0] if len(parts) > 6 and parts[6] else ""
        parents = parts[5].split() if len(parts) > 5 and parts[5] else []
        if len(parents) >= 2 and _RE_FORGE_MERGE_SUBJECT.match(subject.strip()):
            print(f"- {sha[:12]} skipped: forge pull-request merge ref")
            continue
        if sha in author_exempt:
            print(f"- {sha[:12]} skipped: legacy author ({author_exempt[sha]})")
            continue
        if sha in legacy:
            print(f"- {sha[:12]} skipped: predates the role-mailbox rule")
            continue
        seen += 1
        bot_author = bot_identity(an, ae)
        if ce in canonical or (cn, ce) in configured:
            continue
        if forge_committer(ce) and (ae in canonical or bot_author):
            continue
        problems.append((sha[:12], an, ae, cn, ce))
    if not problems:
        print(f"# committer guard: {seen} commit(s) in {rev_range} carry no foreign committer")
        return 0
    print(f"# committer guard: {len(problems)} commit(s) in {rev_range} carry a foreign committer")
    for sha, an, ae, cn, ce in problems:
        print(f"- {sha} FAIL committer {cn} <{ce}> (author {an} <{ae}>)")
    print(
        "# A host merge button (squash or rebase) writes the signed-in account into "
        "the commit it creates, and the privacy gate fails on that personal mailbox "
        "in the history."
    )
    print(
        "# Repair: merge locally as the reviewing role and push - "
        "`teamwork.py pr merge --pr <id> --by <reviewer>` commits as a role "
        "mailbox. To repair an existing commit, amend it to a role mailbox, prove "
        "its tree is byte-identical, and push it with --force-with-lease."
    )
    return 1


def audit_repository(root: Path, args) -> Path:
    """The repository whose history ``identity --audit`` must read."""
    if getattr(args, "project", None):
        return project_path(args)
    here = Path.cwd().resolve()
    result = run_git(here, "rev-parse", "--show-toplevel")
    if result.returncode == 0 and result.stdout.strip():
        return Path(result.stdout.strip()).resolve()
    return work_repo(root, here)


def default_audit_range(project: Path) -> str:
    if run_git(project, "rev-parse", "--verify", "--quiet", "origin/main").returncode == 0:
        return "origin/main..HEAD"
    if run_git(project, "rev-parse", "--verify", "--quiet", "HEAD~1").returncode == 0:
        return "HEAD~1..HEAD"
    return "HEAD"


def rewrite_safe_range(project: Path, rev_range: str) -> str:
    """Narrow ``A..B`` to ``B`` when ``A`` no longer exists, and say so."""
    if ".." not in rev_range:
        return rev_range
    base = rev_range.split("..", 1)[0].strip()
    if not base or base.startswith("-"):
        return rev_range
    if run_git(project, "cat-file", "-e", f"{base}^{{commit}}").returncode == 0:
        return rev_range
    print(
        f"# {base[:12]} is not an ancestor of this clone (history rewrite): "
        f"auditing the tip only, the span before it is unmeasurable"
    )
    tip = rev_range.split("..", 1)[1].strip() or "HEAD"
    if run_git(project, "rev-parse", "--verify", "--quiet", f"{tip}^").returncode != 0:
        return tip
    return f"{tip}^..{tip}"


def _matches_role_display(name: str, canonical_display: str) -> bool:
    """A role mailbox may display its role spaced or run together."""
    return name.replace(" ", "") == canonical_display.replace(" ", "")


def audit_commit_identities(
    project: Path,
    rev_range: str,
    strict_authors: bool = False,
    *,
    legacy_author_exempt: dict[str, str] | None = None,
    legacy_message_exempt: dict[str, str] | None = None,
    legacy_before: str | None = None,
) -> int:
    """Fail when a commit is not authored and committed by the acting role."""
    author_exempt = LEGACY_AUTHOR_EXEMPT if legacy_author_exempt is None else legacy_author_exempt
    message_exempt = (
        LEGACY_MESSAGE_EXEMPT if legacy_message_exempt is None else legacy_message_exempt
    )
    print(f"# Repository read: {project}")
    if rev_range.startswith("-"):
        print(f"teamwork: invalid revision range {rev_range!r}")
        return 2
    rev_range = rewrite_safe_range(project, rev_range)
    proc = run_git(
        project, "log", "--format=%H%x1f%an%x1f%ae%x1f%cn%x1f%ce%x1f%P%x1f%B%x1e", rev_range
    )
    if proc.returncode != 0:
        print(f"teamwork: cannot read {rev_range}: {proc.stderr.strip()}")
        return 2
    canonical = canonical_identities(project)
    legacy = legacy_identity_commits(project, before=legacy_before)
    operator = preset_identity(project)
    account = forge_identity(project)
    problems = []
    seen = 0
    print(f"# Commit identity audit ({rev_range})")
    for record in proc.stdout.split("\x1e"):
        record = record.strip("\n")
        if not record:
            continue
        parts = record.split("\x1f")
        if len(parts) < 6:
            continue
        sha, an, ae, cn, ce = parts[:5]
        parents = parts[5].split()
        body = parts[6] if len(parts) > 6 else ""
        subject = body.splitlines()[0] if body else ""
        short = sha[:12]
        if len(parents) >= 2 and _RE_FORGE_MERGE_SUBJECT.match(subject.strip()):
            print(f"- {short} skipped: forge pull-request merge ref")
            continue
        seen += 1
        reasons = []
        if sha in author_exempt:
            print(f"- {short} skipped: legacy author ({author_exempt[sha]})")
            continue
        if sha in legacy:
            print(f"- {short} skipped: predates the role-mailbox rule ({LEGACY_IDENTITY_REASON})")
            continue
        if bot_identity(an, ae) and ae not in canonical:
            print(f"- {short} ok: bot {an}")
            continue
        if malformed_mailbox(ae) or malformed_mailbox(ce):
            reasons.append(
                f"malformed identity: author <{ae}>, committer <{ce}> - a value that "
                "is not an email address is a redaction placeholder, not an outside "
                "contributor"
            )
            problems.append((short, reasons))
            for reason in reasons:
                print(f"- {short} FAIL {an} <{ae}>: {reason}")
            continue
        expected = canonical.get(ae)
        is_operator = operator is not None and (ae, an) == (operator[1], operator[0])
        if expected is None and is_operator:
            expected = an
        if expected is None:
            team_domain = ae.lower().endswith("@" + _config.IDENTITY_DOMAIN.lower())
            if not strict_authors and not team_domain and an not in BOT_IDENTITIES:
                print(f"- {short} skipped: external contributor {an} <{ae}>")
                continue
            reasons.append(f"not a role mailbox: {ae}")
        elif not is_operator and not _matches_role_display(an, expected):
            reasons.append(f"display name {an!r} does not match role {expected!r}")
        is_forge_committer = (
            expected is not None and _RE_FORGE_COMMITTER_EMAIL.match(ce) is not None
        )
        host_stamped = (
            expected is not None and account is not None and (ce, cn) == (account[1], account[0])
        )
        landing_role = canonical.get(ce) if ce in canonical and (ce != ae or cn != an) else None
        if (
            (ce != ae or cn != an)
            and not is_forge_committer
            and not host_stamped
            and landing_role is None
        ):
            reasons.append(f"committer {cn} <{ce}> differs from author {an} <{ae}>")
        match = _RE_ACTING_ROLE.search(body)
        if not match:
            match = _RE_ROLE_FIELD.search(body)
            if match:
                fallback_role = resolve_role(match.group(1))
                if not is_operator and not _matches_role_display(
                    an, role_identity(fallback_role)[0]
                ):
                    reasons.append(f"'Role: {match.group(1)}' does not match author {an!r}")
                    match = None
        elif not is_operator and not _matches_role_display(match.group(1), an):
            reasons.append(f"'Acting role: {match.group(1)}' does not match author {an!r}")
        if reasons and sha in message_exempt:
            print(f"- {short} ok {an} <{ae}> (published exemption: {message_exempt[sha]})")
            continue
        if reasons:
            problems.append((short, reasons))
            for reason in reasons:
                print(f"- {short} FAIL {an} <{ae}>: {reason}")
        elif landing_role is not None:
            print(f"- {short} ok {an} <{ae}> (landed by {landing_role})")
        elif is_forge_committer:
            print(f"- {short} ok {an} <{ae}> (forge committer {ce})")
        elif sha in message_exempt:
            print(f"- {short} ok {an} <{ae}> (legacy message exemption)")
        else:
            print(f"- {short} ok {an} <{ae}>")
    print(f"# commits: {seen} | problems: {len(problems)}")
    return 1 if problems else 0


def _commit_field_value(body: str, label: str) -> str | None:
    """One field's value from a commit body, continuation lines included."""
    lines = body.splitlines()
    for index, line in enumerate(lines):
        if not line.startswith(f"{label}:"):
            continue
        parts = [line[len(label) + 1 :]]
        for follow in lines[index + 1 :]:
            if any(follow.startswith(f"{other}:") for other in COMMIT_FIELDS):
                break
            parts.append(follow)
        return "\n".join(parts).strip()
    return None


def commit_style_problem(subject: str, body: str, parent_count: int) -> str:
    """Why a commit message is off the canonical shape, or ``""`` when it fits."""
    subject = (subject or "").strip()
    problems = []
    if len(subject) > 72:
        problems.append(f"subject is {len(subject)} characters, the cap is 72")
    if parent_count > 1:
        if not subject.startswith("chore(merge): "):
            problems.append("a merge subject must start 'chore(merge): '")
    elif not _RE_COMMIT_SUBJECT.match(subject):
        problems.append("subject must be '<type>(<area>): <summary>'")
    for label in COMMIT_FIELDS:
        value = _commit_field_value(body, label)
        if value is None:
            problems.append(f"missing field '{label}:'")
        elif not value:
            problems.append(f"empty field '{label}:'")
    return "; ".join(problems)


def _commit_field(label: str, value: str, width: int = 76) -> list:
    """One field of a commit message, wrapped on its own indent."""
    text = one_line(value or "").strip()
    if not text:
        text = "not recorded at this revision"
    return textwrap.wrap(
        text,
        width=width,
        initial_indent=f"{label}: ",
        subsequent_indent="  ",
        break_long_words=False,
        break_on_hyphens=False,
    )


def _producer_roles(value: str, fallback: str) -> str:
    """The producers as role names, never as instances."""
    names = []
    for raw in (value or fallback).replace(";", ",").split(","):
        token = raw.strip()
        if not token:
            continue
        try:
            name = role_identity(token)[0]
        except Exception:
            name = token
        if name not in names:
            names.append(name)
    return ", ".join(names) or fallback


def build_commit_message(role: str, meta: dict) -> str:
    """The message a commit carries: the subject line and its seven fields."""
    typ = (meta.get("type") or "chore").lower()
    if typ not in COMMIT_TYPES:
        typ = "chore"
    area = one_line(meta.get("area") or meta.get("task") or role).lower()
    summary = one_line(meta.get("deliverable") or meta.get("goal") or "update")
    prefix = f"{typ}({area}): "
    summary = summary[: max(0, 72 - len(prefix))]
    subject = prefix + summary
    if len(prefix) >= 72:
        subject = subject[:72]
    name = role_identity(role)[0]
    lines = [subject, ""]
    values = {
        "Role": name,
        "Producers": _producer_roles(meta.get("producers") or "", name),
        "Goal": meta.get("goal") or summary,
        "Deliverable": meta.get("deliverable") or "",
        "Why": meta.get("why") or "",
        "Status": meta.get("status") or "",
        "Result": meta.get("result") or "",
    }
    for label in COMMIT_FIELDS:
        lines.extend(_commit_field(label, values[label]))
    return "\n".join(lines) + "\n"


def _git_author(project: Path, env: dict) -> tuple:
    """(name, email) git would author a commit with in ``env``, or ("", "")."""
    r = subprocess.run(
        ["git", "-C", str(project), "var", "GIT_AUTHOR_IDENT"],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=git_timeout(),
        env=env,
    )
    match = re.match(r"^(.*?) <(.*?)> ", r.stdout.strip()) if r.returncode == 0 else None
    return (match.group(1), match.group(2)) if match else ("", "")


def _primary_checkout_dirty(
    root: Path,
    project: Path,
    *,
    project_of_fn: Callable[[Path], Path] | None = None,
    run_git_fn: Callable | None = None,
) -> list[str]:
    """Uncommitted lane edits in the primary checkout while committing from a worktree."""
    primary_fn = project_of if project_of_fn is None else project_of_fn
    git_fn = run_git if run_git_fn is None else run_git_fn
    primary = primary_fn(root).resolve()
    if primary == Path(project).resolve():
        return []
    result = git_fn(primary, "status", "--porcelain")
    return [
        path
        for line in result.stdout.splitlines()
        if line.strip()
        for path in [line[3:]]
        if path not in GENERATED_PRIMARY_PATHS
    ]
