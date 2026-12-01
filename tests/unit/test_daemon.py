"""Unit: explicit local daemon lifecycle with an injected spawn helper."""

from __future__ import annotations

import importlib
import os
import signal
import stat
import subprocess
import sys
import threading
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

import teamwork
from teamwork import daemon

TEAM = "TestTeam"
FAKE_PID = 424242


@pytest.fixture(autouse=True)
def _no_real_subprocess(monkeypatch: pytest.MonkeyPatch) -> None:
    def boom(*args: Any, **kwargs: Any) -> None:
        raise AssertionError("unit tests must not start a real process")

    monkeypatch.setattr(subprocess, "Popen", boom)
    monkeypatch.setattr(subprocess, "run", boom)


@pytest.fixture
def env(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> dict[str, Any]:
    calls: dict[str, Any] = {
        "spawn": [],
        "signal": [],
        "sleep": [],
        "alive": [],
        "cmdline": [],
        "alive_results": [True, True, False],
    }

    def fake_spawn(root: Path, team: str, host: str, port: int) -> Any:
        calls["spawn"].append((root, team, host, port))
        return SimpleNamespace(pid=FAKE_PID)

    def fake_alive(pid: int) -> bool:
        calls["alive"].append(pid)
        index = len(calls["alive"]) - 1
        results = calls["alive_results"]
        return results[index] if index < len(results) else True

    def fake_cmdline(pid: int) -> str:
        calls["cmdline"].append(pid)
        return f"/usr/bin/python -m teamwork.daemon --worker {tmp_path} --team {TEAM}"

    def fake_signal(pid: int, sig: int) -> bool:
        calls["signal"].append((pid, sig))
        return True

    def fake_sleep(seconds: float) -> None:
        calls["sleep"].append(seconds)

    monkeypatch.setattr(daemon, "_spawn", fake_spawn)
    monkeypatch.setattr(daemon, "_alive", fake_alive)
    monkeypatch.setattr(daemon, "_cmdline", fake_cmdline)
    monkeypatch.setattr(daemon, "_signal", fake_signal)
    monkeypatch.setattr(daemon, "_sleep", fake_sleep)
    return {"daemon": daemon.Daemon(tmp_path, TEAM), "calls": calls, "root": tmp_path}


def test_start_stop_status_happy_path(env: dict[str, Any]) -> None:
    d = env["daemon"]
    calls = env["calls"]
    assert d.status() == {"running": False, "pid": None}
    assert d.start() == {"ok": True, "pid": FAKE_PID, "host": "127.0.0.1", "port": 0}
    assert calls["spawn"] == [(env["root"], TEAM, "127.0.0.1", 0)]
    assert d.status() == {"running": True, "pid": FAKE_PID}
    assert d.stop() == {"ok": True, "pid": FAKE_PID, "reason": "terminated"}
    assert calls["signal"] == [(FAKE_PID, signal.SIGTERM)]
    assert calls["sleep"] == []
    assert not d.pid_path.exists()
    assert d.status() == {"running": False, "pid": None}


def test_already_running_refuses_second_start(env: dict[str, Any]) -> None:
    d = env["daemon"]
    assert d.start()["ok"] is True
    assert d.start() == {"ok": False, "reason": "already_running", "pid": FAKE_PID}
    assert len(env["calls"]["spawn"]) == 1


def test_stale_pid_is_reported_and_cleared(env: dict[str, Any]) -> None:
    d = env["daemon"]
    calls = env["calls"]
    calls["alive_results"] = [False, False]
    d.pid_path.parent.mkdir(parents=True, exist_ok=True)
    d.pid_path.write_text(f"{FAKE_PID}\n", encoding="ascii")
    assert d.status() == {"running": False, "pid": None}
    assert not d.pid_path.exists()
    assert d.stop() == {"ok": True, "pid": None, "reason": "not_running"}

    d.pid_path.write_text(f"{FAKE_PID}\n", encoding="ascii")
    assert d.stop() == {"ok": True, "pid": FAKE_PID, "reason": "stale"}
    assert calls["signal"] == []
    assert not d.pid_path.exists()
    assert d.start()["ok"] is True


def test_shutdown_is_bounded_and_escalates_to_kill(env: dict[str, Any]) -> None:
    d = env["daemon"]
    calls = env["calls"]
    calls["alive_results"] = []
    kill_signal = getattr(signal, "SIGKILL", None)
    assert d.start()["ok"] is True
    assert d.stop() == {
        "ok": True,
        "pid": FAKE_PID,
        "reason": "killed" if kill_signal is not None else "terminated",
    }
    expected_signals = [(FAKE_PID, signal.SIGTERM)]
    if kill_signal is not None:
        expected_signals.append((FAKE_PID, kill_signal))
    assert calls["signal"] == expected_signals
    assert calls["sleep"] == [daemon.STOP_INTERVAL] * daemon.STOP_POLLS
    assert len(calls["alive"]) <= daemon.STOP_POLLS + 3


def test_foreign_pid_is_never_signalled(
    env: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    d = env["daemon"]
    assert d.start()["ok"] is True
    monkeypatch.setattr(daemon, "_cmdline", lambda pid: "python -m unrelated_tool")
    assert d.stop() == {"ok": False, "pid": FAKE_PID, "reason": "not_owned"}
    assert env["calls"]["signal"] == []
    assert d.pid_path.exists()


def test_pid_file_is_digits_only_lf_terminated_and_secret_free(
    env: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("TEAMWORK_UNIT_SECRET", "s3cr3t-value")
    d = env["daemon"]
    assert d.start()["ok"] is True
    raw = d.pid_path.read_bytes()
    assert raw == f"{FAKE_PID}\n".encode("ascii")
    assert b"s3cr3t-value" not in raw
    assert str(env["root"]).encode() not in raw


@pytest.mark.skipif(os.name == "nt", reason="Windows chmod only toggles the read-only bit")
def test_pid_file_is_mode_0600(env: dict[str, Any]) -> None:
    d = env["daemon"]
    assert d.start()["ok"] is True
    assert stat.S_IMODE(d.pid_path.stat().st_mode) == 0o600


def test_spawn_failure_leaves_no_pid_file(
    env: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    def fail(*args: Any, **kwargs: Any) -> None:
        raise OSError("spawn refused")

    monkeypatch.setattr(daemon, "_spawn", fail)
    d = env["daemon"]
    assert d.start() == {"ok": False, "reason": "spawn_failed", "pid": None}
    assert not d.pid_path.exists()


def test_team_name_is_a_single_safe_component(env: dict[str, Any]) -> None:
    root = env["root"]
    d = daemon.Daemon(root, "../../outside")
    assert d.team == "outside"
    assert d.pid_path == root / ".pi/Teamwork/Teams/outside/Runtime/Daemon/outside.pid"
    assert daemon.Daemon(root).team == root.name


def test_foreground_serves_in_process_and_clears_pid(
    env: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    state: dict[str, int] = {"served": 0, "closed": 0}

    def serve_forever(poll_interval: float = 0.5) -> None:
        state["served"] += 1
        raise KeyboardInterrupt

    def server_close() -> None:
        state["closed"] += 1

    server = SimpleNamespace(
        server_address=("127.0.0.1", 55555),
        serve_forever=serve_forever,
        server_close=server_close,
    )

    class FakeState(SimpleNamespace):
        def __init__(self, **kwargs: Any) -> None:
            super().__init__(**kwargs)
            self.stopped = threading.Event()

        def request_stop(self) -> None:
            self.stopped.set()

        def drain(self, timeout: float = 5.0) -> bool:
            return True

    fake_controlplane = SimpleNamespace(
        ControlPlaneState=FakeState,
        create_server=lambda state_arg, host, port: server,
        begin_shutdown=lambda server_arg, state: state.request_stop(),
        finish_shutdown=lambda server_arg, state, timeout=5.0: server_close(),
        SERVE_POLL_INTERVAL=0.1,
    )
    monkeypatch.setattr(teamwork, "controlplane", fake_controlplane, raising=False)
    monkeypatch.setitem(sys.modules, "teamwork.controlplane", fake_controlplane)
    d = env["daemon"]
    assert d.start(foreground=True, host="127.0.0.1", port=0) == {
        "ok": True,
        "pid": os.getpid(),
        "host": "127.0.0.1",
        "port": 55555,
    }
    assert state == {"served": 1, "closed": 1}
    assert env["calls"]["spawn"] == []
    assert not d.pid_path.exists()


def test_import_has_no_process_or_pid_side_effect(
    env: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    original = sys.modules["teamwork.daemon"]
    sys.modules.pop("teamwork.daemon")
    try:
        fresh = importlib.import_module("teamwork.daemon")
        assert fresh.Daemon(env["root"], TEAM).status() == {"running": False, "pid": None}
        assert list(env["root"].rglob("*.pid")) == []
        assert env["calls"]["spawn"] == []
    finally:
        sys.modules["teamwork.daemon"] = original
        teamwork.daemon = original
