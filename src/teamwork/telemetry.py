"""Stdlib Prometheus text and OpenTelemetry JSON telemetry exporter."""

from __future__ import annotations

import json
import time
from collections.abc import Mapping
from typing import Any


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


class TelemetryCollector:
    """In-memory structured metrics sink satisfying the TelemetrySink protocol."""

    def __init__(self, service_name: str = "nidvue-teamwork") -> None:
        self.service_name = service_name
        self._gauges: dict[tuple[str, tuple[tuple[str, str], ...]], float] = {}
        self._counters: dict[tuple[str, tuple[tuple[str, str], ...]], float] = {}
        self._histograms: dict[tuple[str, tuple[tuple[str, str], ...]], list[float]] = {}

    def record_gauge(
        self,
        name: str,
        value: float,
        labels: Mapping[str, str] | None = None,
    ) -> None:
        self._gauges[(name, _label_key(labels))] = float(value)

    def record_counter(
        self,
        name: str,
        delta: float = 1.0,
        labels: Mapping[str, str] | None = None,
    ) -> None:
        key = (name, _label_key(labels))
        self._counters[key] = self._counters.get(key, 0.0) + float(delta)

    def observe_histogram(
        self,
        name: str,
        value: float,
        labels: Mapping[str, str] | None = None,
    ) -> None:
        """Observe one sample; existing gauge and counter series are untouched."""
        key = (name, _label_key(labels))
        self._histograms.setdefault(key, []).append(float(value))

    def render_prometheus(self) -> str:
        lines: list[str] = []
        seen_types: set[str] = set()
        for (name, labels), value in sorted(self._gauges.items()):
            if name not in seen_types:
                lines.append(f"# TYPE {name} gauge")
                seen_types.add(name)
            lines.append(f"{name}{_format_prom_labels(labels)} {value:g}")
        for (name, labels), value in sorted(self._counters.items()):
            if name not in seen_types:
                lines.append(f"# TYPE {name} counter")
                seen_types.add(name)
            lines.append(f"{name}{_format_prom_labels(labels)} {value:g}")
        for (name, labels), samples in sorted(self._histograms.items()):
            if name not in seen_types:
                lines.append(f"# TYPE {name} histogram")
                seen_types.add(name)
            lines.append(f"{name}_sum{_format_prom_labels(labels)} {sum(samples):g}")
            lines.append(f"{name}_count{_format_prom_labels(labels)} {len(samples)}")
        return ("\n".join(lines) + "\n") if lines else ""

    def render_otel_json(self) -> str:
        now_ns = str(time.time_ns())
        metrics: list[dict[str, Any]] = []
        for (name, labels), value in sorted(self._gauges.items()):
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
        for (name, labels), value in sorted(self._counters.items()):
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
        for (name, labels), samples in sorted(self._histograms.items()):
            metrics.append(
                {
                    "name": name,
                    "histogram": {
                        "dataPoints": [
                            {
                                "count": str(len(samples)),
                                "sum": sum(samples),
                                "timeUnixNano": now_ns,
                                "attributes": [
                                    {"key": k, "value": {"stringValue": v}} for k, v in labels
                                ],
                            }
                        ]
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
