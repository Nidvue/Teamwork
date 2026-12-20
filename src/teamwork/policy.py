"""Declarative Policy-as-Code engine: org baseline + repo override TOML, path gates, and FinOps budgets."""

from __future__ import annotations

import fnmatch
import math
import os
import posixpath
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
        "policy.toml",
        "Policy.toml",
        "src/teamwork/policy.py",
        "src/teamwork/ledgersign.py",
        "src/teamwork/capabilities.py",
        "src/teamwork/sandbox.py",
        "src/teamwork/hooks.py",
        "scripts/privacy_scan.py",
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


def has_active_policy(
    project: str | Path,
    *,
    org: str | Path | None = None,
    repo: str | Path | None = None,
) -> bool:
    """True when either an organization policy or a repository policy is active."""
    return repo_policy_path(project, repo) is not None or org_policy_path(org) is not None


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
    if path is None:
        return {}
    if not path.is_file():
        raise FileNotFoundError(f"policy file not found: {path}")
    return dict(tomllib.loads(path.read_text(encoding="utf-8")))


SANDBOX_ISOLATION_RANK: dict[str, int] = {
    "local": 0,
    "readonly": 1,
    "bwrap": 2,
    "container": 3,
    "agent-container": 4,
}


def _unique_strs(items: Any) -> tuple[str, ...]:
    seen: list[str] = []
    for item in items or ():
        text = str(item)
        if text not in seen:
            seen.append(text)
    return tuple(seen)


def _require_mapping(data: Mapping[str, Any], key: str, label: str) -> Mapping[str, Any]:
    if key not in data:
        return {}
    value = data[key]
    if not isinstance(value, Mapping):
        raise ValueError(f"{label} must be a TOML table")
    return value


def _require_str_list(value: Any, label: str) -> list[str]:
    if not isinstance(value, list) or not all(isinstance(item, str) for item in value):
        raise ValueError(f"{label} must be a list of strings")
    return list(value)


def _require_bool(value: Any, label: str) -> bool:
    if not isinstance(value, bool):
        raise ValueError(f"{label} must be a boolean")
    return value


def _require_int(value: Any, label: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise ValueError(f"{label} must be an integer")
    return value


def _require_finite_float(value: Any, label: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f"{label} must be a finite number")
    result = float(value)
    if not math.isfinite(result):
        raise ValueError(f"{label} must be finite")
    return result


def _validate_policy_doc(data: Mapping[str, Any], source: str) -> None:
    if "policy_version" in data:
        _require_int(data["policy_version"], f"{source}.policy_version")
    if "protected_paths" in data:
        _require_str_list(data["protected_paths"], f"{source}.protected_paths")
    profiles = _require_mapping(data, "review_profiles", f"{source}.review_profiles")
    if "fast" in profiles:
        _require_str_list(profiles["fast"], f"{source}.review_profiles.fast")
    if "deep" in profiles:
        _require_str_list(profiles["deep"], f"{source}.review_profiles.deep")
    budget = _require_mapping(data, "budget", f"{source}.budget")
    if "max_tokens_per_task" in budget:
        _require_int(budget["max_tokens_per_task"], f"{source}.budget.max_tokens_per_task")
    if "max_usd_per_milestone" in budget:
        _require_finite_float(
            budget["max_usd_per_milestone"], f"{source}.budget.max_usd_per_milestone"
        )
    if "hard_stop" in budget:
        _require_bool(budget["hard_stop"], f"{source}.budget.hard_stop")
    if "enforce_org_ceilings" in budget:
        _require_bool(budget["enforce_org_ceilings"], f"{source}.budget.enforce_org_ceilings")
    security = _require_mapping(data, "security", f"{source}.security")
    if "require_signed_ledger" in security:
        _require_bool(security["require_signed_ledger"], f"{source}.security.require_signed_ledger")
    if "lock_baseline" in security:
        _require_bool(security["lock_baseline"], f"{source}.security.lock_baseline")
    if "sandbox_mode" in security and not isinstance(security["sandbox_mode"], str):
        raise ValueError(f"{source}.security.sandbox_mode must be a string")


def load_policy(
    org_policy: Path | None = None,
    repo_policy: Path | None = None,
) -> Policy:
    """Load default policy overlaid with optional org baseline and repo override TOML files."""
    org_data = _read_toml(org_policy)
    repo_data = _read_toml(repo_policy)
    _validate_policy_doc(org_data, "org")
    _validate_policy_doc(repo_data, "repo")
    org_merged = _deep_merge(DEFAULT_POLICY, org_data)
    raw = _deep_merge(org_merged, repo_data)

    org_profiles = org_merged["review_profiles"]
    repo_profiles = _require_mapping(repo_data, "review_profiles", "repo.review_profiles")
    profiles = raw["review_profiles"]
    org_budget = org_merged["budget"]
    repo_budget = _require_mapping(repo_data, "budget", "repo.budget")
    budget = raw["budget"]
    org_security = org_merged["security"]
    repo_security = _require_mapping(repo_data, "security", "repo.security")
    security = raw["security"]

    org_sandbox = str(org_security.get("sandbox_mode") or "local").strip().lower()
    if org_sandbox not in VALID_SANDBOX_MODES:
        raise ValueError(f"unsupported sandbox_mode: {org_sandbox!r}")
    sandbox = str(security.get("sandbox_mode") or "local").strip().lower()
    if sandbox not in VALID_SANDBOX_MODES:
        raise ValueError(f"unsupported sandbox_mode: {sandbox!r}")

    org_only_sec = _require_mapping(org_data, "security", "org.security")
    org_only_budget = _require_mapping(org_data, "budget", "org.budget")
    lock_baseline = bool(org_only_sec.get("lock_baseline", False))
    enforce_ceilings = lock_baseline or bool(org_only_budget.get("enforce_org_ceilings", False))

    if org_data:
        protected_paths = _unique_strs(
            [
                *list(org_merged.get("protected_paths") or ()),
                *list(repo_data.get("protected_paths") or ()),
            ]
        )
        deep_paths = _unique_strs(
            [*list(org_profiles.get("deep") or ()), *list(repo_profiles.get("deep") or ())]
        )
        fast_paths = tuple(
            str(p)
            for p in ((org_profiles.get("fast") if lock_baseline else profiles.get("fast")) or ())
        )
        hard_stop = bool(org_budget.get("hard_stop", True)) or bool(
            repo_budget.get("hard_stop", False)
        )
        require_signed_ledger = bool(org_security.get("require_signed_ledger", False)) or bool(
            repo_security.get("require_signed_ledger", False)
        )
        if SANDBOX_ISOLATION_RANK[sandbox] < SANDBOX_ISOLATION_RANK[org_sandbox]:
            sandbox = org_sandbox
    else:
        protected_paths = tuple(str(p) for p in (raw.get("protected_paths") or ()))
        deep_paths = tuple(str(p) for p in (profiles.get("deep") or ()))
        fast_paths = tuple(str(p) for p in (profiles.get("fast") or ()))
        hard_stop = bool(budget.get("hard_stop", True))
        require_signed_ledger = bool(security.get("require_signed_ledger", False))

    org_tokens = _require_int(
        org_budget.get("max_tokens_per_task", 250000), "org.budget.max_tokens_per_task"
    )
    org_usd = _require_finite_float(
        org_budget.get("max_usd_per_milestone", 25.0), "org.budget.max_usd_per_milestone"
    )
    if org_tokens < 0:
        raise ValueError("org.budget.max_tokens_per_task must be non-negative")
    if org_usd < 0:
        raise ValueError("org.budget.max_usd_per_milestone must be non-negative")

    max_tokens = _require_int(budget.get("max_tokens_per_task", 250000), "max_tokens_per_task")
    max_usd = _require_finite_float(
        budget.get("max_usd_per_milestone", 25.0), "max_usd_per_milestone"
    )
    if org_data and enforce_ceilings:
        if "max_tokens_per_task" in repo_budget:
            repo_tokens = _require_int(
                repo_budget["max_tokens_per_task"], "repo.budget.max_tokens_per_task"
            )
            if org_tokens > 0 and repo_tokens > 0:
                max_tokens = min(org_tokens, repo_tokens)
            elif org_tokens > 0:
                max_tokens = org_tokens
        if "max_usd_per_milestone" in repo_budget:
            repo_usd = _require_finite_float(
                repo_budget["max_usd_per_milestone"], "repo.budget.max_usd_per_milestone"
            )
            if org_usd > 0 and repo_usd > 0:
                max_usd = min(org_usd, repo_usd)
            elif org_usd > 0:
                max_usd = org_usd
    if max_tokens < 0:
        raise ValueError("max_tokens_per_task must be non-negative")
    if max_usd < 0:
        raise ValueError("max_usd_per_milestone must be non-negative")

    return Policy(
        policy_version=_require_int(raw.get("policy_version", 1), "policy_version"),
        protected_paths=protected_paths,
        fast_paths=fast_paths,
        deep_paths=deep_paths,
        max_tokens_per_task=max_tokens,
        max_usd_per_milestone=max_usd,
        hard_stop=hard_stop,
        require_signed_ledger=require_signed_ledger,
        sandbox_mode=sandbox,
    )


def _normalize_match_path(path: str) -> tuple[str, bool]:
    cleaned = path.strip().replace("\\", "/")
    while cleaned.startswith("./"):
        cleaned = cleaned[2:]
    if not cleaned:
        return "", False
    if cleaned.startswith("/"):
        return posixpath.normpath(cleaned), True
    norm = posixpath.normpath(cleaned)
    escaped = norm == ".." or norm.startswith("../")
    return norm, escaped


def _match_segments(path_parts: tuple[str, ...], pat_parts: tuple[str, ...]) -> bool:
    p_len = len(path_parts)
    g_len = len(pat_parts)
    dp = [[False] * (g_len + 1) for _ in range(p_len + 1)]
    dp[p_len][g_len] = True
    for g in range(g_len - 1, -1, -1):
        if pat_parts[g] == "**":
            dp[p_len][g] = dp[p_len][g + 1]
    for p in range(p_len - 1, -1, -1):
        for g in range(g_len - 1, -1, -1):
            if pat_parts[g] == "**":
                dp[p][g] = dp[p][g + 1] or dp[p + 1][g]
            elif fnmatch.fnmatch(path_parts[p], pat_parts[g]):
                dp[p][g] = dp[p + 1][g + 1]
    return dp[0][0]


def _matches_any(path: str, patterns: tuple[str, ...]) -> bool:
    norm, escaped = _normalize_match_path(path)
    if not norm or escaped:
        return False
    path_parts = tuple(seg for seg in norm.split("/") if seg)
    for pattern in patterns:
        cleaned_pat = pattern.strip().replace("\\", "/")
        while cleaned_pat.startswith("./"):
            cleaned_pat = cleaned_pat[2:]
        pat_parts = tuple(seg for seg in cleaned_pat.strip("/").split("/") if seg)
        if not pat_parts:
            continue
        if _match_segments(path_parts, pat_parts):
            return True
    return False


def is_protected_path(policy: Policy, path: str) -> bool:
    """True when ``path`` requires explicit authorization under ``policy``."""
    norm, escaped = _normalize_match_path(path)
    if escaped:
        return True
    if (
        norm
        and norm.rsplit("/", 1)[-1].lower() == "policy.toml"
        and any(p.strip() in ("policy.toml", "Policy.toml") for p in policy.protected_paths)
    ):
        return True
    return _matches_any(path, policy.protected_paths)


def review_profile_for_paths(policy: Policy, paths: tuple[str, ...] | list[str]) -> str:
    """Classify a changed file list as fast, standard, or deep under ``policy``."""
    cleaned = [p.strip() for p in paths if p and p.strip()]
    if not cleaned:
        return "standard"
    if any(_normalize_match_path(p)[1] or _matches_any(p, policy.deep_paths) for p in cleaned):
        return "deep"
    if all(_matches_any(p, policy.fast_paths) for p in cleaned):
        return "fast"
    return "standard"


def evaluate_budget(policy: Policy, tokens: int, usd: float) -> BudgetVerdict:
    """Evaluate token and USD spend against FinOps policy caps."""
    if isinstance(tokens, bool) or not isinstance(tokens, int) or tokens < 0:
        raise ValueError("tokens must be a non-negative integer")
    spend = _require_finite_float(usd, "usd")
    if spend < 0:
        raise ValueError("usd must be non-negative")
    if isinstance(policy.max_tokens_per_task, bool) or not isinstance(
        policy.max_tokens_per_task, (int, float)
    ):
        raise ValueError("max_tokens_per_task must be a non-negative number")
    if math.isnan(policy.max_tokens_per_task) or policy.max_tokens_per_task < 0:
        raise ValueError("max_tokens_per_task must be non-negative")
    if isinstance(policy.max_usd_per_milestone, bool) or not isinstance(
        policy.max_usd_per_milestone, (int, float)
    ):
        raise ValueError("max_usd_per_milestone must be a non-negative number")
    cap_usd = float(policy.max_usd_per_milestone)
    if math.isnan(cap_usd) or cap_usd < 0:
        raise ValueError("max_usd_per_milestone must be non-negative")
    reasons: list[str] = []
    if policy.max_tokens_per_task > 0 and tokens > policy.max_tokens_per_task:
        reasons.append(f"tokens {tokens} > cap {policy.max_tokens_per_task}")
    if cap_usd > 0 and spend > cap_usd:
        reasons.append(f"usd {spend:.2f} > cap {cap_usd:.2f}")
    if not reasons:
        return BudgetVerdict(allowed=True, hard_stop=False, reasons=())
    return BudgetVerdict(
        allowed=not policy.hard_stop,
        hard_stop=policy.hard_stop,
        reasons=tuple(reasons),
    )
