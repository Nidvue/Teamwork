"""Unit: TelemetryCollector Prometheus exposition and OpenTelemetry JSON output."""

from __future__ import annotations

import json

from teamwork.telemetry import TelemetryCollector


def test_telemetry_collector_renders_prometheus_and_otel_json() -> None:
    sink = TelemetryCollector(service_name="teamwork-enterprise")
    sink.record_gauge("teamwork_review_p50_seconds", 132.0, {"team": "Teamwork"})
    sink.record_counter("teamwork_merges_total", 1.0, {"role": "reviewer"})
    sink.record_counter("teamwork_merges_total", 2.0, {"role": "reviewer"})

    prom = sink.render_prometheus()
    assert "# TYPE teamwork_review_p50_seconds gauge" in prom
    assert 'teamwork_review_p50_seconds{team="Teamwork"} 132' in prom
    assert "# TYPE teamwork_merges_total counter" in prom
    assert 'teamwork_merges_total{role="reviewer"} 3' in prom

    otel = json.loads(sink.render_otel_json())
    rm = otel["resourceMetrics"][0]
    assert rm["resource"]["attributes"][0]["value"]["stringValue"] == "teamwork-enterprise"
    metrics = {m["name"]: m for m in rm["scopeMetrics"][0]["metrics"]}
    assert metrics["teamwork_review_p50_seconds"]["gauge"]["dataPoints"][0]["asDouble"] == 132.0
    assert metrics["teamwork_merges_total"]["sum"]["dataPoints"][0]["asDouble"] == 3.0
