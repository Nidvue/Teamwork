"""Render and verify ``docs/Team/Board.md`` against the shared role queues.

The committed board is a projection of the queues at the commit that carries it,
and nothing else. The product owns both sides of that invariant:
``teamwork.py board --write`` renders the two task tables from
``Roles/*/TaskQueue.md`` and ``teamwork.py board --check`` exits 1 naming every
row that disagrees (Tester audit TA-01/TA-07). The comparison used to live only
in ``tests/unit/test_board_matches_tool.py``, which skips whenever the
gitignored team tree is absent - CI and every fresh clone - so board drift was
found late and only on a developer machine. The test module is now a thin caller
and keeps its synthetic cases.

D-0025 and D-0026 were both the same defect: a board table that was correct when
it was written and stale by the time a reviewer read it, because the act of
submitting the board flipped the very row it reported. Five review rounds on
T-0002 failed on that one class, and neither `links` nor the release-consistency
gate can see it - a board that contradicts the tool passes both.

So the comparison is an executable invariant instead of a reviewer's diligence.
A row that disagrees on state, PR or merged revision, a task with no row, a row
naming no task, or an In-flight table that is not exactly the open set fails with
both sides printed; the rendered text must also equal the committed text, so a
reordered or duplicated table row cannot survive. An In-flight title, priority and
artifact are the lane's own cells and are preserved verbatim by the renderer.

The queues live in the gitignored team tree, and this module never guesses one:
``--check`` refuses an empty queue set instead of reporting a clean board.

Every staffed role therefore needs an entry in both roster maps: a queue whose
role is unlisted used to reach this render path as ``KeyError: 'technicalwriter'``,
which named a dict key instead of the missing role, so the documented repair
recipe could not run at all. An unlisted role now raises ``UnknownRole`` naming
itself and the two maps to extend.

The floor that separates this milestone's ids from an older one is the one filter
between the queues and the board, and it hid 10 open tasks: five floors were
spelled hyphenated while ``queues()`` looked them up folded (so they never applied),
and the rest were written for M9 ids that M11's re-numbered queues no longer
carry. ``queues()`` is the renderer's only view, so a record dropped there is
dropped from both sides of the comparison and the invariant cannot see it. The
floor therefore may only decide whether a *closed* record is history: an open task
is always in scope, the keys are folded the way the lookup spells them, and
``test_no_queued_task_is_silently_hidden`` counts the raw queues instead of
trusting the view that does the hiding.

One row is exempt from both invariants, and only one kind: a task that is LANDING.
A committed board is a projection at render time, but the act of landing a PR flips
its own task from ``review``/``doing`` to ``done`` plus a merge revision, so no
commit can carry its own post-merge state - the merge that would make the row true
does not exist yet when the row is written. This is structural, not an author's
error: ``projectmanager T-0003`` read ``doing`` on the board and ``done`` +
``c83b17b`` in the queue with no defect behind the difference. So a landing task is
excluded from both sides (the CEO decision: "The board cannot contain its own
post-merge state"), while every other comparison stays strict - an open
``todo``/``doing`` task must still be visible and equal, and a ``done`` task must
still match when both sides say ``done``.
"""

from __future__ import annotations

import difflib
import re
from pathlib import Path

TASK_RE = re.compile(r"^##\s+(T-\d{4,})(?=\s|$|:|·|-)\s*(.*)$")
FIELD_RE = re.compile(r"^- ([a-z_]+):[ \t]*([^\n]*)$")
OPEN = {"todo", "doing", "selfcheck", "review", "blocked"}
BOARD_ROW = re.compile(
    r"^\| ([a-z-]+) \| (T-\d{4,}) \| ((?:\\.|[^\\|\n])*) \| ([a-z]+) \| ((?:\\.|[^\\|\n])*) \| ((?:\\.|[^\\|\n])*) \|$",
    re.M,
)
FLIGHT_ROW = re.compile(
    r"^\| ([a-z-]+) \| (T-\d{4,})(?: (.*?))? \| (P\d) \| ([a-z]+) \| ((?:\\.|[^\\|\n])*) \|$",
    re.M,
)
TABLE_HEAD = "| role | id | area | state | pr | merged revision |"
IN_FLIGHT_HEAD = "## In flight"
FLIGHT_HEAD = "| agent | task | prio | state | artifact |"
FEATURE_HEAD = "| feature | state | owner | squad | paths |"

FLOOR = {
    "architect": 1,
    "ceo": 1,
    "cfo": 1,
    "coo": 1,
    "cto": 1,
    "dataengineer": 1,
    "designer": 1,
    "developer": 1,
    "productmanager": 1,
    "projectmanager": 1,
    "releaseengineer": 1,
    "reviewer": 1,
    "securityauditor": 1,
    "technicalwriter": 1,
    "teamleader": 1,
    "tester": 1,
}

DISPLAY = {
    "architect": "architect",
    "ceo": "ceo",
    "cfo": "cfo",
    "coo": "coo",
    "cto": "cto",
    "dataengineer": "data-engineer",
    "designer": "designer",
    "developer": "developer",
    "productmanager": "product-manager",
    "projectmanager": "project-manager",
    "releaseengineer": "release-engineer",
    "reviewer": "reviewer",
    "securityauditor": "security-auditor",
    "technicalwriter": "technical-writer",
    "teamleader": "team-leader",
    "tester": "tester",
}

TABLE_ANCHOR = "Rows whose PR is not merged"
FLIGHT_ANCHOR = "The task queue (`teamwork.py"


def _escape_cell(value: str) -> str:
    cleaned = " ".join(str(value or "").splitlines()).strip()
    return re.sub(r"(?<!\\)\|", r"\\|", cleaned)


def _unescape_cell(value: str) -> str:
    return value.strip().replace(r"\|", "|")


def norm_role(name: str) -> str:
    """`SecurityAuditor`, `security-auditor` and `securityauditor` are one role."""
    return re.sub(r"[^a-z0-9]", "", name.lower())


class UnknownRole(ValueError):
    """A queue role that `DISPLAY` has no board spelling for.

    Not a `KeyError`: the message has to name the role and the maps to extend,
    because the reader of a failed regeneration needs the fix, not the dict lookup
    that produced it.
    """


def display_role(role: str) -> str:
    """The board's hyphenated spelling for a queue role, or an error naming it."""
    folded = norm_role(role)
    try:
        return DISPLAY[folded]
    except KeyError:
        raise UnknownRole(
            f"queue role {folded!r} has no board spelling: add {folded!r} to DISPLAY "
            f"(with its hyphenated spelling) and to FLOOR (with its milestone floor) "
            f"in {Path(__file__).name}"
        ) from None


def parse_queues(root: Path) -> dict[tuple[str, str], dict[str, str]]:
    """Every record in the queues, keyed by (folded role, id), floor or no floor.

    Delegates to ``records.parse_tasks`` so task bodies and fenced code blocks
    cannot spoof metadata fields.
    """
    from .records import _next_fence, parse_tasks

    out: dict[tuple[str, str], dict[str, str]] = {}
    for path in sorted((root / "Roles").glob("*/TaskQueue.md")):
        role = norm_role(path.parent.name)
        display_role(role)
        raw_titles: dict[str, str] = {}
        fence: str | None = None
        for raw in path.read_text(encoding="utf-8", errors="replace").splitlines():
            if fence is None:
                head = TASK_RE.match(raw)
                if head:
                    raw_titles[head.group(1)] = head.group(2).strip()
                    continue
            fence = _next_fence(fence, raw)
        for task in parse_tasks(path):
            task_id = str(task.get("id") or "")
            if not task_id:
                continue
            entry = {
                str(k): str(v) if v is not None else "" for k, v in task.items() if k != "body"
            }
            if task_id in raw_titles:
                entry["title"] = raw_titles[task_id]
            out[(role, task_id)] = entry
    return out


def in_scope(key: tuple[str, str], fields: dict[str, str]) -> bool:
    """Whether a queue record belongs in this milestone's comparison.

    A task that is open is always in scope, whatever the floor says. That is the
    fix for the M9 floors outliving the M9 ids: a floor may decide only whether a
    *closed* record is history, never whether live work reaches the board.
    """
    if fields.get("status", "") in OPEN:
        return True
    return int(key[1][2:]) >= FLOOR.get(key[0], 1)


def queues(root: Path) -> dict[tuple[str, str], dict[str, str]]:
    """The milestone's tasks, keyed by (folded role, id), with their fields."""
    return {key: fields for key, fields in parse_queues(root).items() if in_scope(key, fields)}


def expected_row(fields: dict[str, str]) -> tuple[str, str, str]:
    """The board's cell for an empty field is `-`, never a blank or a guess."""
    return (
        fields.get("status", ""),
        fields.get("pr") or "-",
        fields.get("merge_commit") or "-",
    )


def board_rows(board: str) -> dict[tuple[str, str], tuple[str, str, str]]:
    return {
        (norm_role(role), tid): (_unescape_cell(state), _unescape_cell(pr), _unescape_cell(merged))
        for role, tid, _area, state, pr, merged in BOARD_ROW.findall(board)
    }


def in_flight(board: str) -> dict[tuple[str, str], str]:
    """The In-flight rows; a board without that section names the skeleton it needs.

    A bare ``str.index`` raised ``ValueError: substring not found`` (finding 15), which
    reads as a crash rather than as "this document is not a board".
    """
    if IN_FLIGHT_HEAD not in board:
        raise ValueError(
            f"the board carries no {IN_FLIGHT_HEAD!r} section: the skeleton is "
            "templates/Docs/Board.md"
        )
    start = board.index(IN_FLIGHT_HEAD)
    end = board.find("\n## ", start + 1)
    section = board[start:] if end == -1 else board[start:end]
    return {
        (norm_role(role), tid): _unescape_cell(state)
        for role, tid, _title, _prio, state, _artifact in FLIGHT_ROW.findall(section)
    }


def is_landing(fields: dict[str, str], row: tuple[str, str, str]) -> bool:
    """Whether this task's state is changing by the act of landing - see the module note.

    A landing task's state changes by the act of landing, so neither side can be
    stable until the post-merge re-render: the queue moves to `review` (the PR is up
    for review) and then to `done` + a merge revision (the PR landed), while the last
    committed board still shows the state it rendered under. Two shapes are that
    window, and nothing else is:

    * either side says `review` - the review the landing waits on; or
    * the queue already carries the merge for the *same* PR whose row is still open
      on the board with no merged revision (`projectmanager T-0003`). Both sides name
      one PR, so the board is exactly one render behind the queue for that PR, which
      a drift between two different PRs can never look like.
    """
    queue_state = fields.get("status", "")
    board_state, board_pr, board_merged = row
    if queue_state == "review" or board_state == "review":
        return True
    return (
        queue_state == "done"
        and board_state in OPEN
        and board_merged in ("", "-")
        and board_pr != "-"
        and board_pr == (fields.get("pr") or "-")
        and bool(fields.get("merge_commit"))
    )


def landing_keys(
    tasks: dict[tuple[str, str], dict[str, str]],
    rows: dict[tuple[str, str], tuple[str, str, str]],
    flight: dict[tuple[str, str], str] | None = None,
) -> set[tuple[str, str]]:
    """The tasks excluded from both invariants because they are mid-landing.

    A task with no board row is read from its In-flight entry instead: that table
    carries no PR, so only the `review` half of the predicate can match, and the
    missing row is itself already reported by `mismatches`.
    """
    out: set[tuple[str, str]] = set()
    for key, fields in tasks.items():
        row = rows.get(key)
        if row is None and flight is not None and key in flight:
            row = (flight[key], fields.get("pr") or "-", "-")
        if row is not None and is_landing(fields, row):
            out.add(key)
    return out


def mismatches(
    tasks: dict[tuple[str, str], dict[str, str]],
    rows: dict[tuple[str, str], tuple[str, str, str]],
    skip: set[tuple[str, str]] | None = None,
) -> list[str]:
    """Both directions: a row that is wrong and a task that has no row.

    ``skip`` names the rows the caller has exempted (the ones the revision did not
    change); it filters findings, never the comparison itself.
    """
    out = []
    landing = landing_keys(tasks, rows)
    for key, fields in sorted(tasks.items()):
        if skip and key in skip:
            continue
        if key in landing:
            continue
        want = expected_row(fields)
        got = rows.get(key)
        if got is None:
            out.append(f"{key[0]} {key[1]}: in the queue as {want}, absent from the board")
        elif got != want:
            out.append(f"{key[0]} {key[1]}: board says {got}, queue says {want}")
    for key in sorted(set(rows) - set(tasks)):
        if skip and key in skip:
            continue
        out.append(f"{key[0]} {key[1]}: on the board, but no such task in the milestone")
    return out


def flight_mismatches(
    tasks: dict[tuple[str, str], dict[str, str]],
    flight: dict[tuple[str, str], str],
    rows: dict[tuple[str, str], tuple[str, str, str]] | None = None,
    skip: set[tuple[str, str]] | None = None,
) -> list[str]:
    """The In-flight table versus the open set, minus the tasks that are landing."""
    landing = landing_keys(tasks, rows or {}, flight)
    tasks = {key: fields for key, fields in tasks.items() if key not in landing}
    flight = {key: state for key, state in flight.items() if key not in landing}
    want = {
        key: fields.get("status", "")
        for key, fields in tasks.items()
        if fields.get("status") in OPEN and not (skip and key in skip)
    }
    flight = {key: state for key, state in flight.items() if not (skip and key in skip)}
    return (
        [
            f"{r} {t}: open in the queue as {want[(r, t)]!r}, missing from In flight"
            for r, t in sorted(set(want) - set(flight))
        ]
        + [
            f"{r} {t}: listed In flight as {flight[(r, t)]!r}, but its queue status is not open"
            for r, t in sorted(set(flight) - set(want))
        ]
        + [
            f"{r} {t}: In flight says {flight[(r, t)]!r}, the queue says {want[(r, t)]!r}"
            for r, t in sorted(set(flight) & set(want))
            if flight[(r, t)] != want[(r, t)]
        ]
    )


def without_landing(board: str, keys: set[tuple[str, str]]) -> str:
    """The board with the landing rows removed from both tables.

    Only those rows are dropped: everything else is still compared and still has to
    be what a regeneration writes, so the exemption cannot spread.
    """
    kept = []
    for line in board.splitlines():
        match = BOARD_ROW.match(line) or FLIGHT_ROW.match(line)
        if match and (norm_role(match.group(1)), match.group(2)) in keys:
            continue
        kept.append(line)
    return "\n".join(kept) + "\n"


def _feature_rows(root: Path) -> list[str]:
    """One row per open feature: its owner and the squad attached under that owner."""
    from . import config, engine

    records = engine.visible_feature_records(root)
    squads: dict[str, list[str]] = {}
    for role in engine.list_roles(root):
        for instance in engine.instances_of(root, role):
            under = engine.instance_under(root, instance)
            if under:
                squads.setdefault(under.lower(), []).append(instance)
    rows = []
    from .records import id_sort_key

    for record in sorted(records, key=lambda r: id_sort_key(r.get("id", ""))):
        if record.get("state") not in config.FEATURE_OPEN_STATES:
            continue
        owner = record.get("owner") or "-"
        squad = ", ".join(sorted(squads.get(owner.lower(), []))) or "-"
        paths = ", ".join(record.get("paths") or []) or "-"
        rows.append(
            f"| {_escape_cell(record['id'])} | {_escape_cell(record['state'])} "
            f"| {_escape_cell(owner)} | {_escape_cell(squad)} | {_escape_cell(paths)} |"
        )
    return rows


_ACRONYM_ROLES = {"ceo", "cfo", "coo", "cto"}


def _shared_services() -> str:
    """The roles attached to no feature, as the config lists them."""
    from . import config

    return ", ".join(
        role.upper() if role in _ACRONYM_ROLES else role.replace("-", " ").title()
        for role in config.FEATURE_SHARED_ROLES
    )


def _shared_services_line() -> str:
    return f"Shared services serve every feature and are attached to none: {_shared_services()}."


def _render_feature_table(text: str, root: Path) -> str:
    """Rewrite the feature table, inserting the section on a board that lacks it.

    The board is written on the base branch at the merge, so a feature branch never
    carries it; the first merge after this change is what adds the section.
    """
    lines = text.splitlines()
    if FEATURE_HEAD not in lines:
        marker = "## In flight"
        if marker not in lines:
            return text
        at = lines.index(marker)
        section = [
            "## Feature teams (rendered)",
            "",
            _shared_services_line(),
            "",
            FEATURE_HEAD,
            "|---|---|---|---|---|",
            *_feature_rows(root),
            "",
        ]
        return "\n".join(lines[:at] + section + lines[at:]) + "\n"
    start = lines.index(FEATURE_HEAD)
    end = start + 1
    if end < len(lines) and re.fullmatch(r"\|[-| ]+\|", lines[end]):
        end += 1
    while end < len(lines) and lines[end].startswith("|"):
        end += 1
    table = [FEATURE_HEAD, "|---|---|---|---|---|", *_feature_rows(root)]
    out = lines[:start] + table + lines[end:]
    for i, line in enumerate(out):
        if line.startswith("Shared services serve every feature"):
            out[i] = _shared_services_line()
            break
    return "\n".join(out) + "\n"


def render(
    tasks: dict[tuple[str, str], dict[str, str]], board: str, root: Path | None = None
) -> str:
    """Rewrite both tables from `tasks`, leaving every other section verbatim.

    It reuses the same accessors the assertions read through, so the generator and
    the check cannot disagree - a second implementation of the table shape is how
    this drifted in the first place. An In-flight row keeps its title, priority and
    artifact; only the agent and state cells are derived.
    """
    order = list(FLOOR)
    rows = sorted(
        tasks,
        key=lambda k: (order.index(k[0]) if k[0] in order else len(order), k[0], int(k[1][2:])),
    )
    table = [TABLE_HEAD, "|---|---|---|---|---|---|"]
    for key in rows:
        fields = tasks[key]
        table.append(
            "| "
            + " | ".join(
                [
                    _escape_cell(display_role(key[0])),
                    _escape_cell(key[1]),
                    _escape_cell(fields.get("area") or "-"),
                    _escape_cell(fields.get("status", "")),
                    _escape_cell(fields.get("pr") or "-"),
                    _escape_cell(fields.get("merge_commit") or "-"),
                ]
            )
            + " |"
        )
    lines = board.splitlines()
    if TABLE_HEAD not in lines:
        raise ValueError(
            f"the board carries no {TABLE_HEAD!r} table: the skeleton is templates/Docs/Board.md"
        )
    start = lines.index(TABLE_HEAD)
    end = next(
        (i for i, line in enumerate(lines) if line.startswith(TABLE_ANCHOR)),
        None,
    )
    if end is None:
        raise ValueError(
            f"the board table is not closed by a {TABLE_ANCHOR!r} anchor: the skeleton "
            "is templates/Docs/Board.md"
        )
    lines = lines[:start] + table + [""] + lines[end:]

    listed = {}
    for match in FLIGHT_ROW.findall(board):
        listed[(norm_role(match[0]), match[1])] = match
    flight = [FLIGHT_HEAD, "|---|---|---|---|---|"]
    for key in rows:
        fields = tasks[key]
        if fields.get("status") not in OPEN:
            continue
        old = listed.get(key)
        if old is not None:
            cells = [
                _escape_cell(display_role(key[0])),
                _escape_cell(f"{key[1]} {old[2]}".strip()),
                _escape_cell(old[3]),
                _escape_cell(fields["status"]),
                _escape_cell(old[5]),
            ]
        else:
            cells = [
                _escape_cell(display_role(key[0])),
                _escape_cell(f"{key[1]} {fields.get('title', '')}".strip()),
                _escape_cell(fields.get("priority", "-")),
                _escape_cell(fields["status"]),
                "-",
            ]
        flight.append("| " + " | ".join(cells) + " |")
    i = lines.index(FLIGHT_HEAD)
    j = next((idx for idx, line in enumerate(lines) if line.startswith(FLIGHT_ANCHOR)), None)
    if j is None:
        raise ValueError(
            f"the in-flight table is not closed by a {FLIGHT_ANCHOR!r} anchor: "
            "the skeleton is templates/Docs/Board.md"
        )
    after = "\n".join(lines[:i] + flight + [""] + lines[j:]) + "\n"
    if root is not None:
        after = _render_feature_table(after, root)
    return after


def _diff_lines(before: str, after: str) -> list[str]:
    """The unified diff body of two renders, without the file headers."""
    return [
        line
        for line in difflib.unified_diff(
            before.splitlines(), after.splitlines(), "committed", "rendered", lineterm="", n=0
        )
        if not line.startswith(("---", "+++", "@@"))
    ]


def _untouched_keys(baseline: str, board: str) -> set[tuple[str, str]]:
    """The rows this revision left exactly as the base revision had them.

    The board is a projection of queues that move under every lane, so a cell a
    sibling flipped after the branch point is stale on any board that was rendered
    before it - re-rendering does not converge, and the lane that edits the board
    can never be green (measured twice on T-0038: "releaseengineer T-0002 board
    blocked vs queue doing"). A row the diff does not touch is not this author's
    finding; the merge re-renders the rest.
    """
    before_rows, before_flight = board_rows(baseline), in_flight(baseline)
    after_rows, after_flight = board_rows(board), in_flight(board)
    keys = set(before_rows) | set(after_rows) | set(before_flight) | set(after_flight)
    return {
        key
        for key in keys
        if before_rows.get(key) == after_rows.get(key)
        and before_flight.get(key) == after_flight.get(key)
    }


def _diff_key(line: str) -> tuple[str, str] | None:
    """The row a unified-diff line names, or ``None`` when it names no task."""
    body = line[1:] if line[:1] in ("+", "-") else line
    match = BOARD_ROW.match(body) or FLIGHT_ROW.match(body)
    return (norm_role(match.group(1)), match.group(2)) if match else None


def problems(
    tasks: dict[tuple[str, str], dict[str, str]],
    board: str,
    root: Path | None = None,
    baseline: str | None = None,
) -> list[str]:
    """Every row that contradicts the queues, named, plus any render drift.

    The row comparators run first because they name the cells; the render equality
    is the backstop for the cells they do not look at (an In-flight title, priority
    or artifact), with the landing rows removed from both sides.

    ``baseline`` is the board at the branch point: with it, a finding for a row this
    revision did not change is dropped, so a lane that edits the board answers for
    the cells it touched and not for a parallel lane's status drift. ``None`` (the
    on-disk `board --check`) compares every row, because there the committed file is
    the only revision in play.
    """
    rows = board_rows(board)
    flight = in_flight(board)
    untouched = _untouched_keys(baseline, board) if baseline is not None else set()
    found = mismatches(tasks, rows, untouched) + flight_mismatches(tasks, flight, rows, untouched)
    if found:
        return found
    landing = landing_keys(tasks, rows, flight)
    rest = {key: fields for key, fields in tasks.items() if key not in landing}
    stable = without_landing(board, landing)
    after = render(rest, stable, root)
    if after == stable:
        return []
    return [line for line in _diff_lines(stable, after) if _diff_key(line) not in untouched]
