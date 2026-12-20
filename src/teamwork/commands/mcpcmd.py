"""CLI surface for the native stdlib MCP JSON-RPC stdio server."""

from __future__ import annotations

import argparse
import sys


def cmd_mcp_serve(args: argparse.Namespace) -> int:
    from .. import engine, mcp

    root = engine.project_path(args)
    team = getattr(args, "team", None)
    server = mcp.MCPServer(root, team)
    try:
        return int(server.serve(sys.stdin, sys.stdout))
    except Exception as exc:
        print(f"teamwork: mcp serve failed: {exc}", file=sys.stderr)
        return 2


def add_parsers(sub: argparse._SubParsersAction, common: argparse.ArgumentParser) -> None:
    m = sub.add_parser("mcp", parents=[common], help="run the native MCP stdio server")
    msub = m.add_subparsers(dest="mcp_command", required=True)
    serve = msub.add_parser(
        "serve", parents=[common], help="serve read-only MCP tools on stdin/stdout"
    )
    serve.set_defaults(func=cmd_mcp_serve)
