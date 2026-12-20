"""Two pure classifications the gates read: what an evidence line proves, and how
hard a diff is to undo.

Why this exists: the protocol already refuses an empty evidence line, and an empty
line was never the problem. The problem is a line that *looks* like evidence and
cannot fail - "looks good to me", "no errors were thrown", "verified". A model
grading its own work is a model grading its own homework with a friend. So the
grade is a property of the text and a program can compute it, which is the only
kind of check worth having.

The ladder, strongest first, is the one the gates accept:

* ``strong`` - a result a program produced: an exit code, a count with a unit
  (``-> 12 passed``, ``# issues: 0``), a verdict token after an arrow, or a
  content digest. This is the only grade that proves the check ran.
* ``medium`` - a pointer a reader can follow: ``path:line``, a record id
  (``TS-0004``, ``PF-0f1e2d3c4b5a``), a revision (``@a1b2c3d``). Reproducible by
  someone else, not proof the author ran anything.
* ``weak`` - a named command or artifact with no observed result.
* ``noise`` - a self-assessment. It is refused on a pass, because it is the one
  grade that a failing tree produces just as easily as a passing one.

The second classification sorts a diff by how hard it is to undo, which is the
question a gate should ask. A confidence score is a number the model produces
about itself and a threshold is a number someone can lower on a busy Friday; a
closed lane has no number to lower.

Owner: architect. Layer: system. Area: gates.
"""

from __future__ import annotations

import re

EVIDENCE_GRADES = ("strong", "medium", "weak", "noise", "none")

_STRONG = (
    re.compile(r"\bexit\s*(code\s*)?[0-9]+\b", re.IGNORECASE),
    re.compile(r"->\s*(PASS|FAIL|ok|OK|green|red)\b"),
    re.compile(r"->\s*[0-9]+\b"),
    re.compile(r"\b[0-9]+\s*(passed|failed|errors?|issues?|problems?|findings?|warnings?)\b"),
    re.compile(r"#\s*(issues|problems|findings|checks)\b[^0-9]{0,20}[0-9]+"),
    re.compile(r"\b[0-9]+/[0-9]+\b"),
    re.compile(r"\b[0-9a-f]{16}\b"),
    re.compile(r"\b(checks|tests)\b[^0-9]{0,12}[0-9]+\b", re.IGNORECASE),
)

_MEDIUM = (
    re.compile(r"\b[\w./-]+\.(py|md|json|toml|yml|yaml|txt|cfg|ini|sh|ts|tsx|js|rs|go):[0-9]+"),
    re.compile(r"\b(TS|PF|K|L|D|T|AC)-[0-9A-Za-z-]{3,}\b"),
    re.compile(r"@[0-9a-f]{7,40}\b"),
    re.compile(r"\bcommit\s+[0-9a-f]{7,40}\b"),
    re.compile(r"https?://\S+"),
)

_NOISE = (
    re.compile(
        r"^(looks?\s+good|looks?\s+fine|lgtm|verified|confirmed|done|ok|okay|pass|passed|"
        r"good|fine|correct|all\s+good|no\s+errors?(\s+were\s+thrown)?|no\s+problems?|"
        r"no\s+issues?|nothing\s+to\s+report|as\s+above|see\s+(the\s+)?run|"
        r"seems?\s+(fine|correct|good)|checked|reviewed|tested)\b",
        re.IGNORECASE,
    ),
)

_WEAK = (
    re.compile(r"\b(teamwork\.py|pytest|ruff|mypy|make|git|rg|grep|npm|go|cargo|node)\b"),
    re.compile(r"\b[\w./-]+\.(py|md|json|toml|yml|yaml|txt|log)\b"),
    re.compile(r"\bArtifacts/|\bReports/|\bScratch/"),
)


_PASS_SEGMENT_SPLIT = re.compile(
    r"[|;\n]|,\s*(?=(?:[0-9]+\s+)?(?:passed|failed|errors?|problems?|findings?|warnings?)\b)",
    re.IGNORECASE,
)

_PASS_SUCCESS = (
    re.compile(r"\b[1-9][0-9]*\s+passed\b", re.IGNORECASE),
    re.compile(
        r"\b0\s+(?:failed|failures?|errors?|problems?|findings?|warnings?)\b", re.IGNORECASE
    ),
    re.compile(r"\bexit\s*(?:code\s*)?0\b", re.IGNORECASE),
    re.compile(r"->\s*0\b"),
    re.compile(r"->\s*(?:PASS|PASSED|ok|OK|green)\b"),
    re.compile(r"#\s*(?:issues|problems|findings|checks)\b[^0-9]{0,20}0\b", re.IGNORECASE),
    re.compile(r"\bno\s+(?:failures?|errors?|problems?|issues?|findings?)\b", re.IGNORECASE),
    re.compile(r"\bAll checks passed\b", re.IGNORECASE),
    re.compile(r"\bno issues found\b", re.IGNORECASE),
    re.compile(r"\bSuccess\b"),
    re.compile(r"\bPASS\b"),
)

_PASS_FAILURE = (
    re.compile(
        r"\b([1-9][0-9]*)\s+(?:failed|failures?|errors?|problems?|findings?)\b",
        re.IGNORECASE,
    ),
    re.compile(r"\bexit\s*(?:code\s*)?[1-9][0-9]*\b", re.IGNORECASE),
    re.compile(r"->\s*(?:FAIL|FAILED|red)\b", re.IGNORECASE),
    re.compile(r"\bFAILED\b"),
    re.compile(r"\b[1-9][0-9]*\s+errors?\s+during collection\b", re.IGNORECASE),
)


def evidence_supports_pass(text: str) -> tuple[bool, str]:
    """Whether a passing result can honestly carry ``text`` as its evidence.

    The grade answers "did a program produce a result"; this answers the next
    question - "was that result green". A pass with ``pytest -q -> 3 failed`` is a
    contradiction the gates used to accept because ``3 failed`` is strong evidence
    of a run, not evidence of success. The last result segment decides: a
    fail-then-pass pair (``pre -> 3 failed | post -> 12 passed``) passes on its
    final green segment, while ``12 passed, 1 failed`` fails on its final red one.
    """
    value = " ".join(str(text or "").split())
    if not value:
        return True, ""
    for segment in reversed(_PASS_SEGMENT_SPLIT.split(value)):
        failure = next(
            (match for pattern in _PASS_FAILURE if (match := pattern.search(segment)) is not None),
            None,
        )
        if failure is not None:
            return False, f"it reports a failing result ({failure.group(0).strip()})"
        if any(pattern.search(segment) for pattern in _PASS_SUCCESS):
            return True, ""
    return True, ""


def evidence_grade(text: str) -> str:
    """Classify one evidence line. ``none`` for empty, never a silent ``strong``."""
    value = " ".join(str(text or "").split())
    if not value:
        return "none"
    if any(pattern.search(value) for pattern in _STRONG):
        return "strong"
    if any(pattern.search(value) for pattern in _MEDIUM):
        return "medium"
    if any(pattern.match(value) for pattern in _NOISE):
        return "noise"
    if any(pattern.search(value) for pattern in _WEAK):
        return "weak"
    return "noise"


EVIDENCE_RANK = {"strong": 4, "medium": 3, "weak": 2, "noise": 1, "none": 0}

UNDO_CLASSES = ("revert", "evidence", "closed")

_CLOSED_MARKERS = (
    "migrations/",
    "alembic/",
    ".sql",
    "schema",
    "payment",
    "billing",
    "invoice",
    ".env",
    "secret",
    "credential",
    "/auth/",
    "/auth.",
    "auth/",
    "crypto",
    "tls",
    "cert",
    ".github/workflows/",
    ".github/actions/",
    "release-exceptions.json",
    "makefile",
    "policy.toml",
    "scripts/check_comments.py",
    "scripts/privacy_scan.py",
    "src/teamwork/grades.py",
    "src/teamwork/policy.py",
    "src/teamwork/ledgersign.py",
    "src/teamwork/capabilities.py",
    "src/teamwork/sandbox.py",
    "src/teamwork/hooks.py",
    "src/teamwork/commands/review.py",
)

_EVIDENCE_MARKERS = (
    "agents.md",
    "architecture.md",
    "pyproject.toml",
    "makefile",
    "src/teamwork/config.py",
    "src/teamwork/records.py",
    "settings.json",
    ".github/",
)


def undo_class(entries) -> tuple:
    """``(class, reason)`` for a diff given as ``(path, added, deleted[, is_delete])`` rows.

    ``closed`` is the lane no score opens: data and schema changes, secrets and
    auth, a workflow that fires on merge, a release exception, and any deletion of
    a tracked file (a deletion is the one edit a revert cannot always undo).
    ``evidence`` is a wide blast radius that a revert does undo - the constitution,
    the frozen contract, the shared record layer, the build and gate config.

    A row that only removes lines is an *edit*, not a deleted file: ``added == 0``
    says nothing about whether the path still exists, so the caller states it in
    the fourth element (git's ``--diff-filter=D``). Without it a one-line deletion
    in a config file read as a removed file and closed the lane.
    """
    rows: list[tuple[str, int, int, bool]] = [
        (entry[0], entry[1], entry[2], bool(entry[3]) if len(entry) > 3 else False)
        for entry in entries
    ]
    deleted = [path for path, _added, _gone, is_delete in rows if is_delete]
    if deleted:
        return "closed", f"{len(deleted)} deleted file(s): " + ", ".join(sorted(deleted)[:3])
    for path, _added, _gone, _is_delete in rows:
        low = path.replace("\\", "/").lower()
        name = low.rsplit("/", 1)[-1]
        is_test_path = low.startswith("tests/") or "/tests/" in low
        marker = ""
        for candidate in _CLOSED_MARKERS:
            if candidate == "makefile":
                if low == "makefile" or low.endswith("/makefile"):
                    marker = candidate
                    break
            elif candidate == ".env":
                if name in (".env.example", ".env.sample", ".env.template"):
                    continue
                if (
                    name == ".env"
                    or (
                        name.startswith(".env.")
                        and not name.endswith((".example", ".sample", ".template"))
                    )
                    or (
                        name.endswith(".env")
                        and not name.endswith((".env.example", ".env.sample", ".env.template"))
                    )
                ):
                    marker = candidate
                    break
            elif candidate in ("cert", "credential") and is_test_path:
                continue
            elif candidate in low:
                marker = candidate
                break
        if marker:
            return "closed", f"{path} matches {marker!r}"
    for path, _added, _gone, _is_delete in rows:
        low = path.replace("\\", "/").lower()
        marker = next((m for m in _EVIDENCE_MARKERS if m in low), "")
        if marker:
            return "evidence", f"{path} is a shared or frozen surface ({marker})"
    return "revert", "one revert undoes it"
