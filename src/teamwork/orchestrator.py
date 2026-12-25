"""Two-phase orchestrator state machine, plan handoff validation, and telemetry helpers.

This module stays leaf-safe (no module-scope imports of ``engine``, ``lanes``, or
``commands.*``) so CLI parsers, lane supervision, and cost checks can share one
source of truth without import cycles.
"""

from __future__ import annotations

import datetime
import json
import math
import os
import re
import shutil
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from . import host_adapters
from .capacity import settings_lock_path
from .config import (
    DEFAULT_BASE,
    DIR_LOCKS,
    DIR_RUNTIME,
    F_SETTINGS,
)
from .gitutil import is_git_repo, run_git
from .io import atomic_write, lock
from .layout import agent_dir, list_roles, task_file, work_repo
from .names import resolve_role, safe_component
from .records import find_task, parse_tasks, today_iso, write_tasks

ORCHESTRATOR_MODES = ("off", "roles", "two-phase")
PHASES = ("plan", "execute", "replan", "escalated", "done")
DEFAULT_PLAN_MINUTES = 8
DEFAULT_PLAN_TOOL_BUDGET = 10
DEFAULT_MAX_REPLANS = 2
DEFAULT_MAX_EXPENSIVE_RUNS = 0
DEFAULT_MAX_PLANNER_SHARE = 0.0
PLAN_TRIGGER_FAILS = 2
REPLAN_MARKER = "replan"
MAX_PLAN_PACKET_BYTES = 6000
TASK_BODY_CLIP_BYTES = 1200
MAX_REJECTED_ITEMS = 8
MAX_REJECTED_CHARS = 240
MAX_ATTEMPT_METRICS = 12

COST_TIERS = ("economy", "balanced", "expensive")
TIER_RATES_PER_1M: dict[str, tuple[float, float]] = {
    "economy": (0.25, 1.0),
    "balanced": (3.0, 15.0),
    "expensive": (15.0, 75.0),
}
EXPENSIVE_MODEL_TOKENS = (
    "claude-opus",
    "o3-pro",
    "o1-pro",
    "gpt-5-pro",
    "gpt-4.5",
    "grok-4-heavy",
    "opus",
    "neon",
    "ultra",
)
BALANCED_EXPLICIT_TOKENS = (
    "deepseek-reasoner",
    "gemini-2.5-pro",
    "grok-4",
    "qwen3-coder-plus",
    "o3-mini",
    "o4-mini",
)
ECONOMY_MODEL_TOKENS = (
    "deepseek-v4.1-flash",
    "deepseek-chat",
    "deepseek-v3",
    "grok-code-fast",
    "grok-3-mini",
    "coder-flash",
    "haiku",
    "flash",
    "mini",
    "hydrogen",
    "qwen",
    "local",
    "ollama",
)
BALANCED_MODEL_TOKENS = (
    "sonnet",
    "carbon",
    "gpt-4.1",
    "gpt-5",
)
MODEL_CATALOG: dict[str, dict[str, str]] = {
    "antigravity": {"balanced": "google/gemini-carbon", "economy": "google/gemini-hydrogen"},
    "agy": {"balanced": "google/gemini-carbon", "economy": "google/gemini-hydrogen"},
    "claude": {"balanced": "anthropic/claude-sonnet-4-6", "economy": "anthropic/claude-haiku-4-5"},
    "codex": {"balanced": "openai/gpt-4.1", "economy": "openai/gpt-4.1-mini"},
    "gemini": {"balanced": "google/gemini-2.5-pro", "economy": "google/gemini-2.5-flash"},
    "grok": {"balanced": "xai/grok-4", "economy": "xai/grok-code-fast-1"},
    "xai": {"balanced": "xai/grok-4", "economy": "xai/grok-code-fast-1"},
    "dsh": {"balanced": "deepseek/deepseek-reasoner", "economy": "deepseek/deepseek-chat"},
    "qwen": {"balanced": "qwen/qwen3-coder-plus", "economy": "qwen/qwen3-coder-flash"},
    "deepseek": {"balanced": "deepseek/deepseek-reasoner", "economy": "deepseek/deepseek-chat"},
    "anthropic": {
        "balanced": "anthropic/claude-sonnet-4-6",
        "economy": "anthropic/claude-haiku-4-5",
    },
    "openai": {"balanced": "openai/gpt-4.1", "economy": "openai/gpt-4.1-mini"},
    "google": {"balanced": "google/gemini-2.5-pro", "economy": "google/gemini-2.5-flash"},
    "ollama": {"balanced": "ollama/qwen2.5-coder", "economy": "ollama/qwen2.5-coder"},
}
_HOST_BINARIES: dict[str, str] = host_adapters.default_host_binaries()
_HOST_SCOPED_ENV_VARS: dict[str, tuple[str, ...]] = {
    **host_adapters.host_scoped_model_vars(),
    "agy": ("AGY_MODEL", "AGY_EXECUTOR_MODEL"),
    "grok-build": ("GROK_MODEL", "GROK_EXECUTOR_MODEL"),
    "deepseek-harness": ("DSH_MODEL", "DSH_EXECUTOR_MODEL"),
}
_ENV_KEY_TO_PROVIDER: tuple[tuple[str, str], ...] = (
    ("DEEPSEEK_API_KEY", "deepseek"),
    ("ANTHROPIC_API_KEY", "anthropic"),
    ("OPENAI_API_KEY", "openai"),
    ("GEMINI_API_KEY", "google"),
    ("GOOGLE_API_KEY", "google"),
    ("XAI_API_KEY", "xai"),
    ("GROK_API_KEY", "xai"),
    ("DASHSCOPE_API_KEY", "qwen"),
)

REQUIRED_PLAN_HEADINGS = (
    "## 1. Objective & Non-Goals",
    "## 2. Owned Files & Symbol Targets",
    "## 3. Atomic Execution Steps",
    "## 4. Verification Commands",
    "## 5. Re-plan if:",
)

PROSE_AREAS = frozenset({"docs", "doc", "prose", "documentation", "readme"})
PROSE_TAGS = frozenset({"prose", "docs", "doc", "documentation"})
DEEP_MARKERS = frozenset({"security", "release", "data", "migration", "schema", "auth"})
PROSE_EXTENSIONS = (".md", ".rst", ".txt", ".adoc")
CODE_EXTENSIONS = (".py", ".ts", ".tsx", ".js", ".jsx", ".go", ".rs", ".java", ".c", ".h", ".sh")

_FILE_PATH_RE = re.compile(
    r"(?:`([^`\n]+)`|(?:^|[\s\-*])([A-Za-z0-9_.\-]+(?:/[A-Za-z0-9_.\-]+)+\.[A-Za-z0-9]+|[A-Za-z0-9_.\-]+\.(?:py|md|toml|yml|yaml|json|ts|tsx|js|jsx|sh|txt|rst|go|rs)))"
)
_STEP_RE = re.compile(r"^\s*\d+[.)]\s+\S+")
_BULLET_RE = re.compile(r"^\s*[-*]\s+\S+")
_KNOWN_FILE_SUFFIXES = (
    ".py",
    ".md",
    ".toml",
    ".yml",
    ".yaml",
    ".json",
    ".ts",
    ".tsx",
    ".js",
    ".jsx",
    ".sh",
    ".txt",
    ".rst",
    ".go",
    ".rs",
    ".cfg",
    ".ini",
)
_JSON_INPUT_KEYS = ("input_tokens", "prompt_tokens", "promptTokens", "inputTokens")
_JSON_OUTPUT_KEYS = ("output_tokens", "completion_tokens", "completionTokens", "outputTokens")
_JSON_COST_KEYS = ("total_cost_usd", "cost_usd", "costUsd", "totalCostUsd")
_TEXT_TOKENS_RE = re.compile(
    r"\binput[_ ]tokens[=:\s]+(\d+)|\boutput[_ ]tokens[=:\s]+(\d+)|\btotal[_ ]tokens[=:\s]+(\d+)|\bcost[_ ]usd[=:\s]+\$?([0-9]+(?:\.[0-9]+)?)",
    re.IGNORECASE,
)


def _compile_token_pattern(tokens: tuple[str, ...]) -> re.Pattern[str]:
    ordered = sorted(tokens, key=len, reverse=True)
    return re.compile(
        r"(?<![a-z])(?:" + "|".join(re.escape(tok) for tok in ordered) + r")(?![a-z])"
    )


_EXPENSIVE_RE = _compile_token_pattern(EXPENSIVE_MODEL_TOKENS)
_BALANCED_EXPLICIT_RE = _compile_token_pattern(BALANCED_EXPLICIT_TOKENS)
_ECONOMY_RE = _compile_token_pattern(ECONOMY_MODEL_TOKENS)
_BALANCED_RE = _compile_token_pattern(BALANCED_MODEL_TOKENS)


def classify_model_cost(model_spec: str, provider: str = "") -> str:
    """Classify a model spec into ``economy``, ``balanced``, or ``expensive``."""
    low_model = (model_spec or "").strip().lower()
    low_prov = (provider or "").strip().lower()
    if _EXPENSIVE_RE.search(low_model):
        return "expensive"
    if _BALANCED_EXPLICIT_RE.search(low_model):
        return "balanced"
    if (
        _ECONOMY_RE.search(low_model)
        or low_prov in ("ollama", "local", "self-hosted")
        or low_model.startswith(("ollama/", "local/"))
    ):
        return "economy"
    if _BALANCED_RE.search(low_model):
        return "balanced"
    return "balanced"


def estimated_rate_per_1m(tier: str) -> tuple[float, float]:
    """Return fallback ``(input_usd_per_1m, output_usd_per_1m)`` rates for a cost tier."""
    return TIER_RATES_PER_1M.get((tier or "").strip().lower(), TIER_RATES_PER_1M["balanced"])


def _estimate_usd(in_tok: int, out_tok: int, cost_tier: str) -> float:
    in_rate, out_rate = estimated_rate_per_1m(cost_tier)
    return round((max(in_tok, 0) * in_rate + max(out_tok, 0) * out_rate) / 1_000_000.0, 6)


def _cost_tier_for(tier: str, model: str, provider: str = "") -> str:
    if (model or "").strip():
        return classify_model_cost(model, provider)
    norm_tier = (tier or "").strip().lower()
    if norm_tier in COST_TIERS:
        return norm_tier
    if norm_tier in ("planner", "strong"):
        return "balanced"
    if norm_tier in ("executor", "economy"):
        return "economy"
    return "balanced"


def split_model_spec(raw: str, default_provider: str = "", host: str = "") -> tuple[str, str]:
    """Derive ``(provider, model)`` consistently across CLI host adapters.

    For ``opencode``, the ``provider/model`` string stays intact as the model
    argument while ``provider`` is extracted for slot leasing and premium checks.
    Other hosts receive the split model name.
    """
    spec = (raw or "").strip()
    fallback = (default_provider or "").strip()
    if not spec:
        return fallback, ""
    normalized_host = (host or "").strip().lower()
    if "/" in spec:
        head, tail = spec.split("/", 1)
        head, tail = head.strip(), tail.strip()
        if head and tail:
            if normalized_host == "opencode":
                return head, f"{head}/{tail}"
            return head, tail
    return fallback, spec


def _parse_int(value: Any, default: int, minimum: int = 0) -> int:
    try:
        parsed = int(str(value).strip())
    except (TypeError, ValueError):
        return default
    return max(parsed, minimum)


def _parse_float(value: Any, default: float, minimum: float = 0.0, maximum: float = 1.0) -> float:
    try:
        parsed = float(str(value).strip())
    except (TypeError, ValueError):
        return default
    if not math.isfinite(parsed):
        return default
    return min(max(parsed, minimum), maximum)


def _parse_bool(value: Any, default: bool = False) -> bool:
    if isinstance(value, bool):
        return value
    if value is None:
        return default
    text = str(value).strip().lower()
    if text in ("1", "true", "yes", "on"):
        return True
    if text in ("0", "false", "no", "off"):
        return False
    return default


def _first_present(*values: Any) -> Any:
    for value in values:
        if value is None:
            continue
        if isinstance(value, str) and not value.strip():
            continue
        return value
    return None


def _clip_utf8(text: str, max_bytes: int) -> str:
    raw = (text or "").encode("utf-8")
    if len(raw) <= max_bytes:
        return text or ""
    return raw[:max_bytes].decode("utf-8", errors="ignore").rstrip()


def _read_settings(root: Path) -> dict[str, Any]:
    path = root / F_SETTINGS
    if not path.is_file():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def _write_settings(root: Path, data: dict[str, Any]) -> None:
    path = root / F_SETTINGS
    path.parent.mkdir(parents=True, exist_ok=True)
    atomic_write(path, json.dumps(data, indent=2, sort_keys=True) + "\n")


def _read_json_dict(path: Path) -> dict[str, Any]:
    if not path.is_file():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def _normalize_host(host: str) -> str:
    return host_adapters.normalize_host(host)


def _allow_candidate(spec: str, allow_expensive: bool) -> bool:
    if not spec:
        return False
    if allow_expensive:
        return True
    prov, mod = split_model_spec(spec)
    return classify_model_cost(mod or spec, prov) != "expensive"


def _local_provider_keys(root: Path, environ: Mapping[str, str]) -> tuple[list[str], list[str]]:
    found: list[str] = []
    sources: list[str] = []
    auth_files = [
        root / DIR_RUNTIME / "AgentAuth" / ".local" / "share" / "opencode" / "auth.json",
        Path.home() / ".local" / "share" / "opencode" / "auth.json",
    ]
    for auth_path in auth_files:
        data = _read_json_dict(auth_path)
        if not data:
            continue
        sources.append(f"auth:{auth_path.name}")
        for key in sorted(data):
            low = str(key).strip().lower()
            if low in MODEL_CATALOG and low not in found:
                found.append(low)
    for env_key, provider in _ENV_KEY_TO_PROVIDER:
        if (environ.get(env_key) or "").strip() and provider not in found:
            found.append(provider)
            sources.append(f"env:{env_key}")
    if (environ.get("OLLAMA_HOST") or "").strip() and "ollama" not in found:
        found.append("ollama")
        sources.append("env:OLLAMA_HOST")
    return found, sources


def _pick_pair_from_candidates(candidates: list[str], allow_expensive: bool) -> tuple[str, str]:
    allowed = [spec for spec in candidates if _allow_candidate(spec, allow_expensive)]
    if not allowed:
        return "", ""
    planner = ""
    executor = ""
    for spec in allowed:
        prov, mod = split_model_spec(spec)
        cost = classify_model_cost(mod or spec, prov)
        if cost == "balanced" and not planner:
            planner = spec
        elif cost == "economy" and not executor:
            executor = spec
        elif cost == "expensive" and allow_expensive and not planner:
            planner = spec
    if not planner:
        planner = allowed[0]
    if not executor:
        executor = allowed[-1] if len(allowed) > 1 else allowed[0]
    return planner, executor


def discover_available_models(
    root: Path,
    host: str = "",
    env: Mapping[str, str] | None = None,
    allow_expensive: bool = False,
) -> dict[str, Any]:
    """Discover planner and executor models strictly offline without inventing unknown hosts."""
    environ = os.environ if env is None else env
    offline = _parse_bool(environ.get("TEAMWORK_OFFLINE"), False)
    settings = _read_settings(root)
    norm_host = _normalize_host(host) or _normalize_host(environ.get("TEAMWORK_AGENT_HOST") or "")
    lane_cmd = (environ.get("TEAMWORK_LANE_CMD") or "").strip() or str(
        settings.get("LaneCommand") or ""
    ).strip()

    explicit_planner = (environ.get("TEAMWORK_MODEL_PLANNER") or "").strip() or (
        environ.get("TEAMWORK_MODEL_STRONG") or ""
    ).strip()
    explicit_executor = (environ.get("TEAMWORK_MODEL_EXECUTOR") or "").strip() or (
        environ.get("TEAMWORK_MODEL_ECONOMY") or ""
    ).strip()
    planner = explicit_planner if _allow_candidate(explicit_planner, allow_expensive) else ""
    executor = explicit_executor if _allow_candidate(explicit_executor, allow_expensive) else ""
    sources: list[str] = []
    candidates: list[str] = []
    if planner:
        sources.append("env:planner")
        candidates.append(planner)
    if executor:
        sources.append("env:executor")
        if executor not in candidates:
            candidates.append(executor)
    if planner and executor:
        return {
            "host": norm_host or "unknown",
            "planner": planner,
            "executor": executor,
            "planner_tier": classify_model_cost(split_model_spec(planner)[1] or planner),
            "executor_tier": classify_model_cost(split_model_spec(executor)[1] or executor),
            "source": "env",
            "sources": sources,
            "candidates": candidates,
            "offline": offline,
            "allow_expensive": allow_expensive,
        }

    if lane_cmd and "{model}" not in lane_cmd and not explicit_planner and not explicit_executor:
        return {
            "host": norm_host or "unknown",
            "planner": "",
            "executor": "",
            "planner_tier": "",
            "executor_tier": "",
            "source": "model-blind-launcher",
            "sources": [],
            "candidates": [],
            "offline": offline,
            "allow_expensive": allow_expensive,
        }

    if not norm_host or norm_host == "unknown":
        if not explicit_planner and not explicit_executor:
            return {
                "host": "unknown",
                "planner": "",
                "executor": "",
                "planner_tier": "",
                "executor_tier": "",
                "source": "unknown-host",
                "sources": [],
                "candidates": [],
                "offline": offline,
                "allow_expensive": allow_expensive,
            }

    host_candidates: list[str] = []
    for var in _HOST_SCOPED_ENV_VARS.get(norm_host, ()):
        val = (environ.get(var) or "").strip()
        if val and _allow_candidate(val, allow_expensive):
            host_candidates.append(val)
            sources.append(f"env:{var}")

    if norm_host in ("opencode", "pi", "aider"):
        oc_dir = Path.home() / ".config" / "opencode"
        for oc_name in ("opencode.json", "opencode.jsonc"):
            oc_cfg = host_adapters.read_jsonc_dict(oc_dir / oc_name)
            for key in ("model", "small_model"):
                val = str(oc_cfg.get(key) or "").strip()
                if val and _allow_candidate(val, allow_expensive) and val not in host_candidates:
                    host_candidates.append(val)
                    sources.append(f"config:{oc_name}:{key}")
        providers, key_sources = _local_provider_keys(root, environ)
        sources.extend(key_sources)
        for prov in providers:
            pairing = MODEL_CATALOG.get(prov)
            if pairing:
                for spec in (pairing["balanced"], pairing["economy"]):
                    if _allow_candidate(spec, allow_expensive) and spec not in host_candidates:
                        host_candidates.append(spec)
    elif norm_host in MODEL_CATALOG:
        if norm_host == "codex":
            codex_home = Path(environ.get("CODEX_HOME") or (Path.home() / ".codex")).expanduser()
            codex_cfg = host_adapters.read_toml_dict(codex_home / "config.toml")
            codex_model = str(codex_cfg.get("model") or "").strip()
            if codex_model and _allow_candidate(codex_model, allow_expensive):
                host_candidates.append(codex_model)
                sources.append("config:codex:config.toml:model")
        elif norm_host == "grok":
            grok_home = Path(environ.get("GROK_HOME") or (Path.home() / ".grok")).expanduser()
            grok_cfg = host_adapters.read_toml_dict(grok_home / "config.toml")
            grok_model = str(grok_cfg.get("model") or "").strip()
            if grok_model and _allow_candidate(grok_model, allow_expensive):
                host_candidates.append(grok_model)
                sources.append("config:grok:config.toml:model")
            providers, key_sources = _local_provider_keys(root, environ)
            sources.extend(key_sources)
            for prov in providers:
                if prov == "xai":
                    pairing = MODEL_CATALOG["xai"]
                    for spec in (pairing["balanced"], pairing["economy"]):
                        if _allow_candidate(spec, allow_expensive) and spec not in host_candidates:
                            host_candidates.append(spec)
        if host_adapters.resolve_host_binary(
            norm_host, which=shutil.which, binary_map=_HOST_BINARIES
        ):
            pairing = MODEL_CATALOG[norm_host]
            for spec in (pairing["balanced"], pairing["economy"]):
                if _allow_candidate(spec, allow_expensive) and spec not in host_candidates:
                    host_candidates.append(spec)
            sources.append(f"host:{norm_host}")
        if (environ.get("OLLAMA_HOST") or "").strip():
            ollama_spec = MODEL_CATALOG["ollama"]["economy"]
            if ollama_spec not in host_candidates:
                host_candidates.append(ollama_spec)
                sources.append("env:OLLAMA_HOST")

    for spec in host_candidates:
        if spec not in candidates:
            candidates.append(spec)
    picked_planner, picked_executor = _pick_pair_from_candidates(host_candidates, allow_expensive)
    if not planner:
        planner = picked_planner
    if not executor:
        executor = picked_executor
    primary_source = sources[0] if sources else "none"
    return {
        "host": norm_host or "unknown",
        "planner": planner,
        "executor": executor,
        "planner_tier": classify_model_cost(split_model_spec(planner)[1] or planner)
        if planner
        else "",
        "executor_tier": classify_model_cost(split_model_spec(executor)[1] or executor)
        if executor
        else "",
        "source": primary_source,
        "sources": sources,
        "candidates": candidates,
        "offline": offline,
        "allow_expensive": allow_expensive,
    }


def can_route_two_tier(
    root: Path,
    cfg: Mapping[str, Any],
    host: str,
    env: Mapping[str, str] | None = None,
) -> bool:
    """Return True only when two-phase routing can actually vary planner and executor models."""
    if not cfg.get("enabled") or str(cfg.get("mode") or "") != "two-phase":
        return False
    environ = os.environ if env is None else env
    settings = _read_settings(root)
    env_mode = (environ.get("TEAMWORK_ORCHESTRATOR") or "").strip().lower()
    explicit_env = (
        env_mode == "two-phase"
        or bool((environ.get("TEAMWORK_MODEL_PLANNER") or "").strip())
        or bool((environ.get("TEAMWORK_MODEL_EXECUTOR") or "").strip())
    )
    stored_raw = settings.get("Orchestrator")
    stored = stored_raw if isinstance(stored_raw, dict) else {}
    top_mode = str(settings.get("OrchestratorMode") or "").strip().lower()
    explicit_settings = (
        bool(stored.get("enabled"))
        and str(stored.get("mode") or "two-phase").strip().lower() == "two-phase"
    ) or top_mode == "two-phase"
    if explicit_env or explicit_settings:
        return True

    lane_cmd = (environ.get("TEAMWORK_LANE_CMD") or "").strip() or str(
        settings.get("LaneCommand") or ""
    ).strip()
    if lane_cmd:
        return "{model}" in lane_cmd

    sandbox_val = (environ.get("TEAMWORK_SANDBOX_MODE") or "").strip().lower() or str(
        settings.get("SandboxMode") or ""
    ).strip().lower()
    if sandbox_val == "agent-container":
        return True

    norm_host = _normalize_host(host)
    if norm_host not in _HOST_BINARIES or not host_adapters.supports_cli_model(norm_host):
        return False
    if not host_adapters.resolve_host_binary(
        norm_host, which=shutil.which, binary_map=_HOST_BINARIES
    ):
        return False
    discovered = discover_available_models(
        root,
        host=norm_host,
        env=environ,
        allow_expensive=bool(cfg.get("allow_expensive", False)),
    )
    d_planner = str(discovered.get("planner") or "").strip()
    d_executor = str(discovered.get("executor") or "").strip()
    return bool(d_planner and d_executor and d_planner != d_executor)


def load_orchestrator_config(root: Path, env: Mapping[str, str] | None = None) -> dict[str, Any]:
    """Return effective orchestrator config, defaulting to two-phase unless explicitly disabled."""
    environ = os.environ if env is None else env
    settings = _read_settings(root)
    stored_raw = settings.get("Orchestrator")
    stored = stored_raw if isinstance(stored_raw, dict) else {}
    top_mode = str(settings.get("OrchestratorMode") or "").strip().lower()
    env_mode = (environ.get("TEAMWORK_ORCHESTRATOR") or "").strip().lower()

    if env_mode in ("roles", "two-phase"):
        mode = env_mode
        enabled = True
        source = "env"
    elif env_mode == "off":
        mode = "off"
        enabled = False
        source = "env"
    elif stored:
        stored_mode_raw = str(stored.get("mode") or "").strip().lower()
        has_enabled = "enabled" in stored
        if stored_mode_raw == "off" or (has_enabled and not bool(stored.get("enabled"))):
            mode = "off"
            enabled = False
            source = "settings"
        elif stored_mode_raw in ("roles", "two-phase"):
            mode = stored_mode_raw
            enabled = bool(stored.get("enabled", True))
            source = "settings"
        elif has_enabled and bool(stored.get("enabled")):
            mode = "two-phase"
            enabled = True
            source = "settings"
        elif top_mode in ("roles", "two-phase"):
            mode = top_mode
            enabled = True
            source = "settings"
        elif top_mode == "off":
            mode = "off"
            enabled = False
            source = "settings"
        else:
            mode = "two-phase"
            enabled = True
            source = "default"
    elif top_mode in ("roles", "two-phase"):
        mode = top_mode
        enabled = True
        source = "settings"
    elif top_mode == "off":
        mode = "off"
        enabled = False
        source = "settings"
    else:
        mode = "two-phase"
        enabled = True
        source = "default"

    planner = (
        (environ.get("TEAMWORK_MODEL_PLANNER") or "").strip()
        or (environ.get("TEAMWORK_MODEL_STRONG") or "").strip()
        or str(stored.get("planner") or "").strip()
    )
    executor = (
        (environ.get("TEAMWORK_MODEL_EXECUTOR") or "").strip()
        or (environ.get("TEAMWORK_MODEL_ECONOMY") or "").strip()
        or str(stored.get("executor") or "").strip()
    )
    reviewer_alt = (environ.get("TEAMWORK_MODEL_ALT") or "").strip() or str(
        stored.get("reviewer_alt") or ""
    ).strip()
    plan_minutes = _parse_int(
        _first_present(
            environ.get("TEAMWORK_PLAN_MINUTES"),
            stored.get("plan_minutes"),
            settings.get("PlanMinutes"),
        ),
        DEFAULT_PLAN_MINUTES,
        minimum=1,
    )
    plan_tool_budget = _parse_int(
        _first_present(
            environ.get("TEAMWORK_PLAN_TOOL_BUDGET"),
            stored.get("plan_tool_budget"),
            settings.get("PlanToolBudget"),
        ),
        DEFAULT_PLAN_TOOL_BUDGET,
        minimum=1,
    )
    max_replans = _parse_int(
        _first_present(
            environ.get("TEAMWORK_MAX_REPLANS"),
            stored.get("max_replans"),
            settings.get("MaxReplans"),
        ),
        DEFAULT_MAX_REPLANS,
        minimum=0,
    )
    allow_expensive_raw = _first_present(
        environ.get("TEAMWORK_ALLOW_EXPENSIVE"),
        stored.get("allow_expensive"),
        settings.get("AllowExpensive"),
    )
    allow_expensive = _parse_bool(allow_expensive_raw, False)
    max_expensive_runs = _parse_int(
        _first_present(
            environ.get("TEAMWORK_MAX_EXPENSIVE_RUNS"),
            stored.get("max_expensive_runs"),
            settings.get("MaxExpensiveRuns"),
        ),
        DEFAULT_MAX_EXPENSIVE_RUNS,
        minimum=0,
    )
    max_planner_share = _parse_float(
        _first_present(
            environ.get("TEAMWORK_MAX_PLANNER_SHARE"),
            stored.get("max_planner_share"),
            settings.get("MaxPlannerTokenShare"),
        ),
        DEFAULT_MAX_PLANNER_SHARE,
        minimum=0.0,
        maximum=1.0,
    )

    return {
        "enabled": enabled,
        "mode": mode,
        "planner": planner,
        "executor": executor,
        "reviewer_alt": reviewer_alt,
        "plan_minutes": plan_minutes,
        "plan_tool_budget": plan_tool_budget,
        "max_replans": max_replans,
        "allow_expensive": allow_expensive,
        "max_expensive_runs": max_expensive_runs,
        "max_planner_share": max_planner_share,
        "allow_reason": str(stored.get("allow_reason") or "").strip(),
        "disabled_reason": str(stored.get("disabled_reason") or "").strip(),
        "host": str(stored.get("host") or "").strip(),
        "source": source,
    }


def save_orchestrator_config(root: Path, cfg: dict[str, Any]) -> dict[str, Any]:
    """Persist ``Settings.json["Orchestrator"]`` under the shared settings lock."""
    mode = str(cfg.get("mode") or "off").strip().lower()
    if mode not in ORCHESTRATOR_MODES:
        raise ValueError(f"unsupported orchestrator mode: {mode!r}")
    enabled = bool(cfg.get("enabled", False)) and mode in ("roles", "two-phase")
    payload = {
        "enabled": enabled,
        "mode": mode if enabled else "off",
        "planner": str(cfg.get("planner") or "").strip(),
        "executor": str(cfg.get("executor") or "").strip(),
        "reviewer_alt": str(cfg.get("reviewer_alt") or "").strip(),
        "plan_minutes": _parse_int(cfg.get("plan_minutes"), DEFAULT_PLAN_MINUTES, minimum=1),
        "plan_tool_budget": _parse_int(
            cfg.get("plan_tool_budget"), DEFAULT_PLAN_TOOL_BUDGET, minimum=1
        ),
        "max_replans": _parse_int(cfg.get("max_replans"), DEFAULT_MAX_REPLANS, minimum=0),
        "allow_expensive": _parse_bool(cfg.get("allow_expensive"), False),
        "max_expensive_runs": _parse_int(
            cfg.get("max_expensive_runs"), DEFAULT_MAX_EXPENSIVE_RUNS, minimum=0
        ),
        "max_planner_share": _parse_float(
            cfg.get("max_planner_share"), DEFAULT_MAX_PLANNER_SHARE, minimum=0.0, maximum=1.0
        ),
        "allow_reason": str(cfg.get("allow_reason") or "").strip(),
        "disabled_reason": str(cfg.get("disabled_reason") or "").strip(),
        "host": str(cfg.get("host") or "").strip(),
    }
    with lock(settings_lock_path(root)):
        settings = _read_settings(root)
        settings["Orchestrator"] = payload
        _write_settings(root, settings)
    return payload


def orchestrator_enabled(root: Path, env: Mapping[str, str] | None = None) -> bool:
    """True unless explicitly turned off via ``Settings.json`` or ``TEAMWORK_ORCHESTRATOR=off``."""
    cfg = load_orchestrator_config(root, env)
    return bool(cfg["enabled"] and cfg["mode"] in ("roles", "two-phase"))


def is_two_phase(root: Path, env: Mapping[str, str] | None = None) -> bool:
    """True when the orchestrator is active in ``two-phase`` mode."""
    cfg = load_orchestrator_config(root, env)
    return bool(cfg["enabled"] and cfg["mode"] == "two-phase")


def resolve_tier_model(
    root: Path,
    tier: str,
    *,
    host: str = "",
    env: Mapping[str, str] | None = None,
) -> tuple[str, str]:
    """Return ``(provider, model)`` for ``planner``, ``executor``, or ``reviewer_alt``."""
    cfg = load_orchestrator_config(root, env)
    active_host = host or str(cfg.get("host") or "")
    norm = (tier or "").strip().lower()
    if norm in ("planner", "strong"):
        spec = cfg["planner"]
        if not spec:
            spec = str(
                discover_available_models(
                    root,
                    host=active_host,
                    env=env,
                    allow_expensive=bool(cfg.get("allow_expensive", False)),
                ).get("planner")
                or ""
            )
    elif norm in ("reviewer_alt", "strong-alt", "alt"):
        spec = cfg["reviewer_alt"]
    else:
        spec = cfg["executor"]
        if not spec:
            spec = str(
                discover_available_models(
                    root,
                    host=active_host,
                    env=env,
                    allow_expensive=bool(cfg.get("allow_expensive", False)),
                ).get("executor")
                or ""
            )
    return split_model_spec(spec, host=active_host)


def orchestrator_dir(root: Path) -> Path:
    return root / DIR_RUNTIME / "Orchestrator"


def state_path(root: Path, role: str, task_id: str) -> Path:
    return orchestrator_dir(root) / (
        f"{safe_component(resolve_role(role))}-{safe_component(task_id.strip().upper())}.json"
    )


def plans_dir(root: Path, instance: str) -> Path:
    return agent_dir(root, instance) / "Plans"


def plan_file_path(root: Path, instance: str, task_id: str, version: int) -> Path:
    return plans_dir(root, instance) / (
        f"{safe_component(task_id.strip().upper())}-plan-v{int(version)}.md"
    )


def _stamp() -> str:
    return datetime.datetime.now().isoformat(timespec="seconds")


def load_state(root: Path, role: str, task_id: str) -> dict[str, Any]:
    """Read the task's orchestrator state JSON, or return ``{}`` when absent."""
    path = state_path(root, role, task_id)
    if not path.is_file():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def _orchestrator_lock(root: Path) -> Path:
    return root / DIR_RUNTIME / DIR_LOCKS / "orchestrator.lock"


def _save_state_unlocked(root: Path, role: str, task_id: str, state: dict[str, Any]) -> Path:
    path = state_path(root, role, task_id)
    path.parent.mkdir(parents=True, exist_ok=True)
    state["updated"] = _stamp()
    atomic_write(path, json.dumps(state, indent=2, sort_keys=True) + "\n")
    return path


def save_state(root: Path, role: str, task_id: str, state: dict[str, Any]) -> Path:
    """Persist the task's orchestrator state JSON atomically."""
    with lock(_orchestrator_lock(root)):
        return _save_state_unlocked(root, role, task_id, state)


def _normalize_candidate_path(raw: str) -> str:
    cleaned = raw.strip().strip("`'\",;:").rstrip(".")
    if not cleaned or any(ch in cleaned for ch in ("<", ">", "*", " ")):
        return ""
    for sep in ("#", ":"):
        if sep in cleaned:
            head, tail = cleaned.split(sep, 1)
            if sep == "#" or tail.isdigit() or tail.startswith("L"):
                cleaned = head
    cleaned = cleaned.replace("\\", "/")
    while cleaned.startswith("./"):
        cleaned = cleaned[2:]
    if not cleaned or cleaned.startswith("http"):
        return ""
    low = cleaned.lower()
    name = low.rsplit("/", 1)[-1]
    if (
        "/" in cleaned
        or cleaned.startswith("/")
        or re.match(r"^[A-Za-z]:/", cleaned)
        or cleaned == ".."
        or cleaned.endswith(_KNOWN_FILE_SUFFIXES)
        or name == ".env"
        or name.startswith(".env.")
        or name.endswith(".env")
        or name == ".git"
        or name in ("ledger.jsonl", "ledger.jsonl.sig")
    ):
        return cleaned
    return ""


def _plan_path_problem(path: str) -> str:
    if path.startswith("/") or re.match(r"^[A-Za-z]:/", path):
        return f"section 2 path {path!r} must be repository-relative"
    if ".." in path.split("/"):
        return f"section 2 path {path!r} escapes repository root ('..')"
    low = path.lower()
    if low == ".git" or low.startswith(".git/") or "/.git/" in low or low.endswith("/.git"):
        return f"section 2 path {path!r} targets protected git internals"
    name = low.rsplit("/", 1)[-1]
    if (
        name == ".env"
        or (name.startswith(".env.") and not name.endswith((".example", ".sample", ".template")))
        or (
            name.endswith(".env")
            and not name.endswith((".env.example", ".env.sample", ".env.template"))
        )
    ):
        return f"section 2 path {path!r} targets a secret .env file"
    if name in ("ledger.jsonl", "ledger.jsonl.sig"):
        return f"section 2 path {path!r} targets protected ledger state"
    return ""


def _extract_section2_candidates(lines: list[str]) -> list[str]:
    found: list[str] = []
    seen: set[str] = set()
    for line in lines:
        for match in _FILE_PATH_RE.finditer(line):
            raw = match.group(1) or match.group(2) or ""
            candidate = _normalize_candidate_path(raw)
            if candidate and candidate not in seen:
                seen.add(candidate)
                found.append(candidate)
        for token in line.split():
            stripped = token.strip("()[]{}`'\",;:").rstrip(".")
            if not stripped:
                continue
            low = stripped.lower()
            looks_suspicious_or_path = (
                stripped.startswith(("/", "../", "..\\"))
                or re.match(r"^[A-Za-z]:[/\\]", stripped)
                or low == ".env"
                or low.startswith(".env.")
                or low.endswith(".env")
                or low == ".git"
                or low.startswith((".git/", ".git\\"))
                or "ledger.jsonl" in low
                or "/../" in stripped
            )
            if looks_suspicious_or_path:
                candidate = _normalize_candidate_path(stripped)
                if candidate and candidate not in seen:
                    seen.add(candidate)
                    found.append(candidate)
    return found


def _extract_sections(text: str) -> dict[str, list[str]]:
    sections: dict[str, list[str]] = {}
    current = ""
    for line in text.splitlines():
        stripped = line.strip()
        if stripped in REQUIRED_PLAN_HEADINGS:
            current = stripped
            sections.setdefault(current, [])
            continue
        if stripped.startswith("## ") and current:
            current = ""
            continue
        if current:
            sections[current].append(line)
    return sections


def validate_plan_packet(text: str) -> tuple[bool, list[str], list[str]]:
    """Validate the five required Plan Handoff Packet sections and byte cap.

    Returns ``(ok, problems, owned_files)`` with deduplicated concrete paths
    extracted from Section 2.
    """
    problems: list[str] = []
    body = text or ""
    byte_len = len(body.encode("utf-8"))
    if byte_len > MAX_PLAN_PACKET_BYTES:
        problems.append(f"plan packet exceeds {MAX_PLAN_PACKET_BYTES} bytes ({byte_len} bytes)")
    sections = _extract_sections(body)
    for heading in REQUIRED_PLAN_HEADINGS:
        if heading not in sections:
            problems.append(f"missing required heading: {heading}")

    obj_lines = [line for line in sections.get(REQUIRED_PLAN_HEADINGS[0], []) if line.strip()]
    if REQUIRED_PLAN_HEADINGS[0] in sections and not obj_lines:
        problems.append("section 1 (Objective & Non-Goals) is empty")

    owned_files: list[str] = []
    seen_files: set[str] = set()
    for candidate in _extract_section2_candidates(sections.get(REQUIRED_PLAN_HEADINGS[1], [])):
        path_err = _plan_path_problem(candidate)
        if path_err:
            problems.append(path_err)
            continue
        if candidate not in seen_files:
            seen_files.add(candidate)
            owned_files.append(candidate)
    if (
        REQUIRED_PLAN_HEADINGS[1] in sections
        and not owned_files
        and not any(p.startswith("section 2 path ") for p in problems)
    ):
        problems.append("section 2 (Owned Files & Symbol Targets) must list at least 1 file path")

    step_lines = [
        line for line in sections.get(REQUIRED_PLAN_HEADINGS[2], []) if _STEP_RE.match(line)
    ]
    if REQUIRED_PLAN_HEADINGS[2] in sections and not step_lines:
        problems.append("section 3 (Atomic Execution Steps) must have at least 1 numbered step")

    commands: list[str] = []
    for line in sections.get(REQUIRED_PLAN_HEADINGS[3], []):
        stripped = line.strip()
        if not stripped or stripped.startswith("```") or stripped.startswith("#"):
            continue
        cleaned = stripped.lstrip("-* ").lstrip("$ ").strip("`").strip()
        if cleaned and not (cleaned.startswith("<") and cleaned.endswith(">")):
            commands.append(cleaned)
    if REQUIRED_PLAN_HEADINGS[3] in sections and not commands:
        problems.append(
            "section 4 (Verification Commands) must include at least 1 concrete command"
        )

    triggers = [
        line for line in sections.get(REQUIRED_PLAN_HEADINGS[4], []) if _BULLET_RE.match(line)
    ]
    if REQUIRED_PLAN_HEADINGS[4] in sections and not triggers:
        problems.append("section 5 (Re-plan if:) must include at least 1 trigger bullet")

    return len(problems) == 0, problems, owned_files


def _task_role_hint(task: Mapping[str, Any], role: str = "") -> str:
    raw = (
        role
        or str(task.get("role") or "")
        or str(task.get("owner") or "")
        or str(task.get("claimed_by") or "")
    ).strip()
    return resolve_role(raw) if raw else ""


def _has_prose_markers(task: Mapping[str, Any], role: str = "") -> bool:
    tags = {item.strip().lower() for item in str(task.get("tags") or "").split(",") if item.strip()}
    area = str(task.get("area") or "").strip().lower()
    if (tags & DEEP_MARKERS) or area in DEEP_MARKERS:
        return False
    declared = [
        item.strip().lower() for item in str(task.get("files") or "").split(",") if item.strip()
    ]
    if declared:
        return all(path.endswith(PROSE_EXTENSIONS) for path in declared)
    if tags & PROSE_TAGS:
        return True
    if area in PROSE_AREAS:
        return True
    if _task_role_hint(task, role) == "technical-writer":
        title = str(task.get("title") or "").strip().lower()
        return not any(ext in title for ext in CODE_EXTENSIONS)
    return False


def infer_task_profile(task: Mapping[str, Any], role: str = "") -> str:
    """Infer ``fast``, ``standard``, or ``deep`` from task metadata before branching."""
    explicit = str(task.get("review_profile") or "").strip().lower()
    if explicit in ("fast", "standard", "deep"):
        return explicit
    tags = {item.strip().lower() for item in str(task.get("tags") or "").split(",") if item.strip()}
    area = str(task.get("area") or "").strip().lower()
    if (tags & DEEP_MARKERS) or area in DEEP_MARKERS:
        return "deep"
    if _has_prose_markers(task, role=role):
        return "fast"
    title = str(task.get("title") or "").strip().lower()
    if any(
        word in title for word in ("prose", "readme", "changelog", "typo", "docs", "documentation")
    ) and not any(ext in title for ext in CODE_EXTENSIONS):
        return "fast"
    return "standard"


def should_skip_plan(profile: str, task: Mapping[str, Any], role: str = "") -> bool:
    """Prose/docs/TechnicalWriter and fast-prose tasks skip planning and run on executor tier."""
    norm_profile = (profile or "").strip().lower() or infer_task_profile(task, role=role)
    if norm_profile == "deep":
        return False
    if _has_prose_markers(task, role=role):
        return True
    if norm_profile != "fast":
        return False
    declared = [
        item.strip().lower() for item in str(task.get("files") or "").split(",") if item.strip()
    ]
    if declared:
        return all(path.endswith(PROSE_EXTENSIONS) for path in declared)
    title = str(task.get("title") or "").strip().lower()
    if any(
        word in title for word in ("prose", "readme", "changelog", "typo", "docs", "documentation")
    ):
        return True
    return not any(ext in title for ext in CODE_EXTENSIONS)


def _current_head(root: Path) -> str:
    project = work_repo(root)
    if not is_git_repo(project):
        return ""
    res = run_git(project, "rev-parse", "HEAD")
    return res.stdout.strip() if res.returncode == 0 else ""


def ensure_state(
    root: Path,
    role: str,
    task: Mapping[str, Any],
    profile: str,
    *,
    base_rev: str = "",
    env: Mapping[str, str] | None = None,
) -> dict[str, Any]:
    """Return existing task orchestrator state, or initialize it under the orchestrator lock."""
    norm_role = resolve_role(role)
    task_id = str(task.get("id") or "").strip().upper()
    cfg = load_orchestrator_config(root, env)
    head = base_rev or _current_head(root)
    with lock(_orchestrator_lock(root)):
        existing = load_state(root, norm_role, task_id)
        if existing:
            return existing
        if cfg["mode"] == "two-phase" and not should_skip_plan(profile, task, role=norm_role):
            phase, tier = "plan", "planner"
        else:
            phase, tier = "execute", "executor"
        state: dict[str, Any] = {
            "role": norm_role,
            "task_id": task_id,
            "phase": phase,
            "tier": tier,
            "profile": profile or infer_task_profile(task, role=norm_role),
            "plan_version": 0,
            "plan_review_fails": 0,
            "max_replans": int(cfg["max_replans"]),
            "plan_path": "",
            "plan_base_rev": head,
            "owned_files": [],
            "rejected": [],
            "attempt_metrics": [],
            "last_reason": "",
            "history": [
                {
                    "at": _stamp(),
                    "phase": phase,
                    "tier": tier,
                    "reason": "initialized",
                }
            ],
        }
        _save_state_unlocked(root, norm_role, task_id, state)
        return state


def _task_review_fails(root: Path, role: str, task_id: str) -> int:
    path = task_file(root, role)
    if not path.is_file():
        return 0
    try:
        tasks = parse_tasks(path)
        index = find_task(tasks, task_id)
        if index is None:
            return 0
        return int(tasks[index].get("review_fails") or 0)
    except (OSError, ValueError):
        return 0


def _populate_empty_task_files(root: Path, role: str, task_id: str, owned_files: list[str]) -> None:
    if not owned_files:
        return
    path = task_file(root, role)
    if not path.is_file():
        return
    with lock(root / DIR_RUNTIME / DIR_LOCKS / f"role-{resolve_role(role)}.lock"):
        tasks = parse_tasks(path)
        index = find_task(tasks, task_id)
        if index is None:
            return
        if str(tasks[index].get("files") or "").strip():
            return
        tasks[index]["files"] = ",".join(owned_files)
        tasks[index]["updated"] = today_iso()
        write_tasks(path, tasks, resolve_role(role))


def record_plan(
    root: Path,
    role: str,
    task_id: str,
    instance: str,
    text: str,
    *,
    validate: bool = True,
    base_rev: str = "",
    review_fails: int | None = None,
) -> tuple[bool, list[str], dict[str, Any]]:
    """Validate (when requested) and freeze a plan version under the orchestrator lock."""
    norm_role = resolve_role(role)
    tid = task_id.strip().upper()
    ok, problems, owned_files = validate_plan_packet(text)
    if validate and not ok:
        return False, problems, load_state(root, norm_role, tid)
    cfg = load_orchestrator_config(root)
    fails_baseline = (
        _task_review_fails(root, norm_role, tid) if review_fails is None else int(review_fails)
    )
    computed_head = base_rev or _current_head(root)
    with lock(_orchestrator_lock(root)):
        state = load_state(root, norm_role, tid)
        version = int(state.get("plan_version") or 0) + 1
        target = plan_file_path(root, instance, tid, version)
        target.parent.mkdir(parents=True, exist_ok=True)
        atomic_write(target, text if text.endswith("\n") else text + "\n")
        head = computed_head or str(state.get("plan_base_rev") or "")
        history = list(state.get("history") or [])
        history.append(
            {
                "at": _stamp(),
                "phase": "execute",
                "tier": "executor",
                "plan_version": version,
                "plan_path": str(target),
                "reason": f"plan v{version} frozen by {instance}",
            }
        )
        updated: dict[str, Any] = {
            "role": norm_role,
            "task_id": tid,
            "phase": "execute",
            "tier": "executor",
            "profile": str(state.get("profile") or "standard"),
            "plan_version": version,
            "plan_review_fails": max(fails_baseline, 0),
            "max_replans": int(state.get("max_replans", cfg["max_replans"])),
            "plan_path": str(target),
            "plan_base_rev": head,
            "owned_files": owned_files,
            "rejected": list(state.get("rejected") or []),
            "attempt_metrics": list(state.get("attempt_metrics") or []),
            "last_reason": f"plan v{version} frozen",
            "history": history,
        }
        _save_state_unlocked(root, norm_role, tid, updated)
    _populate_empty_task_files(root, norm_role, tid, owned_files)
    return True, [], updated


def _normalize_rejected(note: str, plan_version: int = 0) -> str:
    cleaned = " ".join((note or "").split())
    if not cleaned:
        return ""
    entry = f"v{int(plan_version)}: {cleaned}" if plan_version >= 0 else cleaned
    return entry[:MAX_REJECTED_CHARS]


def _append_rejected(existing: Sequence[Any], note: str, plan_version: int) -> list[str]:
    items = [str(item) for item in existing if str(item).strip()]
    entry = _normalize_rejected(note, plan_version)
    if entry and entry not in items:
        items.append(entry)
    return items[-MAX_REJECTED_ITEMS:]


def record_rejection(root: Path, role: str, task_id: str, note: str) -> list[str]:
    """Append one normalized rejected-approach note under the orchestrator lock."""
    norm_role = resolve_role(role)
    tid = task_id.strip().upper()
    with lock(_orchestrator_lock(root)):
        state = load_state(root, norm_role, tid)
        if not state:
            return []
        plan_version = int(state.get("plan_version") or 0)
        updated = _append_rejected(state.get("rejected") or [], note, plan_version)
        state["rejected"] = updated
        _save_state_unlocked(root, norm_role, tid, state)
        return updated


def check_execution_stagnation(
    metrics: Sequence[Mapping[str, Any]],
    *,
    plan_version: int | None = None,
) -> tuple[bool, str]:
    """Detect non-shrinking failure counts (3+) or repeated identical failure signatures (2+)."""
    scoped: list[Mapping[str, Any]] = []
    for item in metrics:
        if not isinstance(item, Mapping):
            continue
        if plan_version is not None and int(item.get("plan_version") or 0) != int(plan_version):
            continue
        scoped.append(item)
    counts = [
        item["failure_count"]
        for item in scoped
        if isinstance(item.get("failure_count"), int)
        and not isinstance(item.get("failure_count"), bool)
        and item["failure_count"] >= 0
    ]
    if len(counts) >= 3 and counts[-1] > 0 and counts[-1] >= counts[-2] >= counts[-3]:
        return (
            True,
            f"failure count did not shrink across 2 consecutive retries "
            f"({counts[-3]} -> {counts[-2]} -> {counts[-1]})",
        )
    if len(scoped) >= 2:
        prev_sig = str(scoped[-2].get("signature") or "").strip()
        last_sig = str(scoped[-1].get("signature") or "").strip()
        if prev_sig and prev_sig == last_sig:
            return (
                True,
                f"identical failure signature across 2 consecutive attempts ({last_sig[:80]})",
            )
    return False, ""


def record_execute_attempt(
    root: Path,
    role: str,
    task_id: str,
    *,
    plan_version: int,
    failure_count: int | None = None,
    signature: str = "",
) -> tuple[bool, str, dict[str, Any]]:
    """Record one failed execute attempt and report whether execution is stagnating."""
    norm_role = resolve_role(role)
    tid = task_id.strip().upper()
    fc: int | None = None
    if (
        isinstance(failure_count, int)
        and not isinstance(failure_count, bool)
        and failure_count >= 0
    ):
        fc = failure_count
    sig = " ".join((signature or "").split())[:MAX_REJECTED_CHARS]
    with lock(_orchestrator_lock(root)):
        state = load_state(root, norm_role, tid)
        if not state:
            return False, "", {}
        metrics = list(state.get("attempt_metrics") or [])
        metrics.append(
            {
                "at": _stamp(),
                "plan_version": int(plan_version),
                "failure_count": fc,
                "signature": sig,
            }
        )
        state["attempt_metrics"] = metrics[-MAX_ATTEMPT_METRICS:]
        stalled, why = check_execution_stagnation(
            state["attempt_metrics"], plan_version=int(plan_version)
        )
        _save_state_unlocked(root, norm_role, tid, state)
        return stalled, why, state


def transition_handoff(
    root: Path,
    role: str,
    task_id: str,
    to_phase: str,
    *,
    reason: str = "",
    base_rev: str = "",
) -> dict[str, Any]:
    """Transition task phase under the orchestrator lock, escalating past ``max_replans``."""
    target_phase = (to_phase or "").strip().lower()
    if target_phase not in PHASES:
        raise ValueError(f"unsupported handoff target: {target_phase!r}")
    norm_role = resolve_role(role)
    tid = task_id.strip().upper()
    cfg = load_orchestrator_config(root)
    computed_head = base_rev or _current_head(root)
    with lock(_orchestrator_lock(root)):
        state = load_state(root, norm_role, tid) or {
            "role": norm_role,
            "task_id": tid,
            "phase": "plan",
            "tier": "planner",
            "profile": "standard",
            "plan_version": 0,
            "plan_review_fails": 0,
            "max_replans": int(cfg["max_replans"]),
            "plan_path": "",
            "plan_base_rev": computed_head,
            "owned_files": [],
            "rejected": [],
            "attempt_metrics": [],
            "history": [],
        }
        max_replans = int(state.get("max_replans", cfg["max_replans"]))
        plan_version = int(state.get("plan_version") or 0)
        note = (reason or "").strip()
        if target_phase == "replan":
            if plan_version >= max_replans:
                effective = "escalated"
                tier = "planner"
                note = note or f"replan cap reached ({plan_version}/{max_replans})"
            else:
                effective = "replan"
                tier = "planner"
        elif target_phase == "execute":
            effective = "execute"
            tier = "executor"
        elif target_phase in ("plan", "escalated"):
            effective = target_phase
            tier = "planner"
        else:
            effective = "done"
            tier = str(state.get("tier") or "executor")
        if target_phase in ("replan", "escalated") and note:
            state["rejected"] = _append_rejected(state.get("rejected") or [], note, plan_version)
        else:
            state.setdefault("rejected", [])
        state.setdefault("attempt_metrics", [])
        history = list(state.get("history") or [])
        history.append(
            {
                "at": _stamp(),
                "phase": effective,
                "tier": tier,
                "requested": target_phase,
                "reason": note,
            }
        )
        state["phase"] = effective
        state["tier"] = tier
        state["last_reason"] = note
        if base_rev:
            state["plan_base_rev"] = base_rev
        state["history"] = history
        _save_state_unlocked(root, norm_role, tid, state)
        return state


def owned_files_drifted(
    root: Path, state: Mapping[str, Any], base_branch: str = DEFAULT_BASE
) -> list[str]:
    """Return Section-2 owned files modified on ``base_branch`` since ``plan_base_rev``."""
    base_rev = str(state.get("plan_base_rev") or "").strip()
    owned = [str(item).replace("\\", "/").lstrip("./") for item in (state.get("owned_files") or [])]
    if not base_rev or not owned:
        return []
    project = work_repo(root)
    if not is_git_repo(project):
        return []
    res = run_git(project, "diff", "--name-only", f"{base_rev}..{base_branch}")
    if res.returncode != 0:
        return []
    changed = {
        line.strip().replace("\\", "/").lstrip("./")
        for line in res.stdout.splitlines()
        if line.strip()
    }
    return sorted(set(owned) & changed)


def should_trigger_replan(
    root: Path,
    task: Mapping[str, Any],
    state: Mapping[str, Any],
    *,
    verdict: str = "",
    base_branch: str = DEFAULT_BASE,
) -> tuple[bool, str]:
    """Decide whether an execute-phase task must move back to ``replan`` or ``escalated``."""
    if (verdict or "").strip().lower() == REPLAN_MARKER:
        return True, "LANE-RESULT: replan"
    fails = int(task.get("review_fails") or 0)
    baseline_fails = int(state.get("plan_review_fails") or 0)
    if fails >= PLAN_TRIGGER_FAILS and fails > baseline_fails:
        return True, f"review_fails={fails}"
    stalled, stall_why = check_execution_stagnation(
        state.get("attempt_metrics") or [],
        plan_version=int(state.get("plan_version") or 0),
    )
    if stalled:
        return True, f"stalled: {stall_why}"
    drifted = owned_files_drifted(root, state, base_branch=base_branch)
    if drifted:
        return True, f"base modified owned file(s): {', '.join(drifted[:5])}"
    return False, ""


def read_plan_text(state: Mapping[str, Any]) -> str:
    path_str = str(state.get("plan_path") or "").strip()
    if not path_str:
        return ""
    path = Path(path_str)
    if not path.is_file():
        return ""
    try:
        return path.read_text(encoding="utf-8")
    except OSError:
        return ""


def build_planner_packet(
    *,
    run_id: str,
    instance: str,
    role: str,
    task_id: str,
    title: str,
    cli: str,
    minutes: int,
    tool_budget: int,
    host: str,
    model: str,
    provider: str,
    phase: str = "plan",
    reason: str = "",
    workspace: str = "",
    project: str = "",
    engine_note: str = "",
    sandbox_lines: list[str] | None = None,
    task_body: str = "",
    owned_files: list[str] | None = None,
    open_lessons: list[str] | None = None,
    message_lines: list[str] | None = None,
    returned: list[str] | None = None,
    retry_delta: list[str] | None = None,
    rejected: list[str] | None = None,
) -> str:
    """Build the read-only Planner Packet forbidding commit/selfcheck/PR mutations."""
    lines = [
        f"# Orchestrator {phase.title()} Packet · {run_id} · {instance} ({role})",
        "",
        f"Task: `{task_id}` - {title}",
    ]
    if workspace or project:
        parts = []
        if workspace:
            parts.append(f"Workspace: `{workspace}`.")
        if project:
            parts.append(f"Project: `{project}`.")
        lines.append(" ".join(parts))
    lines.append(f"Host: `{host}`. Model: `{model or '(host default)'}`. Provider: `{provider}`.")
    if sandbox_lines:
        lines.extend(sandbox_lines)
    lines.append(f"CLI: `{cli}`")
    if engine_note:
        lines += ["", engine_note]
    lines.append("")
    if reason:
        lines += [f"Trigger: {reason}", ""]
    if task_body and task_body.strip():
        lines += ["## Task brief", _clip_utf8(task_body.strip(), TASK_BODY_CLIP_BYTES), ""]
    if returned:
        lines += list(returned)
    if retry_delta:
        lines += list(retry_delta)
    if rejected:
        lines += [
            "## Rejected approaches (do not repeat)",
            "```text",
            *[f"- {entry}" for entry in rejected],
            "```",
            "",
        ]
    if message_lines:
        lines += [*message_lines, ""]
    if owned_files:
        lines += [
            "## Files currently assigned",
            "```text",
            *[f"- {path}" for path in owned_files],
            "```",
            "",
        ]
    if open_lessons:
        lines += list(open_lessons)
    lines += [
        "## Read-only constraints",
        "- Produce a plan handoff packet only. Do NOT commit, self-check, open a PR, or edit code.",
        "- Inspect only the files needed to name concrete paths, symbols, steps, and tests.",
        f"- Keep the plan packet at or under {MAX_PLAN_PACKET_BYTES} bytes.",
        "",
        "## Required plan headings (verbatim)",
        *[f"- `{heading}`" for heading in REQUIRED_PLAN_HEADINGS],
        "",
        "## Freeze command",
        "```sh",
        f"teamwork orchestrator plan {role} {task_id} --file <plan.md> --validate",
        "```",
        "",
        "## Budget",
        f"- at most {tool_budget} tool calls and {minutes} minutes.",
        "",
        "## Report back",
        "End with one line, no leading space:",
        "`LANE-RESULT: <ok|blocked|failed> <one sentence naming the frozen plan or blocker>`",
        "",
    ]
    return "\n".join(lines)


def build_executor_packet(
    *,
    run_id: str,
    instance: str,
    role: str,
    task_id: str,
    title: str,
    cli: str,
    minutes: int,
    tool_budget: int,
    host: str,
    model: str,
    provider: str,
    plan_text: str,
    owned_files: list[str] | None = None,
    returned: list[str] | None = None,
    retry_delta: list[str] | None = None,
    rejected: list[str] | None = None,
    workspace: str = "",
    project: str = "",
    engine_note: str = "",
    sandbox_lines: list[str] | None = None,
    message_lines: list[str] | None = None,
) -> str:
    """Build a compact Executor Packet injecting the frozen plan verbatim."""
    lines = [
        f"# Orchestrator Execute Packet · {run_id} · {instance} ({role})",
        "",
        f"Task: `{task_id}` - {title}",
    ]
    if workspace or project:
        parts = []
        if workspace:
            parts.append(f"Workspace: `{workspace}`.")
        if project:
            parts.append(f"Project: `{project}`.")
        lines.append(" ".join(parts))
    lines.append(f"Host: `{host}`. Model: `{model or '(host default)'}`. Provider: `{provider}`.")
    if sandbox_lines:
        lines.extend(sandbox_lines)
    lines.append(f"CLI: `{cli}`")
    if engine_note:
        lines += ["", engine_note]
    lines.append("")
    if returned:
        lines += list(returned)
    if retry_delta:
        lines += list(retry_delta)
    if rejected:
        lines += [
            "## Rejected approaches (do not repeat)",
            "```text",
            *[f"- {entry}" for entry in rejected],
            "```",
            "",
        ]
    if message_lines:
        lines += [*message_lines, ""]
    plan_body = (plan_text or "").strip()
    if owned_files and REQUIRED_PLAN_HEADINGS[1] not in plan_body:
        lines += [
            "## Files you own (do not touch any other)",
            "```text",
            *[f"- {path}" for path in owned_files],
            "```",
            "",
        ]
    lines += [
        "## Frozen plan",
        plan_body,
        "",
        "## Execute",
        "```sh",
        f"teamwork branch start --agent {instance} --task {task_id} --worktree",
        f"teamwork commit --role {role} --task {task_id} --type feat --area <area> \\",
        "    --goal '<goal>' --deliverable '<files>' --why '<why>' --status '<status>' \\",
        "    --result '<cmd @<sha> -> result>' --paths <p1>,<p2>",
        f"teamwork preflight {role} {task_id} --run",
        f"teamwork selfcheck {role} {task_id} --by {instance} --note '<proof>' --test '<cmd @<sha> -> result>'",
        f"teamwork pr open --agent {instance} --task {task_id} --title '<one line>'",
        "```",
        "",
        "## Budget",
        f"- at most {tool_budget} tool calls and {minutes} minutes.",
        "",
        "## Report back",
        "End with one line, no leading space:",
        "`LANE-RESULT: <ok|replan|blocked|failed> <one sentence naming revision, trigger+evidence, or blocker>`",
        "",
    ]
    return "\n".join(lines)


def _extract_json_line_usage(line: str) -> tuple[int, int, float, bool]:
    stripped = line.strip()
    if not stripped.startswith("{"):
        return 0, 0, 0.0, False
    try:
        payload = json.loads(stripped)
    except ValueError:
        return 0, 0, 0.0, False
    if not isinstance(payload, dict):
        return 0, 0, 0.0, False
    in_tok = 0
    out_tok = 0
    cost = 0.0
    found = False
    usage = payload.get("usage")
    candidates = [payload]
    if isinstance(usage, dict):
        candidates.append(usage)
    for obj in candidates:
        for key in _JSON_INPUT_KEYS:
            if key in obj and isinstance(obj[key], (int, float)) and not isinstance(obj[key], bool):
                in_tok += max(int(obj[key]), 0)
                found = True
        for key in _JSON_OUTPUT_KEYS:
            if key in obj and isinstance(obj[key], (int, float)) and not isinstance(obj[key], bool):
                out_tok += max(int(obj[key]), 0)
                found = True
        for key in _JSON_COST_KEYS:
            if key in obj and isinstance(obj[key], (int, float)) and not isinstance(obj[key], bool):
                cost += max(float(obj[key]), 0.0)
                found = True
    return in_tok, out_tok, cost, found


def _extract_json_usage(log_text: str) -> tuple[int, int, float, bool]:
    in_tok = 0
    out_tok = 0
    cost = 0.0
    found = False
    for line in log_text.splitlines():
        li, lo, lc, lf = _extract_json_line_usage(line)
        if lf:
            in_tok += li
            out_tok += lo
            cost += lc
            found = True
    return in_tok, out_tok, cost, found


def _extract_text_line_usage(
    line: str, cur_in: int, cur_out: int, cur_cost: float
) -> tuple[int, int, float, bool]:
    found = False
    in_tok = cur_in
    out_tok = cur_out
    cost = cur_cost
    for match in _TEXT_TOKENS_RE.finditer(line):
        if match.group(1):
            in_tok += int(match.group(1))
            found = True
        elif match.group(2):
            out_tok += int(match.group(2))
            found = True
        elif match.group(3):
            total_hint = int(match.group(3))
            if total_hint > in_tok + out_tok:
                out_tok += total_hint - (in_tok + out_tok)
            found = True
        elif match.group(4):
            cost += float(match.group(4))
            found = True
    return in_tok, out_tok, cost, found


def _finalize_usage(
    packet_bytes: int,
    log_bytes: int,
    in_tok: int,
    out_tok: int,
    cost: float,
    found: bool,
    tier: str = "",
    model: str = "",
) -> dict[str, Any]:
    pkt_b = max(int(packet_bytes), 0)
    log_b = max(int(log_bytes), 0)
    cost_tier = _cost_tier_for(tier, model) if (tier or model) else ""
    if found:
        est_cost = _estimate_usd(in_tok, out_tok, cost_tier) if cost_tier else 0.0
        result: dict[str, Any] = {
            "packet_bytes": pkt_b,
            "log_bytes": log_b,
            "input_tokens": in_tok,
            "output_tokens": out_tok,
            "total_tokens": in_tok + out_tok,
            "cost_usd": round(cost, 6),
            "tokens_estimated": False,
        }
        if cost_tier:
            result["cost_tier"] = cost_tier
            result["estimated_cost_usd"] = round(cost, 6) if cost > 0.0 else est_cost
        return result
    est_in = max(pkt_b // 4, 0)
    est_out = max(log_b // 4, 0)
    est_cost = _estimate_usd(est_in, est_out, cost_tier) if cost_tier else 0.0
    result = {
        "packet_bytes": pkt_b,
        "log_bytes": log_b,
        "input_tokens": est_in,
        "output_tokens": est_out,
        "total_tokens": est_in + est_out,
        "cost_usd": 0.0,
        "tokens_estimated": True,
    }
    if cost_tier:
        result["cost_tier"] = cost_tier
        result["estimated_cost_usd"] = est_cost
    return result


def estimate_tokens_and_cost(
    packet_bytes: int,
    log_text: str,
    tier: str = "",
    model: str = "",
) -> dict[str, Any]:
    """Extract token/USD usage from CLI output, falling back to a marked byte estimate."""
    body = log_text or ""
    in_tok, out_tok, cost, found = _extract_json_usage(body)
    if not found:
        in_tok, out_tok, cost, found = _extract_text_line_usage(body, 0, 0, 0.0)
    log_bytes = len(body.encode("utf-8"))
    return _finalize_usage(packet_bytes, log_bytes, in_tok, out_tok, cost, found, tier, model)


def estimate_tokens_and_cost_from_file(
    packet_bytes: int,
    log_path: Path | str,
    tier: str = "",
    model: str = "",
    *,
    chunk_size: int = 65536,
) -> dict[str, Any]:
    """Scan an entire log file in chunks for token/USD usage using full file byte size."""
    path = Path(log_path) if log_path else Path("")
    if not str(log_path or "") or not path.is_file():
        return _finalize_usage(packet_bytes, 0, 0, 0, 0.0, False, tier, model)
    try:
        log_bytes = path.stat().st_size
    except OSError:
        return _finalize_usage(packet_bytes, 0, 0, 0, 0.0, False, tier, model)
    json_in = 0
    json_out = 0
    json_cost = 0.0
    json_found = False
    txt_in = 0
    txt_out = 0
    txt_cost = 0.0
    txt_found = False
    step = max(int(chunk_size), 1024)
    remainder = b""
    try:
        with path.open("rb") as handle:
            while True:
                chunk = handle.read(step)
                if not chunk:
                    break
                buffer = remainder + chunk
                lines = buffer.split(b"\n")
                remainder = lines.pop()
                for raw_line in lines:
                    decoded = raw_line.decode("utf-8", errors="replace")
                    li, lo, lc, lf = _extract_json_line_usage(decoded)
                    if lf:
                        json_in += li
                        json_out += lo
                        json_cost += lc
                        json_found = True
                    elif not json_found:
                        txt_in, txt_out, txt_cost, tf = _extract_text_line_usage(
                            decoded, txt_in, txt_out, txt_cost
                        )
                        txt_found = txt_found or tf
            if remainder:
                decoded = remainder.decode("utf-8", errors="replace")
                li, lo, lc, lf = _extract_json_line_usage(decoded)
                if lf:
                    json_in += li
                    json_out += lo
                    json_cost += lc
                    json_found = True
                elif not json_found:
                    txt_in, txt_out, txt_cost, tf = _extract_text_line_usage(
                        decoded, txt_in, txt_out, txt_cost
                    )
                    txt_found = txt_found or tf
    except OSError:
        return _finalize_usage(packet_bytes, log_bytes, 0, 0, 0.0, False, tier, model)
    if json_found:
        return _finalize_usage(
            packet_bytes, log_bytes, json_in, json_out, json_cost, True, tier, model
        )
    return _finalize_usage(
        packet_bytes, log_bytes, txt_in, txt_out, txt_cost, txt_found, tier, model
    )


def _verified_task_keys(root: Path) -> tuple[set[tuple[str, str]], set[str]]:
    verified_pairs: set[tuple[str, str]] = set()
    verified_ids: set[str] = set()
    for role_name in list_roles(root):
        qpath = task_file(root, role_name)
        if not qpath.is_file():
            continue
        try:
            rows = parse_tasks(qpath)
        except (OSError, ValueError):
            continue
        norm_role = resolve_role(role_name)
        for row in rows:
            tid = str(row.get("id") or "").strip().upper()
            if not tid:
                continue
            status = str(row.get("status") or "").strip().lower()
            review = str(row.get("review") or "").strip().lower()
            review_status = str(row.get("review_status") or "").strip().lower()
            if status == "done" and (review == "na" or review_status == "passed"):
                verified_pairs.add((norm_role, tid))
                verified_ids.add(tid)
    return verified_pairs, verified_ids


def aggregate_lane_spend(root: Path) -> dict[str, Any]:
    """Sum lane byte, token, USD, tier, and per-task telemetry under ``Runtime/Lanes``."""
    base = root / DIR_RUNTIME / "Lanes"
    by_task: dict[str, dict[str, Any]] = {}
    totals: dict[str, Any] = {
        "runs": 0,
        "packet_bytes": 0,
        "log_bytes": 0,
        "input_tokens": 0,
        "output_tokens": 0,
        "total_tokens": 0,
        "cost_usd": 0.0,
        "estimated_cost_usd": 0.0,
        "planner_runs": 0,
        "expensive_runs": 0,
        "planner_tokens": 0,
        "expensive_tokens": 0,
        "verified_tasks": 0,
        "executor_token_share": 0.0,
        "tokens_per_verified_task": None,
        "estimated_cost_per_verified_task": None,
        "by_task": by_task,
    }
    if not base.is_dir():
        return totals
    verified_pairs, verified_ids = _verified_task_keys(root)
    seen_verified_pairs: set[tuple[str, str]] = set()
    seen_legacy_verified_ids: set[str] = set()
    for path in sorted(base.glob("L-*.json")):
        if not re.fullmatch(r"L-\d{4,}", path.stem):
            continue
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if not isinstance(data, dict):
            continue
        totals["runs"] += 1
        pkt_b = max(int(data.get("packet_bytes") or 0), 0)
        log_b = max(int(data.get("log_bytes") or 0), 0)
        in_tok = max(int(data.get("input_tokens") or 0), 0)
        out_tok = max(int(data.get("output_tokens") or 0), 0)
        tot_tok = max(int(data.get("total_tokens") or (in_tok + out_tok)), 0)
        cost = max(float(data.get("cost_usd") or 0.0), 0.0)
        phase = str(data.get("phase") or "").strip().lower()
        tier = str(data.get("tier") or "").strip().lower()
        model = str(data.get("model") or "").strip()
        provider = str(data.get("provider") or "").strip()
        recorded_ct = str(data.get("cost_tier") or "").strip().lower()
        cost_tier = (
            recorded_ct if recorded_ct in COST_TIERS else _cost_tier_for(tier, model, provider)
        )
        recorded_est = max(float(data.get("estimated_cost_usd") or 0.0), 0.0)
        if cost > 0.0:
            effective_usd = cost
        elif recorded_est > 0.0:
            effective_usd = recorded_est
        elif tot_tok > 0:
            effective_usd = _estimate_usd(
                in_tok if (in_tok or out_tok) else tot_tok, out_tok, cost_tier
            )
        else:
            effective_usd = 0.0
        is_planner = phase in ("plan", "replan", "escalated") or tier == "planner"
        is_expensive = cost_tier == "expensive"
        totals["packet_bytes"] += pkt_b
        totals["log_bytes"] += log_b
        totals["input_tokens"] += in_tok
        totals["output_tokens"] += out_tok
        totals["total_tokens"] += tot_tok
        totals["cost_usd"] += cost
        totals["estimated_cost_usd"] += effective_usd
        if is_planner:
            totals["planner_runs"] += 1
            totals["planner_tokens"] += tot_tok
        if is_expensive:
            totals["expensive_runs"] += 1
            totals["expensive_tokens"] += tot_tok
        task_id = str(data.get("task") or "").strip().upper()
        if task_id:
            run_role_raw = str(data.get("role") or "").strip()
            if run_role_raw:
                pair = (resolve_role(run_role_raw), task_id)
                if pair in verified_pairs:
                    seen_verified_pairs.add(pair)
            elif task_id in verified_ids:
                seen_legacy_verified_ids.add(task_id)
            row = by_task.setdefault(
                task_id,
                {
                    "runs": 0,
                    "input_tokens": 0,
                    "output_tokens": 0,
                    "total_tokens": 0,
                    "cost_usd": 0.0,
                    "estimated_cost_usd": 0.0,
                    "planner_runs": 0,
                    "expensive_runs": 0,
                    "planner_tokens": 0,
                    "expensive_tokens": 0,
                },
            )
            row["runs"] += 1
            row["input_tokens"] += in_tok
            row["output_tokens"] += out_tok
            row["total_tokens"] += tot_tok
            row["cost_usd"] = round(row["cost_usd"] + cost, 6)
            row["estimated_cost_usd"] = round(row["estimated_cost_usd"] + effective_usd, 6)
            if is_planner:
                row["planner_runs"] += 1
                row["planner_tokens"] += tot_tok
            if is_expensive:
                row["expensive_runs"] += 1
                row["expensive_tokens"] += tot_tok
    totals["cost_usd"] = round(totals["cost_usd"], 6)
    totals["estimated_cost_usd"] = round(totals["estimated_cost_usd"], 6)
    explicit_verified_ids = {tid for _r, tid in seen_verified_pairs}
    verified_count = len(seen_verified_pairs) + len(
        seen_legacy_verified_ids - explicit_verified_ids
    )
    tot_tokens = int(totals["total_tokens"])
    plan_tokens = int(totals["planner_tokens"])
    est_usd = float(totals["estimated_cost_usd"])
    totals["verified_tasks"] = verified_count
    totals["executor_token_share"] = (
        round(max(tot_tokens - plan_tokens, 0) / tot_tokens, 4) if tot_tokens > 0 else 0.0
    )
    totals["tokens_per_verified_task"] = (
        round(tot_tokens / verified_count) if verified_count > 0 else None
    )
    totals["estimated_cost_per_verified_task"] = (
        round(est_usd / verified_count, 6) if verified_count > 0 else None
    )
    return totals
