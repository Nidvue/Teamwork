"""Coordination metrics, throughput diagnostics, review latency, and status summaries."""

from __future__ import annotations

import datetime
import json
import re
import time
from collections import Counter
from collections.abc import Callable
from pathlib import Path
from typing import Any

from . import harness
from .config import (
    DIR_RUNTIME,
    F_LEDGER,
    LAYER_OWNER,
    PRIORITY_ORDER,
    TEST_LAYERS,
)
from .gitutil import branch_exists, is_git_repo
from .io import atomic_write
from .layout import (
    docs_dir,
    instances_of,
    known_instances,
    list_agents,
    list_roles,
    project_of,
    retired_dir,
    reviews_path,
    task_file,
    tests_path,
)
from .names import one_line, pascal, resolve_role
from .records import (
    days_since,
    executable,
    local_dep_map,
    norm_role,
    parse_reviews,
    parse_tasks,
    parse_tests,
)

__all__ = [
    "COORD_CHECK_TITLE",
    "COORD_CREDIT_DAYS",
    "COORD_CREDIT_FLOOR",
    "COORD_MERGE_FLOOR",
    "COORD_MERGE_STALL_HOURS",
    "COORD_OPEN",
    "COORD_PR_TERMINAL",
    "COORD_RECLAIM_DAYS",
    "COORD_TASK_TERMINAL",
    "COORD_TRUST_FLOOR",
    "COORD_VERDICT_FLOOR",
    "COORD_VERDICT_SHARE",
    "COORD_VERIFICATION_ROLES",
    "LANE_ROW_LIMIT",
    "PULSE_HEARTBEAT",
    "STATUS_ACTIVITY_MAX",
    "STATUS_LAST_MAX",
    "_ACTIVITY_VERB",
    "_LANE_OUTCOMES",
    "_VERDICTS",
    "_activity_age",
    "_activity_text",
    "_clip_words",
    "_coord_finding",
    "_coordination_print",
    "_evidence_body",
    "_evidence_commands",
    "_first_word_in",
    "_lane_is_terminal",
    "_lane_model_text",
    "_lane_row",
    "_ledger_verdicts",
    "_model_for",
    "_model_label",
    "_pr_task",
    "_print_throughput",
    "_pulse_age",
    "_ready_for_role",
    "_recent_reclaims",
    "_sha7",
    "_signal",
    "_status_activity",
    "_status_clock",
    "_status_counts",
    "_status_elapsed",
    "_status_row",
    "_task_id_in",
    "all_tasks",
    "coordination_report",
    "duplicate_task_pairs",
    "idle_test_roles",
    "iter_tasks",
    "lane_rows",
    "lane_runtime_live",
    "merge_health",
    "pr_is_abandoned",
    "pr_owes_action",
    "recent_activity",
    "review_economy",
    "review_latency",
    "status_meta",
    "status_rows",
    "status_snapshot",
    "task_owes_action",
    "throughput_report",
    "write_pulse_heartbeat",
]

STATUS_LAST_MAX = 200
STATUS_ACTIVITY_MAX = 48
LANE_ROW_LIMIT = 6
PULSE_HEARTBEAT = "Pulse.json"

_ACTIVITY_VERB = {
    "lane.start": "lane started",
    "commit": "commit",
    "selfcheck": "self-check",
    "review.claim": "review",
    "review.verdict": "review",
    "message.send": "message",
}

_LANE_OUTCOMES = ("done", "lost", "timeout", "stopped", "failed")
_VERDICTS = ("pass", "fail")

COORD_OPEN = ("todo", "doing", "paused", "selfcheck", "blocked", "review")
COORD_PR_TERMINAL = ("merged", "closed", "superseded")
COORD_TASK_TERMINAL = ("done", "dropped", "superseded")
COORD_VERIFICATION_ROLES = ("reviewer", "security-auditor", "tester")
COORD_VERDICT_FLOOR = 6
COORD_MERGE_FLOOR = 4
COORD_TRUST_FLOOR = 8
COORD_VERDICT_SHARE = 0.75
COORD_RECLAIM_DAYS = 7
COORD_MERGE_STALL_HOURS = 24
COORD_CREDIT_DAYS = 14
COORD_CREDIT_FLOOR = 5

COORD_CHECK_TITLE = {
    "diversity": "diversity - lanes that share a model, a context and a queue fail together",
    "trust": "trust - a single source is provisional, a copied check is no check",
    "turf": "turf - a conflicting directive is not a hostile agent",
    "merge": "merge health - work that conflicts gets abandoned, not fixed",
    "capacity": "capacity - a starved queue makes every lane poll and race",
    "review": "review throughput - the queue cannot move faster than its lanes",
}

_CREDIT_REV_RE = re.compile(r"@([0-9a-f]{7,40})\b")


def _resolve_engine_attr(name: str, explicit: Any = None) -> Any:
    if explicit is not None:
        return explicit
    from . import engine

    return getattr(engine, name)


def iter_tasks(root: Path, statuses=None):
    """Yield (role, task) for every task on every role queue."""
    for role in list_roles(root):
        for t in parse_tasks(task_file(root, role)):
            if statuses is None or t["status"] in statuses:
                yield role, t


def all_tasks(root: Path) -> list:
    return list(iter_tasks(root))


def idle_test_roles(root: Path, records: list | None = None) -> list:
    """Staffed roles that have designed no test of their own layer yet."""
    records = records if records is not None else parse_tests(tests_path(root))
    return [
        owner
        for layer in TEST_LAYERS
        if (owner := LAYER_OWNER[layer])
        and instances_of(root, owner)
        and not any(r["layer"] == layer for r in records)
    ]


def _ready_for_role(root: Path, role: str) -> list:
    tasks = parse_tasks(task_file(root, role))
    lookup = local_dep_map(tasks)
    cache: dict = {}
    ready = [t for t in tasks if executable(t, lookup, cache, root)]
    ready.sort(key=lambda t: (PRIORITY_ORDER.get(t["priority"], 9), t["created"], t["id"]))
    return ready


def _iso_epoch(raw: str) -> float | None:
    """Convert an ISO timestamp (including trailing ``Z``) to epoch seconds."""
    text = (raw or "").strip()
    if not text:
        return None
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    try:
        stamp = datetime.datetime.fromisoformat(text)
    except ValueError:
        return None
    if stamp.tzinfo is None:
        return stamp.timestamp()
    return stamp.astimezone(datetime.UTC).timestamp()


def review_latency(root: Path, *, ledger_read_fn: Callable[[Path], list] | None = None) -> dict:
    """Claim -> verdict durations from the ledger, in minutes."""
    read_ledger = _resolve_engine_attr("ledger_read", ledger_read_fn)
    claims: dict = {}
    durations = []
    for record in read_ledger(root):
        action = record.get("action")
        key = (norm_role(record.get("role") or ""), (record.get("target") or "").upper())
        stamp_ts = _iso_epoch(record.get("ts") or "")
        if stamp_ts is None:
            continue
        if action == "review.claim":
            claims[key] = stamp_ts
        elif action in ("review.pass", "review.fail") and key in claims:
            durations.append((stamp_ts - claims.pop(key)) / 60)
    durations.sort()

    def pct(share: float):
        if not durations:
            return None
        return round(durations[min(len(durations) - 1, int(len(durations) * share))], 1)

    return {
        "count": len(durations),
        "p50": pct(0.5),
        "p90": pct(0.9),
        "max": round(durations[-1], 1) if durations else None,
    }


def _status_clock(seconds: int) -> str:
    """The five-column clock the widget draws: ``42s``, ``3m01s``, ``15m``, ``1h05m``."""
    if seconds < 60:
        return f"{seconds}s"
    if seconds < 3600:
        minutes, rest = divmod(seconds, 60)
        return f"{minutes}m" if minutes >= 10 else f"{minutes}m{rest:02d}s"
    return f"{seconds // 3600}h{seconds % 3600 // 60:02d}m"


def _status_elapsed(seconds: int) -> str:
    if seconds < 60:
        return f"{seconds}s"
    if seconds < 3600:
        return f"{seconds // 60}m{seconds % 60:02d}s"
    return f"{seconds // 3600}h{seconds % 3600 // 60:02d}m"


def recent_activity(root: Path, limit_bytes: int = 65536) -> dict:
    """The newest ledger event per actor, read from a bounded tail.

    The widget asks "what is this agent doing right now", and the ledger is the one
    store every engine command appends to as it happens. Reading the whole file
    would cost a 7k-record parse on every 2 s refresh, so only the tail is read;
    an actor whose last event is older than the tail simply has no entry and the
    panel shows the lane state instead of a stale command. The first line of the
    tail is dropped unless it is whole, because a seek can land mid-record.
    """
    path = root / F_LEDGER
    if not path.exists():
        return {}
    try:
        size = path.stat().st_size
        with path.open("rb") as handle:
            start = max(0, size - max(limit_bytes, 1))
            handle.seek(start)
            chunk = handle.read().decode("utf-8", errors="replace")
    except OSError:
        return {}
    lines = chunk.splitlines()
    if start > 0 and lines:
        lines = lines[1:]
    newest: dict = {}
    for line in lines:
        text = line.strip()
        if not text:
            continue
        try:
            record = json.loads(text)
        except ValueError:
            continue
        if not isinstance(record, dict):
            continue
        actor = str(record.get("actor") or "")
        if actor:
            newest[pascal(actor)] = record
    return newest


def _activity_text(record: dict) -> str:
    """One line for a ledger event: what ran, on what, and the result it reported."""
    action = one_line(str(record.get("action") or ""))
    target = one_line(str(record.get("target") or ""))
    detail = one_line(str(record.get("detail") or ""))
    head = " ".join(part for part in (action, target) if part)
    text = f"{head} - {detail}" if head and detail else (head or detail)
    return text[:STATUS_LAST_MAX]


def _activity_age(record: dict, now: float) -> int | None:
    stamp = str(record.get("ts") or "")
    when_ts = _iso_epoch(stamp)
    if when_ts is None:
        return None
    when = datetime.datetime.fromtimestamp(when_ts)
    return max(int(now - when.timestamp()), 0)


def _first_word_in(text: str, words: tuple, default: str = "") -> str:
    for token in text.split():
        clean = token.strip(".,:;()[]")
        if clean in words:
            return clean
    return default


def _sha7(text: str) -> str:
    for token in text.split():
        clean = token.strip(".,:;()[]")
        if len(clean) >= 7 and all(ch in "0123456789abcdef" for ch in clean[:7]):
            return clean[:7]
    return ""


def _task_id_in(text: str) -> str:
    for token in text.split():
        clean = token.strip(".,:;()[]")
        if len(clean) == 6 and clean.startswith("T-") and clean[2:].isdigit():
            return clean
    return ""


def _clip_words(value: str, limit: int) -> str:
    """Clip a phrase at a word boundary so a row never ends mid-token."""
    clean = one_line(value)
    if len(clean) <= limit:
        return clean
    if limit <= 1:
        return "…"[:limit]
    cut = clean[: limit - 1].rstrip()
    space = cut.rfind(" ")
    if space > 0:
        cut = cut[:space]
    return f"{cut.rstrip()}…"


def _status_activity(record: dict, fallback: str) -> str:
    """The compact state string a row draws: one short verb, one target, no prose."""
    action = one_line(str(record.get("action") or ""))
    if not action:
        return _clip_words(fallback, STATUS_ACTIVITY_MAX)
    detail = one_line(str(record.get("detail") or ""))
    target = one_line(str(record.get("target") or ""))
    head = [_ACTIVITY_VERB.get(action, action)]
    tail = target
    if action == "lane.finish":
        head = ["lane", _first_word_in(detail, _LANE_OUTCOMES, "done")]
    elif action == "commit":
        tail = _sha7(target) or _sha7(detail) or target
    elif action in ("selfcheck", "review.verdict"):
        verdict = _first_word_in(detail, _VERDICTS)
        if verdict:
            head = [head[0], verdict]
    elif action in ("review.claim", "message.send"):
        tail = _task_id_in(target) or _task_id_in(detail) or target
    return _clip_words(" ".join(part for part in (*head, tail) if part), STATUS_ACTIVITY_MAX)


def _lane_is_terminal(run: dict | None) -> bool:
    """True when the newest lane record for an instance has already ended."""
    from . import lanes as lane_runtime

    return run is not None and str(run.get("state") or "") not in lane_runtime.LIVE


def _status_row(
    instance: str,
    now: float,
    live: dict,
    held: dict,
    titles: dict,
    dispatching: float = 0.0,
    activity: dict | None = None,
    newest: dict | None = None,
) -> dict:
    """One instance's live state: the lane record if it runs, else the claim.

    ``dispatching`` is the age in seconds of the CEO's last pulse. The CEO is the
    leader session: when it holds no task it is still running the loop (dispatch,
    arbitration, folding), so a fresh pulse is work, not idleness - the panel says
    ``dispatching`` instead of ``idle`` for it.
    """
    run = live.get(pascal(instance)) or {}
    task = ""
    title_role = resolve_role(instance)
    if run.get("task"):
        owner = str(run.get("review_owner") or "")
        task = f"{owner}/{run['task']}" if owner else str(run["task"])
        if owner:
            title_role = resolve_role(owner)
    else:
        claimed = held.get(pascal(instance)) or ("", "")
        title_role, task = resolve_role(claimed[0]), str(claimed[1])
    elapsed = None
    elapsed_seconds = None
    budget_seconds = None
    remaining_seconds = None
    remaining_text = "-"
    progress = "idle"
    progress_pct = None
    if run:
        elapsed = max(int(now - float(run.get("created") or now)), 0)
        minutes = int(run.get("minutes") or 0)
        budget = minutes * 60
        percent = min(int(elapsed * 100 / budget), 100) if budget else 0
        progress = f"attempt {run.get('attempt')}/{run.get('attempts')}, {percent}% of {minutes}m"
        progress_pct = percent if budget else None
        elapsed_seconds = elapsed
        budget_seconds = budget
        if budget > 0:
            remaining_seconds = max(budget - elapsed, 0)
            remaining_text = _status_clock(remaining_seconds)
    elif task:
        progress = "claimed, no lane record"
    elif dispatching:
        progress = f"dispatching (last pulse {int(dispatching // 60)}m ago)"
    title = str(titles.get((title_role, task.rsplit("/", 1)[-1]), ""))
    if dispatching and not task and not run:
        title = "pulse: dispatch, arbitrate, fold"
    events = activity or {}
    state = "busy" if (task or run or dispatching) else "idle"
    record = events.get(pascal(instance)) or {}
    if not record and state == "busy":
        record = events.get(pascal(resolve_role(instance))) or {}
    last = _activity_text(record)
    stalled = bool(task) and not run and _lane_is_terminal((newest or {}).get(pascal(instance)))
    if stalled:
        state = "stalled"
        progress = "claimed, no live lane"
        elapsed = None
        elapsed_seconds = None
        budget_seconds = None
        remaining_seconds = None
        remaining_text = "-"
        progress_pct = None
    return {
        "instance": instance,
        "role": resolve_role(instance),
        "state": state,
        "task": task,
        "title": title,
        "elapsed": elapsed,
        "elapsed_text": _status_elapsed(elapsed) if elapsed is not None else "-",
        "elapsed_seconds": elapsed_seconds,
        "budget_seconds": budget_seconds,
        "remaining_seconds": remaining_seconds,
        "remaining_text": remaining_text,
        "progress": progress,
        "progress_pct": progress_pct,
        "stalled": stalled,
        "activity": _status_activity(record, last),
        "lane": str(run.get("id") or ""),
        "lane_state": str(run.get("state") or ""),
        "last": last,
        "last_at": str(record.get("ts") or ""),
        "last_seconds": _activity_age(record, now),
    }


def _model_for(
    config: dict,
    instance: str,
    role: str,
    *,
    root: Path | None = None,
    cost_gate_fn: Callable[[Path], bool] | None = None,
) -> tuple:
    """The pair an instance runs with: its agent entry, else its role default."""
    if root is not None:
        gate_fn = _resolve_engine_attr("_cost_gate", cost_gate_fn)
        if not gate_fn(root):
            return "", ""
    wanted = pascal(instance)
    for key, entry in config["agents"].items():
        if pascal(key) == wanted and isinstance(entry, dict):
            return str(entry.get("model") or ""), str(entry.get("provider") or "")
    entry = config["roles"].get(role)
    if isinstance(entry, dict):
        return str(entry.get("model") or ""), str(entry.get("provider") or "")
    return "", ""


def _lane_row(run: dict, now: float, config: dict) -> dict:
    """One lane as the feed and the widget print it."""
    instance = str(run.get("agent") or "")
    role = str(run.get("role") or resolve_role(instance)) if instance else ""
    cfg_model, cfg_provider = _model_for(config, instance, role)
    model = str(run.get("model") or cfg_model or "")
    provider = str(run.get("provider") or cfg_provider or "")
    elapsed = max(int(now - float(run.get("created") or now)), 0)
    review = bool(str(run.get("review_owner") or ""))
    return {
        "id": str(run.get("id") or ""),
        "instance": instance,
        "role": role,
        "task": "" if review else str(run.get("task") or ""),
        "state": str(run.get("state") or ""),
        "elapsed_text": _status_elapsed(elapsed),
        "model": model,
        "provider": provider,
        "phase": str(run.get("phase") or ""),
        "tier": str(run.get("tier") or ""),
        "attempt": f"{int(run.get('attempt') or 0)}/{int(run.get('attempts') or 0)}",
    }


def lane_rows(runs: list, now: float, config: dict) -> list:
    """The lanes worth showing: live first, then newest, bounded and stable."""
    from . import lanes as lane_runtime

    ordered = sorted(
        runs,
        key=lambda run: (
            run.get("state") not in lane_runtime.LIVE,
            -float(run.get("created") or 0),
            str(run.get("id") or ""),
        ),
    )
    return [_lane_row(run, now, config) for run in ordered[:LANE_ROW_LIMIT]]


def status_snapshot(
    root: Path,
    *,
    review_is_held_fn: Callable[[dict], bool] | None = None,
    load_model_config_fn: Callable[[Path], dict] | None = None,
) -> tuple:
    """Instance rows and lane rows from one settle and one Settings read."""
    from . import lanes as lane_runtime

    is_held = _resolve_engine_attr("review_is_held", review_is_held_fn)
    read_models = _resolve_engine_attr("load_model_config", load_model_config_fn)

    now = time.time()
    runs = lane_runtime.settle(root)
    live: dict = {}
    for run in runs:
        if run.get("state") not in lane_runtime.LIVE:
            continue
        agent = pascal(str(run.get("agent") or ""))
        if not agent:
            continue
        previous = live.get(agent)
        if previous is None or float(run.get("created") or 0) > float(previous.get("created") or 0):
            live[agent] = run
    newest: dict = {}
    for run in runs:
        agent = pascal(str(run.get("agent") or ""))
        if not agent:
            continue
        previous = newest.get(agent)
        if previous is None or float(run.get("created") or 0) > float(previous.get("created") or 0):
            newest[agent] = run
    held: dict = {}
    for role in list_roles(root):
        for task in parse_tasks(task_file(root, role)):
            if task["status"] in ("doing", "selfcheck") and task.get("claimed_by"):
                held[pascal(task["claimed_by"])] = (resolve_role(role), task["id"])
            elif is_held(task):
                held[pascal(task["review_claim"])] = (resolve_role(role), task["id"])
    titles = {
        (resolve_role(role), str(t["id"])): str(t.get("title") or "")
        for role, t in iter_tasks(root)
    }
    config = read_models(root)
    pulse_age = _pulse_age(root, now)
    activity = recent_activity(root)
    rows = [
        _status_row(
            name,
            now,
            live,
            held,
            titles,
            dispatching=pulse_age if resolve_role(name) == "ceo" else 0.0,
            activity=activity,
            newest=newest,
        )
        for name in known_instances(root)
    ]
    for row in rows:
        row["model"], row["provider"] = _model_for(config, row["instance"], row["role"])
    return rows, lane_rows(runs, now, config)


def status_rows(
    root: Path,
    *,
    review_is_held_fn: Callable[[dict], bool] | None = None,
    load_model_config_fn: Callable[[Path], dict] | None = None,
) -> list:
    """Every instance's live state, from the queue claim and the lane records.

    The queue says who holds what; ``Runtime/Lanes`` says what is actually
    running, so a claim left behind by a dead lane reads as busy with no lane
    record instead of as work in flight. Reconciling a lane whose process ended
    without an outcome file is the same write every lane command performs.
    """
    return status_snapshot(
        root,
        review_is_held_fn=review_is_held_fn,
        load_model_config_fn=load_model_config_fn,
    )[0]


def write_pulse_heartbeat(root: Path, minutes: int, actor: str) -> None:
    """Record that the CEO's loop just ran, so `status` shows it as dispatching.

    The CEO is a leader session, not an engine process; its work is the pulse. A
    heartbeat is the only honest signal that the loop is alive, so the panel reads
    this file instead of guessing. Best effort: a failed write must never stop a
    wake.
    """
    payload = {"ts": time.time(), "minutes": max(int(minutes), 1), "actor": actor or "ceo"}
    try:
        atomic_write(root / DIR_RUNTIME / PULSE_HEARTBEAT, json.dumps(payload) + "\n")
    except OSError:
        return


def _pulse_age(root: Path, now: float) -> float:
    """Seconds since the last pulse, or 0 when none is fresh (or unreadable)."""
    path = root / DIR_RUNTIME / PULSE_HEARTBEAT
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
        ts = float(payload.get("ts") or 0)
        minutes = max(int(payload.get("minutes") or 5), 1)
    except (OSError, ValueError, TypeError):
        return 0.0
    age = now - ts
    if age < 0 or age > minutes * 60:
        return 0.0
    return age


def status_meta(root: Path, rows: list, lanes_shown: list) -> dict:
    """The aggregate the panel and the widget print instead of idle detail rows."""
    from . import lanes as lane_runtime

    runs = lane_runtime.load_runs(root)
    activated = {pascal(str(run.get("agent") or "")) for run in runs}
    activated |= {pascal(row["instance"]) for row in rows}
    activated.discard("")
    retired_root = retired_dir(root)
    retired = (
        len([path for path in retired_root.iterdir() if path.is_dir()])
        if retired_root.is_dir()
        else 0
    )
    live_total = sum(1 for run in runs if run.get("state") in lane_runtime.LIVE)
    return {
        "activated": len(activated),
        "retired": retired,
        "lanes_live": live_total,
        "lanes_ended": len(runs) - live_total,
    }


def _lane_model_text(provider: str, model: str) -> str:
    """``provider/model`` when both are known, the one that is known, else a dash."""
    if provider and model:
        return f"{provider}/{model}"
    return model or provider or "-"


def _status_counts(
    root: Path,
    rows: list,
    *,
    awaiting_review_fn: Callable[[Path], list] | None = None,
) -> dict:
    """Team-wide totals for the UI header, not the narrowed --agent view."""
    get_awaiting = _resolve_engine_attr("awaiting_review", awaiting_review_fn)
    return {
        "busy": sum(1 for row in rows if row["state"] == "busy"),
        "stalled": sum(1 for row in rows if row["state"] == "stalled"),
        "idle": sum(1 for row in rows if row["state"] == "idle"),
        "ready": sum(len(_ready_for_role(root, role)) for role in list_roles(root)),
        "review": len(get_awaiting(root)),
    }


def lane_runtime_live() -> tuple:
    from . import lanes as lane_runtime

    return lane_runtime.LIVE


def _coord_finding(
    code: str, check: str, severity: str, subject: str, detail: str, fix: str
) -> dict:
    return {
        "code": code,
        "check": check,
        "severity": severity,
        "subject": subject,
        "detail": detail,
        "fix": fix,
    }


def _signal(text) -> str:
    """A comparison key that survives wording noise: lowercase words only."""
    return re.sub(r"[^a-z0-9]+", " ", str(text or "").lower()).strip()


def _evidence_body(value) -> str:
    """The command/result line without the engine's appended evidence packet."""
    text = str(value or "")
    return re.split(r"\s\|\s(?:artifacts|baseline|replay):", text, maxsplit=1)[0].strip()


def _ledger_verdicts(root: Path, *, ledger_read_fn: Callable[[Path], list] | None = None) -> dict:
    """Reviewer verdicts by instance, from the append-only trail."""
    read_ledger = _resolve_engine_attr("ledger_read", ledger_read_fn)
    out: dict = {}
    for record in read_ledger(root):
        action = record.get("action")
        if action not in ("review.pass", "review.fail"):
            continue
        actor = pascal(record.get("actor") or "")
        if not actor:
            continue
        row = out.setdefault(actor, {"pass": 0, "fail": 0})
        row["pass" if action.endswith("pass") else "fail"] += 1
    return out


def _model_label(
    root: Path, lane: str, *, resolved_model_fn: Callable[[Path, str], dict] | None = None
) -> str:
    get_model = _resolve_engine_attr("resolved_model", resolved_model_fn)
    entry = get_model(root, lane)
    provider = (entry.get("provider") or "").strip()
    model = (entry.get("model") or "").strip()
    if provider and model:
        return f"{provider}/{model}"
    return model or provider


def pr_owes_action(pr: dict) -> bool:
    """Does this PR record still say somebody owes the forge an action?

    Read from the record alone, never from the case in front of you:

    * ``merged`` / ``closed`` / ``superseded`` are terminal by their own status;
    * ``approved`` is terminal only once the record carries the ``merge_commit``
      that landed it - an approval with no commit is still an owed merge;
    * every other status (``open``, ``in-review``, ``changes-requested``, and any
      status this engine does not know) still expects an action. An unknown
      status fails closed: a record the engine cannot read is not evidence that
      the work finished.
    """
    status = re.sub(r"[\s_]+", "-", (pr.get("status") or "").strip().lower())
    if status in COORD_PR_TERMINAL:
        return False
    if status == "approved" and (pr.get("merge_commit") or "").strip():
        return False
    return True


def task_owes_action(task) -> bool:
    """Does the task behind a PR still owe the team an outcome?

    ``None`` (no task record resolves) fails closed, for the same reason an
    unknown PR status does: the absence of a finished task is not evidence that
    the work landed.
    """
    if not task:
        return True
    status = (task.get("status") or "").strip().lower()
    return status not in COORD_TASK_TERMINAL


def pr_is_abandoned(pr: dict, task, branch_gone: bool) -> bool:
    """A PR the forge still has open, whose branch is gone, whose work is live.

    All three conditions come from a record and all three must hold. The rule is
    about the records, not about the PRs that first exposed the defect:

    1. the PR status still expects an action (:func:`pr_owes_action`);
    2. the branch the record names no longer resolves in the git repository;
    3. the task it was opened for is not terminal (:func:`task_owes_action`).

    A `superseded` PR, a merged or approved-and-merged one, and any PR whose
    task is done or dropped are history: their branch is gone because the work
    ended. Only a live PR on a dead branch is abandonment - the case where work
    disappears and no record says so.
    """
    return bool(branch_gone) and pr_owes_action(pr) and task_owes_action(task)


def _pr_task(pr: dict, index: dict):
    """The task a PR record names, or ``None`` when it cannot be resolved.

    ``index`` maps ``(role, T-id)`` to the task. Task ids are unique per queue,
    not per team (every role has a T-0001), so the record's own ``role`` decides
    first. Without a usable role, a bare id that is unique across the queues
    still resolves; an ambiguous one does not, and the caller then fails closed.
    """
    handle = (pr.get("task") or "").strip().upper()
    if not handle:
        return None
    role = (pr.get("role") or "").strip().lower()
    if role and (role, handle) in index:
        return index[(role, handle)]
    candidates = [task for (_, tid), task in index.items() if tid == handle]
    if len(candidates) == 1:
        return candidates[0]
    return None


def duplicate_task_pairs(root: Path, threshold: float = 0.6) -> list:
    """Near-duplicate open tasks, as ``(percent, role, task, role, task)``.

    One implementation for both `audit` (which prints them) and `coordination`
    (which counts them as a diversity failure): two detectors drifting apart is
    how a duplicate survives one gate and passes the other.
    """
    items = []
    for name in list_roles(root):
        for task in parse_tasks(task_file(root, name)):
            if task["status"] in ("done", "dropped"):
                continue
            words = {w for w in re.findall(r"[a-z0-9]+", task["title"].lower()) if len(w) > 3}
            items.append((name, task, words))
    pairs = []
    for i in range(len(items)):
        for j in range(i + 1, len(items)):
            name1, task1, words1 = items[i]
            name2, task2, words2 = items[j]
            if not words1 or not words2:
                continue
            jaccard = len(words1 & words2) / len(words1 | words2)
            if jaccard >= threshold:
                pairs.append((int(jaccard * 100), name1, task1, name2, task2))
    return pairs


def _evidence_commands(text: str) -> list:
    """The command part of every '<cmd> @<rev> -> <result>' line in one evidence string."""
    out = []
    for chunk in re.split(r";\s*|\n", str(text or "")):
        if "@" in chunk and "->" in chunk:
            command = chunk.split("@", 1)[0].strip()
            if len(command) >= 8:
                out.append(re.sub(r"\s+", " ", command))
    return out


def review_economy(
    root: Path,
    tasks: list,
    *,
    ledger_read_fn: Callable[[Path], list] | None = None,
    same_revision_fn: Callable[[str, str], bool] | None = None,
    record_revision_fn: Callable[[dict], str] | None = None,
) -> dict:
    """Recent passes: how many cited a credit, how many re-reviewed a fix, and
    which reviews re-ran a gate already recorded green at the same revision.

    A review that repeats another role's command buys wall-clock, not
    independence: independence is about the author, so the duplication is
    measurable and is reported instead of defended.
    """
    read_ledger = _resolve_engine_attr("ledger_read", ledger_read_fn)
    same_rev = _resolve_engine_attr("_same_revision", same_revision_fn)
    rec_rev = _resolve_engine_attr("record_revision", record_revision_fn)

    cutoff_ts = datetime.datetime.now().timestamp() - COORD_CREDIT_DAYS * 86400
    index = {(norm_role(role), task["id"].upper()): task for role, task in tasks}
    by_id = {task["id"].upper(): task for _, task in tasks}
    recent, credited, repasses = 0, 0, 0
    for record in read_ledger(root):
        if record.get("action") != "review.pass":
            continue
        stamp_ts = _iso_epoch(record.get("ts") or "")
        if stamp_ts is None or stamp_ts < cutoff_ts:
            continue
        recent += 1
        target = (record.get("target") or "").upper()
        task = index.get((norm_role(record.get("role") or ""), target)) or by_id.get(target)
        if task is None:
            continue
        if "credited:" in (task.get("review_evidence") or ""):
            credited += 1
        if int(task.get("review_fails") or 0) >= 1:
            repasses += 1
    passing: dict = {}
    for test in parse_tests(tests_path(root)):
        if test.get("status") != "passing":
            continue
        command = re.sub(r"\s+", " ", (test.get("command") or "").strip())
        if len(command) >= 8:
            passing.setdefault(command, []).append(test)
    duplicated = []
    for role, task in tasks:
        evidence = task.get("review_evidence") or ""
        if not evidence:
            continue
        match = _CREDIT_REV_RE.search(evidence)
        rev = match.group(1) if match else ""
        for command in _evidence_commands(evidence):
            for test in passing.get(command, []):
                if same_rev(rec_rev(test), rev):
                    duplicated.append((f"{role}/{task['id']}", command, test["id"]))
                    break
    return {
        "days": COORD_CREDIT_DAYS,
        "recent_passes": recent,
        "credited_passes": credited,
        "delta_reviews": repasses,
        "duplicated": duplicated,
    }


def _recent_reclaims(root: Path, *, ledger_read_fn: Callable[[Path], list] | None = None) -> list:
    read_ledger = _resolve_engine_attr("ledger_read", ledger_read_fn)
    cutoff_ts = datetime.datetime.now().timestamp() - COORD_RECLAIM_DAYS * 86400
    rows = []
    for record in read_ledger(root):
        if record.get("action") != "task.reclaim":
            continue
        stamp_ts = _iso_epoch(record.get("ts") or "")
        if stamp_ts is not None and stamp_ts >= cutoff_ts:
            rows.append(record)
    return rows


def merge_health(root: Path, *, ledger_read_fn: Callable[[Path], list] | None = None) -> dict:
    """Time-resolved merge signal from the append-only trail.

    Unreadable rows and rows without a usable ISO timestamp are ignored: a
    corrupt record is not evidence of a merge or of a stall.
    """
    read_ledger = _resolve_engine_attr("ledger_read", ledger_read_fn)
    now_ts = datetime.datetime.now().timestamp()
    cutoff_ts = now_ts - COORD_MERGE_STALL_HOURS * 3600
    recent = 0
    latest_ts = None
    for record in read_ledger(root):
        if record.get("action") != "pr.merge":
            continue
        stamp_ts = _iso_epoch(str(record.get("ts") or ""))
        if stamp_ts is None:
            continue
        if stamp_ts >= cutoff_ts:
            recent += 1
        if latest_ts is None or stamp_ts > latest_ts:
            latest_ts = stamp_ts
    hours = max(0.0, (now_ts - latest_ts) / 3600) if latest_ts is not None else None
    return {"merges_24h": recent, "hours_since_last_merge": hours}


def coordination_report(
    root: Path,
    *,
    ledger_read_fn: Callable[[Path], list] | None = None,
    resolved_model_fn: Callable[[Path, str], dict] | None = None,
    awaiting_review_fn: Callable[[Path], list] | None = None,
    load_providers_fn: Callable[[Path], dict] | None = None,
    reap_slots_fn: Callable[[Path], list] | None = None,
    used_slots_fn: Callable[[Path, str], list] | None = None,
    open_review_items_fn: Callable[[Path], list] | None = None,
    busy_instances_fn: Callable[[Path], set] | None = None,
    expired_review_claims_fn: Callable[[Path], list] | None = None,
    review_is_held_fn: Callable[[dict], bool] | None = None,
    held_review_items_fn: Callable[[Path], list] | None = None,
    same_revision_fn: Callable[[str, str], bool] | None = None,
    record_revision_fn: Callable[[dict], str] | None = None,
) -> dict:
    """Measure the multi-agent failure modes the records can actually show.

    Every finding names the record it came from and the action that clears it;
    nothing here invents a metric the team does not already write down.
    """
    read_ledger = _resolve_engine_attr("ledger_read", ledger_read_fn)
    get_awaiting = _resolve_engine_attr("awaiting_review", awaiting_review_fn)
    get_providers = _resolve_engine_attr("load_providers", load_providers_fn)
    do_reap = _resolve_engine_attr("reap_slots", reap_slots_fn)
    get_used_slots = _resolve_engine_attr("used_slots", used_slots_fn)
    get_open_reviews = _resolve_engine_attr("open_review_items", open_review_items_fn)
    get_busy = _resolve_engine_attr("busy_instances", busy_instances_fn)
    get_expired_claims = _resolve_engine_attr("expired_review_claims", expired_review_claims_fn)
    is_held = _resolve_engine_attr("review_is_held", review_is_held_fn)
    get_held_items = _resolve_engine_attr("held_review_items", held_review_items_fn)

    tasks = all_tasks(root)
    open_tasks = [(role, t) for role, t in tasks if t.get("status") in COORD_OPEN]
    findings: list = []

    branches: dict = {}
    shared_refs: dict = {}
    for role, task in open_tasks:
        branch = (task.get("branch") or "").strip()
        if branch:
            branches.setdefault(branch, []).append(f"{role}/{task['id']}")
        shared = _signal(task.get("shared") or "")
        if shared:
            shared_refs.setdefault(shared, []).append(f"{role}/{task['id']}")

    for branch, holders in sorted(branches.items()):
        if len(holders) > 1:
            findings.append(
                _coord_finding(
                    "C-DIV-BRANCH",
                    "diversity",
                    "high",
                    branch,
                    f"one branch is attached to {len(holders)} open task(s): " + ", ".join(holders),
                    "give each task its own branch (`branch start` names it from the "
                    "task id); a shared branch guarantees the second PR conflicts",
                )
            )
    for pct, role1, task1, role2, task2 in duplicate_task_pairs(root):
        findings.append(
            _coord_finding(
                "C-DIV-TASK",
                "diversity",
                "medium",
                f"{role1}/{task1['id']} vs {role2}/{task2['id']}",
                f"{pct}% similar titles: {task1['title']!r} / {task2['title']!r}",
                "merge or re-scope the duplicate before two lanes produce the same "
                "artifact; `task add` a link to the original instead",
            )
        )
    for shared, holders in sorted(shared_refs.items()):
        if len(holders) > 1:
            findings.append(
                _coord_finding(
                    "C-DIV-SHARED",
                    "diversity",
                    "medium",
                    shared,
                    "one shared board/PR reference is claimed by " + ", ".join(holders),
                    "one task per reference, or record which lane owns which part",
                )
            )

    for role in COORD_VERIFICATION_ROLES:
        lanes = instances_of(root, role)
        if not lanes:
            continue
        if len(lanes) == 1:
            findings.append(
                _coord_finding(
                    "C-DIV-SINGLE",
                    "diversity",
                    "high" if role == "reviewer" else "medium",
                    lanes[0],
                    f"{role} is staffed with one lane ({lanes[0]}): the two-stage gate "
                    "has one stage and no cross-check",
                    f"add a second lane with `teamwork.py instance add {role} --count 1`, "
                    "then fan the verdicts across both",
                )
            )
            continue
        labels = {
            lane: _model_label(root, lane, resolved_model_fn=resolved_model_fn) for lane in lanes
        }
        known = {label for label in labels.values() if label}
        if len(known) == 1:
            label = next(iter(known))
            findings.append(
                _coord_finding(
                    "C-DIV-MODEL",
                    "diversity",
                    "high" if role == "reviewer" else "medium",
                    ", ".join(lanes),
                    f"every {role} lane resolves to the same model ({label}), so the "
                    "independent check shares one set of blind spots",
                    "pin one lane with `model set <lane> --provider ... --model ...`; "
                    "switching every lane needs the user's explicit demand "
                    "(`model auto --apply --allow-switch --reason '<who asked>'`)",
                )
            )

    for role, task in tasks:
        if task.get("review_status") != "passed":
            continue
        author = _signal(_evidence_body(task.get("evidence") or ""))
        reviewer = _signal(_evidence_body(task.get("review_evidence") or ""))
        if len(author) >= 20 and author == reviewer:
            findings.append(
                _coord_finding(
                    "C-TRUST-ECHO",
                    "trust",
                    "medium",
                    f"{role}/{task['id']}",
                    "the reviewer's evidence is the author's evidence verbatim, so the "
                    "check may have been copied instead of run",
                    "re-run the verification yourself and record your own command and "
                    "result; the reviewer's line is the independent signal",
                )
            )

    verdicts = _ledger_verdicts(root, ledger_read_fn=read_ledger)
    total_verdicts = sum(row["pass"] + row["fail"] for row in verdicts.values())
    if total_verdicts >= COORD_VERDICT_FLOOR:
        top_lane, top_row = max(
            verdicts.items(), key=lambda item: item[1]["pass"] + item[1]["fail"]
        )
        top_total = top_row["pass"] + top_row["fail"]
        share = top_total / total_verdicts
        if share >= COORD_VERDICT_SHARE:
            findings.append(
                _coord_finding(
                    "C-TRUST-MONOCULTURE",
                    "trust",
                    "high" if top_total == total_verdicts else "medium",
                    top_lane,
                    f"{top_total} of {total_verdicts} verdicts came from one Reviewer lane",
                    "fan the review queue across the Reviewer lanes (`pulse --commit` "
                    "does this one per lane); one lane is one blind spot",
                )
            )
    for lane, row in sorted(verdicts.items()):
        if row["pass"] >= COORD_TRUST_FLOOR and row["fail"] == 0:
            findings.append(
                _coord_finding(
                    "C-TRUST-NOFAIL",
                    "trust",
                    "low",
                    lane,
                    f"{row['pass']} passes and no finding ever recorded",
                    "sample one passed deliverable end to end with a second Reviewer, "
                    "or confirm the sample is genuinely defect-free",
                )
            )

    reclaims = _recent_reclaims(root, ledger_read_fn=read_ledger)
    if reclaims:
        who = ", ".join(
            f"{record.get('actor') or '?'}->{record.get('target') or '?'}"
            for record in reclaims[-4:]
        )
        findings.append(
            _coord_finding(
                "C-TURF-RECLAIM",
                "turf",
                "low",
                f"{len(reclaims)} reclaim(s) in {COORD_RECLAIM_DAYS} days",
                "recent take-overs: " + who,
                "reclaim only a silent lane; the engine now refuses while the owner "
                "holds a live slot. A disputed scope goes to the CEO, never to force",
            )
        )

    prs = parse_reviews(reviews_path(root))
    live_states = ("open", "approved", "changes-requested")
    total_prs = sum(1 for pr in prs if pr.get("status") in live_states + ("merged",))
    merged = sum(1 for pr in prs if pr.get("status") == "merged")
    if total_prs >= COORD_MERGE_FLOOR and merged / total_prs < 0.5:
        findings.append(
            _coord_finding(
                "C-MERGE-RATE",
                "merge",
                "medium",
                f"{merged}/{total_prs} merged",
                "most opened PRs never landed; conflicting work is being abandoned "
                "instead of rebased",
                "rebase each branch on the default branch before review, keep one "
                "writer per file, and re-scope a PR that conflicts twice",
            )
        )
    health = merge_health(root, ledger_read_fn=read_ledger)
    stalled_hours = health["hours_since_last_merge"]
    pending_review = bool(get_awaiting(root)) or any(
        pr.get("status") in ("open", "approved") for pr in prs
    )
    if pending_review and (stalled_hours is None or stalled_hours > COORD_MERGE_STALL_HOURS):
        hours_text = f"{stalled_hours:.1f}" if stalled_hours is not None else "infinite"
        findings.append(
            _coord_finding(
                "C-MERGE-STALL",
                "merge",
                "medium",
                f"{hours_text}h since last merge",
                f"{hours_text} hours since the last pr.merge; "
                f"{health['merges_24h']} merge(s) in the last 24h while a review or PR is open",
                "land the oldest open PR before opening more work; a merge older than "
                "24h with work waiting means the queue is not draining",
            )
        )
    project = project_of(root)
    if is_git_repo(project):
        task_index = {(norm_role(role), task["id"].upper()): task for role, task in tasks}
        abandoned = []
        for pr in prs:
            branch = (pr.get("branch") or "").strip()
            if not branch or branch_exists(project, branch):
                continue
            if pr_is_abandoned(pr, _pr_task(pr, task_index), True):
                abandoned.append(pr)
        if abandoned:
            findings.append(
                _coord_finding(
                    "C-MERGE-ABANDONED",
                    "merge",
                    "high",
                    f"{len(abandoned)} abandoned PR(s)",
                    "branch gone while the PR is open: "
                    + ", ".join(pr["id"] for pr in abandoned[:6]),
                    "re-open the branch from the PR head or close the PR with a reason; "
                    "silent abandonment is how work disappears",
                )
            )

    limits = get_providers(root)
    do_reap(root)
    over, free = [], 0
    for provider, cap in sorted(limits.items()):
        if provider == "default":
            continue
        used = len(get_used_slots(root, provider))
        free += max(cap - used, 0)
        if used > cap:
            over.append(f"{provider} {used}>{cap}")
    if over:
        findings.append(
            _coord_finding(
                "C-CAP-OVER",
                "capacity",
                "high",
                ", ".join(over),
                "more leases are held than the provider cap allows",
                "release stale leases (`slot reap`) and never acquire past the cap",
            )
        )
    latency = review_latency(root, ledger_read_fn=read_ledger)
    ready = 0
    for role in list_roles(root):
        queue = parse_tasks(task_file(root, role))
        lookup = local_dep_map(queue)
        cache: dict = {}
        ready += sum(1 for task in queue if executable(task, lookup, cache, root))
    if ready and free == 0:
        findings.append(
            _coord_finding(
                "C-CAP-STARVED",
                "capacity",
                "medium",
                f"{ready} ready / 0 free",
                "executable work exists but every provider slot is leased",
                "release finished leases, take work that needs no model call, or fan "
                "out on another provider; do not let lanes poll for a slot",
            )
        )

    open_reviews = get_open_reviews(root)
    review_lanes = len(instances_of(root, "reviewer"))
    if open_reviews and len(open_reviews) > 2 * review_lanes:
        oldest_review = max(days_since(t.get("created") or "") for _, t in open_reviews)
        findings.append(
            _coord_finding(
                "C-REVIEW-BACKLOG",
                "review",
                "medium",
                f"{len(open_reviews)} unclaimed / {review_lanes} lane(s), oldest {oldest_review}d",
                "the Reviewer queue is the team's throughput limit",
                "staff another Reviewer lane, send prose-only items to a fast "
                "review, and renew claims instead of re-claiming",
            )
        )
    if review_lanes > 2 * max(len(open_reviews), 1) and review_lanes > 2:
        lanes = instances_of(root, "reviewer")
        busy = get_busy(root)
        idle = [lane for lane in lanes if pascal(lane) not in busy]
        findings.append(
            _coord_finding(
                "C-REVIEW-OVERSUPPLY",
                "review",
                "low",
                f"{review_lanes} lane(s) / {len(open_reviews)} unclaimed",
                "reviewer lanes ("
                + ", ".join(lanes)
                + f") exceed twice the {len(open_reviews)} unclaimed item(s); "
                "idle reviewers: " + (", ".join(idle) or "none"),
                "retire or reuse an idle Reviewer lane; scale back up when the "
                "queue passes twice the lanes",
            )
        )
    expired = get_expired_claims(root)
    if expired:
        findings.append(
            _coord_finding(
                "C-REVIEW-LEASE",
                "review",
                "medium",
                ", ".join(
                    f"{lane} on {name}/{t['id']} {age}m" for name, t, lane, age in expired[:3]
                ),
                "a review claim outlived the lease it was granted, so the other lane "
                "may take the same deliverable over - duplicated review work",
                "renew the claim while reviewing, take the next one with "
                "`review --next`, and treat a repeated expiry as a lease that is too "
                "short for that profile",
            )
        )

    economy = review_economy(
        root,
        tasks,
        ledger_read_fn=read_ledger,
        same_revision_fn=same_revision_fn,
        record_revision_fn=record_revision_fn,
    )
    if economy["duplicated"]:
        rows = economy["duplicated"][:3]
        findings.append(
            _coord_finding(
                "C-REVIEW-DUP",
                "review",
                "low",
                ", ".join(row[0] for row in rows),
                "the review re-ran a gate another role already recorded green at the "
                "same revision: " + "; ".join(f"{row[1]} = {row[2]}" for row in rows),
                "cite it instead of re-running it (`review ... --result pass --credit "
                "<TS-id>`); re-run only the acceptance layer, the uncovered criteria "
                "and one sampled credit",
            )
        )
    if economy["recent_passes"] >= COORD_CREDIT_FLOOR and not economy["credited_passes"]:
        findings.append(
            _coord_finding(
                "C-REVIEW-NOCREDIT",
                "review",
                "medium",
                f"0/{economy['recent_passes']} passes in {economy['days']}d cited a credit",
                "every review is re-deriving gates another role already recorded at the "
                "same revision, so the Reviewer pays the whole cost of the check again",
                "read `review <role> <T-id> --packet`: it lists the records you may cite; "
                "cite them with --credit, and run only the acceptance layer, the "
                "uncovered criteria and one sampled credit",
            )
        )

    return {
        "findings": findings,
        "metrics": {
            "open_tasks": len(open_tasks),
            "ready_tasks": ready,
            "prs": total_prs,
            "merged": merged,
            "merge_fraction": round(merged / total_prs, 2) if total_prs else None,
            "merges_24h": health["merges_24h"],
            "hours_since_last_merge": health["hours_since_last_merge"],
            "verdicts": total_verdicts,
            "reviewer_lanes": len(instances_of(root, "reviewer")),
            "review_queue": len([item for item in get_awaiting(root) if not is_held(item[1])]),
            "review_claims": len(get_held_items(root)),
            "review_expired_claims": len(get_expired_claims(root)),
            "review_p50_minutes": latency["p50"],
            "review_p90_minutes": latency["p90"],
            "review_recent_passes": economy["recent_passes"],
            "review_credited_passes": economy["credited_passes"],
            "review_delta_passes": economy["delta_reviews"],
            "review_duplicated_gates": len(economy["duplicated"]),
            "free_slots": free,
            "reclaims": len(reclaims),
        },
    }


def _coordination_print(report: dict, root: Path) -> int:
    findings = report["findings"]
    severity_rank = {"high": 0, "medium": 1, "low": 2}
    counts = {key: 0 for key in severity_rank}
    for finding in findings:
        counts[finding["severity"]] += 1
    print(f"# Coordination health ({root})")
    print(f"# {counts['high']} high, {counts['medium']} medium, {counts['low']} low finding(s)")
    print()
    for check, title in COORD_CHECK_TITLE.items():
        rows = [f for f in findings if f["check"] == check]
        rows.sort(key=lambda f: (severity_rank.get(f["severity"], 9), f["code"]))
        print(f"## {check}")
        print(f"# {title}")
        if not rows:
            print("- no finding")
        for finding in rows:
            print(
                f"- [{finding['severity']}] {finding['code']} {finding['subject']}: "
                f"{finding['detail']}"
            )
            print(f"  fix: {finding['fix']}")
        print()
    metrics = report["metrics"]
    fraction = metrics["merge_fraction"]
    print("## metrics")
    print(f"- open tasks: {metrics['open_tasks']} ({metrics['ready_tasks']} ready)")
    print(
        f"- PRs: {metrics['merged']}/{metrics['prs']} merged"
        + (f" ({fraction})" if fraction is not None else "")
    )
    hours = metrics["hours_since_last_merge"]
    hours_text = f"{hours:.1f}h ago" if hours is not None else "never"
    print(f"- merge health: {metrics['merges_24h']} merge(s) in 24h | last merge {hours_text}")
    print(
        f"- Reviewer lanes: {metrics['reviewer_lanes']} | verdicts: "
        f"{metrics['verdicts']} | free slots: {metrics['free_slots']}"
    )
    print(
        f"- review queue: {metrics['review_queue']} unclaimed | claims: "
        f"{metrics['review_claims']} | claim->verdict p50/p90: "
        f"{metrics['review_p50_minutes']}/{metrics['review_p90_minutes']} min"
    )
    print(
        f"- review economy: {metrics['review_credited_passes']}/"
        f"{metrics['review_recent_passes']} recent passes cited a credit | "
        f"{metrics['review_delta_passes']} re-reviewed a fix | "
        f"{metrics['review_duplicated_gates']} duplicated gate run(s)"
    )
    print(f"- reclaims in {COORD_RECLAIM_DAYS} days: {metrics['reclaims']}")
    return 0


def throughput_report(root: Path, *, ledger_read_fn: Callable[[Path], list] | None = None) -> dict:
    """The measured token/throughput surface, read from the ledger and the tree.

    Read-only by construction: every value is a count, a percentile or a file
    size computed at call time. The report is the reproducible reader for
    docs/Team/Throughput.md, so it must never append a ledger record.
    """
    read_ledger = _resolve_engine_attr("ledger_read", ledger_read_fn)

    records = read_ledger(root)
    action_counts = Counter(str(record.get("action") or "") for record in records)
    top_actions = [
        {"action": action, "count": count}
        for action, count in sorted(action_counts.items(), key=lambda item: (-item[1], item[0]))[
            :10
        ]
    ]

    verdicts = [
        record for record in records if record.get("action") in ("review.pass", "review.fail")
    ]
    by_target: dict = {}
    for record in verdicts:
        key = (record.get("role") or "", record.get("target") or "")
        by_target[key] = by_target.get(key, 0) + 1
    latency = review_latency(root, ledger_read_fn=read_ledger)

    queue = []
    for role in list_roles(root):
        counts = {"todo": 0, "doing": 0, "review": 0}
        for task in parse_tasks(task_file(root, role)):
            status = task.get("status")
            if status in counts:
                counts[status] += 1
        queue.append({"role": role, **counts})

    project = project_of(root)
    docs = docs_dir(root)

    def size(path: Path) -> int:
        return path.stat().st_size if path.is_file() else 0

    docs_total = sum(size(path) for path in docs.glob("*.md")) if docs.is_dir() else 0
    queue_sizes = [(role, size(task_file(root, role))) for role in list_roles(root)]
    largest_role, largest_bytes = max(
        queue_sizes, key=lambda row: (row[1], row[0]), default=("", 0)
    )

    read_records = [r for r in records if r.get("action") == "read.sparse"]
    read_bytes = 0
    read_full = 0
    for record in read_records:
        detail = str(record.get("detail") or "")
        found = re.search(r"bytes=(\d+) full=(\d+)", detail)
        if found:
            read_bytes += int(found.group(1))
            read_full += int(found.group(2))

    startup = [row.always_on for row in harness.budget_rows(project, root, None)[0]]

    return {
        "team": root.name,
        "ledger_records": len(records),
        "actions": top_actions,
        "review": {
            "count": latency["count"],
            "p50_minutes": latency["p50"],
            "p90_minutes": latency["p90"],
            "max_minutes": latency["max"],
            "pass": sum(1 for record in verdicts if record.get("action") == "review.pass"),
            "fail": sum(1 for record in verdicts if record.get("action") == "review.fail"),
            "targets": len(by_target),
            "multi_verdict_targets": sum(1 for count in by_target.values() if count > 1),
        },
        "queue": queue,
        "instances": len(list_agents(root)),
        "read": {
            "count": len(read_records),
            "returned_bytes": read_bytes,
            "full_bytes": read_full,
            "saved_bytes": max(read_full - read_bytes, 0),
            "saved_percent": (
                round(100.0 * max(read_full - read_bytes, 0) / read_full, 1) if read_full else 0.0
            ),
        },
        "surface": {
            "agents_bytes": harness.file_size(project / "AGENTS.md"),
            "skill_bytes": harness.file_size(project / "SKILL.md"),
            "startup_min_bytes": min(startup) if startup else 0,
            "startup_max_bytes": max(startup) if startup else 0,
            "archive_bytes": size(docs / "Archive.md"),
            "archive_tokens": size(docs / "Archive.md") // 4,
            "decisions_bytes": size(docs / "Decisions.md"),
            "decisions_tokens": size(docs / "Decisions.md") // 4,
            "plan_bytes": size(docs / "Plan.md"),
            "plan_tokens": size(docs / "Plan.md") // 4,
            "docs_bytes": docs_total,
            "docs_tokens": docs_total // 4,
            "largest_task_queue": largest_role,
            "largest_task_queue_bytes": largest_bytes,
            "largest_task_queue_tokens": largest_bytes // 4,
        },
    }


def _print_throughput(report: dict) -> None:
    review = report["review"]
    surface = report["surface"]

    def minutes(value) -> str:
        return "-" if value is None else f"{value}m"

    print(f"# throughput ({report['team']})")
    print(f"ledger records: {report['ledger_records']}")
    print()
    print("## top actions")
    for row in report["actions"]:
        print(f"- {row['action']}: {row['count']}")
    print()
    print("## review")
    print(
        f"review claim->verdict: n={review['count']} "
        f"p50={minutes(review['p50_minutes'])} p90={minutes(review['p90_minutes'])} "
        f"max={minutes(review['max_minutes'])}"
    )
    print(f"verdicts: {review['pass']} pass / {review['fail']} fail")
    print(
        f"targets: {review['multi_verdict_targets']}/{review['targets']} with more than one verdict"
    )
    print()
    print("## queue")
    for row in report["queue"]:
        print(f"- {row['role']}: todo={row['todo']} doing={row['doing']} review={row['review']}")
    print(f"instances: {report['instances']}")
    print()
    read = report.get("read") or {}
    if read.get("count"):
        print("## sparse read")
        print(
            f"reads: {read['count']} | returned {read['returned_bytes']} B of "
            f"{read['full_bytes']} B -> saved {read['saved_bytes']} B "
            f"({read['saved_percent']}%)"
        )
        print()
    print("## surface")
    print(
        f"AGENTS {surface['agents_bytes']} B | SKILL {surface['skill_bytes']} B | "
        f"startup {surface['startup_min_bytes']}..{surface['startup_max_bytes']} B"
    )
    print(
        f"Archive {surface['archive_bytes']} B (~{surface['archive_tokens']} tokens) | "
        f"Decisions {surface['decisions_bytes']} B (~{surface['decisions_tokens']} tokens)"
    )
    print(
        f"Plan {surface['plan_bytes']} B (~{surface['plan_tokens']} tokens) | "
        f"docs/Team {surface['docs_bytes']} B (~{surface['docs_tokens']} tokens)"
    )
    print(
        f"largest TaskQueue {surface['largest_task_queue'] or '-'} "
        f"{surface['largest_task_queue_bytes']} B "
        f"(~{surface['largest_task_queue_tokens']} tokens)"
    )
