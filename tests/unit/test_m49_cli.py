"""Owner: developer. Layer: unit. Area: mcp-cli.

Covers Architecture.md section 25.4: the CLI surface for the MCP stdio server
and the local daemon lifecycle, and the byte-identical post-M50 CLI surface.
"""

from __future__ import annotations

import argparse
import hashlib
import io
import sys
from pathlib import Path
from typing import Any

import pytest

from teamwork import daemon, engine, mcp
from teamwork.commands import (
    contributecmd,
    daemoncmd,
    deploycmd,
    mcpcmd,
    orchestratorcmd,
    sandboxcmd,
)

NEW_LEAVES = frozenset(
    {
        "mcp serve",
        "daemon start",
        "daemon stop",
        "daemon status",
        "deploy plan",
        "deploy apply",
        "deploy status",
        "deploy k8s",
        "deploy helm",
        "deploy harness",
        "contribute propose",
        "contribute export",
        "contribute keygen",
        "contribute approve",
        "contribute revoke",
        "contribute intake",
        "contribute outcome",
        "contribute audit",
        "authorize",
        "sandbox probe",
        "sandbox run",
        "sandbox bootstrap",
        "sandbox auth",
        "sandbox exec",
        "sandbox status",
        "sandbox stop",
        "orchestrator status",
        "orchestrator enable",
        "orchestrator disable",
        "orchestrator plan",
        "orchestrator handoff",
    }
)

FROZEN_LEAF_DIGEST = "7ffd17e2edce31fbe30ada7f99fc779743e88d575793d9c20ac32a3fb394c08f"
FROZEN_HELP_DIGEST = "29ef3a945624bfbd6cad9849767e401913f641104d292f0c40589cdcd4d71b36"


def _choices() -> dict:
    parser = engine.build_parser()
    actions = [a for a in parser._actions if isinstance(a, argparse._SubParsersAction)]
    assert len(actions) == 1
    return actions[0].choices


def _verbs(command: str) -> dict:
    parser = _choices()[command]
    actions = [a for a in parser._actions if isinstance(a, argparse._SubParsersAction)]
    assert len(actions) == 1
    return actions[0].choices


def _flags(parser: argparse.ArgumentParser) -> set[str]:
    return {opt for action in parser._actions for opt in action.option_strings}


def _defaults(parser: argparse.ArgumentParser) -> dict:
    return dict(parser._defaults)


def _parse(project: Path, *argv: str) -> argparse.Namespace:
    return engine.build_parser().parse_args(["--project", str(project), *argv])


def test_parser_registers_mcp_serve() -> None:
    commands = _choices()
    assert "mcp" in commands
    verbs = _verbs("mcp")
    assert set(verbs) == {"serve"}
    serve = verbs["serve"]
    assert _defaults(serve)["func"] is mcpcmd.cmd_mcp_serve
    assert _flags(serve) == {
        "-h",
        "--help",
        "--project",
        "--team",
    }, "mcp serve adds no flags beyond the frozen form"


def test_parser_registers_daemon_verbs() -> None:
    commands = _choices()
    assert "daemon" in commands
    verbs = _verbs("daemon")
    assert set(verbs) == {"start", "stop", "status"}
    assert {"--project", "--team"} <= _flags(_choices()["daemon"]), (
        "the daemon group carries the global options before its verb"
    )
    expected = {"-h", "--help", "--project", "--team", "--json"}
    for verb in ("start", "stop", "status"):
        leaf = verbs[verb]
        assert _defaults(leaf)["func"] is daemoncmd.cmd_daemon
        verb_expected = (
            expected | {"--foreground", "--host", "--port", "--db", "--signing-key-env"}
            if verb == "start"
            else expected
        )
        assert _flags(leaf) == verb_expected
    start = verbs["start"]
    host = next(a for a in start._actions if "--host" in a.option_strings)
    port = next(a for a in start._actions if "--port" in a.option_strings)
    signing_key_env = next(a for a in start._actions if "--signing-key-env" in a.option_strings)
    db = next(a for a in start._actions if "--db" in a.option_strings)
    assert host.default == "127.0.0.1"
    assert port.default == 0
    assert port.type is int
    assert signing_key_env.default == "TEAMWORK_WEBHOOK_KEY"
    assert db.default is None


def test_mcp_serve_uses_injected_streams(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    calls: list[Any] = []

    class FakeServer:
        def __init__(self, root: Path, team: str | None) -> None:
            calls.append(("init", root, team))

        def serve(self, stream_in: io.StringIO, stream_out: io.StringIO) -> int:
            calls.append(("serve", stream_in, stream_out))
            for line in stream_in:
                stream_out.write(f"echo:{line.strip()}\n")
            return 0

    monkeypatch.setattr(mcp, "MCPServer", FakeServer)
    args = _parse(tmp_path, "--team", "Probe", "mcp", "serve")
    stream_in = io.StringIO('{"jsonrpc":"2.0","id":1,"method":"ping"}\n')
    stream_out = io.StringIO()
    monkeypatch.setattr(sys, "stdin", stream_in)
    monkeypatch.setattr(sys, "stdout", stream_out)

    assert mcpcmd.cmd_mcp_serve(args) == 0
    assert calls[0] == ("init", tmp_path.resolve(), "Probe")
    assert calls[1] == ("serve", stream_in, stream_out)
    assert stream_out.getvalue() == 'echo:{"jsonrpc":"2.0","id":1,"method":"ping"}\n'


def test_mcp_serve_failure_exits_two(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    class FailingServer:
        def __init__(self, root: Path, team: str | None) -> None:
            pass

        def serve(self, stream_in: Any, stream_out: Any) -> int:
            raise OSError("closed stream")

    monkeypatch.setattr(mcp, "MCPServer", FailingServer)
    monkeypatch.setattr(sys, "stdin", io.StringIO(""))
    monkeypatch.setattr(sys, "stdout", io.StringIO())
    args = _parse(tmp_path, "mcp", "serve")

    assert mcpcmd.cmd_mcp_serve(args) == 2
    assert "teamwork: mcp serve failed: closed stream" in capsys.readouterr().err


class FakeDaemon:
    instances: list[FakeDaemon] = []
    verdict: dict = {}

    def __init__(self, root: Path, team: str | None) -> None:
        self.root = root
        self.team = team
        self.calls: list[tuple[str, dict]] = []
        FakeDaemon.instances.append(self)

    def start(self, **kwargs: Any) -> dict:
        self.calls.append(("start", kwargs))
        return FakeDaemon.verdict

    def stop(self) -> dict:
        self.calls.append(("stop", {}))
        return FakeDaemon.verdict

    def status(self) -> dict:
        self.calls.append(("status", {}))
        return FakeDaemon.verdict


@pytest.fixture
def fake_daemon(monkeypatch: pytest.MonkeyPatch) -> type[FakeDaemon]:
    monkeypatch.setattr(daemon, "Daemon", FakeDaemon)
    FakeDaemon.instances = []
    FakeDaemon.verdict = {}
    return FakeDaemon


def _run_daemon(monkeypatch: pytest.MonkeyPatch, tmp_path: Path, *argv: str) -> tuple[int, str]:
    args = _parse(tmp_path, "daemon", *argv)
    stream = io.StringIO()
    monkeypatch.setattr(sys, "stdout", stream)
    return args.func(args), stream.getvalue()


def test_daemon_start_passes_flags_and_prints_verdict(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, fake_daemon: type[FakeDaemon]
) -> None:
    fake_daemon.verdict = {"ok": True, "pid": 42, "host": "127.0.0.1", "port": 8123}
    code, output = _run_daemon(
        monkeypatch,
        tmp_path,
        "--team",
        "Probe",
        "start",
        "--foreground",
        "--host",
        "0.0.0.0",
        "--port",
        "9000",
    )
    instance = fake_daemon.instances[0]
    assert instance.root == tmp_path.resolve()
    assert instance.team == "Probe"
    assert instance.calls == [("start", {"foreground": True, "host": "0.0.0.0", "port": 9000})]
    assert output == "host=127.0.0.1\nok=true\npid=42\nport=8123\n"
    assert code == 0


def test_daemon_start_defaults_are_forwarded(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, fake_daemon: type[FakeDaemon]
) -> None:
    fake_daemon.verdict = {"ok": True, "pid": 7, "host": "127.0.0.1", "port": 0}
    code, _output = _run_daemon(monkeypatch, tmp_path, "start")
    assert fake_daemon.instances[0].calls == [
        ("start", {"foreground": False, "host": "127.0.0.1", "port": 0})
    ]
    assert code == 0


def test_daemon_stop_refusal_exits_two(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, fake_daemon: type[FakeDaemon]
) -> None:
    fake_daemon.verdict = {"ok": False, "pid": 9, "reason": "not_owned"}
    code, output = _run_daemon(monkeypatch, tmp_path, "stop")
    assert fake_daemon.instances[0].calls == [("stop", {})]
    assert output == "ok=false\npid=9\nreason=not_owned\n"
    assert code == 2


def test_daemon_status_has_no_ok_key_and_exits_zero(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, fake_daemon: type[FakeDaemon]
) -> None:
    fake_daemon.verdict = {"running": False, "pid": None}
    code, output = _run_daemon(monkeypatch, tmp_path, "status")
    assert fake_daemon.instances[0].calls == [("status", {})]
    assert output == "pid=None\nrunning=false\n"
    assert code == 0


def test_preexisting_cli_surface_is_byte_identical(monkeypatch: pytest.MonkeyPatch) -> None:
    """Disabling only the two new hooks reproduces the post-M50 frozen CLI.

    The leaf walk and help text come from the cli-contract helpers. The leaf
    digest is the post-M50 baseline: 189 leaves with the M49-B3-4 `mcp serve`
    and `daemon` hooks disabled. The help digest was re-frozen at the current
    HEAD under COLUMNS=80 because the old value was recorded under a terminal
    width that a clean checkout cannot reproduce; the help text itself is
    unchanged across the CI matrix. COLUMNS is pinned so a developer terminal
    cannot change the result. Both byte-level comparisons still fail on any
    change to an existing command, flag or help string.
    """
    from test_cli_contract import _leaf_commands, canonical_help

    monkeypatch.setenv("COLUMNS", "80")

    def noop(sub: argparse._SubParsersAction, common: argparse.ArgumentParser) -> None:
        return None

    with monkeypatch.context() as scope:
        scope.setattr(mcpcmd, "add_parsers", noop)
        scope.setattr(daemoncmd, "add_parsers", noop)
        scope.setattr(deploycmd, "add_parsers", noop)
        scope.setattr(sandboxcmd, "add_parsers", noop)
        scope.setattr(contributecmd, "add_parsers", noop)
        scope.setattr(orchestratorcmd, "add_parsers", noop)
        scope.setattr(engine, "_parsers_authorize", noop)
        baseline = engine.build_parser()

    leaves = _leaf_commands(baseline)
    assert len(leaves) == 189
    assert hashlib.sha256("\n".join(sorted(leaves)).encode("utf-8")).hexdigest() == (
        FROZEN_LEAF_DIGEST
    )
    assert (
        hashlib.sha256(canonical_help(baseline.format_help()).encode("utf-8")).hexdigest()
        == FROZEN_HELP_DIGEST
    )

    current = frozenset(_leaf_commands(engine.build_parser()))
    assert NEW_LEAVES <= current
    assert current - NEW_LEAVES == frozenset(leaves)


def test_leaf_digest_changes_when_a_baseline_leaf_is_removed(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The post-M50 digest is a measurement, not a constant a removed leaf can slip past."""
    from test_cli_contract import _leaf_commands

    def noop(sub: argparse._SubParsersAction, common: argparse.ArgumentParser) -> None:
        return None

    with monkeypatch.context() as scope:
        scope.setattr(mcpcmd, "add_parsers", noop)
        scope.setattr(daemoncmd, "add_parsers", noop)
        scope.setattr(deploycmd, "add_parsers", noop)
        scope.setattr(sandboxcmd, "add_parsers", noop)
        scope.setattr(contributecmd, "add_parsers", noop)
        scope.setattr(orchestratorcmd, "add_parsers", noop)
        scope.setattr(engine, "_parsers_authorize", noop)
        baseline = engine.build_parser()

    leaves = sorted(_leaf_commands(baseline))
    assert "doctor" in leaves and "config check" in leaves
    reduced = [leaf for leaf in leaves if leaf != "doctor"]
    assert hashlib.sha256("\n".join(reduced).encode("utf-8")).hexdigest() != FROZEN_LEAF_DIGEST
