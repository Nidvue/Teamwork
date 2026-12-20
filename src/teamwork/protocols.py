"""Enterprise runtime protocols for pluggable storage, forge, launcher, and telemetry backends."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any, Protocol, runtime_checkable


@runtime_checkable
class StorageBackend(Protocol):
    """Transactional record store with explicit schema versioning and deterministic export."""

    def schema_version(self) -> int: ...

    def put_record(
        self, kind: str, record_id: str, payload: Mapping[str, Any], epoch: int = 0
    ) -> None: ...

    def get_record(self, kind: str, record_id: str) -> dict[str, Any] | None: ...

    def list_records(self, kind: str) -> list[dict[str, Any]]: ...

    def delete_record(self, kind: str, record_id: str) -> bool: ...

    def append_event(self, event_type: str, payload: Mapping[str, Any]) -> int: ...

    def export_markdown(self, kind: str) -> str: ...


@runtime_checkable
class ForgeAdapter(Protocol):
    """Remote git forge contract for PRs, status checks, and protected branches."""

    def name(self) -> str: ...

    def default_branch(self, repo: Path) -> str: ...

    def check_status(self, repo: Path, rev: str) -> dict[str, str]: ...

    def list_open_prs(self, repo: Path) -> list[dict[str, Any]]: ...


@runtime_checkable
class LauncherAdapter(Protocol):
    """Execution adapter for spawning and supervising agent lanes across local or remote runners."""

    def mode(self) -> str: ...

    def prepare_command(
        self,
        command: Sequence[str],
        cwd: Path,
        env: Mapping[str, str],
        *,
        name: str = "",
    ) -> tuple[list[str], dict[str, str]]: ...

    def start(
        self,
        lane_id: str,
        command: Sequence[str],
        cwd: Path,
        env: Mapping[str, str],
        timeout_seconds: float,
    ) -> dict[str, Any]: ...

    def status(self, lane_id: str) -> dict[str, Any]: ...

    def stop(self, lane_id: str) -> bool: ...


@runtime_checkable
class TelemetrySink(Protocol):
    """Structured metrics sink supporting Prometheus and OpenTelemetry exposition."""

    def record_gauge(
        self,
        name: str,
        value: float,
        labels: Mapping[str, str] | None = None,
    ) -> None: ...

    def record_counter(
        self,
        name: str,
        delta: float = 1.0,
        labels: Mapping[str, str] | None = None,
    ) -> None: ...

    def observe_histogram(
        self,
        name: str,
        value: float,
        labels: Mapping[str, str] | None = None,
    ) -> None: ...

    def render_prometheus(self) -> str: ...

    def render_otel_json(self) -> str: ...
