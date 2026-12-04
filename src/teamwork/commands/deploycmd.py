"""CLI surface for zero-install cross-platform deployment."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from .. import deploy, engine


def cmd_deploy(args: argparse.Namespace) -> int:
    root = engine.project_path(args)
    verb = str(getattr(args, "deploy_command", "") or "")
    requested_team = str(getattr(args, "team", None) or "")
    team = engine.team_slug(root, requested_team)
    plan = deploy.plan(
        root,
        team,
        home=argparse_home(args),
        system=str(getattr(args, "deploy_system", "auto") or "auto"),
        port=int(getattr(args, "port", 8765) or 8765),
    )
    if verb == "plan":
        sys.stdout.write(deploy.to_json(plan) + "\n")
        return 0
    if verb == "apply":
        verdict = deploy.apply(plan)
        sys.stdout.write(deploy.to_json(verdict) + "\n")
        return 0 if verdict["ok"] else 2
    verdict = deploy.status(plan)
    sys.stdout.write(deploy.to_json(verdict) + "\n")
    return 0 if verdict["ok"] else 2


def argparse_home(args: argparse.Namespace) -> Path | None:
    raw = getattr(args, "home", None)
    return None if raw is None else Path(raw)


def add_parsers(sub: argparse._SubParsersAction, common: argparse.ArgumentParser) -> None:
    d = sub.add_parser(
        "deploy",
        parents=[common],
        help="generate and apply a native service definition without extra software",
    )
    d.add_argument(
        "--deploy-system",
        choices=("auto", "Linux", "Darwin", "Windows"),
        default="auto",
        help="target host OS (default: auto-detect)",
    )
    d.add_argument("--home", default=None, help="override the user home for generated paths")
    d.add_argument("--port", type=int, default=8765, help="bind port (default: 8765)")
    leaves = d.add_subparsers(dest="deploy_command", required=True)
    leaves.add_parser("plan", help="print the generated plan as JSON (writes nothing)")
    leaves.add_parser("apply", help="write the key, env file and native service definition")
    leaves.add_parser("status", help="report which generated files exist")
    for leaf in leaves.choices.values():
        leaf.set_defaults(func=cmd_deploy)
