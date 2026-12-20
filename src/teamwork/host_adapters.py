"""Universal agent-harness registry, launcher builders, config readers, and skill sync.

This module stays leaf-safe (no imports of ``engine``, ``lanes``, ``orchestrator``,
``deploy``, or ``commands.*``) so host detection, CLI argv generation, model discovery,
and cross-harness skill installation share one source of truth without import cycles.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import tomllib
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .io import atomic_write
from .resources import skill_root

BUNDLE_ENTRIES: tuple[str, ...] = (
    "SKILL.md",
    "AGENTS.md",
    "roles",
    "references",
    "templates",
    "scripts",
    "src",
    "extensions",
)
IGNORED_DIR_NAMES: frozenset[str] = frozenset(
    {"__pycache__", ".pytest_cache", ".mypy_cache", ".ruff_cache", ".git"}
)
IGNORED_FILE_NAMES: frozenset[str] = frozenset({".DS_Store"})
IGNORED_SUFFIXES: frozenset[str] = frozenset({".pyc", ".pyo"})

SKILL_NAME_RE = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")
MAX_SKILL_NAME_LEN = 64
MAX_SKILL_DESC_LEN = 1024
MAX_SKILL_BODY_BYTES = 38000

BRIDGE_BEGIN = "<!-- BEGIN teamwork -->"
BRIDGE_END = "<!-- END teamwork -->"


@dataclass(frozen=True)
class HarnessSpec:
    name: str
    display_name: str
    aliases: tuple[str, ...] = ()
    env_markers: tuple[str, ...] = ()
    binaries: tuple[str, ...] = ()
    model_env_vars: tuple[str, ...] = ()
    supports_cli_model: bool = False
    preserves_provider_prefix: bool = False
    project_skill_dirs: tuple[str, ...] = (".agents/skills",)
    user_skill_dirs: tuple[str, ...] = (".agents/skills",)
    user_home_env: str = ""
    native_agents_md: bool = True
    rule_bridge_path: str = ""


HARNESS_SPECS: tuple[HarnessSpec, ...] = (
    HarnessSpec(
        name="pi",
        display_name="Pi",
        env_markers=("PI_SESSION_ID", "PI_PROVIDER", "PI_MODEL"),
        binaries=("pi",),
        model_env_vars=("PI_MODEL",),
        supports_cli_model=True,
        project_skill_dirs=(".agents/skills", ".pi/skills"),
        user_skill_dirs=(".pi/agent/skills", ".agents/skills"),
    ),
    HarnessSpec(
        name="claude",
        display_name="Claude Code",
        aliases=("claude-code", "claude code", "claudecode"),
        env_markers=(
            "CLAUDECODE",
            "CLAUDE_CODE_ENTRYPOINT",
            "CLAUDE_SESSION_ID",
            "ANTHROPIC_MODEL",
        ),
        binaries=("claude",),
        model_env_vars=("ANTHROPIC_MODEL",),
        supports_cli_model=True,
        project_skill_dirs=(".claude/skills", ".agents/skills"),
        user_skill_dirs=(".claude/skills", ".agents/skills"),
        native_agents_md=False,
        rule_bridge_path="CLAUDE.md",
    ),
    HarnessSpec(
        name="opencode",
        display_name="opencode",
        aliases=("open-code",),
        env_markers=("OPENCODE_CONFIG", "OPENCODE_MODEL", "OPENCODE_SESSION", "OPENCODE"),
        binaries=("opencode",),
        model_env_vars=("OPENCODE_MODEL",),
        supports_cli_model=True,
        preserves_provider_prefix=True,
        project_skill_dirs=(".agents/skills", ".opencode/skills"),
        user_skill_dirs=(".config/opencode/skills", ".agents/skills"),
    ),
    HarnessSpec(
        name="codex",
        display_name="Codex",
        aliases=("openai-codex",),
        env_markers=(
            "CODEX_HOME",
            "CODEX_MODEL",
            "CODEX_THREAD_ID",
            "CODEX_SANDBOX",
            "OPENAI_MODEL",
        ),
        binaries=("codex",),
        model_env_vars=("CODEX_MODEL", "OPENAI_MODEL"),
        supports_cli_model=True,
        project_skill_dirs=(".agents/skills", ".codex/skills"),
        user_skill_dirs=(".codex/skills", ".agents/skills"),
        user_home_env="CODEX_HOME",
    ),
    HarnessSpec(
        name="cursor",
        display_name="Cursor",
        aliases=("cursor-agent", "cursor_agent", "cursor cli"),
        env_markers=("CURSOR_TRACE_ID", "CURSOR_MODEL", "CURSOR_AGENT"),
        binaries=("cursor-agent", "agent"),
        model_env_vars=("CURSOR_MODEL",),
        supports_cli_model=False,
        project_skill_dirs=(".cursor/skills", ".agents/skills"),
        user_skill_dirs=(".cursor/skills", ".agents/skills"),
        rule_bridge_path=".cursor/rules/teamwork.mdc",
    ),
    HarnessSpec(
        name="gemini",
        display_name="Gemini CLI",
        aliases=("gemini-cli", "gemini cli"),
        env_markers=("GEMINI_CLI", "GEMINI_MODEL"),
        binaries=("gemini",),
        model_env_vars=("GEMINI_MODEL",),
        supports_cli_model=True,
        project_skill_dirs=(".agents/skills", ".gemini/skills"),
        user_skill_dirs=(".gemini/skills", ".agents/skills"),
    ),
    HarnessSpec(
        name="antigravity",
        display_name="Antigravity",
        aliases=("agy", "google-antigravity"),
        env_markers=(
            "ANTIGRAVITY_APP_DATA_DIR",
            "ANTIGRAVITY_CLI",
            "AGY_MODEL",
            "AGY_EXECUTOR_MODEL",
        ),
        binaries=("agy",),
        model_env_vars=("AGY_MODEL", "AGY_EXECUTOR_MODEL"),
        supports_cli_model=True,
        project_skill_dirs=(".agents/skills", ".gemini/skills"),
        user_skill_dirs=(".gemini/skills", ".agents/skills"),
    ),
    HarnessSpec(
        name="aider",
        display_name="Aider",
        env_markers=("AIDER_MODEL", "AIDER_CONF"),
        binaries=("aider",),
        model_env_vars=("AIDER_MODEL",),
        supports_cli_model=True,
        project_skill_dirs=(".agents/skills",),
        user_skill_dirs=(".agents/skills",),
    ),
    HarnessSpec(
        name="grok",
        display_name="Grok Build",
        aliases=("grok-build", "grok_build", "grok build", "grokbuild", "xai", "xai-grok"),
        env_markers=(
            "GROK_BUILD",
            "GROK_HOME",
            "GROK_MODEL",
            "GROK_EXECUTOR_MODEL",
            "GROK_SESSION_ID",
        ),
        binaries=("grok", "grok-build"),
        model_env_vars=("GROK_MODEL", "GROK_EXECUTOR_MODEL"),
        supports_cli_model=True,
        project_skill_dirs=(".grok/skills", ".agents/skills"),
        user_skill_dirs=(".grok/skills", ".agents/skills"),
        user_home_env="GROK_HOME",
    ),
    HarnessSpec(
        name="dsh",
        display_name="DeepSeek Harness",
        aliases=("deepseek-harness", "deepseek_harness", "deepseek harness"),
        env_markers=(
            "DSH_HOME",
            "DSH_PROFILE",
            "DSH_MODEL",
            "DSH_EXECUTOR_MODEL",
            "DSH_SESSION_ID",
        ),
        binaries=("dsh",),
        model_env_vars=("DSH_MODEL", "DSH_EXECUTOR_MODEL"),
        supports_cli_model=False,
        project_skill_dirs=(".agents/skills", ".dsh/skills"),
        user_skill_dirs=(".dsh/skills", ".agents/skills"),
        user_home_env="DSH_HOME",
    ),
    HarnessSpec(
        name="goose",
        display_name="Goose",
        aliases=("block-goose",),
        env_markers=("GOOSE_MODEL", "GOOSE_PROVIDER", "GOOSE_SESSION_ID"),
        binaries=("goose",),
        model_env_vars=("GOOSE_MODEL",),
        supports_cli_model=True,
        project_skill_dirs=(".goose/skills", ".agents/skills"),
        user_skill_dirs=(".config/goose/skills", ".agents/skills"),
    ),
    HarnessSpec(
        name="qwen",
        display_name="Qwen Code",
        aliases=("qwen-code", "qwen_code", "qwen code"),
        env_markers=("QWEN_CODE", "QWEN_MODEL"),
        binaries=("qwen",),
        model_env_vars=("QWEN_MODEL",),
        supports_cli_model=True,
        project_skill_dirs=(".qwen/skills", ".agents/skills"),
        user_skill_dirs=(".qwen/skills", ".agents/skills"),
    ),
    HarnessSpec(
        name="amp",
        display_name="Amp",
        aliases=("ampcode", "sourcegraph-amp"),
        env_markers=("AMP_THREAD_ID", "AMP_MODEL", "AMP_URL"),
        binaries=("amp",),
        model_env_vars=("AMP_MODEL",),
        supports_cli_model=False,
        project_skill_dirs=(".agents/skills",),
        user_skill_dirs=(".config/agents/skills", ".agents/skills"),
    ),
    HarnessSpec(
        name="droid",
        display_name="Droid",
        aliases=("factory", "factory-droid"),
        env_markers=("DROID_MODEL", "FACTORY_MODEL"),
        binaries=("droid",),
        model_env_vars=("DROID_MODEL",),
        supports_cli_model=True,
        project_skill_dirs=(".factory/skills", ".agents/skills"),
        user_skill_dirs=(".factory/skills", ".agents/skills"),
    ),
    HarnessSpec(
        name="kiro",
        display_name="Kiro",
        aliases=("kiro-cli", "kiro_cli"),
        env_markers=("KIRO_MODEL", "KIRO_SESSION_ID"),
        binaries=("kiro-cli", "kiro"),
        model_env_vars=("KIRO_MODEL",),
        supports_cli_model=False,
        project_skill_dirs=(".kiro/skills", ".agents/skills"),
        user_skill_dirs=(".kiro/skills", ".agents/skills"),
    ),
    HarnessSpec(
        name="copilot",
        display_name="Copilot CLI",
        aliases=("github-copilot", "gh-copilot", "copilot-cli"),
        env_markers=("COPILOT_MODEL", "GH_COPILOT_MODEL"),
        binaries=("copilot",),
        model_env_vars=("COPILOT_MODEL",),
        supports_cli_model=True,
        project_skill_dirs=(".github/skills", ".agents/skills"),
        user_skill_dirs=(".copilot/skills", ".agents/skills"),
        rule_bridge_path=".github/copilot-instructions.md",
    ),
    HarnessSpec(
        name="windsurf",
        display_name="Windsurf",
        aliases=("codeium",),
        env_markers=("WINDSURF_MODEL", "CODEIUM_ENV"),
        binaries=(),
        model_env_vars=("WINDSURF_MODEL",),
        supports_cli_model=False,
        project_skill_dirs=(".windsurf/skills", ".agents/skills"),
        user_skill_dirs=(".codeium/windsurf/skills", ".agents/skills"),
        rule_bridge_path=".windsurfrules",
    ),
    HarnessSpec(
        name="cline",
        display_name="Cline",
        env_markers=("CLINE_MODEL", "CLINE_VERSION"),
        binaries=(),
        model_env_vars=("CLINE_MODEL",),
        supports_cli_model=False,
        project_skill_dirs=(".cline/skills", ".agents/skills"),
        user_skill_dirs=(".cline/skills", ".agents/skills"),
        rule_bridge_path=".clinerules",
    ),
    HarnessSpec(
        name="roo",
        display_name="Roo Code",
        aliases=("roo-code", "roo_code", "roo code"),
        env_markers=("ROO_MODEL", "ROO_CODE"),
        binaries=(),
        model_env_vars=("ROO_MODEL",),
        supports_cli_model=False,
        project_skill_dirs=(".roo/skills", ".agents/skills"),
        user_skill_dirs=(".roo/skills", ".agents/skills"),
        rule_bridge_path=".roo/rules/teamwork.md",
    ),
    HarnessSpec(
        name="generic",
        display_name="Generic",
        aliases=("agents", "standard"),
        env_markers=(),
        binaries=(),
        model_env_vars=(),
        supports_cli_model=False,
        project_skill_dirs=(".agents/skills",),
        user_skill_dirs=(".agents/skills",),
    ),
)

HARNESS_BY_NAME: dict[str, HarnessSpec] = {spec.name: spec for spec in HARNESS_SPECS}

_ALIAS_MAP: dict[str, str] = {}
for _spec in HARNESS_SPECS:
    _ALIAS_MAP[_spec.name] = _spec.name
    for _alias in _spec.aliases:
        _low = _alias.strip().lower()
        _ALIAS_MAP[_low] = _spec.name
        _ALIAS_MAP[re.sub(r"[\s_]+", "-", _low)] = _spec.name


def normalize_host(raw: str) -> str:
    """Map harness aliases (including spaced/underscored names) to canonical ids."""
    cleaned = (raw or "").strip().lower()
    if not cleaned:
        return ""
    if cleaned in _ALIAS_MAP:
        return _ALIAS_MAP[cleaned]
    collapsed = re.sub(r"[\s_]+", "-", cleaned)
    if collapsed in _ALIAS_MAP:
        return _ALIAS_MAP[collapsed]
    return cleaned


def get_spec(host: str) -> HarnessSpec | None:
    """Return the registered :class:`HarnessSpec` for ``host`` or its alias."""
    return HARNESS_BY_NAME.get(normalize_host(host))


def agent_host_markers() -> dict[str, tuple[str, ...]]:
    """Environment-marker table used by host auto-detection."""
    markers = {spec.name: spec.env_markers for spec in HARNESS_SPECS if spec.name != "generic"}
    markers["unknown"] = ()
    return markers


def host_scoped_model_vars() -> dict[str, tuple[str, ...]]:
    """Per-host model environment variable priority map."""
    return {spec.name: spec.model_env_vars for spec in HARNESS_SPECS if spec.model_env_vars}


def host_model_vars() -> tuple[str, ...]:
    """Ordered tuple of global and host-scoped model override variables."""
    ordered: list[str] = [
        "TEAMWORK_MODEL_STRONG",
        "AGY_MODEL",
        "AIDER_MODEL",
        "ANTHROPIC_MODEL",
        "PI_MODEL",
        "OPENCODE_MODEL",
        "CODEX_MODEL",
        "CURSOR_MODEL",
        "GEMINI_MODEL",
        "OPENAI_MODEL",
    ]
    for spec in HARNESS_SPECS:
        for var in spec.model_env_vars:
            if var not in ordered:
                ordered.append(var)
    return tuple(ordered)


def default_host_binaries() -> dict[str, str]:
    """Primary CLI binary map for all CLI-bearing harnesses plus common aliases."""
    binaries: dict[str, str] = {}
    for spec in HARNESS_SPECS:
        if spec.binaries:
            binaries[spec.name] = spec.binaries[0]
    binaries["agy"] = "agy"
    binaries["grok-build"] = "grok"
    binaries["deepseek-harness"] = "dsh"
    binaries["qwen-code"] = "qwen"
    binaries["kiro-cli"] = "kiro-cli"
    return binaries


def resolve_host_binary(
    host: str,
    *,
    which: Callable[[str], str | None] = shutil.which,
    binary_map: Mapping[str, str] | None = None,
) -> str | None:
    """Resolve the first available binary for ``host``, honoring caller overrides."""
    raw = (host or "").strip().lower()
    norm = normalize_host(raw)
    candidates: list[str] = []
    if binary_map is not None:
        for key in (raw, norm):
            entry = binary_map.get(key)
            if entry and entry not in candidates:
                candidates.append(entry)
    spec = HARNESS_BY_NAME.get(norm)
    if spec is not None:
        for entry in spec.binaries:
            if entry and entry not in candidates:
                candidates.append(entry)
    for candidate in candidates:
        found = which(candidate)
        if found:
            return found
    return None


def supports_cli_model(host: str) -> bool:
    """Whether the built-in CLI launcher accepts a ``--model`` argument."""
    spec = get_spec(host)
    return bool(spec and spec.supports_cli_model)


def preserves_provider_prefix(host: str) -> bool:
    """Whether ``provider/model`` must stay intact when passed to the CLI."""
    spec = get_spec(host)
    return bool(spec and spec.preserves_provider_prefix)


def build_host_argv(
    host: str,
    binary: str,
    prompt: str,
    model: str,
    provider: str,
    session: str,
) -> list[str]:
    """Build the headless CLI invocation argv for any registered harness."""
    norm = normalize_host(host)
    if norm == "pi":
        argv = [binary, "-p"]
        argv += ["--session-id", session] if session else ["--no-session"]
        if model:
            if provider:
                argv += ["--provider", provider]
            argv += ["--model", model]
        return argv + [prompt]
    if norm in ("codex", "droid"):
        argv = [binary, "exec"]
        if model:
            argv += ["--model", model]
        return argv + [prompt]
    if norm == "opencode":
        argv = [binary, "run"]
        if model:
            argv += ["--model", model]
        return argv + [prompt]
    if norm == "cursor":
        return [binary, "-p", prompt]
    if norm == "aider":
        argv = [binary, "--message", prompt, "--yes-always", "--no-auto-commits"]
        if model:
            argv += ["--model", model]
        return argv
    if norm == "grok":
        argv = [binary, "-p"]
        if model:
            argv += ["--model", model]
        if session:
            argv += ["-s", session]
        return argv + [prompt]
    if norm == "dsh":
        argv = [binary, "--profile", "headless"]
        if session:
            argv += ["--session-id", session]
        return argv + [prompt]
    if norm == "goose":
        argv = [binary, "run"]
        argv += ["--session-id", session] if session else ["--no-session"]
        if model:
            if provider:
                argv += ["--provider", provider]
            argv += ["--model", model]
        return argv + ["-t", prompt]
    if norm == "amp":
        return [binary, "-x", prompt]
    if norm == "kiro":
        return [binary, "chat", "--no-interactive", prompt]
    argv = [binary, "-p"]
    if model:
        argv += ["--model", model]
    return argv + [prompt]


def _strip_jsonc_comments(text: str) -> str:
    out: list[str] = []
    i = 0
    n = len(text)
    in_string = False
    escaped = False
    while i < n:
        ch = text[i]
        nxt = text[i + 1] if i + 1 < n else ""
        if in_string:
            out.append(ch)
            if escaped:
                escaped = False
            elif ch == "\\":
                escaped = True
            elif ch == '"':
                in_string = False
            i += 1
            continue
        if ch == '"':
            in_string = True
            out.append(ch)
            i += 1
            continue
        if ch == "/" and nxt == "/":
            i += 2
            while i < n and text[i] != "\n":
                i += 1
            continue
        if ch == "/" and nxt == "*":
            i += 2
            while i + 1 < n and not (text[i] == "*" and text[i + 1] == "/"):
                if text[i] == "\n":
                    out.append("\n")
                i += 1
            i += 2
            continue
        out.append(ch)
        i += 1
    return "".join(out)


def _strip_trailing_commas(text: str) -> str:
    out: list[str] = []
    i = 0
    n = len(text)
    in_string = False
    escaped = False
    while i < n:
        ch = text[i]
        if in_string:
            out.append(ch)
            if escaped:
                escaped = False
            elif ch == "\\":
                escaped = True
            elif ch == '"':
                in_string = False
            i += 1
            continue
        if ch == '"':
            in_string = True
            out.append(ch)
            i += 1
            continue
        if ch == ",":
            j = i + 1
            while j < n and text[j] in " \t\r\n":
                j += 1
            if j < n and text[j] in "}]":
                i += 1
                continue
        out.append(ch)
        i += 1
    return "".join(out)


def read_jsonc_dict(path: Path) -> dict[str, Any]:
    """Read a JSON or JSONC file (comments and trailing commas), returning ``{}`` on error."""
    if not path.is_file():
        return {}
    try:
        raw = path.read_text(encoding="utf-8")
        cleaned = _strip_trailing_commas(_strip_jsonc_comments(raw))
        data = json.loads(cleaned)
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def read_toml_dict(path: Path) -> dict[str, Any]:
    """Read a TOML config file using stdlib ``tomllib``, returning ``{}`` on error."""
    if not path.is_file():
        return {}
    try:
        data = tomllib.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def _parse_frontmatter(text: str) -> tuple[dict[str, str], str] | None:
    normalized = text.replace("\r\n", "\n")
    if not normalized.startswith("---\n"):
        return None
    end = normalized.find("\n---\n", 4)
    if end == -1:
        if normalized.endswith("\n---"):
            end = len(normalized) - 4
            body = ""
        else:
            return None
    else:
        body = normalized[end + 5 :]
    raw_block = normalized[4:end]
    fields: dict[str, str] = {}
    lines = raw_block.splitlines()
    idx = 0
    while idx < len(lines):
        line = lines[idx]
        if not line.strip() or line.lstrip().startswith("#"):
            idx += 1
            continue
        if line[0] in (" ", "\t") or ":" not in line:
            idx += 1
            continue
        key, _, rest = line.partition(":")
        key = key.strip()
        val = rest.strip()
        if val in ("|", ">", "|-", ">-"):
            folded: list[str] = []
            idx += 1
            while idx < len(lines) and (lines[idx].startswith((" ", "\t")) or not lines[idx]):
                folded.append(lines[idx].strip())
                idx += 1
            sep = " " if val.startswith(">") else "\n"
            fields[key] = sep.join(part for part in folded if part).strip()
            continue
        if len(val) >= 2 and val[0] == val[-1] and val[0] in ("'", '"'):
            quote = val[0]
            inner = val[1:-1]
            fields[key] = inner.replace("''", "'") if quote == "'" else inner
        else:
            fields[key] = val
        idx += 1
    return fields, body


def validate_skill_frontmatter(skill_md: Path, *, expected_name: str | None = None) -> list[str]:
    """Validate an open Agent Skills ``SKILL.md`` manifest."""
    problems: list[str] = []
    if not skill_md.is_file():
        return [f"missing manifest: {skill_md}"]
    try:
        text = skill_md.read_text(encoding="utf-8")
    except OSError as exc:
        return [f"unreadable manifest {skill_md}: {exc}"]
    parsed = _parse_frontmatter(text)
    if parsed is None:
        return [f"missing or unclosed YAML frontmatter in {skill_md}"]
    fields, body = parsed
    name = fields.get("name", "").strip()
    description = fields.get("description", "").strip()
    expected = skill_md.parent.name if expected_name is None else expected_name
    if not name:
        problems.append(f"{skill_md}: frontmatter missing 'name'")
    else:
        if len(name) > MAX_SKILL_NAME_LEN:
            problems.append(f"{skill_md}: skill name exceeds {MAX_SKILL_NAME_LEN} chars")
        if not SKILL_NAME_RE.fullmatch(name):
            problems.append(f"{skill_md}: invalid skill name {name!r}")
        if name != expected:
            problems.append(f"{skill_md}: name {name!r} does not match directory {expected!r}")
    if not description:
        problems.append(f"{skill_md}: frontmatter missing 'description'")
    elif len(description) > MAX_SKILL_DESC_LEN:
        problems.append(f"{skill_md}: description exceeds {MAX_SKILL_DESC_LEN} chars")
    body_bytes = len(body.encode("utf-8"))
    if body_bytes >= MAX_SKILL_BODY_BYTES:
        problems.append(f"{skill_md}: body {body_bytes} B >= {MAX_SKILL_BODY_BYTES} B limit")
    return problems


def _is_ignored_rel(rel: Path) -> bool:
    for part in rel.parts:
        if part in IGNORED_DIR_NAMES:
            return True
    name = rel.name
    if name in IGNORED_FILE_NAMES:
        return True
    return rel.suffix in IGNORED_SUFFIXES


def _iter_bundle_files(root: Path) -> dict[str, Path]:
    files: dict[str, Path] = {}
    for entry in BUNDLE_ENTRIES:
        target = root / entry
        if target.is_file():
            files[entry] = target
        elif target.is_dir():
            for child in sorted(target.rglob("*")):
                if not child.is_file():
                    continue
                rel = child.relative_to(root)
                if _is_ignored_rel(rel):
                    continue
                files[rel.as_posix()] = child
    return files


def _iter_skill_dir_files(skill_dir: Path) -> dict[str, Path]:
    files: dict[str, Path] = {}
    for child in sorted(skill_dir.rglob("*")):
        if not child.is_file():
            continue
        rel = child.relative_to(skill_dir)
        if _is_ignored_rel(rel):
            continue
        files[rel.as_posix()] = child
    return files


def _discover_companions(source_root: Path) -> dict[str, Path]:
    companions: dict[str, Path] = {}
    for base in (source_root / "skills", source_root / ".agents" / "skills"):
        if not base.is_dir():
            continue
        for child in sorted(base.iterdir()):
            if child.is_dir() and (child / "SKILL.md").is_file():
                if child.name != "tw" and child.name not in companions:
                    companions[child.name] = child
    parent = source_root.parent
    if source_root.name == "tw" and parent.is_dir():
        for child in sorted(parent.iterdir()):
            if (
                child.is_dir()
                and child.name.startswith("tw-")
                and (child / "SKILL.md").is_file()
                and child.name not in companions
            ):
                companions[child.name] = child
    return companions


def _clean_stale_bytecode(target_dir: Path) -> int:
    removed = 0
    if not target_dir.is_dir():
        return 0
    for child in sorted(target_dir.rglob("*"), reverse=True):
        if child.is_file() and (
            child.suffix in IGNORED_SUFFIXES or child.name in IGNORED_FILE_NAMES
        ):
            child.unlink(missing_ok=True)
            removed += 1
        elif child.is_dir() and child.name == "__pycache__":
            shutil.rmtree(child, ignore_errors=True)
            removed += 1
    return removed


def _count_stale_bytecode(target_dir: Path) -> int:
    if not target_dir.is_dir():
        return 0
    count = 0
    for child in target_dir.rglob("*"):
        if child.is_dir() and child.name == "__pycache__":
            count += 1
        elif child.is_file() and child.suffix in IGNORED_SUFFIXES:
            count += 1
    return count


def _sync_file_map(
    files: Mapping[str, Path],
    dest_dir: Path,
    *,
    apply: bool,
) -> dict[str, Any]:
    if not files:
        return {"status": "empty", "missing": 0, "drifted": 0, "copied": 0, "stale_pyc": 0}
    missing: list[str] = []
    drifted: list[str] = []
    copied = 0
    for rel, src in files.items():
        dst = dest_dir / rel
        if not dst.is_file():
            missing.append(rel)
            if apply:
                dst.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(src, dst)
                shutil.copymode(src, dst)
                copied += 1
            continue
        try:
            same = src.read_bytes() == dst.read_bytes()
        except OSError:
            same = False
        if not same:
            drifted.append(rel)
            if apply:
                dst.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(src, dst)
                shutil.copymode(src, dst)
                copied += 1
    stale_pyc = _clean_stale_bytecode(dest_dir) if apply else _count_stale_bytecode(dest_dir)
    if apply:
        status = "synced" if (copied or stale_pyc) else "up-to-date"
    elif missing or drifted or stale_pyc:
        status = "drift"
    else:
        status = "up-to-date"
    return {
        "status": status,
        "files": len(files),
        "missing": len(missing),
        "drifted": len(drifted),
        "copied": copied,
        "stale_pyc": stale_pyc,
    }


def _resolve_targets(
    raw_targets: Sequence[str],
    project_root: Path,
    environ: Mapping[str, str],
) -> list[str]:
    expanded: list[str] = []
    for item in raw_targets:
        for part in str(item).split(","):
            token = part.strip()
            if token:
                expanded.append(token)
    if not expanded:
        expanded = ["auto"]
    if any(tok.lower() == "all" for tok in expanded):
        return [spec.name for spec in HARNESS_SPECS]
    resolved: list[str] = []
    for token in expanded:
        if token.lower() == "auto":
            detected: list[str] = []
            override = normalize_host(environ.get("TEAMWORK_AGENT_HOST", ""))
            if override in HARNESS_BY_NAME:
                detected.append(override)
            for spec in HARNESS_SPECS:
                if spec.name in ("generic", *detected):
                    continue
                if any(environ.get(marker) for marker in spec.env_markers):
                    detected.append(spec.name)
                    continue
                if spec.binaries and resolve_host_binary(spec.name):
                    detected.append(spec.name)
                    continue
                if any(
                    (project_root / rel).is_dir()
                    for rel in spec.project_skill_dirs
                    if rel != ".agents/skills"
                ):
                    detected.append(spec.name)
            if not detected:
                detected = ["generic"]
            for name in detected:
                if name not in resolved:
                    resolved.append(name)
        else:
            norm = normalize_host(token)
            if norm not in resolved:
                resolved.append(norm)
    return resolved


def _user_skill_root(spec: HarnessSpec, home_dir: Path, environ: Mapping[str, str]) -> Path:
    rel = spec.user_skill_dirs[0]
    if spec.user_home_env:
        override = (environ.get(spec.user_home_env) or "").strip()
        if override:
            return Path(override).expanduser() / "skills"
    return home_dir / rel


def _bridge_block(rel_path: str) -> str:
    body = (
        f"{BRIDGE_BEGIN}\n"
        "This repository uses Nidvue Teamwork (`tw`). Read `AGENTS.md` before planning,\n"
        "editing, testing, or reviewing work, and keep the managed block in `AGENTS.md`\n"
        "as the single source of truth.\n"
        f"{BRIDGE_END}\n"
    )
    if rel_path.endswith(".mdc"):
        return "---\ndescription: Nidvue Teamwork rules bridge\nalwaysApply: true\n---\n\n" + body
    return body


def _merge_bridge(existing: str, rel_path: str) -> str:
    block = (
        f"{BRIDGE_BEGIN}\n"
        "This repository uses Nidvue Teamwork (`tw`). Read `AGENTS.md` before planning,\n"
        "editing, testing, or reviewing work, and keep the managed block in `AGENTS.md`\n"
        "as the single source of truth.\n"
        f"{BRIDGE_END}"
    )
    normalized = existing.replace("\r\n", "\n")
    start = normalized.find(BRIDGE_BEGIN)
    end = normalized.find(BRIDGE_END)
    if start != -1 and end != -1 and end >= start:
        tail_idx = end + len(BRIDGE_END)
        updated = normalized[:start] + block + normalized[tail_idx:]
        return updated if updated.endswith("\n") else updated + "\n"
    if not normalized.strip():
        return _bridge_block(rel_path)
    sep = "\n" if normalized.endswith("\n") else "\n\n"
    if not normalized.endswith("\n\n") and sep == "\n":
        sep = "\n\n"
    return normalized + sep + block + "\n"


def _sync_bridge(path: Path, rel_path: str, *, apply: bool) -> dict[str, Any]:
    desired = _merge_bridge(path.read_text(encoding="utf-8") if path.is_file() else "", rel_path)
    current = ""
    if path.is_file():
        try:
            current = path.read_text(encoding="utf-8").replace("\r\n", "\n")
        except OSError:
            current = ""
    if current == desired:
        return {"path": rel_path, "status": "up-to-date"}
    if apply:
        path.parent.mkdir(parents=True, exist_ok=True)
        atomic_write(path, desired)
        return {"path": rel_path, "status": "written"}
    return {"path": rel_path, "status": "drift" if path.is_file() else "missing"}


def _safe_rel_bridge(rel_path: str) -> bool:
    p = Path(rel_path)
    return bool(rel_path) and not p.is_absolute() and ".." not in p.parts


def sync_harnesses(
    project_root: Path,
    *,
    targets: Sequence[str] = ("auto",),
    scope: str = "project",
    home: Path | None = None,
    dest: Path | None = None,
    bridge_rules: bool = False,
    apply: bool = False,
    check: bool = False,
    env: Mapping[str, str] | None = None,
    source_root: Path | None = None,
) -> dict[str, Any]:
    """Plan, apply, or verify ``tw`` plus companion skills and rule bridges across harnesses."""
    if scope not in ("project", "user"):
        raise ValueError(f"invalid scope {scope!r}; expected 'project' or 'user'")
    environ = os.environ if env is None else env
    home_dir = (home or Path.home()).expanduser().resolve()
    proj = project_root.resolve()
    src_root = (source_root or skill_root()).resolve()
    tw_files = _iter_bundle_files(src_root)
    companions = _discover_companions(src_root)

    manifest_errors: list[str] = []
    if (src_root / "SKILL.md").is_file():
        manifest_errors.extend(
            validate_skill_frontmatter(src_root / "SKILL.md", expected_name="tw")
        )
    for comp_dir in companions.values():
        manifest_errors.extend(validate_skill_frontmatter(comp_dir / "SKILL.md"))

    chosen = _resolve_targets(targets, proj, environ)
    dest_groups: dict[str, list[str]] = {}
    bridge_paths: list[str] = []
    for name in chosen:
        spec = HARNESS_BY_NAME.get(name, HARNESS_BY_NAME["generic"])
        if dest is not None:
            skill_base = dest.expanduser().resolve()
        elif scope == "user":
            skill_base = _user_skill_root(spec, home_dir, environ).resolve()
        else:
            skill_base = (proj / spec.project_skill_dirs[0]).resolve()
        key = str(skill_base)
        dest_groups.setdefault(key, [])
        if name not in dest_groups[key]:
            dest_groups[key].append(name)
        if bridge_rules and scope == "project" and spec.rule_bridge_path:
            if (
                _safe_rel_bridge(spec.rule_bridge_path)
                and spec.rule_bridge_path not in bridge_paths
            ):
                bridge_paths.append(spec.rule_bridge_path)

    destinations: list[dict[str, Any]] = []
    has_drift = False
    for raw_base, names in dest_groups.items():
        base = Path(raw_base)
        tw_dest = base / "tw"
        if tw_dest.resolve() == src_root:
            tw_report: dict[str, Any] = {
                "status": "same-source",
                "files": len(tw_files),
                "missing": 0,
                "drifted": 0,
                "copied": 0,
                "stale_pyc": _clean_stale_bytecode(tw_dest)
                if apply
                else _count_stale_bytecode(tw_dest),
            }
        else:
            tw_report = _sync_file_map(tw_files, tw_dest, apply=apply)
        if tw_report["status"] == "drift" or (check and tw_report["stale_pyc"] > 0):
            has_drift = True
        comp_reports: dict[str, dict[str, Any]] = {}
        for comp_name, comp_src in companions.items():
            comp_dest = base / comp_name
            if comp_dest.resolve() == comp_src.resolve():
                rep: dict[str, Any] = {
                    "status": "same-source",
                    "files": len(_iter_skill_dir_files(comp_src)),
                    "missing": 0,
                    "drifted": 0,
                    "copied": 0,
                    "stale_pyc": _clean_stale_bytecode(comp_dest)
                    if apply
                    else _count_stale_bytecode(comp_dest),
                }
            else:
                rep = _sync_file_map(_iter_skill_dir_files(comp_src), comp_dest, apply=apply)
            comp_reports[comp_name] = rep
            if rep["status"] == "drift" or (check and rep["stale_pyc"] > 0):
                has_drift = True
        destinations.append(
            {
                "path": raw_base,
                "harnesses": names,
                "tw": tw_report,
                "companions": comp_reports,
            }
        )

    bridges: list[dict[str, Any]] = []
    for rel in bridge_paths:
        rep = _sync_bridge(proj / rel, rel, apply=apply)
        bridges.append(rep)
        if rep["status"] in ("drift", "missing"):
            has_drift = True

    ok = not manifest_errors and not (check and not apply and has_drift)
    mode = "apply" if apply else ("check" if check else "plan")
    return {
        "ok": ok,
        "kind": "harness",
        "mode": mode,
        "scope": scope,
        "source": str(src_root),
        "targets": chosen,
        "companions": sorted(companions),
        "destinations": destinations,
        "bridges": bridges,
        "manifest_errors": manifest_errors,
        "drift": has_drift,
    }
