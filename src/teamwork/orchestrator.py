"""Two-phase orchestrator state machine, plan handoff validation, and telemetry helpers.

This module stays leaf-safe (no module-scope imports of ``engine``, ``lanes``, or
``commands.*``) so CLI parsers, lane supervision, and cost checks can share one
source of truth without import cycles.
"""

from __future__ import annotations

import datetime
import json
import os
import re
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from .capacity import settings_lock_path
from .config import (
    DEFAULT_BASE,
    DIR_LOCKS,
    DIR_RUNTIME,
    F_SETTINGS,
)
from .gitutil import is_git_repo, run_git
from .io import atomic_write, lock
from .layout import agent_dir, task_file, work_repo
from .names import resolve_role, safe_component
from .records import find_task, parse_tasks, today_iso, write_tasks

ORCHESTRATOR_MODES = ("off", "roles", "two-phase")
PHASES = ("plan", "execute", "replan", "escalated", "done")
DEFAULT_PLAN_MINUTES = 8
DEFAULT_PLAN_TOOL_BUDGET = 10
DEFAULT_MAX_REPLANS = 2
PLAN_TRIGGER_FAILS = 2
REPLAN_MARKER = "replan"

REQUIRED_PLAN_HEADINGS = (
    "## 1. Objective & Non-Goals",
    "## 2. Owned Files & Symbol Targets",
    "## 3. Atomic Execution Steps",
    "## 4. Verification Commands",
    "## 5. Re-plan if:",
)

PROSE_AREAS = frozenset({"docs", "doc", "prose", "documentation", "readme"})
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


def load_orchestrator_config(root: Path, env: Mapping[str, str] | None = None) -> dict[str, Any]:
    """Return effective orchestrator configuration, defaulting strictly to off."""
    environ = os.environ if env is None else env
    settings = _read_settings(root)
    stored_raw = settings.get("Orchestrator")
    stored = stored_raw if isinstance(stored_raw, dict) else {}

    stored_enabled = bool(stored.get("enabled", False))
    stored_mode = (
        str(stored.get("mode") or ("two-phase" if stored_enabled else "off")).strip().lower()
    )
    env_mode = (environ.get("TEAMWORK_ORCHESTRATOR") or "").strip().lower()

    if env_mode in ("roles", "two-phase"):
        mode = env_mode
        enabled = True
    elif env_mode == "off":
        mode = "off"
        enabled = False
    elif stored_enabled and stored_mode in ("roles", "two-phase"):
        mode = stored_mode
        enabled = True
    else:
        mode = "off"
        enabled = False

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
        environ.get("TEAMWORK_PLAN_MINUTES") or stored.get("plan_minutes"),
        DEFAULT_PLAN_MINUTES,
        minimum=1,
    )
    plan_tool_budget = _parse_int(
        environ.get("TEAMWORK_PLAN_TOOL_BUDGET") or stored.get("plan_tool_budget"),
        DEFAULT_PLAN_TOOL_BUDGET,
        minimum=1,
    )
    raw_replans = environ.get("TEAMWORK_MAX_REPLANS")
    if raw_replans is None or str(raw_replans).strip() == "":
        raw_replans = stored.get("max_replans")
    max_replans = _parse_int(raw_replans, DEFAULT_MAX_REPLANS, minimum=0)

    return {
        "enabled": enabled,
        "mode": mode,
        "planner": planner,
        "executor": executor,
        "reviewer_alt": reviewer_alt,
        "plan_minutes": plan_minutes,
        "plan_tool_budget": plan_tool_budget,
        "max_replans": max_replans,
        "allow_reason": str(stored.get("allow_reason") or "").strip(),
        "disabled_reason": str(stored.get("disabled_reason") or "").strip(),
        "host": str(stored.get("host") or "").strip(),
        "source": "env"
        if env_mode in ORCHESTRATOR_MODES
        else ("settings" if stored else "default"),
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
    """True only when explicitly enabled via settings or ``TEAMWORK_ORCHESTRATOR``."""
    cfg = load_orchestrator_config(root, env)
    return bool(cfg["enabled"] and cfg["mode"] in ("roles", "two-phase"))


def is_two_phase(root: Path, env: Mapping[str, str] | None = None) -> bool:
    """True when the orchestrator is enabled in ``two-phase`` mode."""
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
    norm = (tier or "").strip().lower()
    if norm in ("planner", "strong"):
        spec = cfg["planner"]
    elif norm in ("reviewer_alt", "strong-alt", "alt"):
        spec = cfg["reviewer_alt"]
    else:
        spec = cfg["executor"]
    return split_model_spec(spec, host=host or str(cfg.get("host") or ""))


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


def save_state(root: Path, role: str, task_id: str, state: dict[str, Any]) -> Path:
    """Persist the task's orchestrator state JSON atomically."""
    path = state_path(root, role, task_id)
    path.parent.mkdir(parents=True, exist_ok=True)
    with lock(root / DIR_RUNTIME / DIR_LOCKS / "orchestrator.lock"):
        state["updated"] = _stamp()
        atomic_write(path, json.dumps(state, indent=2, sort_keys=True) + "\n")
    return path


def _normalize_candidate_path(raw: str) -> str:
    cleaned = raw.strip().strip("`'\".,;:")
    if not cleaned or any(ch in cleaned for ch in ("<", ">", "*", " ")):
        return ""
    for sep in ("#", ":"):
        if sep in cleaned:
            head, tail = cleaned.split(sep, 1)
            if sep == "#" or tail.isdigit() or tail.startswith("L"):
                cleaned = head
    cleaned = cleaned.replace("\\", "/").lstrip("./")
    if not cleaned or cleaned.startswith("http"):
        return ""
    if "/" in cleaned or cleaned.endswith(_KNOWN_FILE_SUFFIXES):
        return cleaned
    return ""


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
    """Validate the five required Plan Handoff Packet sections.

    Returns ``(ok, problems, owned_files)`` with deduplicated concrete paths
    extracted from Section 2.
    """
    problems: list[str] = []
    sections = _extract_sections(text or "")
    for heading in REQUIRED_PLAN_HEADINGS:
        if heading not in sections:
            problems.append(f"missing required heading: {heading}")

    obj_lines = [line for line in sections.get(REQUIRED_PLAN_HEADINGS[0], []) if line.strip()]
    if REQUIRED_PLAN_HEADINGS[0] in sections and not obj_lines:
        problems.append("section 1 (Objective & Non-Goals) is empty")

    owned_files: list[str] = []
    seen_files: set[str] = set()
    for line in sections.get(REQUIRED_PLAN_HEADINGS[1], []):
        for match in _FILE_PATH_RE.finditer(line):
            raw = match.group(1) or match.group(2) or ""
            candidate = _normalize_candidate_path(raw)
            if candidate and candidate not in seen_files:
                seen_files.add(candidate)
                owned_files.append(candidate)
    if REQUIRED_PLAN_HEADINGS[1] in sections and not owned_files:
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


def should_skip_plan(profile: str, task: Mapping[str, Any]) -> bool:
    """Fast-profile prose tasks skip planning and execute directly on the executor tier."""
    if (profile or "").strip().lower() != "fast":
        return False
    tags = {item.strip().lower() for item in str(task.get("tags") or "").split(",") if item.strip()}
    if tags & {"prose", "docs", "doc", "documentation"}:
        return True
    area = str(task.get("area") or "").strip().lower()
    if area in PROSE_AREAS:
        return True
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
    """Return existing task orchestrator state, or initialize it from mode and profile."""
    norm_role = resolve_role(role)
    task_id = str(task.get("id") or "").strip().upper()
    existing = load_state(root, norm_role, task_id)
    if existing:
        return existing
    cfg = load_orchestrator_config(root, env)
    if cfg["mode"] == "two-phase" and not should_skip_plan(profile, task):
        phase, tier = "plan", "planner"
    else:
        phase, tier = "execute", "executor"
    state: dict[str, Any] = {
        "role": norm_role,
        "task_id": task_id,
        "phase": phase,
        "tier": tier,
        "profile": profile or "standard",
        "plan_version": 0,
        "max_replans": int(cfg["max_replans"]),
        "plan_path": "",
        "plan_base_rev": base_rev or _current_head(root),
        "owned_files": [],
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
    save_state(root, norm_role, task_id, state)
    return state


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
) -> tuple[bool, list[str], dict[str, Any]]:
    """Validate (when requested) and freeze a plan version, transitioning to ``execute``."""
    norm_role = resolve_role(role)
    tid = task_id.strip().upper()
    ok, problems, owned_files = validate_plan_packet(text)
    state = load_state(root, norm_role, tid)
    if validate and not ok:
        return False, problems, state
    cfg = load_orchestrator_config(root)
    version = int(state.get("plan_version") or 0) + 1
    target = plan_file_path(root, instance, tid, version)
    target.parent.mkdir(parents=True, exist_ok=True)
    atomic_write(target, text if text.endswith("\n") else text + "\n")
    head = base_rev or _current_head(root) or str(state.get("plan_base_rev") or "")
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
        "max_replans": int(state.get("max_replans", cfg["max_replans"])),
        "plan_path": str(target),
        "plan_base_rev": head,
        "owned_files": owned_files,
        "last_reason": f"plan v{version} frozen",
        "history": history,
    }
    save_state(root, norm_role, tid, updated)
    _populate_empty_task_files(root, norm_role, tid, owned_files)
    return True, [], updated


def transition_handoff(
    root: Path,
    role: str,
    task_id: str,
    to_phase: str,
    *,
    reason: str = "",
    base_rev: str = "",
) -> dict[str, Any]:
    """Transition task phase, escalating automatically once ``plan_version >= max_replans``."""
    target_phase = (to_phase or "").strip().lower()
    if target_phase not in PHASES:
        raise ValueError(f"unsupported handoff target: {target_phase!r}")
    norm_role = resolve_role(role)
    tid = task_id.strip().upper()
    cfg = load_orchestrator_config(root)
    state = load_state(root, norm_role, tid) or {
        "role": norm_role,
        "task_id": tid,
        "phase": "plan",
        "tier": "planner",
        "profile": "standard",
        "plan_version": 0,
        "max_replans": int(cfg["max_replans"]),
        "plan_path": "",
        "plan_base_rev": base_rev or _current_head(root),
        "owned_files": [],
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
    save_state(root, norm_role, tid, state)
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
    if fails >= PLAN_TRIGGER_FAILS:
        return True, f"review_fails={fails}"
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
) -> str:
    """Build the read-only Planner Packet forbidding commit/selfcheck/PR mutations."""
    lines = [
        f"# Orchestrator {phase.title()} Packet · {run_id} · {instance} ({role})",
        "",
        f"Task: `{task_id}` - {title}",
        f"Host: `{host}`. Model: `{model or '(host default)'}`. Provider: `{provider}`.",
        f"CLI: `{cli}`",
        "",
    ]
    if reason:
        lines += [f"Trigger: {reason}", ""]
    lines += [
        "## Read-only constraints",
        "- Produce a plan handoff packet only. Do NOT commit, self-check, open a PR, or edit code.",
        "- Inspect only the files needed to name concrete paths, symbols, steps, and tests.",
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
) -> str:
    """Build a compact Executor Packet injecting the frozen plan verbatim."""
    lines = [
        f"# Orchestrator Execute Packet · {run_id} · {instance} ({role})",
        "",
        f"Task: `{task_id}` - {title}",
        f"Host: `{host}`. Model: `{model or '(host default)'}`. Provider: `{provider}`.",
        f"CLI: `{cli}`",
        "",
    ]
    if returned:
        lines += list(returned)
    if retry_delta:
        lines += list(retry_delta)
    if owned_files:
        lines += [
            "## Files you own (do not touch any other)",
            "```text",
            *[f"- {path}" for path in owned_files],
            "```",
            "",
        ]
    lines += [
        "## Frozen plan",
        (plan_text or "").strip(),
        "",
        "## Execute",
        "```sh",
        f"teamwork branch start --agent {instance} --task {task_id} --worktree",
        f"teamwork commit --role {role} --task {task_id} --type feat --area <area> \\",
        "    --goal '<goal>' --deliverable '<files>' --why '<why>' --status '<status>' \\",
        "    --result '<cmd @<sha> -> result>' --paths <p1>,<p2>",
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


def _extract_json_usage(log_text: str) -> tuple[int, int, float, bool]:
    in_tok = 0
    out_tok = 0
    cost = 0.0
    found = False
    for line in log_text.splitlines():
        stripped = line.strip()
        if not stripped.startswith("{"):
            continue
        try:
            payload = json.loads(stripped)
        except ValueError:
            continue
        if not isinstance(payload, dict):
            continue
        usage = payload.get("usage")
        candidates = [payload]
        if isinstance(usage, dict):
            candidates.append(usage)
        for obj in candidates:
            for key in _JSON_INPUT_KEYS:
                if (
                    key in obj
                    and isinstance(obj[key], (int, float))
                    and not isinstance(obj[key], bool)
                ):
                    in_tok += max(int(obj[key]), 0)
                    found = True
            for key in _JSON_OUTPUT_KEYS:
                if (
                    key in obj
                    and isinstance(obj[key], (int, float))
                    and not isinstance(obj[key], bool)
                ):
                    out_tok += max(int(obj[key]), 0)
                    found = True
            for key in _JSON_COST_KEYS:
                if (
                    key in obj
                    and isinstance(obj[key], (int, float))
                    and not isinstance(obj[key], bool)
                ):
                    cost += max(float(obj[key]), 0.0)
                    found = True
    return in_tok, out_tok, cost, found


def estimate_tokens_and_cost(packet_bytes: int, log_text: str) -> dict[str, Any]:
    """Extract token/USD usage from CLI output, falling back to a marked byte estimate."""
    in_tok, out_tok, cost, found = _extract_json_usage(log_text or "")
    if not found:
        for match in _TEXT_TOKENS_RE.finditer(log_text or ""):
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
    log_bytes = len((log_text or "").encode("utf-8"))
    if found:
        return {
            "packet_bytes": max(int(packet_bytes), 0),
            "log_bytes": log_bytes,
            "input_tokens": in_tok,
            "output_tokens": out_tok,
            "total_tokens": in_tok + out_tok,
            "cost_usd": round(cost, 6),
            "tokens_estimated": False,
        }
    est_in = max(int(packet_bytes) // 4, 0)
    est_out = max(log_bytes // 4, 0)
    return {
        "packet_bytes": max(int(packet_bytes), 0),
        "log_bytes": log_bytes,
        "input_tokens": est_in,
        "output_tokens": est_out,
        "total_tokens": est_in + est_out,
        "cost_usd": 0.0,
        "tokens_estimated": True,
    }


def aggregate_lane_spend(root: Path) -> dict[str, Any]:
    """Sum recorded lane byte, token, and USD telemetry under ``Runtime/Lanes``."""
    base = root / DIR_RUNTIME / "Lanes"
    totals = {
        "runs": 0,
        "packet_bytes": 0,
        "log_bytes": 0,
        "input_tokens": 0,
        "output_tokens": 0,
        "total_tokens": 0,
        "cost_usd": 0.0,
    }
    if not base.is_dir():
        return totals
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
        totals["packet_bytes"] += max(int(data.get("packet_bytes") or 0), 0)
        totals["log_bytes"] += max(int(data.get("log_bytes") or 0), 0)
        in_tok = max(int(data.get("input_tokens") or 0), 0)
        out_tok = max(int(data.get("output_tokens") or 0), 0)
        totals["input_tokens"] += in_tok
        totals["output_tokens"] += out_tok
        totals["total_tokens"] += max(int(data.get("total_tokens") or (in_tok + out_tok)), 0)
        totals["cost_usd"] += max(float(data.get("cost_usd") or 0.0), 0.0)
    totals["cost_usd"] = round(totals["cost_usd"], 6)
    return totals
