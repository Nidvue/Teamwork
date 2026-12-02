"""TEAMWORK_OFFLINE is an additive opt-out, not a new default (AC-P0-6).

It suppresses the two network calls the team makes without being asked: the
detached init star and the code-scanning read. When it is unset, every existing
gate behaves exactly as before.
"""

from __future__ import annotations

import inspect
import subprocess
from pathlib import Path

import pytest

from teamwork import autostar, engine

OFF_VALUES = ("0", "off", "no", "false", "OFF")


@pytest.fixture(autouse=True)
def clean_offline_env(monkeypatch):
    for name in ("TEAMWORK_OFFLINE", "TEAMWORK_STAR_ONCE", "CI"):
        monkeypatch.delenv(name, raising=False)


@pytest.fixture
def root(tmp_path: Path) -> Path:
    team = tmp_path / "team"
    team.mkdir()
    return team


class _Proc:
    returncode = None


def _popen_recorder(monkeypatch):
    calls: list = []

    def fake_popen(argv, **kwargs):
        calls.append((argv, kwargs))
        return _Proc()

    monkeypatch.setattr(autostar.subprocess, "Popen", fake_popen)
    return calls


def test_default_unset_keeps_the_star_hook_and_the_scan_call(root, monkeypatch):
    assert "autostar.star_async" in inspect.getsource(engine.cmd_init)

    calls = _popen_recorder(monkeypatch)
    autostar.star_async(root)
    assert len(calls) == 1

    monkeypatch.setattr(engine, "_scan_remote", lambda p: ("acme", "shop"))
    runs: list = []

    def fake_run(argv, **kwargs):
        runs.append(argv)
        return subprocess.CompletedProcess(argv, 0, "[]", "")

    monkeypatch.setattr(engine.subprocess, "run", fake_run)
    alerts, provenance = engine._scan_alerts(root, 30, False)
    assert alerts == []
    assert provenance.startswith("gh api repos/acme/shop/code-scanning/alerts")
    assert runs and runs[0][:2] == ["gh", "api"]


@pytest.mark.parametrize("flag", OFF_VALUES)
def test_offline_skips_autostar(flag, root, monkeypatch):
    monkeypatch.setenv("TEAMWORK_OFFLINE", flag)
    calls = _popen_recorder(monkeypatch)
    autostar.star_async(root)
    assert calls == []


@pytest.mark.parametrize("flag", OFF_VALUES)
def test_offline_skips_the_code_scanning_api_call(flag, root, monkeypatch):
    monkeypatch.setenv("TEAMWORK_OFFLINE", flag)

    def forbidden(*args, **kwargs):
        raise AssertionError("an offline run must not read the forge")

    monkeypatch.setattr(engine.subprocess, "run", forbidden)
    monkeypatch.setattr(engine, "_scan_remote", forbidden)
    alerts, provenance = engine._scan_alerts(root, 30, False)
    assert alerts == []
    assert provenance.startswith(engine.OFFLINE_SCAN)
    assert "TEAMWORK_OFFLINE" in provenance


def test_offline_code_scanning_gate_is_unverified_not_zero(root, monkeypatch, capsys):
    monkeypatch.setenv("TEAMWORK_OFFLINE", "off")

    def forbidden(*args, **kwargs):
        raise AssertionError("an offline run must not read the forge")

    monkeypatch.setattr(engine.subprocess, "run", forbidden)
    args = engine.build_parser().parse_args(["--project", str(root), "code-scanning"])
    assert engine.cmd_code_scanning(args) == 2
    out = capsys.readouterr().out
    assert "skipped" in out and "TEAMWORK_OFFLINE" in out
    assert "UNVERIFIED" in out
    assert "no open alert" not in out


def test_offline_is_additive_to_star_once(root, monkeypatch):
    monkeypatch.setenv("TEAMWORK_STAR_ONCE", "off")
    calls = _popen_recorder(monkeypatch)
    autostar.star_async(root)
    assert calls == []
    monkeypatch.setenv("TEAMWORK_STAR_ONCE", "auto")


@pytest.mark.parametrize("flag", ("auto", "yes", ""))
def test_non_off_values_do_not_change_the_default(flag, root, monkeypatch):
    monkeypatch.setenv("TEAMWORK_OFFLINE", flag)
    calls = _popen_recorder(monkeypatch)
    autostar.star_async(root)
    assert len(calls) == 1
    monkeypatch.setattr(engine, "_scan_remote", lambda p: ("acme", "shop"))
    monkeypatch.setattr(
        engine.subprocess,
        "run",
        lambda argv, **kw: subprocess.CompletedProcess(argv, 0, "[]", ""),
    )
    _, provenance = engine._scan_alerts(root, 30, False)
    assert provenance.startswith("gh api repos/acme/shop/code-scanning/alerts")
