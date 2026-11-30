"""Unit: SLO evaluation thresholds and EventBus auto-remediation dispatch."""

from __future__ import annotations

from typing import Any

from teamwork.events import EventBus
from teamwork.slo import SLOConfig, TeamMetrics, dispatch_remediations, evaluate_slos


def test_healthy_metrics_produce_no_violations() -> None:
    cfg = SLOConfig()
    healthy = TeamMetrics(
        review_p90_minutes=10.0,
        merge_stall_hours=0.2,
        rework_rate=0.12,
        open_tasks=5,
    )
    assert evaluate_slos(cfg, healthy) == []


def test_breached_slos_emit_remediation_events() -> None:
    cfg = SLOConfig(
        max_review_p90_minutes=15.0,
        max_merge_stall_hours=2.0,
        max_rework_rate=0.30,
        max_open_tasks=20,
    )
    breached = TeamMetrics(
        review_p90_minutes=22.5,
        merge_stall_hours=3.5,
        rework_rate=0.45,
        open_tasks=25,
    )
    violations = evaluate_slos(cfg, breached)
    assert [v.action for v in violations] == [
        "scale_reviewers",
        "reclaim_stalled",
        "alert_webhook",
        "circuit_break",
    ]

    bus = EventBus()
    seen: list[dict[str, Any]] = []
    bus.subscribe("*", lambda ev: seen.append(ev))
    emitted = dispatch_remediations(violations, bus)
    assert len(emitted) == 4
    assert [ev["event_type"] for ev in seen] == [
        "slo.remediate.scale_reviewers",
        "slo.remediate.reclaim_stalled",
        "slo.remediate.alert_webhook",
        "slo.remediate.circuit_break",
    ]
