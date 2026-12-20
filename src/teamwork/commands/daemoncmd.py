"""CLI surface for the explicit local daemon lifecycle."""

from __future__ import annotations

import argparse
import json
import sys
from typing import Any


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
        raw_port = getattr(args, "port", None)
        port = 0 if raw_port is None else int(raw_port)
        if isinstance(raw_port, bool) or not (0 <= port <= 65535):
            print(f"teamwork: port must be between 0 and 65535, got {raw_port!r}", file=sys.stderr)
            return 2
        kwargs: dict[str, Any] = {
            "foreground": bool(getattr(args, "foreground", False)),
            "host": str(getattr(args, "host", "127.0.0.1") or "127.0.0.1"),
            "port": port,
        }
        signing_key_env = getattr(args, "signing_key_env", None)
        if signing_key_env is not None and signing_key_env != "TEAMWORK_WEBHOOK_KEY":
            kwargs["signing_key_env"] = str(signing_key_env)
        db = getattr(args, "db", None)
        if db is not None:
            kwargs["db"] = db
        verdict = server.start(**kwargs)
    elif verb == "stop":
        verdict = server.stop()
    else:
        verdict = server.status()
    if getattr(args, "as_json", False):
        sys.stdout.write(json.dumps(verdict, sort_keys=True) + "\n")
    else:
        _verdict_lines(verdict)
    return 0 if verdict.get("ok", True) else 2


def add_parsers(sub: argparse._SubParsersAction, common: argparse.ArgumentParser) -> None:
    d = sub.add_parser("daemon", parents=[common], help="manage the local control-plane daemon")
    d.add_argument("--json", dest="as_json", action="store_true", help="emit JSON verdict")
    dsub = d.add_subparsers(dest="daemon_command", required=True)
    for verb, description in (
        ("start", "start the local daemon"),
        ("stop", "stop the running daemon"),
        ("status", "report whether the daemon is running"),
    ):
        leaf = dsub.add_parser(verb, parents=[common], help=description)
        leaf.add_argument(
            "--json",
            dest="as_json",
            action="store_true",
            default=argparse.SUPPRESS,
            help="emit JSON verdict",
        )
        if verb == "start":
            leaf.add_argument("--foreground", action="store_true", help="run in the foreground")
            leaf.add_argument(
                "--host", default="127.0.0.1", help="bind address (default: 127.0.0.1)"
            )
            leaf.add_argument(
                "--port", type=int, default=0, help="bind port (default: OS-assigned)"
            )
            leaf.add_argument(
                "--signing-key-env",
                default="TEAMWORK_WEBHOOK_KEY",
                help="environment variable holding the webhook HMAC key",
            )
            leaf.add_argument(
                "--db",
                default=None,
                help="optional SQLiteStore database path",
            )
        leaf.set_defaults(func=cmd_daemon)
