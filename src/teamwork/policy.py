"""Declarative Policy-as-Code engine: org baseline + repo override TOML, path gates, and FinOps budgets."""

from __future__ import annotations

import fnmatch
import os
import tomllib
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

DEFAULT_POLICY: dict[str, Any] = {
    "policy_version": 1,
    "protected_paths": [
        ".github/workflows/**",
        "pyproject.toml",
        "SECURITY.md",
    ],
    "review_profiles": {
        "fast": ["docs/**", "README.md", "CHANGELOG.md", "assets/**"],
        "deep": [".github/workflows/**", "src/teamwork/hooks.py", "scripts/privacy_scan.py"],
    },
    "budget": {
        "max_tokens_per_task": 250000,
        "max_usd_per_milestone": 25.0,
        "hard_stop": True,
    },
    "security": {
        "require_signed_ledger": False,
        "sandbox_mode": "local",
    },
}

VALID_SANDBOX_MODES = frozenset({"local", "container", "agent-container", "readonly", "bwrap"})

POLICY_FILE = "policy.toml"

_POLICY_NAMES = (POLICY_FILE, "Policy.toml")


def org_policy_path(explicit: str | Path | None = None) -> Path | None:
    """The org baseline named by the caller or ``TEAMWORK_POLICY_ORG``."""
    raw = str(explicit or os.environ.get("TEAMWORK_POLICY_ORG", "")).strip()
    return Path(raw) if raw else None


def _project_policy_file(root: Path) -> Path | None:
    """The real directory entry for a policy name, keeping the spelling it has.

    ``policy.toml`` is the documented name and ``Policy.toml`` the compatibility
    spelling. On a case-insensitive filesystem both spellings open one file, so a
    constructed path would report a name that does not exist as an entry; listing
    the directory returns the entry the reader can see and quote.
    """
    try:
        entries = [entry for entry in root.iterdir() if entry.is_file()]
    except OSError:
        return None
    for name in _POLICY_NAMES:
        for entry in entries:
            if entry.name == name:
                return entry
    for name in _POLICY_NAMES:
        folded = name.lower()
        for entry in entries:
            if entry.name.lower() == folded:
                return entry
    return None


def repo_policy_path(project: str | Path, explicit: str | Path | None = None) -> Path | None:
    """The repository policy: explicit path, env override, then ``policy.toml``.

    The documented name is lowercase. ``Policy.toml`` is accepted as a
    compatibility spelling for a case-sensitive host where an older checkout
    still has the capitalised name; the first existing entry wins and is returned
    with the spelling the directory holds.
    """
    raw = str(explicit or "").strip()
    if not raw:
        raw = (
            os.environ.get("TEAMWORK_POLICY_REPO", "").strip()
            or os.environ.get("TEAMWORK_POLICY", "").strip()
        )
    if raw:
        return Path(raw)
    return _project_policy_file(Path(project))


def load_for(
    project: str | Path,
    *,
    org: str | Path | None = None,
    repo: str | Path | None = None,
) -> Policy:
    """Load the effective policy for ``project`` with repository discovery.

    A policy file that exists but cannot be parsed raises ``ValueError`` naming
    the file; a caller that gates on policy must fail closed rather than fall
    back to the permissive defaults.
    """
    return load_policy(org_policy_path(org), repo_policy_path(project, repo))


@dataclass(frozen=True)
class BudgetVerdict:
    """Result of evaluating actual token and USD usage against the policy budget."""

    allowed: bool
    hard_stop: bool
    reasons: tuple[str, ...] = field(default_factory=tuple)


@dataclass(frozen=True)
class Policy:
    """Resolved immutable enterprise policy."""

    policy_version: int
    protected_paths: tuple[str, ...]
    fast_paths: tuple[str, ...]
    deep_paths: tuple[str, ...]
    max_tokens_per_task: int
    max_usd_per_milestone: float
    hard_stop: bool
    require_signed_ledger: bool
    sandbox_mode: str


def _deep_merge(base: Mapping[str, Any], override: Mapping[str, Any]) -> dict[str, Any]:
    merged: dict[str, Any] = dict(base)
    for key, value in override.items():
        if isinstance(value, Mapping) and isinstance(merged.get(key), Mapping):
            merged[key] = _deep_merge(merged[key], value)
        else:
            merged[key] = value
    return merged


def _read_toml(path: Path | None) -> dict[str, Any]:
    if path is None or not path.is_file():
        return {}
    return dict(tomllib.loads(path.read_text(encoding="utf-8")))


def load_policy(
    org_policy: Path | None = None,
    repo_policy: Path | None = None,
) -> Policy:
    """Load default policy overlaid with optional org baseline and repo override TOML files."""
    raw = _deep_merge(DEFAULT_POLICY, _read_toml(org_policy))
    raw = _deep_merge(raw, _read_toml(repo_policy))

    profiles = raw.get("review_profiles") or {}
    budget = raw.get("budget") or {}
    security = raw.get("security") or {}
    sandbox = str(security.get("sandbox_mode") or "local").strip().lower()
    if sandbox not in VALID_SANDBOX_MODES:
        raise ValueError(f"unsupported sandbox_mode: {sandbox!r}")

    return Policy(
        policy_version=int(raw.get("policy_version", 1)),
        protected_paths=tuple(str(p) for p in (raw.get("protected_paths") or ())),
        fast_paths=tuple(str(p) for p in (profiles.get("fast") or ())),
        deep_paths=tuple(str(p) for p in (profiles.get("deep") or ())),
        max_tokens_per_task=int(budget.get("max_tokens_per_task", 250000)),
        max_usd_per_milestone=float(budget.get("max_usd_per_milestone", 25.0)),
        hard_stop=bool(budget.get("hard_stop", True)),
        require_signed_ledger=bool(security.get("require_signed_ledger", False)),
        sandbox_mode=sandbox,
    )


def _matches_any(path: str, patterns: tuple[str, ...]) -> bool:
    norm = path.strip()
    while norm.startswith("./"):
        norm = norm[2:]
    for pattern in patterns:
        if fnmatch.fnmatch(norm, pattern):
            return True
        if pattern.endswith("/**") and norm.startswith(pattern[:-3] + "/"):
            return True
    return False


def is_protected_path(policy: Policy, path: str) -> bool:
    """True when ``path`` requires explicit authorization under ``policy``."""
    return _matches_any(path, policy.protected_paths)


def review_profile_for_paths(policy: Policy, paths: tuple[str, ...] | list[str]) -> str:
    """Classify a changed file list as fast, standard, or deep under ``policy``."""
    cleaned = [p.strip() for p in paths if p and p.strip()]
    if not cleaned:
        return "standard"
    if any(_matches_any(p, policy.deep_paths) for p in cleaned):
        return "deep"
    if all(_matches_any(p, policy.fast_paths) for p in cleaned):
        return "fast"
    return "standard"


def evaluate_budget(policy: Policy, tokens: int, usd: float) -> BudgetVerdict:
    """Evaluate token and USD spend against FinOps policy caps."""
    reasons: list[str] = []
    if tokens > policy.max_tokens_per_task:
        reasons.append(f"tokens {tokens} > cap {policy.max_tokens_per_task}")
    if usd > policy.max_usd_per_milestone:
        reasons.append(f"usd {usd:.2f} > cap {policy.max_usd_per_milestone:.2f}")
    if not reasons:
        return BudgetVerdict(allowed=True, hard_stop=False, reasons=())
    return BudgetVerdict(
        allowed=not policy.hard_stop,
        hard_stop=policy.hard_stop,
        reasons=tuple(reasons),
    )
