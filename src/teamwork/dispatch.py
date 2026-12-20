"""Stable command-family registry for the P-0019 dispatch seam.

The CLI surface stays in ``engine.py``; this module owns only the *map* from a
command name to its family, so a lane can move one family at a time without
renaming a command or changing a leaf ``--help`` digest.
"""

from __future__ import annotations

import re

COMMAND_FAMILIES: dict[str, tuple[str, ...]] = {
    "records": (
        "task",
        "branch",
        "commit",
        "pr",
        "review",
        "selfcheck",
        "archive",
        "stage",
        "board",
        "preflight",
        "trace",
        "audit",
        "ledger",
        "coordination",
        "links",
        "parallel",
    ),
    "governance": (
        "criteria",
        "tests",
        "decision",
        "lesson",
        "knowledge",
        "context",
        "index",
        "ask",
        "prompt",
        "feature",
        "dispute",
        "attention",
        "identity",
        "authorize",
        "hooks",
        "hook",
        "contribute",
    ),
    "runtime": (
        "init",
        "load",
        "memory",
        "remember",
        "global",
        "recall",
        "touch",
        "forget",
        "instance",
        "slot",
        "pulse",
        "swarm",
        "lane",
        "status",
        "loop",
        "graph",
        "hunt",
        "clean",
        "stats",
        "agents",
        "consolidate",
        "evolution",
    ),
    "operations": (
        "serve",
        "health",
        "doctor",
        "metrics",
        "policy",
        "slo",
        "capability",
        "db",
        "sarif",
        "config",
        "mcp",
        "daemon",
        "federate",
        "code-scanning",
        "privacy",
        "version",
        "map",
        "selftest",
        "imaging",
        "harness",
        "repo",
        "star",
        "message",
        "claim",
        "read",
        "model",
        "skill",
        "redline",
        "ui",
        "check",
        "throughput",
        "deploy",
        "sandbox",
        "docs",
        "build",
        "install",
        "release-check",
        "agents-md",
        "orchestrator",
    ),
}

_FAMILY_BY_COMMAND = {
    command: family for family, commands in COMMAND_FAMILIES.items() for command in commands
}

_USAGE_RE = re.compile(r"\{([^}]+)\}")


def commands_from_help(text: str) -> tuple[str, ...]:
    """Read command names out of the top-level ``--help`` usage line."""
    match = _USAGE_RE.search(text)
    if match is None:
        return ()
    return tuple(
        name.strip() for name in match.group(1).split(",") if name.strip() and name.strip() != "..."
    )


def family_of(command: str) -> str | None:
    """Return the owning family, or None for a command the registry has missed."""
    return _FAMILY_BY_COMMAND.get(command)


def unmapped_commands(help_text: str) -> tuple[str, ...]:
    """Commands present in the CLI but absent from the family map."""
    return tuple(name for name in commands_from_help(help_text) if family_of(name) is None)
