"""Stdlib Prometheus text and OpenTelemetry JSON telemetry exporter."""

from __future__ import annotations

import bisect
import json
import math
import re
import threading
import time
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

MAX_SERIES_DEFAULT = 4096
_PROM_METRIC_RE = re.compile(r"^[a-zA-Z_:][a-zA-Z0-9_:]*$")
_PROM_LABEL_RE = re.compile(r"^[a-zA-Z_][a-zA-Z0-9_]*$")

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


def _validate_metric_name(name: str) -> str:
    if not isinstance(name, str) or not _PROM_METRIC_RE.fullmatch(name):
        raise ValueError(f"invalid Prometheus metric name: {name!r}")
    return name


def _label_key(labels: Mapping[str, str] | None) -> tuple[tuple[str, str], ...]:
    if not labels:
        return ()
    items: list[tuple[str, str]] = []
    for k, v in labels.items():
        key = str(k)
        if not _PROM_LABEL_RE.fullmatch(key):
            raise ValueError(f"invalid Prometheus label name: {key!r}")
        items.append((key, str(v)))
    return tuple(sorted(items))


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


def _otel_double(value: float) -> float | str:
    if math.isnan(value):
        return "NaN"
    if math.isinf(value):
        return "Infinity" if value > 0 else "-Infinity"
    return value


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
        if not math.isfinite(val) or val < 0.0:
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
        max_series: int = MAX_SERIES_DEFAULT,
    ) -> None:
        self.service_name = service_name
        self.max_series = max(1, int(max_series))
        self.dropped_series = 0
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

    def _has_capacity_for_new_series(self) -> bool:
        total = len(self._gauges) + len(self._counters) + len(self._histograms)
        if total >= self.max_series:
            self.dropped_series += 1
            return False
        return True

    def record_gauge(
        self,
        name: str,
        value: float,
        labels: Mapping[str, str] | None = None,
    ) -> None:
        metric = _validate_metric_name(name)
        key = (metric, _label_key(labels))
        with self._lock:
            if key not in self._gauges and not self._has_capacity_for_new_series():
                return
            self._gauges[key] = float(value)

    def record_counter(
        self,
        name: str,
        delta: float = 1.0,
        labels: Mapping[str, str] | None = None,
    ) -> None:
        metric = _validate_metric_name(name)
        val = float(delta)
        if not math.isfinite(val) or val < 0.0:
            return
        key = (metric, _label_key(labels))
        with self._lock:
            if key not in self._counters and not self._has_capacity_for_new_series():
                return
            self._counters[key] = self._counters.get(key, 0.0) + val

    def observe_histogram(
        self,
        name: str,
        value: float,
        labels: Mapping[str, str] | None = None,
    ) -> None:
        """Observe one non-negative finite sample into bounded fixed buckets."""
        metric = _validate_metric_name(name)
        val = float(value)
        if not math.isfinite(val) or val < 0.0:
            return
        key = (metric, _label_key(labels))
        with self._lock:
            series = self._histograms.get(key)
            if series is None:
                if not self._has_capacity_for_new_series():
                    return
                series = _HistogramSeries(len(self._buckets))
                self._histograms[key] = series
            series.observe(val, self._buckets)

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
                                "asDouble": _otel_double(value),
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
                        "aggregationTemporality": 2,
                        "isMonotonic": True,
                        "dataPoints": [
                            {
                                "asDouble": _otel_double(value),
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
                                "sum": _otel_double(total),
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
        return json.dumps(payload, sort_keys=True, ensure_ascii=False, allow_nan=False)
