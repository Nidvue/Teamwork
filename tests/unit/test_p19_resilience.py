"""Unit: P-0019 resilience contracts — chain continuity, probe integrity and webhook limits."""

from __future__ import annotations

import time
from pathlib import Path

from teamwork import controlplane, events, health


def test_event_replay_restores_the_signature_chain(tmp_path: Path) -> None:
    log = tmp_path / "Events.jsonl"
    secret = b"p19-secret"
    first = events.EventBus(log_path=log, secret=secret)
    emitted = first.emit("lane.started", {"lane": "one"})
    second = events.EventBus(log_path=log, secret=secret)
    replayed = second.replay()
    assert replayed == [emitted]
    again = second.emit("lane.finished", {"lane": "one"})
    assert again["prev_hash"] == emitted["sig"]


def test_health_detects_a_tampered_signed_ledger(tmp_path: Path) -> None:
    team_root = tmp_path / "team"
    team_root.mkdir()
    secret = b"p19-secret"
    bus = events.EventBus(log_path=team_root / "Ledger.jsonl", secret=secret)
    bus.emit("task.added", {"id": "T-1"})
    content = (team_root / "Ledger.jsonl").read_text(encoding="utf-8")
    tampered = content.replace("T-1", "T-9")
    (team_root / "Ledger.jsonl").write_text(tampered, encoding="utf-8")
    report = health.run_health_check(repo=tmp_path, team_root=team_root)
    by_name = {c.name: c.status for c in report.checks}
    assert by_name["ledger"] == health.STATUS_FAIL


def test_health_accepts_an_unsigned_ledger(tmp_path: Path) -> None:
    team_root = tmp_path / "team"
    team_root.mkdir()
    (team_root / "Ledger.jsonl").write_text('{"action":"init"}\n', encoding="utf-8")
    report = health.run_health_check(repo=tmp_path, team_root=team_root)
    by_name = {c.name: c.status for c in report.checks}
    assert by_name["ledger"] == health.STATUS_OK


def test_control_plane_rejects_oversized_and_malformed_bodies(tmp_path: Path) -> None:
    state = controlplane.ControlPlaneState(repo=tmp_path, signing_key=b"key")
    handler = controlplane.make_handler(state)

    class Fake:
        path = "/webhook"
        headers = {"Content-Length": str(controlplane.MAX_BODY_BYTES + 1)}
        rfile = None
        connection = None
        client_address = ("127.0.0.1", 1)

        def __init__(self) -> None:
            self.result: tuple[int, bytes] | None = None

        def _send(self, code: int, _ctype: str, body: bytes) -> None:
            self.result = (code, body)

    oversized = Fake()
    handler.do_POST(oversized)  # type: ignore[arg-type]
    assert oversized.result is not None and oversized.result[0] == 413

    bad = Fake()
    bad.headers = {"Content-Length": "not-a-number"}  # type: ignore[assignment]
    handler.do_POST(bad)  # type: ignore[arg-type]
    assert bad.result is not None and bad.result[0] == 400


def test_webhook_delivery_is_idempotent(tmp_path: Path) -> None:
    state = controlplane.ControlPlaneState(repo=tmp_path, signing_key=b"key")
    assert state.remember_event_id("delivery-1") is True
    assert state.remember_event_id("delivery-1") is False
    assert state.remember_event_id("delivery-2") is True


def test_readyz_is_cached_for_a_short_window(tmp_path: Path) -> None:
    state = controlplane.ControlPlaneState(repo=tmp_path)
    calls: list[int] = []

    def probe() -> dict:
        calls.append(1)
        return {"ready": True}

    assert state.readyz(probe) == {"ready": True}
    assert state.readyz(probe) == {"ready": True}
    assert len(calls) == 1
    state._ready_cache_at = time.monotonic() - controlplane.READYZ_CACHE_SECONDS - 1
    assert state.readyz(probe) == {"ready": True}
    assert len(calls) == 2


def test_ledger_check_reports_record_count(tmp_path: Path) -> None:
    team_root = tmp_path / "team"
    team_root.mkdir()
    (team_root / "Ledger.jsonl").write_text('{"action":"init"}\n{"action":"x"}\n', encoding="utf-8")
    report = health.run_health_check(repo=tmp_path, team_root=team_root)
    ledger = next(c for c in report.checks if c.name == "ledger")
    assert "2 valid record(s)" in ledger.detail
