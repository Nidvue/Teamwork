"""Declarative Policy-as-Code engine: org baseline + repo override TOML, path gates, and FinOps budgets."""

from __future__ import annotations

import fnmatch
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

VALID_SANDBOX_MODES = frozenset({"local", "container", "readonly"})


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
