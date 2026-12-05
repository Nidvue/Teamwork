"""Unit: enterprise runtime Protocols support runtime structural subtyping."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from teamwork.protocols import ForgeAdapter, LauncherAdapter, StorageBackend, TelemetrySink


class _DummyStorage:
    def schema_version(self) -> int:
        return 1

    def put_record(self, kind: str, record_id: str, payload: Mapping[str, Any]) -> None:
        return None

    def get_record(self, kind: str, record_id: str) -> dict[str, Any] | None:
        return None

    def list_records(self, kind: str) -> list[dict[str, Any]]:
        return []

    def delete_record(self, kind: str, record_id: str) -> bool:
        return False

    def append_event(self, event_type: str, payload: Mapping[str, Any]) -> int:
        return 1

    def export_markdown(self, kind: str) -> str:
        return ""


class _DummyForge:
    def name(self) -> str:
        return "github"

    def default_branch(self, repo: Path) -> str:
        return "main"

    def check_status(self, repo: Path, rev: str) -> dict[str, str]:
        return {"ci": "success"}

    def list_open_prs(self, repo: Path) -> list[dict[str, Any]]:
        return []


class _DummyLauncher:
    def mode(self) -> str:
        return "container"

    def prepare_command(
        self,
        command: Sequence[str],
        cwd: Path,
        env: Mapping[str, str],
    ) -> tuple[list[str], dict[str, str]]:
        return list(command), dict(env)

    def start(
        self,
        lane_id: str,
        command: Sequence[str],
        cwd: Path,
        env: Mapping[str, str],
        timeout_seconds: float,
    ) -> dict[str, Any]:
        return {"lane_id": lane_id, "state": "running"}

    def status(self, lane_id: str) -> dict[str, Any]:
        return {"lane_id": lane_id, "state": "running"}

    def stop(self, lane_id: str) -> bool:
        return True


class _DummyTelemetry:
    def record_gauge(
        self,
        name: str,
        value: float,
        labels: Mapping[str, str] | None = None,
    ) -> None:
        return None

    def record_counter(
        self,
        name: str,
        delta: float = 1.0,
        labels: Mapping[str, str] | None = None,
    ) -> None:
        return None

    def observe_histogram(
        self,
        name: str,
        value: float,
        labels: Mapping[str, str] | None = None,
    ) -> None:
        return None

    def render_prometheus(self) -> str:
        return ""

    def render_otel_json(self) -> str:
        return "{}"


def test_conforming_implementations_satisfy_runtime_protocols() -> None:
    assert isinstance(_DummyStorage(), StorageBackend)
    assert isinstance(_DummyForge(), ForgeAdapter)
    assert isinstance(_DummyLauncher(), LauncherAdapter)
    assert isinstance(_DummyTelemetry(), TelemetrySink)


def test_incomplete_object_does_not_satisfy_protocols() -> None:
    bare = object()
    assert not isinstance(bare, StorageBackend)
    assert not isinstance(bare, ForgeAdapter)
    assert not isinstance(bare, LauncherAdapter)
    assert not isinstance(bare, TelemetrySink)
