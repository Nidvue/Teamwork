"""Enterprise SLO evaluator and EventBus-driven auto-remediation dispatcher."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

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
