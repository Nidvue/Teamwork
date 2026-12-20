"""Enterprise SLO evaluator and EventBus-driven auto-remediation dispatcher."""

from __future__ import annotations

import datetime
import json
import math
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from . import config, events


@dataclass(frozen=True)
class SLOConfig:
    """Configurable enterprise throughput and quality SLO thresholds."""

    max_review_p90_minutes: float = float(config.TEAMWORK_SLO_REVIEW_P90_MINUTES)
    max_merge_stall_hours: float = float(config.TEAMWORK_SLO_MERGE_STALL_HOURS)
    max_rework_rate: float = config.TEAMWORK_SLO_REWORK_RATE
    max_open_tasks: int = 50


@dataclass(frozen=True)
class TeamMetrics:
    """Measured team runtime snapshot evaluated against SLOConfig."""

    review_p90_minutes: float
    merge_stall_hours: float
    rework_rate: float
    open_tasks: int


@dataclass(frozen=True)
class SLOViolation:
    """One breached SLO with its recommended automated remediation action."""

    metric: str
    observed: float
    threshold: float
    action: str
    severity: str


def _load_records(ledger: Path, *, strict: bool = False) -> list[dict[str, Any]]:
    if not ledger.is_file():
        return []
    records: list[dict[str, Any]] = []
    with ledger.open("r", encoding="utf-8") as handle:
        for line_no, line in enumerate(handle, start=1):
            if not line.strip():
                continue
            try:
                value = json.loads(line)
            except ValueError as exc:
                if strict:
                    raise ValueError(f"corrupt ledger JSON at line {line_no}: {exc}") from exc
                continue
            if not isinstance(value, dict):
                if strict:
                    raise ValueError(f"non-object ledger JSON at line {line_no}")
                continue
            records.append(value)
    return records


def as_utc(moment: datetime.datetime) -> datetime.datetime:
    """``moment`` in UTC, with one awareness, whichever one it arrived in.

    The ledger writes ``ts`` with a naive ``datetime.now()``, so a stamp without an
    offset is the writer's local time; ``astimezone`` reads it that way and never
    shifts every age by the host's offset.
    """
    return moment.astimezone(datetime.UTC)


def _timestamp(record: dict[str, Any]) -> datetime.datetime | None:
    raw = record.get("ts")
    if isinstance(raw, (int, float)) and not isinstance(raw, bool):
        try:
            return datetime.datetime.fromtimestamp(float(raw), tz=datetime.UTC)
        except (ValueError, OverflowError, OSError):
            return None
    text = str(raw or "").strip()
    if not text:
        return None
    try:
        return as_utc(datetime.datetime.fromisoformat(text))
    except (ValueError, OverflowError, OSError):
        return None


def _p90(values: list[float]) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    rank = max(1, math.ceil(0.9 * len(ordered)))
    return ordered[min(len(ordered) - 1, rank - 1)]


def measure_from_ledger(
    ledger: Path,
    *,
    open_tasks: int = 0,
    now: datetime.datetime | None = None,
    strict: bool = False,
) -> TeamMetrics:
    """Derive SLO inputs from recorded review and merge events, not placeholders."""
    records = _load_records(ledger, strict=strict)
    claims: dict[str, datetime.datetime] = {}
    opened: dict[str, datetime.datetime] = {}
    merged: set[str] = set()
    verdicts: dict[str, list[str]] = {}
    durations: list[float] = []
    for record in records:
        action = str(record.get("action") or "")
        target = str(record.get("target") or record.get("task") or "")
        ts = _timestamp(record)
        if not target or ts is None:
            continue
        if action == "review.claim":
            claims[target] = ts
        elif action in ("review.pass", "review.fail"):
            claim_ts = claims.pop(target, None)
            if claim_ts is not None:
                durations.append(max(0.0, (ts - claim_ts).total_seconds() / 60.0))
            verdicts.setdefault(target, []).append(action)
        elif action == "pr.open":
            opened[target] = ts
            merged.discard(target)
        elif action == "pr.merge":
            merged.add(target)
            opened.pop(target, None)
        elif action in ("pr.close", "task.drop"):
            opened.pop(target, None)
            claims.pop(target, None)
    current = as_utc(now) if now is not None else datetime.datetime.now(datetime.UTC)
    stalls = [
        max(0.0, (current - ts).total_seconds() / 3600.0)
        for target, ts in opened.items()
        if target not in merged
    ]
    stalls.extend(max(0.0, (current - ts).total_seconds() / 3600.0) for ts in claims.values())
    rework_rate = (
        sum(1 for actions in verdicts.values() if "review.fail" in actions) / len(verdicts)
        if verdicts
        else 0.0
    )
    return TeamMetrics(
        review_p90_minutes=_p90(durations),
        merge_stall_hours=max(stalls, default=0.0),
        rework_rate=rework_rate,
        open_tasks=open_tasks,
    )


def evaluate_slos(config: SLOConfig, metrics: TeamMetrics) -> list[SLOViolation]:
    """Evaluate ``metrics`` against ``config`` and return ordered SLO violations."""
    violations: list[SLOViolation] = []
    if metrics.review_p90_minutes > config.max_review_p90_minutes:
        violations.append(
            SLOViolation(
                metric="review_p90_minutes",
                observed=metrics.review_p90_minutes,
                threshold=config.max_review_p90_minutes,
                action="scale_reviewers",
                severity="high",
            )
        )
    if metrics.merge_stall_hours > config.max_merge_stall_hours:
        violations.append(
            SLOViolation(
                metric="merge_stall_hours",
                observed=metrics.merge_stall_hours,
                threshold=config.max_merge_stall_hours,
                action="reclaim_stalled",
                severity="high",
            )
        )
    if metrics.rework_rate > config.max_rework_rate:
        violations.append(
            SLOViolation(
                metric="rework_rate",
                observed=metrics.rework_rate,
                threshold=config.max_rework_rate,
                action="alert_webhook",
                severity="medium",
            )
        )
    if metrics.open_tasks > config.max_open_tasks:
        violations.append(
            SLOViolation(
                metric="open_tasks",
                observed=float(metrics.open_tasks),
                threshold=float(config.max_open_tasks),
                action="circuit_break",
                severity="high",
            )
        )
    return violations


def dispatch_remediations(
    violations: Sequence[SLOViolation],
    bus: events.EventBus,
) -> list[dict[str, object]]:
    """Emit structured auto-remediation events onto ``bus`` for each SLO violation."""
    emitted: list[dict[str, object]] = []
    for item in violations:
        ev = bus.emit(
            f"slo.remediate.{item.action}",
            {
                "metric": item.metric,
                "observed": item.observed,
                "threshold": item.threshold,
                "action": item.action,
                "severity": item.severity,
            },
        )
        emitted.append(ev)
    return emitted
