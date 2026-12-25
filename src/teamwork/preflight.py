"""Preflight evaluator, gate identity, and undo-class checks.

Extracted from ``teamwork.commands.review`` and ``teamwork.engine`` so the
mechanical gate layer has no module-scope cycle with ``engine`` or command
modules.
"""

from __future__ import annotations

import contextlib
import io
import json
import os
import re
import shlex
import subprocess
from pathlib import Path

from . import board as boardlib
from . import grades
from .commit_identity import commit_style_problem
from .config import DEFAULT_BASE, DIR_DOCS
from .features import _feature_gate, merged_feature_records
from .gitutil import patch_id
from .layout import roles_dir
from .ledger import _ledger_key, ledger_path, ledger_signatures_path
from .names import git_identity_args, resolve_role
from .records import open_records


def _eng():
    from . import engine

    return engine


__all__ = [
    "BOARD_ANCHORS",
    "GATE_SHELL_METACHARACTERS",
    "GATE_SURFACES",
    "PREFLIGHT_BOARD_PATH",
    "PREFLIGHT_DIGEST_CHECKS",
    "PREFLIGHT_FAIL",
    "PREFLIGHT_GATE_TIMEOUT",
    "PREFLIGHT_OK",
    "PREFLIGHT_ORDER",
    "PREFLIGHT_SETTINGS_KEY",
    "PREFLIGHT_UNVERIFIED",
    "PREFLIGHT_WARN",
    "PreflightCheck",
    "PreflightResult",
    "SLICE_BUDGETS",
    "_RE_EVIDENCE_REV",
    "_RE_PREFLIGHT_DIGEST",
    "_RE_SUPERSEDED_REV",
    "_UNDO_RANK",
    "_board_problems",
    "_closed_paths_for_task",
    "_conflict_note",
    "_gate_argv",
    "_gate_tree",
    "_gate_tree_label",
    "_ledger_gate",
    "_merge_tree_conflicts",
    "_names_rev",
    "_owned_by",
    "_preflight_board",
    "_preflight_branch",
    "_preflight_commitstyle",
    "_preflight_evidence",
    "_preflight_features",
    "_preflight_files",
    "_preflight_gate",
    "_preflight_gateid",
    "_preflight_identity",
    "_preflight_mergeable",
    "_preflight_slice",
    "_preflight_tree",
    "_preflight_undo",
    "_print_preflight",
    "_queues_initialised",
    "_replace_check",
    "_rev_commit_exists",
    "_rev_count",
    "_rev_reachable",
    "_same_patch_revs",
    "_settings_problem",
    "_settings_string",
    "_soften_behind_branch",
    "_split_command_tokens",
    "_superseded_revs",
    "_task_undo_class",
    "_undo_entries",
    "authorized_reason",
    "gate_identity",
    "merge_tree_probe",
    "run_preflight",
]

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


def _settings_string(root: Path, key: str) -> str:
    """A string policy value from the team ``Settings.json``, or "" when unset."""
    import json

    from . import engine as _engine

    path = _engine.providers_path(root)
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return ""
    if not isinstance(data, dict):
        return ""
    value = data.get(key)
    return value.strip() if isinstance(value, str) else ""


def _settings_problem(root: Path) -> str:
    """Why the team Settings.json cannot be trusted, or "" when it is fine.

    A missing file is a new workspace; an existing file that does not parse is a
    merge marker, a partial write or a crash, and treating it as "no gate" turns
    the evaluator off for every lane silently.
    """
    import json

    from . import engine as _engine

    path = _engine.providers_path(root)
    if not path.exists():
        return ""
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        return f"the settings file {path} is unreadable: {exc}"
    if not isinstance(data, dict):
        return f"the settings file {path} is not a JSON object"
    return ""


GATE_SURFACES = (
    "Makefile",
    "pyproject.toml",
    "scripts/check_comments.py",
    "src/teamwork/grades.py",
    "src/teamwork/preflight.py",
    "src/teamwork/commands/review.py",
)


def gate_identity(root: Path, tree: Path) -> tuple[str, str]:
    """The evaluator's fingerprint: the gate command and the files that define it.

    The task file lives in the same writable tree as ``Settings.json``, so the value
    a task froze is not enough on its own - an agent could rewrite both. The ledger
    records the fingerprint at branch start, and this function re-derives it from
    the tree under test so a moved evaluator is visible to the gate.
    """
    import hashlib

    command = _settings_string(root, PREFLIGHT_SETTINGS_KEY)
    if not command:
        return "", ""
    normalized = " ".join(command.split())
    digest = hashlib.sha256()
    digest.update(normalized.encode("utf-8"))
    for surface in GATE_SURFACES:
        digest.update(surface.encode("utf-8"))
        try:
            digest.update((tree / surface).read_bytes())
        except OSError:
            digest.update(b"")
    return "PFG-" + digest.hexdigest()[:12], normalized


def _rev_commit_exists(project: Path, rev: str) -> bool:
    """Whether ``rev`` names a COMMIT here - the evidence gate's one question.

    ``cat-file -e`` on the bare name accepts a blob or a tree, so the ``^{commit}``
    peel is what makes a reachable *blob* stop looking like a reachable revision.
    """
    if not rev or rev.startswith("-"):
        return False
    return _eng().run_git(project, "cat-file", "-e", f"{rev}^{{commit}}").returncode == 0


def _rev_count(project: Path, rev_range: str) -> int:
    """Commits in ``rev_range``, or 0 when git cannot count them."""
    proc = _eng().run_git(project, "rev-list", "--count", rev_range)
    try:
        return int(proc.stdout.strip())
    except ValueError:
        return 0


def _merge_tree_conflicts(stdout: str) -> list:
    """The conflicted paths from ``git merge-tree --write-tree --name-only``.

    Line 1 is the merged tree's oid and the paths follow until a blank line, after
    which git reports informational messages ("Auto-merging ..."). Reading the
    whole output would report a message as a path.
    """
    paths = []
    for line in stdout.splitlines()[1:]:
        line = line.strip()
        if not line or line.startswith(("CONFLICT", "Auto-merging", "Merge ")):
            break
        paths.append(line)
    return paths


def merge_tree_probe(project: Path, base: str, branch: str) -> tuple:
    """``git merge-tree --write-tree <base> <branch>``: (exit, command, paths, detail).

    One probe for the author's preflight, the Reviewer's verdict and the merge
    itself. A pass must never precede a merge that cannot happen, and three
    implementations of that probe would be three answers to one question.

    ``paths`` is filled only for exit 1, which is git saying "this conflicts"; any
    other non-zero exit means the probe could not answer (git < 2.38, an unknown
    revision), and ``detail`` carries git's first line so the caller can say why.
    """
    proc = _eng().run_git(project, "merge-tree", "--write-tree", "--name-only", base, branch)
    measured = f"git merge-tree --write-tree {base} {branch}"
    paths = _merge_tree_conflicts(proc.stdout) if proc.returncode == 1 else []
    detail = ""
    if proc.returncode not in (0, 1):
        lines = (proc.stderr or proc.stdout).strip().splitlines()
        detail = lines[0] if lines else ""
    return proc.returncode, measured, paths, detail


def _conflict_note(code: int, measured: str, paths: list, detail: str) -> str:
    """The one-line measurement of a failed probe, naming the paths when git knew them."""
    if paths:
        return f"{measured} -> CONFLICT in " + ", ".join(paths)
    return f"{measured} -> exit {code} ({detail or 'no output'})"


def _preflight_branch(project: Path, base: str, branch: str, role: str) -> PreflightCheck:
    """Branch and base exist, and the branch carries exactly one commit over the base.

    One commit is the target because a review reads one change-set; a second commit
    is a warning (reviewable once squashed), while a branch that is *behind* the
    base is a failure - that is the eleven-in-43 "branch not mergeable" class, and
    the author can always fix it before the review.

    A task with NO branch is a warning, not a failure: a task may legitimately carry
    no code (a verdict, a records pass, a research note - `pr open` is optional and
    a review can pass a task with no diff), so failing here would refuse the shipped
    flow and teach every lane to `--force` on its first day, which is the opposite of
    what this gate is for. A branch that is NAMED but missing locally is still a
    failure: the task points at work nobody can read.
    """
    name = "branch"
    rebase = "git " + " ".join(git_identity_args(role)) + f" rebase {base}"
    if not branch:
        return PreflightCheck(
            name,
            PREFLIGHT_WARN,
            "the task names no branch, so there is no revision to compare",
            f"teamwork.py branch start --agent {role} --task <T-id>   # if this task carries code",
        )
    if not _eng().branch_exists(project, branch):
        return PreflightCheck(
            name,
            PREFLIGHT_FAIL,
            f"no branch {branch!r} in this repository",
            f"teamwork.py branch start --agent {role} --task <T-id>",
        )
    if not _rev_commit_exists(project, base):
        return PreflightCheck(
            name,
            PREFLIGHT_FAIL,
            f"the base {base!r} is not a commit here, so the branch cannot be compared",
            f"fetch it, or create it at the revision you branched from: git branch {base} <rev>",
        )
    behind = _rev_count(project, f"{branch}..{base}")
    if behind:
        return PreflightCheck(
            name,
            PREFLIGHT_FAIL,
            f"{branch} is {behind} commit(s) behind {base}: main has moved since"
            " the branch started",
            f"{rebase}   # then re-run preflight",
        )
    ahead = _rev_count(project, f"{base}..{branch}")
    if ahead == 0:
        return PreflightCheck(
            name,
            PREFLIGHT_FAIL,
            f"{branch} carries no commit over {base}: there is nothing to review",
            f"teamwork.py commit --role {role} --task <T-id> ...",
        )
    if ahead > 1:
        return PreflightCheck(
            name,
            PREFLIGHT_WARN,
            f"{ahead} commits over {base} (the target is one)",
            f"{rebase} --interactive   # squash to one coherent change-set",
        )
    return PreflightCheck(name, PREFLIGHT_OK, f"1 commit over {base} on {branch}")


def _preflight_identity(project: Path, base: str, branch: str, role: str) -> PreflightCheck:
    """Every commit over the base is authored AND committed by an accepted identity.

    This is `teamwork.py identity --audit --range <base>..<branch>` - the same
    function CI runs - so the author sees the failure the Reviewer's own gate would
    raise instead of a second implementation of the same rule.
    """
    from . import engine as _engine

    name = "identity"
    captured = io.StringIO()
    with contextlib.redirect_stdout(captured):
        code = _engine.audit_commit_identities(project, f"{base}..{branch}")
    output = captured.getvalue()
    measured = ""
    for line in reversed(output.splitlines()):
        counts = re.match(r"# commits: (\d+) \| problems: (\d+)", line)
        if counts:
            measured = f"{counts.group(1)} commit(s), {counts.group(2)} problem(s)"
            break
    if code == 0:
        return PreflightCheck(name, PREFLIGHT_OK, measured or "0 problems")
    problems = [line.lstrip("- ") for line in output.splitlines() if " FAIL " in line]
    return PreflightCheck(
        name,
        PREFLIGHT_FAIL,
        "identity --audit "
        + f"{base}..{branch} -> exit {code}: "
        + "; ".join(problems[:3] or ["see teamwork.py identity --audit"]),
        f"commit with `teamwork.py commit --role {role} ...` so the author and the "
        "committer are one accepted identity",
    )


def _rev_reachable(project: Path, sha: str) -> bool:
    """True when some ref contains ``sha``, so a reader can check it out."""
    result = _eng().run_git(project, "for-each-ref", "--contains", sha)
    return result.returncode == 0 and bool(result.stdout.strip())


def _preflight_evidence(
    project: Path, task: dict, extra_text: str = "", head_rev: str = ""
) -> PreflightCheck:
    """Every ``@<sha>`` in the task's evidence and self-check note is a real commit.

    A claim bound to a revision nobody can check out is not evidence, and it is one
    of the four classes a Reviewer has already failed a deliverable for. Existing is
    not enough: a rebase can leave the commit in the object store while no ref
    contains it, so the reader cannot check it out.

    ``extra_text`` is the note `selfcheck` is ABOUT TO store, including its
    ``--test`` line: the stored ``self_note`` is only written after this runs, so
    without it a self-check whose ``--test`` names a missing revision is the one
    text this gate never reads - and the digest it records then certifies a
    measurement nobody can reproduce.

    The newest note and the task evidence must name the branch head: a self-check
    that measured an older revision is refused, because the tree moved after the run
    and its counts no longer reproduce. A record naming both an old and the head (a
    repro's before/after) passes; one naming no revision is left to the Reviewer.
    A named revision that carries the **same patch** as the head against the task's
    base is the head for this purpose: a rebase, a restack or a `--amend` that only
    moves the commit leaves the diff byte-identical, so the run reproduces and
    re-running it would only re-measure the same change at a new SHA.

    The note is append-only, so the LAST segment is the only authoritative one: an
    earlier round's ``--test`` line names the revision that round measured, and a
    rewrite legitimately removes it. Reading the whole history would make every
    amendment after a self-check permanently red, so only the newest segment is
    checked. A revision the newest text itself marks ``superseded`` is accepted too:
    a record may say "@<old> superseded by @<new>" and the old commit is then
    allowed to be gone from every ref, because the marker is the record's own
    statement that nobody should check it out.
    """
    name = "evidence"
    latest = (task.get("self_note", "") or "").split(" || ")[-1]
    digest = _RE_PREFLIGHT_DIGEST.sub("", task.get("evidence", ""))
    note = _RE_PREFLIGHT_DIGEST.sub("", extra_text or latest)
    superseded = _superseded_revs(digest) | _superseded_revs(note)
    evidence_revs = sorted({m.lower() for m in _RE_EVIDENCE_REV.findall(digest)} - superseded)
    note_revs = sorted(
        {m.lower() for m in _RE_EVIDENCE_REV.findall(note)} - superseded - set(evidence_revs)
    )
    named = sorted(set(evidence_revs) | set(note_revs))
    if not named:
        return PreflightCheck(name, PREFLIGHT_OK, "the task names no @<rev> revision yet")

    base = (task.get("base") or "").strip() or DEFAULT_BASE
    equivalent = _same_patch_revs(project, base, named, head_rev)

    evidence_missing = [
        sha
        for sha in evidence_revs
        if sha not in equivalent and not _rev_commit_exists(project, sha)
    ]
    evidence_dangling = [
        sha
        for sha in evidence_revs
        if sha not in equivalent
        and sha not in evidence_missing
        and not _rev_reachable(project, sha)
    ]
    note_missing = [
        sha for sha in note_revs if sha not in equivalent and not _rev_commit_exists(project, sha)
    ]
    note_dangling = [
        sha
        for sha in note_revs
        if sha not in equivalent and sha not in note_missing and not _rev_reachable(project, sha)
    ]

    problems = []
    if evidence_dangling:
        problems.append(
            "the task evidence names "
            + ", ".join(f"@{sha}" for sha in evidence_dangling[:5])
            + ", which no ref contains (a rebase, amend or reset removed it)"
        )
    if evidence_missing:
        problems.append(
            "the task evidence names "
            + ", ".join(f"@{sha}" for sha in evidence_missing[:5])
            + ", which is not a commit in this repository"
        )
    if note_missing:
        problems.append(
            "the stored self-check names "
            + ", ".join(f"@{sha}" for sha in note_missing[:5])
            + ", which is not a commit in this repository"
        )
    if note_dangling:
        problems.append(
            "the stored self-check names "
            + ", ".join(f"@{sha}" for sha in note_dangling[:5])
            + ", which no ref contains after a rewrite"
        )
    if evidence_dangling or evidence_missing:
        return PreflightCheck(
            name,
            PREFLIGHT_FAIL,
            "; ".join(problems),
            "re-point the evidence at the revision you measured now: git log --oneline -5,"
            " then task set <role> <T-id> --evidence '<cmd> @<sha> -> <result>'",
        )
    if note_dangling or note_missing:
        return PreflightCheck(
            name,
            PREFLIGHT_FAIL,
            "; ".join(problems),
            "refresh the note: selfcheck <agent> <T-id> --by <you> --note '<what you"
            " re-read>' --test '<cmd> @<current-rev> -> <result>'; if the revision was"
            " rewritten away on purpose, name it in the new note as"
            " '@<old> superseded by @<current-rev>' and the gate stops checking it",
        )
    if head_rev and named and not any(_names_rev(head_rev, sha) for sha in named):
        if not equivalent:
            return PreflightCheck(
                name,
                PREFLIGHT_FAIL,
                "the record names "
                + ", ".join(f"@{sha}" for sha in named[:5])
                + f", but the branch head is @{head_rev[:7]}: the tree moved after the run",
                "re-run the command at the head and record it: selfcheck <agent> <T-id> --by "
                f"<you> --note '<what you re-read>' --test '<cmd> @{head_rev[:7]} -> <result>'",
            )
    shown = ", ".join(f"@{sha}" for sha in named[:5])
    detail = f"{len(named)} evidence revision(s) reachable: {shown}"
    if superseded:
        accepted = ", ".join(f"@{sha}" for sha in sorted(superseded)[:5])
        detail += f"; {len(superseded)} marked superseded and not checked: {accepted}"
    if equivalent:
        moved = ", ".join(f"@{sha}" for sha in sorted(equivalent)[:3])
        detail += (
            f"; {moved} carries the same patch as the head @{head_rev[:7]}"
            " (a rebase moves the commit, not the change)"
        )
    return PreflightCheck(name, PREFLIGHT_OK, detail)


def _same_patch_revs(project: Path, base: str, named: list, head: str) -> set:
    """The named revisions whose diff against ``base`` is the head's own patch.

    This is the one way a record may name a revision other than the head and still
    pass the evidence gate: a rebase, a restack or a reword leaves the branch's own
    diff byte-identical, so the run reproduces and re-running it would only measure
    the same change at a new SHA. Equivalence is also what lets such a revision be
    unreachable - a rebase removes it from every ref, which is otherwise a fail.

    Anything git cannot answer - no head, an unknown base, an empty diff, a missing
    ``patch-id`` - answers the empty set, so the gate stays fail-closed.
    """
    if not head or not base or not _rev_commit_exists(project, base):
        return set()
    unique = list(dict.fromkeys(sha.strip().lower() for sha in named if sha and sha.strip()))
    candidates = [
        sha
        for sha in unique
        if not _names_rev(head, sha)
        and _rev_commit_exists(project, sha)
        and _eng().run_git(project, "merge-base", "--is-ancestor", sha, base).returncode != 0
    ]
    if not candidates:
        return set()
    target = patch_id(project, base, head)
    if not target:
        return set()
    return {sha for sha in candidates if patch_id(project, base, sha) == target}


def _names_rev(head: str, sha: str) -> bool:
    """True when ``sha`` (short or full) is the commit ``head`` (full)."""
    head = (head or "").strip().lower()
    sha = (sha or "").strip().lower()
    if not head or not sha:
        return False
    return head == sha or (len(sha) >= 4 and head.startswith(sha))


def _superseded_revs(text: str) -> set:
    """Revisions a record deliberately marks ``superseded``, so a rewrite may drop them."""
    found = set()
    for match in _RE_SUPERSEDED_REV.finditer(text or ""):
        sha = match.group(1) or match.group(2)
        if sha:
            found.add(sha.lower())
    return found


def _preflight_mergeable(project: Path, base: str, branch: str, role: str) -> PreflightCheck:
    """``git merge-tree --write-tree <base> <branch>`` is clean, or names the conflict.

    This is the probe a Reviewer's pass runs before it records a verdict: a pass
    that precedes an impossible merge leaves the work unlanded behind a green
    verdict. It is fail-closed - a git too old to answer is a failure, never a pass.
    """
    name = "mergeable"
    code, measured, paths, detail = merge_tree_probe(project, base, branch)
    if code == 0:
        return PreflightCheck(name, PREFLIGHT_OK, f"{measured} -> clean")
    if code != 1:
        return PreflightCheck(
            name,
            PREFLIGHT_FAIL,
            f"{measured} -> exit {code} ({detail or 'no output'})"
            ": mergeability cannot be proved here; git >= 2.38 is required",
            "upgrade git: a probe that cannot answer is a failure, never a pass",
        )
    return PreflightCheck(
        name,
        PREFLIGHT_FAIL,
        _conflict_note(code, measured, paths, detail),
        "git " + " ".join(git_identity_args(role)) + f" rebase {base}   # resolve, commit,"
        " re-run preflight",
    )


def _queues_initialised(root: Path) -> bool:
    """Whether `init` has left a queue behind: an empty queue is not a missing one.

    A fresh `init` creates one empty `TaskQueue.md` per role, so a new project has
    nothing to render yet and the projection of no work is an empty table. Treating
    that as "no task records: run init first" refused the board of a project that
    had just run `init` (T-0007). Only a team tree with no queue at all means the
    command is looking at a project whose queues were never created.
    """
    return any(roles_dir(root).glob("*/TaskQueue.md"))


def _board_problems(root: Path, text: str, baseline: str | None = None) -> list:
    """What is wrong with this Board.md TEXT against the live queues (read-only).

    Shared by `board --check` and `preflight` so the two can never disagree about
    what "the board matches" means; the caller decides whether a missing anchor is
    a usage error (the file on disk) or a finding (a revision under review).
    """
    missing = [anchor for anchor in BOARD_ANCHORS if anchor not in text]
    if missing:
        return ["not a rendered board: missing " + ", ".join(repr(a) for a in missing)]
    try:
        tasks = boardlib.queues(root)
    except ValueError as exc:
        return [f"cannot read the role queues under {roles_dir(root)}: {exc}"]
    if not tasks and not _queues_initialised(root):
        return [f"no task records under {roles_dir(root)}: run `teamwork.py init` first"]
    try:
        return boardlib.problems(tasks, text, root, baseline)
    except (ValueError, StopIteration) as exc:
        return [f"cannot compare this board with the queues: {exc}"]


def _preflight_board(root: Path, project: Path, base: str, branch: str) -> PreflightCheck:
    """The generated board is only red here when THIS branch changed it.

    `docs/Team/Board.md` is a projection of the role queues, and the queues move
    under every lane, so charging an author for drift a sibling caused is the false
    alarm that teaches a team to ignore a gate. When the branch does carry the
    board, the comparison is the renderer's own, against the file at that revision.
    """
    name = "board"
    changed = _eng().run_git(
        project, "diff", "--name-only", f"{base}...{branch}", "--", PREFLIGHT_BOARD_PATH
    )
    if changed.returncode != 0:
        return PreflightCheck(
            name,
            PREFLIGHT_FAIL,
            f"cannot diff {base}...{branch}: {changed.stderr.strip()}",
            "commit both revisions so the branch can be compared",
        )
    if PREFLIGHT_BOARD_PATH not in changed.stdout.split():
        return PreflightCheck(
            name,
            PREFLIGHT_OK,
            f"{branch} does not carry {PREFLIGHT_BOARD_PATH}: the merging Reviewer"
            " renders it, so drift here is not this author's",
        )
    blob = _eng().run_git(project, "show", f"{branch}:{PREFLIGHT_BOARD_PATH}")
    if blob.returncode != 0:
        return PreflightCheck(
            name,
            PREFLIGHT_FAIL,
            f"{branch} removes {PREFLIGHT_BOARD_PATH}",
            "the board is generated output: teamwork.py board --write, then commit it",
        )
    base_blob = _eng().run_git(project, "show", f"{base}:{PREFLIGHT_BOARD_PATH}")
    baseline = base_blob.stdout if base_blob.returncode == 0 else None
    found = _board_problems(root, blob.stdout, baseline)
    if found:
        return PreflightCheck(
            name,
            PREFLIGHT_FAIL,
            f"{PREFLIGHT_BOARD_PATH} on {branch} disagrees with the queues: "
            + " | ".join(found[:4]),
            "teamwork.py board --write   # in this lane's work tree, then commit the render",
        )
    return PreflightCheck(
        name, PREFLIGHT_OK, f"{PREFLIGHT_BOARD_PATH} on {branch} matches the queues"
    )


def _preflight_features(root: Path, project: Path, base: str, branch: str) -> PreflightCheck:
    """The independence rule at the tree this branch would land (13.1, 13.3).

    A lane's own `feature check` reads its own revision and can be green while the
    merged tree is red - the record it collides with may live on another branch -
    so the author's gate measures base's records with this branch's rows folded in.
    No records anywhere is green: a team that has filed no feature has nothing to
    judge.
    """
    name = "features"
    problems = _feature_gate(project, base, branch)
    if not problems:
        records, seen = merged_feature_records(project, base, branch)
        detail = (
            f"no overlaps in {len(open_records(records))} open feature(s) at {base}+{branch}"
            if seen
            else "no feature records at this tree (nothing to judge)"
        )
        return PreflightCheck(name, PREFLIGHT_OK, detail)
    return PreflightCheck(
        name,
        PREFLIGHT_FAIL,
        f"{len(problems)} feature-independence problem(s) at the tree this branch lands: "
        + " | ".join(problem.message for problem in problems[:4]),
        "teamwork.py feature check   # rebase onto the base first: the answer is "
        "dated at your revision",
    )


def _undo_entries(project: Path, base: str, branch: str) -> list:
    """``(path, added, deleted, is_delete)`` rows for one branch, empty when unreadable.

    ``is_delete`` comes from git's own ``--diff-filter=D``, not from ``added == 0``:
    a row that only removes lines still has its file, and treating the two alike
    closed a lane for a one-line config edit.
    """
    if not (branch and _eng().is_git_repo(project) and _eng().branch_exists(project, branch)):
        return []
    diff = _eng().run_git(project, "diff", "--numstat", f"{base}...{branch}")
    if diff.returncode != 0:
        return []
    gone_files = set()
    names = _eng().run_git(project, "diff", "--diff-filter=D", "--name-only", f"{base}...{branch}")
    if names.returncode == 0:
        gone_files = {line.strip() for line in names.stdout.splitlines() if line.strip()}
    entries = []
    for line in diff.stdout.splitlines():
        parts = line.split("\t")
        if len(parts) < 3:
            continue
        added = int(parts[0]) if parts[0].isdigit() else 0
        gone = int(parts[1]) if parts[1].isdigit() else 0
        entries.append((parts[2], added, gone, parts[2] in gone_files))
    return entries


_SKIP_DIRECTIVE_RE = re.compile(
    r"^(?:@(?:pytest\.mark\.(?:skip|skipif|xfail)|unittest\.skip(?:If|Unless)?)\b"
    r"|(?:pytest\.(?:skip|xfail)|(?:test|it|describe)\.skip)\s*\()"
)
_TEST_DEF_RE = re.compile(r"^(?:async\s+)?def\s+test_[A-Za-z0-9_]*\s*\(")


def _is_test_file(rel: str) -> bool:
    norm = rel.replace("\\", "/")
    while norm.startswith("./"):
        norm = norm[2:]
    low = norm.lower()
    if low.startswith("tests/") or "/tests/" in low:
        return True
    name = low.rsplit("/", 1)[-1]
    return bool(re.match(r"^(?:test_[^/]+\.[^/]+|[^/]+_test\.[^/]+)$", name))


def _actor_role_for_tamper_check(branch: str, task: dict | None, role: str) -> str:
    for raw in (
        role,
        str((task or {}).get("role") or ""),
        str((task or {}).get("claimed_by") or ""),
        branch.split("/", 1)[0] if "/" in branch else "",
    ):
        cleaned = raw.strip()
        if cleaned:
            return resolve_role(cleaned)
    return ""


def baseline_test_tampering(
    project: Path,
    base: str,
    branch: str,
    entries: list,
    task: dict | None = None,
    role: str = "",
) -> list[tuple[str, str]]:
    """Detect edits that weaken pre-existing baseline tests or touch evaluator-layer suites."""
    if not base or not branch or not _eng().is_git_repo(project):
        return []
    actor_role = _actor_role_for_tamper_check(branch, task, role)
    findings: list[tuple[str, str]] = []
    for entry in entries:
        path = str(entry[0])
        is_delete = bool(entry[3]) if len(entry) > 3 else False
        if is_delete or not _is_test_file(path):
            continue
        if _eng().run_git(project, "cat-file", "-e", f"{base}:{path}").returncode != 0:
            continue
        low = path.replace("\\", "/").lower()
        is_evaluator_suite = (
            low.startswith("tests/acceptance/")
            or "/tests/acceptance/" in low
            or low.startswith("tests/integration/")
            or "/tests/integration/" in low
        )
        if is_evaluator_suite and actor_role == "developer":
            findings.append((path, f"{path} modifies a pre-existing evaluator test on {base}"))
            continue
        diff = _eng().run_git(project, "diff", "-U0", f"{base}...{branch}", "--", path)
        if diff.returncode != 0:
            continue
        added_skips = 0
        removed_skips = 0
        added_defs = 0
        removed_defs = 0
        for line in diff.stdout.splitlines():
            if line.startswith("+++") or line.startswith("---"):
                continue
            if line.startswith("+"):
                body = line[1:].strip()
                if _SKIP_DIRECTIVE_RE.match(body):
                    added_skips += 1
                if _TEST_DEF_RE.match(body):
                    added_defs += 1
            elif line.startswith("-"):
                body = line[1:].strip()
                if _SKIP_DIRECTIVE_RE.match(body):
                    removed_skips += 1
                if _TEST_DEF_RE.match(body):
                    removed_defs += 1
        if added_skips > removed_skips:
            findings.append((path, f"{path} injects skip/xfail into a pre-existing test on {base}"))
        elif added_defs < removed_defs:
            findings.append(
                (path, f"{path} removes test function(s) from a pre-existing test on {base}")
            )
    return findings


def _task_undo_class(root: Path, project: Path, task: dict) -> tuple:
    """``(class, reason)`` for a task's own branch; ``("", "")`` when it has none."""
    from . import engine as _engine

    base = (task.get("base") or "").strip() or DEFAULT_BASE
    branch = (task.get("branch") or "").strip()
    entries = _engine._undo_entries(project, base, branch)
    if not entries:
        return "", ""
    cls, reason = grades.undo_class(entries)
    from . import policy

    if policy.has_active_policy(project):
        try:
            loaded = policy.load_for(project)
        except (OSError, UnicodeError, ValueError):
            return cls, reason
        protected = sorted(
            path
            for path, _added, _gone, _deleted in entries
            if policy.is_protected_path(loaded, path)
        )
        if protected:
            return "closed", "policy protected path(s): " + ", ".join(protected[:3])
    if cls != "closed":
        tampered = baseline_test_tampering(project, base, branch, entries, task)
        if tampered:
            return "closed", "baseline test tampering: " + "; ".join(
                why for _p, why in tampered[:3]
            )
    return cls, reason


_UNDO_RANK = {"revert": 0, "evidence": 1, "closed": 2}


def _closed_paths_for_task(root: Path, project: Path, task: dict) -> list[str]:
    """Sorted paths on ``task``'s branch that classify as ``closed``."""
    from . import engine as _engine

    base = (task.get("base") or "").strip() or DEFAULT_BASE
    branch = (task.get("branch") or "").strip()
    entries = _engine._undo_entries(project, base, branch)
    if not entries:
        return []
    from . import policy

    loaded = None
    if policy.has_active_policy(project):
        try:
            loaded = policy.load_for(project)
        except (OSError, UnicodeError, ValueError):
            loaded = None
    closed: set[str] = set()
    normal_entries: list = []
    for entry in entries:
        if len(entry) == 3 and isinstance(entry[2], str):
            path = str(entry[1])
            if entry[2] == "closed":
                closed.add(path)
            elif loaded is not None and policy.is_protected_path(loaded, path):
                closed.add(path)
            continue
        normal_entries.append(entry)
        path = str(entry[0])
        if grades.undo_class([entry])[0] == "closed":
            closed.add(path)
        elif loaded is not None and policy.is_protected_path(loaded, path):
            closed.add(path)
    for path, _why in baseline_test_tampering(project, base, branch, normal_entries, task):
        closed.add(path)
    return sorted(closed)


def authorized_reason(root: Path, task: dict) -> str:
    """The latest *signed* CEO authorization for ``task``, else ``""``.

    The task file is writable next to the queue, so a value that exists only in
    ``undo_authorized`` is not an authorization: the ledger is the authority. The
    chain alone is tamper-evident, not authenticating - a role can append a record
    with a recomputed ``prev``/``hash`` - so the selected ``task.authorize`` line
    must also carry a sidecar signature that verifies against the key read from the
    environment (T-0048). A missing key, a missing or stale sidecar entry, a bad
    signature and a reason edited after signing all return ``""``: the gate fails
    closed and never falls back to an unsigned record.
    """
    task_id = str(task.get("id") or "")
    if not task_id:
        return ""
    key = _ledger_key()
    if key is None:
        return ""
    from . import ledgersign

    path = ledger_path(root)
    sig_path = ledger_signatures_path(root)
    if not path.is_file() or not sig_path.is_file():
        return ""
    lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
    entries: dict = {}
    for entry_line in sig_path.read_text(encoding="utf-8", errors="replace").splitlines():
        if not entry_line.strip():
            continue
        try:
            entry = json.loads(entry_line)
        except ValueError:
            return ""
        if isinstance(entry, dict) and isinstance(entry.get("payload"), str):
            entries[entry["payload"]] = entry
    prefix = "closed lane authorized: "
    for index in range(len(lines) - 1, -1, -1):
        raw = lines[index]
        if not raw.strip():
            continue
        try:
            record = json.loads(raw)
        except ValueError:
            continue
        if not isinstance(record, dict):
            continue
        if record.get("action") != "task.authorize" or record.get("target") != task_id:
            continue
        entry = entries.get(raw)
        if entry is None or not ledgersign.verify_line(entry, key):
            return ""
        detail = str(record.get("detail") or "")
        reason = detail[len(prefix) :] if detail.startswith(prefix) else detail
        if " | paths=" in reason:
            reason_text, paths_part = reason.rsplit(" | paths=", 1)
            authorized_paths = {p.strip() for p in paths_part.split(",") if p.strip()}
            current_closed = set(
                _closed_paths_for_task(root, _gate_tree(root, _eng().project_of(root), task), task)
            )
            if not current_closed.issubset(authorized_paths):
                return ""
            return reason_text
        return reason
    return ""


def _preflight_undo(
    root: Path, project: Path, base: str, branch: str, task: dict, role: str = ""
) -> PreflightCheck | None:
    """The lane a score cannot open: sort the diff by how hard it is to undo.

    A confidence score is a number the model produces about itself, and a threshold
    is a number someone can lower on a busy Friday. So the gate asks a different
    question - what does a mistake cost here - and a ``closed`` lane needs a person:
    the CEO's recorded authorization, because the CEO is the only role that may take
    an irreversible action. Only a ``task.authorize`` ledger record counts (T-0046):
    ``undo_authorized`` written into the task file by hand is not an authorization.

    Omitted while the class is ``revert``, so the ordinary report keeps its length;
    ``evidence`` warns, ``closed`` fails until the ledger records the authorization.
    """
    from . import engine as _engine

    entries = _engine._undo_entries(project, base, branch)
    if not entries:
        return None
    cls, reason = grades.undo_class(entries)
    from . import policy

    if policy.has_active_policy(project):
        try:
            loaded = policy.load_for(project)
        except (OSError, UnicodeError, ValueError) as exc:
            return PreflightCheck(
                "undo",
                PREFLIGHT_FAIL,
                f"the repository policy is unreadable: {exc}",
                "fix policy.toml or remove it; a policy that cannot be parsed fail-closes",
            )
        protected = sorted(
            path
            for path, _added, _gone, _deleted in entries
            if policy.is_protected_path(loaded, path)
        )
        if protected:
            cls = "closed"
            reason = "policy protected path(s): " + ", ".join(protected[:3])
    if cls != "closed":
        tampered = baseline_test_tampering(project, base, branch, entries, task, role=role)
        if tampered:
            cls = "closed"
            reason = "baseline test tampering: " + "; ".join(why for _p, why in tampered[:3])
    override = task.get("undo") or ""
    if override in grades.UNDO_CLASSES and _UNDO_RANK.get(override, 0) > _UNDO_RANK.get(cls, 0):
        cls, reason = override, task.get("undo_reason") or reason
    if cls == "revert":
        return None
    authorized = authorized_reason(root, task)
    if cls == "evidence":
        return PreflightCheck(
            "undo",
            PREFLIGHT_WARN,
            f"{cls}: {reason}; a shared surface needs hard evidence, not a summary",
            "cite the strong evidence (a command and its result) in the self-check note",
        )
    if authorized:
        return PreflightCheck("undo", PREFLIGHT_OK, f"{cls}: {reason} - authorized: {authorized}")
    return PreflightCheck(
        "undo",
        PREFLIGHT_FAIL,
        f"{cls}: {reason}; no authorization is recorded in the ledger, "
        "so no verdict can open this lane",
        "the CEO records it: teamwork.py authorize <role> <T-id> --reason "
        "'<why this irreversible change must happen>' --by <CEO instance>",
    )


def _preflight_files(project: Path, base: str, branch: str, task: dict) -> PreflightCheck | None:
    """The swarm file-ownership rule: a lane touches only the files it declared.

    Two lanes editing one file is the collision that costs a merge, and the cheapest
    place to stop it is the author's own gate. Omitted when the task declares no
    ownership, so an undeclared task is not silently forced into a budget it never
    set. A path outside the declared list warns (never fails): a genuine cross-file
    fix names the extra path in the self-check note and the Reviewer judges it.
    """
    declared = [item.strip() for item in str(task.get("files") or "").split(",") if item.strip()]
    if not declared:
        return None
    diff = _eng().run_git(project, "diff", "--name-only", f"{base}...{branch}")
    if diff.returncode != 0:
        return None
    touched = [line.strip() for line in diff.stdout.splitlines() if line.strip()]
    outside = [path for path in touched if not _owned_by(path, declared)]
    if not outside:
        return PreflightCheck(
            "files",
            PREFLIGHT_OK,
            f"{len(touched)} path(s), all within the {len(declared)} declared",
        )
    shown = ", ".join(outside[:4]) + (" +more" if len(outside) > 4 else "")
    return PreflightCheck(
        "files",
        PREFLIGHT_WARN,
        f"{len(outside)} path(s) outside the declared ownership: {shown}",
        "touch only the files this task owns, or declare the extra path with "
        "`task set --files '<a,b>'` and say in the self-check note why it belongs here",
    )


def _owned_by(path: str, declared: list) -> bool:
    """True when a repo-relative path matches a declared file or directory prefix."""
    for item in declared:
        item = item.strip().rstrip("/")
        if not item:
            continue
        if path == item or path.startswith(item + "/"):
            return True
        if any(char in item for char in "*?["):
            import fnmatch

            if fnmatch.fnmatch(path, item):
                return True
    return False


def _preflight_slice(
    project: Path, base: str, branch: str, root: Path, role: str, task: dict
) -> PreflightCheck | None:
    """Warn when this diff is larger than its review profile's slice.

    A warning, never a failure: splitting a task is a scheduling decision, not a
    correctness one. The check is omitted while the diff is inside the budget so
    the ordinary seven-check report stays byte-identical.
    """
    from . import engine as _engine

    diff = _eng().run_git(project, "diff", "--numstat", f"{base}...{branch}")
    if diff.returncode != 0:
        return None
    files = 0
    changed = 0
    for line in diff.stdout.splitlines():
        parts = line.split("\t")
        if len(parts) < 3:
            continue
        files += 1
        for value in parts[:2]:
            if value.isdigit():
                changed += int(value)
    profile_task = dict(task)
    profile_task["base"] = base
    profile, _reason = _engine.review_profile_for(root, role, profile_task)
    _file_budget, line_budget = SLICE_BUDGETS.get(profile, SLICE_BUDGETS["standard"])
    if changed <= line_budget:
        return None
    return PreflightCheck(
        "slice",
        PREFLIGHT_WARN,
        f"{changed} changed lines over {files} file(s) vs the {profile} budget "
        f"of {line_budget}; split the task or record why it cannot be split",
        "split the task into review-sized slices, or say in the self-check note "
        "why it is one coherent change",
    )


GATE_SHELL_METACHARACTERS = "&|;<>\n"


def _split_command_tokens(command: str) -> list[str]:
    if os.name == "nt":
        lexer = shlex.shlex(command, posix=True)
        lexer.whitespace_split = True
        lexer.commenters = ""
        lexer.escape = ""
        return list(lexer)
    return shlex.split(command)


def _gate_argv(command: str) -> list[str] | str:
    """The argv `_preflight_gate` starts, raising `ValueError` for an unquotable one.

    A `PreflightCommand` is a shell line as the docs spell it (`make check`,
    `ruff check . && mypy src`), so a compound command is handed to the host shell:
    `shlex` alone passes `&&` to the first program as an argument, and
    `ruff check . && ...` then exits 2 on a spelling the docs invite (T-0005). A
    single command keeps the no-shell path, so a missing program still reports
    "could not start" instead of a shell's exit 127.

    On Windows the line is returned as one string to be run with `shell=True`,
    never as `["cmd", "/c", command]`: `subprocess` re-quotes a list argument, so
    the quotes in `"C:\\...\\python.exe" -c "print(1)"` reach `cmd.exe` backslash-
    escaped and it looks for a program whose name begins with a quote (T-0094).
    """
    if any(char in command for char in GATE_SHELL_METACHARACTERS):
        if os.name == "nt":
            return command
        return ["/bin/sh", "-c", command]
    return _split_command_tokens(command)


def _gate_tree(root: Path, project: Path, task: dict) -> Path:
    """The tree the gate must run in: the lane's worktree when the task records one.

    The tree a command acts on is its cwd, and a lane that invokes `preflight --run`
    from the main checkout while its work lives in `Runtime/Worktrees/<Instance>/<T-id>`
    measured the wrong tree: a syntax error in the lane passed its own gate (T-0058).
    A recorded worktree that is gone is not a tree to run in, so the checkout wins.
    A store records a path relative to the team root (K-0008), and records written
    before that rule carry the project-relative form, so both are tried; resolving
    either against the process cwd made a lane invoked from anywhere but the
    checkout fall back to the checkout silently (T-0058).
    """
    recorded = (task.get("worktree") or "").strip()
    if recorded:
        stored = Path(recorded)
        candidates = [stored] if stored.is_absolute() else [root / stored, project / stored]
        for tree in candidates:
            if tree.is_dir():
                return tree
    return project


def _gate_tree_label(project: Path, tree: Path) -> str:
    """Which tree the gate ran in, in the shortest form a reader can act on."""
    if tree.resolve() == project.resolve():
        return "the project checkout"
    try:
        return str(tree.resolve().relative_to(project.resolve()))
    except ValueError:
        return str(tree)


def _preflight_gate(
    root: Path, project: Path, run: bool, task: dict | None = None
) -> PreflightCheck:
    """The project's own gate, if it configured one - the skill names no toolchain.

    `--run` is explicit because the command is the project's, not the skill's: a
    preflight that ran `make check` by default would be a language assumption, and
    one that ran it silently would make every self-check pay for a full suite.
    The working directory is the task's own worktree when it records one, never the
    main checkout: a gate that reads a tree other than the revision under review is
    a false green (T-0058), and the detail line names the tree it measured.
    A command this host cannot start is reported as a FAILED gate carrying the
    command and the reason, never raised: a gate nobody can read is a gate that
    taught the lane to skip it (T-0003). The command runs in the tree that holds
    the branch under test, and every line names that tree (T-0058).
    """
    tree = _gate_tree(root, project, task or {})
    where = _gate_tree_label(project, tree)
    name = "gate"
    problem = _settings_problem(root)
    if problem:
        return PreflightCheck(
            name,
            PREFLIGHT_FAIL,
            problem,
            "fix or remove Settings.json; a settings file that cannot be parsed "
            "must never turn the gate off",
        )
    command = _settings_string(root, PREFLIGHT_SETTINGS_KEY)
    if not command:
        return PreflightCheck(
            name,
            PREFLIGHT_UNVERIFIED,
            "UNVERIFIED: no PreflightCommand configured",
            'add "PreflightCommand": "make check" to Settings.json to have preflight'
            " run the project gate",
        )
    if not run:
        return PreflightCheck(
            name,
            PREFLIGHT_UNVERIFIED,
            f"UNVERIFIED: PreflightCommand not run (pass --run): {command}",
        )
    try:
        argv = _gate_argv(command)
    except ValueError as exc:
        return PreflightCheck(name, PREFLIGHT_FAIL, f"PreflightCommand is not quotable: {exc}")
    if not argv:
        return PreflightCheck(name, PREFLIGHT_FAIL, "PreflightCommand is empty")
    if not tree.is_dir():
        return PreflightCheck(
            name,
            PREFLIGHT_FAIL,
            f"{command} -> the tree to measure is missing: {tree}",
            "recreate it: teamwork.py branch start --agent <you> --task <T-id>",
        )
    from . import engine as _engine
    from .io import killable_run

    timeout = _engine.PREFLIGHT_GATE_TIMEOUT
    try:
        proc = killable_run(
            argv,
            cwd=tree,
            timeout=timeout,
            shell=isinstance(argv, str),
        )
    except subprocess.TimeoutExpired:
        return PreflightCheck(
            name,
            PREFLIGHT_FAIL,
            f"{command} -> no exit in {where}: still running after {timeout}s",
            f"{command}   # a gate that hangs is not a pass; make it finish, then re-run"
            " preflight --run",
        )
    except OSError as exc:
        return PreflightCheck(
            name,
            PREFLIGHT_FAIL,
            f"{command} -> could not start in {where}: {exc}",
            "install it, or point PreflightCommand at a command this host has"
            "   # then re-run preflight --run",
        )
    if proc.returncode == 0:
        return PreflightCheck(name, PREFLIGHT_OK, f"{command} -> exit 0 in {where}")
    tail = (proc.stdout + proc.stderr).strip().splitlines()[-3:]
    return PreflightCheck(
        name,
        PREFLIGHT_FAIL,
        f"{command} -> exit {proc.returncode} in {where}: " + " / ".join(tail or ["no output"]),
        f"{command}   # then re-run preflight --run",
    )


def _ledger_gate(root: Path, task_id: str) -> str:
    """The evaluator fingerprint the ledger recorded at this task's branch start.

    The task file is writable next to ``Settings.json``, so the task's own ``gate``
    value can be rewritten after the evaluator moves; the hash-chained ledger cannot
    be edited without breaking ``ledger verify``, so it is the authority.
    """
    if not task_id:
        return ""
    for record in reversed(_eng().ledger_read(root)):
        if record.get("action") != "branch.start" or record.get("target") != task_id:
            continue
        match = re.search(r"gate (PFG-[0-9a-f]{12})\s*$", str(record.get("detail") or ""))
        if match:
            return match.group(1)
    return ""


def _preflight_gateid(root: Path, project: Path, task: dict) -> PreflightCheck:
    """The evaluator a task started under must not move while it is being scored.

    The fingerprint is frozen on the task at branch start and in the ledger. The
    ledger is the authority because the task file shares a writable tree with
    ``Settings.json``, so a moved evaluator paired with a rewritten ``gate`` value
    must still fail. A command or gate-defining file that changes mid-task makes
    every later verdict incomparable, so it fails until the CEO records why - the
    same authorization that opens a closed lane.
    """
    name = "gateid"
    tree = _gate_tree(root, project, task)
    problem = _settings_problem(root)
    if problem:
        return PreflightCheck(
            name,
            PREFLIGHT_FAIL,
            problem,
            "fix or remove Settings.json; a settings file that cannot be parsed "
            "must never turn the evaluator off",
        )
    from . import engine as _engine

    frozen = (
        _engine._ledger_gate(root, str(task.get("id") or "")) or (task.get("gate") or "").strip()
    )
    current, command = _engine.gate_identity(root, tree)
    if not frozen and not current:
        return PreflightCheck(
            name, PREFLIGHT_UNVERIFIED, "UNVERIFIED: no PreflightCommand configured"
        )
    if frozen == current:
        return PreflightCheck(name, PREFLIGHT_OK, f"{current} unchanged ({command})")
    if not frozen:
        return PreflightCheck(
            name,
            PREFLIGHT_UNVERIFIED,
            f"UNVERIFIED: {current} is not frozen on the task (branch started before the freeze)",
        )
    authorized = authorized_reason(root, task)
    if authorized:
        return PreflightCheck(
            name, PREFLIGHT_OK, f"{frozen} -> {current}; authorized: {authorized}"
        )
    return PreflightCheck(
        name,
        PREFLIGHT_FAIL,
        f"the evaluator moved mid-task: {frozen} -> {current} ({command or 'no command'})",
        "the CEO records it: teamwork.py authorize <role> <T-id> --reason "
        "'<why the evaluator moved>' --by <CEO instance>",
    )


def _preflight_commitstyle(project: Path, base: str, branch: str) -> PreflightCheck:
    """Every commit in ``base..HEAD`` carries the canonical message shape.

    The canonical shape is enforced where a commit is written, but a merge, a
    forced message or a hand commit can slip past it, so preflight measures the
    branch's own commits and fails with the SHA, the problem and the fix. The
    range starts at the task's base, so a violation already in history is never
    blamed on this branch.
    """
    name = "commitstyle"
    if not base or not branch:
        return PreflightCheck(name, PREFLIGHT_WARN, "not measured: no base or branch")
    proc = _eng().run_git(project, "rev-list", "--parents", f"{base}..{branch}")
    if proc.returncode != 0:
        return PreflightCheck(
            name,
            PREFLIGHT_WARN,
            f"not measured: git rev-list {base}..{branch} failed",
        )
    offenders = []
    count = 0
    for line in proc.stdout.splitlines():
        parts = line.split()
        if not parts:
            continue
        count += 1
        sha, parents = parts[0], parts[1:]
        message = _eng().run_git(project, "log", "-1", "--format=%B", sha).stdout
        subject, _, body = message.partition("\n")
        problem = commit_style_problem(subject, body, len(parents))
        if problem:
            offenders.append(f"{sha[:12]} {problem}")
    if not count:
        return PreflightCheck(name, PREFLIGHT_WARN, f"not measured: no commits in {base}..{branch}")
    if offenders:
        return PreflightCheck(
            name,
            PREFLIGHT_FAIL,
            f"{len(offenders)} of {count} commits off the canonical shape: " + "; ".join(offenders),
            "rewrite each message to '<type>(<area>): <summary>' (<=72) with Role, "
            "Producers, Goal, Deliverable, Why, Status, Result; a merge uses "
            "'chore(merge): ' and the same fields; see AGENTS.md COMMIT MESSAGE STYLE",
        )
    return PreflightCheck(name, PREFLIGHT_OK, f"{count} commit(s) match the canonical shape")


def _soften_behind_branch(checks: list, base: str, ahead: int) -> None:
    """A branch behind the base is a WARN when it merges cleanly and the gate is green.

    A concurrent merge moves the base under a lane between its commit and its
    self-check, so a hard "behind" failure and the evidence binding could not both
    hold (T-0076, D-0017): the rebase that clears the one rewrites the revision the
    other records. The staleness is then a rebase reminder, not a blocker - but only
    when nothing else is wrong with the tree. ``ahead`` is measured, never read out of
    the branch detail: a branch with no commit over the base is behind it too, so
    keying on the detail would soften an empty branch and pass a revision with nothing
    to review. A conflict in the merge probe or a red project gate keeps the failure,
    so a genuinely stale tree still fails closed. D-0017 item (b) makes the clean
    merge tree the condition, so an unmeasured gate still softens - the detail says
    the gate was not measured and names the ``--run`` that would measure it, because
    a read-only invocation cannot run the project gate and must not deadlock the lane
    on one.
    """
    by_name = {check.name: check for check in checks}
    branch = by_name.get("branch")
    mergeable = by_name.get("mergeable")
    gate = by_name.get("gate")
    if branch is None or branch.status != PREFLIGHT_FAIL or "behind" not in branch.detail:
        return
    if ahead == 0:
        return
    if mergeable is None or mergeable.status != PREFLIGHT_OK:
        return
    if gate is not None and gate.status == PREFLIGHT_FAIL:
        return
    gate_note = (
        "the gate is green at it"
        if gate is not None and gate.status == PREFLIGHT_OK
        else "the project gate is not measured here (pass --run to measure it)"
    )
    _replace_check(
        checks,
        branch,
        PreflightCheck(
            branch.name,
            PREFLIGHT_WARN,
            f"{branch.detail}; the merge tree is clean and {gate_note}",
            f"git rebase {base}   # clears the reminder; not required to pass review",
        ),
    )


def _replace_check(checks: list, old: PreflightCheck, new: PreflightCheck) -> None:
    """Swap one check for its replacement in place, so a second pass is a no-op."""
    for index, check in enumerate(checks):
        if check is old:
            checks[index] = new


def _preflight_cache_path(root: Path, role: str, task_id: str) -> Path:
    from .names import resolve_role, safe_component

    return (
        root
        / "Runtime"
        / "Preflight"
        / f"{safe_component(resolve_role(role))}-{safe_component(task_id.strip().upper())}.json"
    )


def cached_preflight_line(root: Path, role: str, task_id: str) -> str:
    """Return the cached green preflight summary line, or ``""`` when absent/failed."""
    import json

    path = _preflight_cache_path(root, role, task_id)
    if not path.is_file():
        return ""
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return ""
    if not isinstance(data, dict) or data.get("failed"):
        return ""
    digest = str(data.get("digest") or "").strip()
    rev = str(data.get("short_revision") or "").strip()
    if not digest or not rev:
        return ""
    return f"PF-{digest} @{rev}"


def _read_preflight_cache(
    root: Path, role: str, task_id: str, revision: str, gateid_detail: str
) -> dict | None:
    import json

    if not revision:
        return None
    path = _preflight_cache_path(root, role, task_id)
    if not path.is_file():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(data, dict):
        return None
    if data.get("failed"):
        return None
    if str(data.get("revision") or "") != revision:
        return None
    if str(data.get("gateid") or "") != gateid_detail:
        return None
    return data


def _write_preflight_cache(
    root: Path, role: str, task_id: str, result: PreflightResult, gateid_detail: str
) -> None:
    import json

    from .io import atomic_write

    if result.failed or not result.revision:
        return
    gate_check = next((check for check in result.checks if check.name == "gate"), None)
    if gate_check is None or gate_check.status != PREFLIGHT_OK:
        return
    path = _preflight_cache_path(root, role, task_id)
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "role": role,
        "task_id": task_id,
        "revision": result.revision,
        "short_revision": result.short_revision,
        "digest": result.digest,
        "gateid": gateid_detail,
        "gate_detail": gate_check.detail,
        "failed": len(result.failed),
    }
    atomic_write(path, json.dumps(payload, indent=2, sort_keys=True) + "\n")


def _tree_is_clean_for_cache(project: Path, revision: str) -> bool:
    if not revision or not _eng().is_git_repo(project):
        return False
    head = _eng().run_git(project, "rev-parse", "--verify", "--quiet", "HEAD^{commit}")
    if head.returncode != 0 or head.stdout.strip() != revision:
        return False
    status = _eng().run_git(project, "status", "--porcelain", "-uno")
    return status.returncode == 0 and not status.stdout.strip()


def run_preflight(
    root: Path,
    role: str,
    task: dict,
    run_gate: bool = False,
    extra_text: str = "",
) -> PreflightResult:
    """Every mechanical check for one task, in a fixed order, without printing.

    `cmd_preflight` prints this and `selfcheck` consumes it silently, so the command
    an author runs and the gate that blocks the self-check cannot disagree.
    ``run_gate`` is False from `selfcheck` by construction: the author's own gate
    command is opt-in and must never run behind their back. ``extra_text`` is the
    self-check note being recorded, so the evidence check reads the ``--test`` line
    before it is written rather than one round too late.
    """

    project = _eng().work_repo(root)
    base = (task.get("base") or "").strip() or DEFAULT_BASE
    branch = (task.get("branch") or "").strip()
    revision = ""
    if branch:
        proc = _eng().run_git(project, "rev-parse", "--verify", "--quiet", f"{branch}^{{commit}}")
        if proc.returncode == 0:
            revision = proc.stdout.strip()
    checks = [_preflight_branch(project, base, branch, role)]
    blocked = ""
    if not branch or not _eng().branch_exists(project, branch):
        blocked = f"no branch {branch!r} to measure" if branch else "no branch started"
    elif not _rev_commit_exists(project, base):
        blocked = f"no base {base!r} to compare against"
    if blocked:

        def unmeasured(name: str) -> PreflightCheck:
            return PreflightCheck(name, PREFLIGHT_WARN, f"not measured: {blocked}", checks[0].fix)

        checks.append(unmeasured("identity"))
        checks.append(_preflight_evidence(project, task, extra_text, revision))
        checks.append(unmeasured("mergeable"))
        checks.append(unmeasured("board"))
        checks.append(unmeasured("features"))
    else:
        checks.append(_preflight_identity(project, base, branch, role))
        checks.append(_preflight_evidence(project, task, extra_text, revision))
        checks.append(_preflight_mergeable(project, base, branch, role))
        checks.append(_preflight_board(root, project, base, branch))
        checks.append(_preflight_features(root, project, base, branch))
        files_check = _preflight_files(project, base, branch, task)
        if files_check is not None:
            checks.append(files_check)
        slice_check = _preflight_slice(project, base, branch, root, role, task)
        if slice_check is not None:
            checks.append(slice_check)
        undo_check = _preflight_undo(root, project, base, branch, task, role=role)
        if undo_check is not None:
            checks.append(undo_check)
    tree_check = _preflight_tree(root, project, task)
    checks.append(tree_check)
    gateid_check = _preflight_gateid(root, project, task)
    checks.append(gateid_check)
    checks.append(_preflight_commitstyle(project, base, branch))
    task_id = str(task.get("id") or "")
    cache_allowed = (
        run_gate
        and tree_check.status != PREFLIGHT_FAIL
        and _tree_is_clean_for_cache(project, revision)
    )
    cached = (
        _read_preflight_cache(root, role, task_id, revision, gateid_check.detail)
        if cache_allowed
        else None
    )
    if run_gate and cached is not None:
        checks.append(PreflightCheck("gate", PREFLIGHT_OK, f"{cached.get('gate_detail')} (cached)"))
    else:
        checks.append(_preflight_gate(root, project, run_gate, task))
    ahead = 0 if blocked else _rev_count(project, f"{base}..{branch}")
    _soften_behind_branch(checks, base, ahead)
    result = PreflightResult(role, task_id, branch, base, revision, checks)
    if cache_allowed and cached is None:
        _write_preflight_cache(root, role, task_id, result, gateid_check.detail)
    return result


def _preflight_tree(root: Path, project: Path, task: dict) -> PreflightCheck:
    """The command must run in the tree the task's work lives in.

    Every instance works in its own worktree unless the task deliberately runs
    shared (`branch start --shared`). A check that ran in the main checkout while
    the task records a worktree measured a different tree, so its green says nothing
    about this revision - that is the false green T-0058, and it is a failure here,
    not a warning, because the reviewer would have to re-derive the whole gate.
    """
    from . import engine as _engine

    name = "tree"
    recorded = _engine.task_worktree(root, task)
    if recorded is not None:
        expected = recorded
        if not expected.is_dir():
            return PreflightCheck(
                name,
                PREFLIGHT_FAIL,
                f"{task.get('id', 'the task')} records the worktree {recorded}, which is gone",
                f"recreate it: teamwork.py branch start --agent <you> --task {task.get('id', '')}",
            )
        if project.resolve() != expected.resolve():
            return PreflightCheck(
                name,
                PREFLIGHT_FAIL,
                f"this command ran in {project}, but the task works in {expected}",
                f"cd {expected}   # then re-run the same command there",
            )
        return PreflightCheck(name, PREFLIGHT_OK, f"the task's own worktree: {expected}")
    if project.resolve() == _eng().project_of(root).resolve():
        return PreflightCheck(
            name,
            PREFLIGHT_WARN,
            "no worktree recorded, so this measured the shared checkout",
            "teamwork.py branch start --agent <you> --task <T-id>   # gives the task its "
            "own tree; --shared only when the work genuinely needs the main checkout",
        )
    return PreflightCheck(name, PREFLIGHT_OK, f"no worktree recorded; running in {project}")


def _print_preflight(result: PreflightResult) -> None:
    """The author's report: one line per check, the fix under each miss, the digest."""
    print(
        f"# preflight {result.role} {result.task_id} @{result.short_revision}"
        f" ({result.branch or 'no branch'} from {result.base})"
    )
    for check in result.checks:
        print(f"- {check.status:10s} {check.name:10s} {check.detail}")
        if check.fix and check.status in (PREFLIGHT_FAIL, PREFLIGHT_WARN):
            print(f"           fix: {check.fix}")
    print()
    print(result.summary())
    print(result.digest_line())
    if result.failed:
        print("# the Reviewer will fail this on the same evidence: fix it here, not in review")
