"""Stdlib Prometheus text and OpenTelemetry JSON telemetry exporter."""

from __future__ import annotations

import bisect
import json
import math
import threading
import time
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

DEFAULT_HISTOGRAM_BUCKETS: tuple[float, ...] = (
    0.005,
    0.01,
    0.025,
    0.05,
    0.1,
    0.25,
    0.5,
    1.0,
    2.5,
    5.0,
    10.0,
    30.0,
    60.0,
    300.0,
)


def _label_key(labels: Mapping[str, str] | None) -> tuple[tuple[str, str], ...]:
    if not labels:
        return ()
    return tuple(sorted((str(k), str(v)) for k, v in labels.items()))


def _escape_prom(value: str) -> str:
    return value.replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n")


def _format_prom_labels(items: tuple[tuple[str, str], ...]) -> str:
    if not items:
        return ""
    body = ",".join(f'{k}="{_escape_prom(v)}"' for k, v in items)
    return "{" + body + "}"


def _format_prom_float(value: float) -> str:
    if math.isnan(value):
        return "NaN"
    if math.isinf(value):
        return "+Inf" if value > 0 else "-Inf"
    return f"{value:g}"


def _bucket_labels(labels: tuple[tuple[str, str], ...], le: str) -> tuple[tuple[str, str], ...]:
    filtered = tuple((k, v) for k, v in labels if k != "le")
    return filtered + (("le", le),)


@dataclass
class _HistogramSeries:
    bucket_count: int
    count: int = 0
    total: float = 0.0
    buckets: list[int] = field(init=False)

    def __post_init__(self) -> None:
        self.buckets = [0] * (self.bucket_count + 1)

    def observe(self, value: float, bounds: tuple[float, ...]) -> None:
        val = float(value)
        if math.isnan(val):
            return
        self.count += 1
        self.total += val
        idx = bisect.bisect_left(bounds, val)
        self.buckets[idx] += 1


class TelemetryCollector:
    """In-memory structured metrics sink satisfying the TelemetrySink protocol."""

    def __init__(
        self,
        service_name: str = "nidvue-teamwork",
        histogram_buckets: Sequence[float] | None = None,
    ) -> None:
        self.service_name = service_name
        raw_bounds = (
            DEFAULT_HISTOGRAM_BUCKETS if histogram_buckets is None else tuple(histogram_buckets)
        )
        cleaned = sorted(
            {float(b) for b in raw_bounds if not math.isnan(float(b)) and math.isfinite(float(b))}
        )
        self._buckets: tuple[float, ...] = tuple(cleaned)
        self._lock = threading.Lock()
        self._gauges: dict[tuple[str, tuple[tuple[str, str], ...]], float] = {}
        self._counters: dict[tuple[str, tuple[tuple[str, str], ...]], float] = {}
        self._histograms: dict[tuple[str, tuple[tuple[str, str], ...]], _HistogramSeries] = {}

    def record_gauge(
        self,
        name: str,
        value: float,
        labels: Mapping[str, str] | None = None,
    ) -> None:
        key = (name, _label_key(labels))
        with self._lock:
            self._gauges[key] = float(value)

    def record_counter(
        self,
        name: str,
        delta: float = 1.0,
        labels: Mapping[str, str] | None = None,
    ) -> None:
        key = (name, _label_key(labels))
        with self._lock:
            self._counters[key] = self._counters.get(key, 0.0) + float(delta)

    def observe_histogram(
        self,
        name: str,
        value: float,
        labels: Mapping[str, str] | None = None,
    ) -> None:
        """Observe one sample into bounded fixed buckets."""
        key = (name, _label_key(labels))
        with self._lock:
            series = self._histograms.get(key)
            if series is None:
                series = _HistogramSeries(len(self._buckets))
                self._histograms[key] = series
            series.observe(value, self._buckets)

    def render_prometheus(self) -> str:
        with self._lock:
            gauges = sorted(self._gauges.items())
            counters = sorted(self._counters.items())
            histograms = [
                (key, series.count, series.total, list(series.buckets))
                for key, series in sorted(self._histograms.items())
            ]
        lines: list[str] = []
        seen_types: set[str] = set()
        for (name, labels), value in gauges:
            if name not in seen_types:
                lines.append(f"# TYPE {name} gauge")
                seen_types.add(name)
            lines.append(f"{name}{_format_prom_labels(labels)} {_format_prom_float(value)}")
        for (name, labels), value in counters:
            if name not in seen_types:
                lines.append(f"# TYPE {name} counter")
                seen_types.add(name)
            lines.append(f"{name}{_format_prom_labels(labels)} {_format_prom_float(value)}")
        for (name, labels), count, total, buckets in histograms:
            if name not in seen_types:
                lines.append(f"# TYPE {name} histogram")
                seen_types.add(name)
            cumulative = 0
            for bound, bucket_val in zip(self._buckets, buckets[:-1], strict=True):
                cumulative += bucket_val
                b_labels = _bucket_labels(labels, _format_prom_float(bound))
                lines.append(f"{name}_bucket{_format_prom_labels(b_labels)} {cumulative}")
            cumulative += buckets[-1]
            inf_labels = _bucket_labels(labels, "+Inf")
            lines.append(f"{name}_bucket{_format_prom_labels(inf_labels)} {cumulative}")
            lines.append(f"{name}_sum{_format_prom_labels(labels)} {_format_prom_float(total)}")
            lines.append(f"{name}_count{_format_prom_labels(labels)} {count}")
        return ("\n".join(lines) + "\n") if lines else ""

    def render_otel_json(self) -> str:
        now_ns = str(time.time_ns())
        with self._lock:
            gauges = sorted(self._gauges.items())
            counters = sorted(self._counters.items())
            histograms = [
                (key, series.count, series.total, list(series.buckets))
                for key, series in sorted(self._histograms.items())
            ]
        metrics: list[dict[str, Any]] = []
        for (name, labels), value in gauges:
            metrics.append(
                {
                    "name": name,
                    "gauge": {
                        "dataPoints": [
                            {
                                "asDouble": value,
                                "timeUnixNano": now_ns,
                                "attributes": [
                                    {"key": k, "value": {"stringValue": v}} for k, v in labels
                                ],
                            }
                        ]
                    },
                }
            )
        for (name, labels), value in counters:
            metrics.append(
                {
                    "name": name,
                    "sum": {
                        "isMonotonic": True,
                        "dataPoints": [
                            {
                                "asDouble": value,
                                "timeUnixNano": now_ns,
                                "attributes": [
                                    {"key": k, "value": {"stringValue": v}} for k, v in labels
                                ],
                            }
                        ],
                    },
                }
            )
        for (name, labels), count, total, buckets in histograms:
            metrics.append(
                {
                    "name": name,
                    "histogram": {
                        "aggregationTemporality": 2,
                        "dataPoints": [
                            {
                                "count": str(count),
                                "sum": total,
                                "bucketCounts": [str(c) for c in buckets],
                                "explicitBounds": list(self._buckets),
                                "timeUnixNano": now_ns,
                                "attributes": [
                                    {"key": k, "value": {"stringValue": v}} for k, v in labels
                                ],
                            }
                        ],
                    },
                }
            )
        payload = {
            "resourceMetrics": [
                {
                    "resource": {
                        "attributes": [
                            {"key": "service.name", "value": {"stringValue": self.service_name}}
                        ]
                    },
                    "scopeMetrics": [{"scope": {"name": "teamwork.telemetry"}, "metrics": metrics}],
                }
            ]
        }
        return json.dumps(payload, sort_keys=True, ensure_ascii=False)
