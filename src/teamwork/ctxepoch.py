"""Context epoch: the compaction count of the session that produced a claim.

Revision binding says a result belongs to one tree. That half of the rule is
worthless inside one long lane: the tree never moved, yet the model that ran
the command no longer holds its output - a context compaction replaced the
transcript with a summary. So a run also records *which context* produced it,
and a citation from an earlier epoch of the same session is refused rather
than trusted.

The signal is the host session transcript, whose path the host exports as
``PI_SESSION_FILE``: every compaction appends one entry with ``"type":
"compaction"``. The epoch is therefore ``<PI_SESSION_ID>@<compactions>``. A
session that never set the variables has no epoch, and every comparison on an
empty or unknown epoch answers "not stale" - the rule binds a context it can
see, and says nothing about one it cannot. Only the same session id is
comparable: two lanes have no order between their contexts, and the revision
axis already governs a cross-lane claim.

Owner: developer. Related: references/Evidence.md
"""

from __future__ import annotations

import json
import os
from pathlib import Path


def _compactions(path: Path) -> int:
    count = 0
    with path.open("r", encoding="utf-8", errors="replace") as handle:
        for line in handle:
            if '"compaction"' not in line:
                continue
            try:
                entry = json.loads(line)
            except ValueError:
                continue
            if entry.get("type") == "compaction":
                count += 1
    return count


SESSION_ID_VARS = (
    "PI_SESSION_ID",
    "TEAMWORK_SESSION_ID",
    "OPENCODE_SESSION",
    "CLAUDE_SESSION_ID",
    "CODEX_THREAD_ID",
    "CURSOR_TRACE_ID",
    "GROK_SESSION_ID",
    "DSH_SESSION_ID",
    "GOOSE_SESSION_ID",
    "AMP_THREAD_ID",
    "KIRO_SESSION_ID",
)


def _session_id() -> str:
    for var in SESSION_ID_VARS:
        value = (os.environ.get(var) or "").strip()
        if value:
            return value
    return ""


def _session_file() -> str:
    for var in ("PI_SESSION_FILE", "TEAMWORK_SESSION_FILE"):
        value = (os.environ.get(var) or "").strip()
        if value:
            return value
    return ""


def epoch() -> str:
    """``<session>@<compactions>``, ``<session>@?`` when the transcript is absent."""
    session = _session_id()
    if not session:
        return ""
    raw = _session_file()
    if not raw or not Path(raw).is_file():
        return f"{session}@?"
    return f"{session}@{_compactions(Path(raw))}"


def stale(record: str, live: str) -> bool:
    """True when ``record`` was written in an earlier compaction of ``live``'s session."""
    if not record or not live or record.endswith("@?") or live.endswith("@?"):
        return False
    record_session, _, record_count = record.rpartition("@")
    live_session, _, live_count = live.rpartition("@")
    if record_session != live_session or not (record_count.isdigit() and live_count.isdigit()):
        return False
    return int(record_count) < int(live_count)
