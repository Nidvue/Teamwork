"""CLI surface for the explicit local daemon lifecycle."""

from __future__ import annotations

import argparse


def _verdict_lines(verdict: dict) -> None:
    for key in sorted(verdict):
        value = verdict[key]
        if isinstance(value, bool):
            value = "true" if value else "false"
        print(f"{key}={value}")


def cmd_daemon(args: argparse.Namespace) -> int:
    from .. import daemon, engine

    root = engine.project_path(args)
    team = getattr(args, "team", None)
    server = daemon.Daemon(root, team)
    verb = str(getattr(args, "daemon_command", "") or "")
    if verb == "start":
        verdict = server.start(
            foreground=bool(getattr(args, "foreground", False)),
            host=str(getattr(args, "host", "127.0.0.1") or "127.0.0.1"),
            port=int(getattr(args, "port", 0) or 0),
        )
    elif verb == "stop":
        verdict = server.stop()
    else:
        verdict = server.status()
    _verdict_lines(verdict)
    return 0 if verdict.get("ok", True) else 2


def _add_flags(leaf: argparse.ArgumentParser) -> None:
    leaf.add_argument("--foreground", action="store_true", help="run in the foreground")
    leaf.add_argument("--host", default="127.0.0.1", help="bind address (default: 127.0.0.1)")
    leaf.add_argument("--port", type=int, default=0, help="bind port (default: OS-assigned)")


def add_parsers(sub: argparse._SubParsersAction, common: argparse.ArgumentParser) -> None:
    d = sub.add_parser("daemon", parents=[common], help="manage the local control-plane daemon")
    dsub = d.add_subparsers(dest="daemon_command", required=True)
    for verb, description in (
        ("start", "start the local daemon"),
        ("stop", "stop the running daemon"),
        ("status", "report whether the daemon is running"),
    ):
        leaf = dsub.add_parser(verb, help=description)
        _add_flags(leaf)
        leaf.set_defaults(func=cmd_daemon)
