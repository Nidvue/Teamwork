"""Unit: P-0019 live observability and truthful SLO measurement."""

from __future__ import annotations

import io
import json
import threading
from datetime import UTC, datetime, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from teamwork import controlplane, logging, otlp, slo, telemetry


def test_histogram_renders_in_both_formats_without_touching_counters() -> None:
    sink = telemetry.TelemetryCollector()
    sink.record_counter("teamwork_requests_total", 2.0, {"path": "healthz"})
    sink.observe_histogram("teamwork_review_seconds", 12.0)
    sink.observe_histogram("teamwork_review_seconds", 30.0)
    prom = sink.render_prometheus()
    assert "teamwork_review_seconds_sum 42" in prom
    assert "teamwork_review_seconds_count 2" in prom
    assert 'teamwork_requests_total{path="healthz"} 2' in prom
    otel = json.loads(sink.render_otel_json())
    names = [item["name"] for item in otel["resourceMetrics"][0]["scopeMetrics"][0]["metrics"]]
    assert "teamwork_review_seconds" in names


def test_structured_logging_trace_fields_and_secret_redaction() -> None:
    stream = io.StringIO()
    logging.configure(level="INFO", sink=stream)
    try:
        record = logging.emit(
            "lane.started",
            correlation_id="corr-1",
            trace_id="trace-1",
            parent_id="parent-1",
            api_token="planted-secret",
        )
    finally:
        logging.configure(level="INFO", sink=None)
    assert record["correlation_id"] == "corr-1"
    assert record["trace_id"] == "trace-1"
    assert record["parent_id"] == "parent-1"
    assert record["fields"]["api_token"] == "<redacted>"
    assert "planted-secret" not in stream.getvalue()
    plain = logging.emit("plain", correlation_id="corr-2")
    assert "trace_id" not in plain and "parent_id" not in plain


def test_slo_metrics_are_derived_from_ledger_records(tmp_path: Path) -> None:
    ledger = tmp_path / "Ledger.jsonl"
    now = datetime.now(UTC)

    def stamp(minutes_ago: float) -> str:
        return (now - timedelta(minutes=minutes_ago)).isoformat()

    records = [
        {"action": "review.claim", "target": "T-1", "ts": stamp(60)},
        {"action": "review.pass", "target": "T-1", "ts": stamp(40)},
        {"action": "review.claim", "target": "T-2", "ts": stamp(30)},
        {"action": "review.fail", "target": "T-2", "ts": stamp(10)},
        {"action": "pr.open", "target": "T-3", "ts": stamp(180)},
    ]
    ledger.write_text("\n".join(json.dumps(record) for record in records) + "\n", encoding="utf-8")
    metrics = slo.measure_from_ledger(ledger, open_tasks=3, now=now)
    assert metrics.review_p90_minutes == 20.0
    assert metrics.rework_rate == 0.5
    assert 2.9 < metrics.merge_stall_hours < 3.1
    assert metrics.open_tasks == 3


def test_slo_reads_a_naive_ledger_stamp_without_a_datetime_typeerror(tmp_path: Path) -> None:
    """The ledger writes ``ts`` naive; the injected clock is aware. Both must subtract."""
    ledger = tmp_path / "Ledger.jsonl"
    now = datetime.now(UTC)
    local_now = now.astimezone().replace(tzinfo=None)

    def stamp(minutes_ago: float) -> str:
        return (local_now - timedelta(minutes=minutes_ago)).isoformat()

    records = [
        {"action": "review.claim", "target": "T-1", "ts": stamp(60)},
        {"action": "review.pass", "target": "T-1", "ts": stamp(40)},
        {"action": "pr.open", "target": "T-2", "ts": stamp(180)},
    ]
    ledger.write_text("\n".join(json.dumps(record) for record in records) + "\n", encoding="utf-8")

    metrics = slo.measure_from_ledger(ledger, open_tasks=1, now=now)

    assert metrics.review_p90_minutes == 20.0
    assert 2.9 < metrics.merge_stall_hours < 3.1


def test_slo_mixes_aware_and_naive_stamps_and_reads_a_naive_clock(tmp_path: Path) -> None:
    ledger = tmp_path / "Ledger.jsonl"
    now = datetime.now(UTC)
    local_now = now.astimezone().replace(tzinfo=None)
    records = [
        {"action": "pr.open", "target": "T-1", "ts": local_now.isoformat()},
        {"action": "pr.merge", "target": "T-1", "ts": (now - timedelta(hours=1)).isoformat()},
        {"action": "pr.open", "target": "T-2", "ts": (now - timedelta(hours=2)).isoformat()},
        {"action": "pr.merge", "target": "T-3", "ts": (now - timedelta(hours=9)).isoformat()},
    ]
    ledger.write_text("\n".join(json.dumps(record) for record in records) + "\n", encoding="utf-8")

    metrics = slo.measure_from_ledger(ledger, open_tasks=0, now=local_now)

    assert 1.9 < metrics.merge_stall_hours < 2.1
    assert metrics.review_p90_minutes == 0.0


def test_slo_ignores_an_unreadable_stamp(tmp_path: Path) -> None:
    ledger = tmp_path / "Ledger.jsonl"
    records = [{"action": "pr.open", "target": "T-1", "ts": "not-a-date"}]
    ledger.write_text("\n".join(json.dumps(record) for record in records) + "\n", encoding="utf-8")

    metrics = slo.measure_from_ledger(ledger, open_tasks=0, now=datetime.now(UTC))

    assert metrics.merge_stall_hours == 0.0


def test_request_labels_are_bounded_and_metrics_are_live(tmp_path: Path) -> None:
    state = controlplane.ControlPlaneState(repo=tmp_path)
    state.record_request("/healthz")
    state.record_request("/webhook?event=arbitrary")
    state.record_request("/some/user/id/12345")
    prom = state.sink.render_prometheus()
    labels = {
        line.split("{", 1)[1].split("}", 1)[0] for line in prom.splitlines() if "{path=" in line
    }
    assert labels == {'path="healthz"', 'path="webhook"', 'path="other"'}


def test_otlp_retries_then_succeeds_and_counts_drops() -> None:
    attempts = 0

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self) -> None:  # noqa: N802
            nonlocal attempts
            attempts += 1
            length = int(self.headers.get("Content-Length") or "0")
            self.rfile.read(length)
            self.send_response(503 if attempts < 3 else 200)
            self.end_headers()

        def log_message(self, *args: object) -> None:
            return

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        endpoint = f"http://127.0.0.1:{server.server_address[1]}/v1/metrics"
        exporter = otlp.OTLPExporter(endpoint, retries=2, backoff=0.001)
        verdict = exporter.export({"resourceMetrics": []})
        assert verdict["ok"] is True
        assert verdict["attempts"] == 3
        assert attempts == 3
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)


def test_failed_export_is_a_drop_verdict() -> None:
    verdict = otlp.OTLPExporter("", retries=2).export({"resourceMetrics": []})
    assert verdict["ok"] is False
    assert verdict["reason"] == "empty endpoint"
