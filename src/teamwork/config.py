"""Workspace paths, record names, caps and shared constants.

Everything here is data: changing a constant is the supported way to tune the
workspace, and no module imports the command layer to read it.
"""

from __future__ import annotations

import json
import math
import os
import sys
from collections.abc import Mapping, Sequence
from pathlib import Path

from . import resources as _resources

SKILL_DIR = _resources.skill_root()

ROLES_DIR = _resources.asset("roles")

TEMPLATES_DIR = _resources.asset("templates")

DIR_TEAM_MAP_TPL = "TeamMap.md"

TEAM_ROOT_DIR = ".tw"

LEGACY_TEAM_ROOT_DIR = ".pi/Teamwork"

TEAMS_SUBDIR = "Teams"

DIR_GLOBAL = "Global"

DIR_ROLES = "Roles"

DIR_AGENTS = "Agents"

DIR_RUNTIME = "Runtime"

DIR_RETIRED = "Retired"

DIR_LOCKS = "Locks"

DIR_SLOTS = "Slots"

DIR_ARTIFACTS = "Artifacts"

DIR_REPORTS = "Reports"

DIR_RUNS = "Runs"

DIR_SCRATCH = "Scratch"

DIR_DOCS = ("docs", "Team")

F_SHORT = "ShortTermMemory.md"

F_LONG = "LongTermMemory.md"

F_MEM_ARCHIVE = "ArchivedMemory.md"

F_TASKS = "TaskQueue.md"

F_TASK_ARCHIVE = "TaskArchive.md"

F_ROLE = "Role.md"

F_START = "StartHere.md"

F_WORKLOG = "WorkLog.md"

F_INBOX = "Inbox.md"

F_GLOBAL = "GlobalMemory.md"

F_GLOBAL_ARCHIVE = "GlobalMemoryArchive.md"

F_DISPUTES = "Disputes.md"

F_REDLINES = "RedLines.md"

F_MAP = "TeamMap.md"

F_REVIEWS = "Reviews.md"

F_CRITERIA = "Criteria.md"
F_TESTS = "Tests.md"
F_TESTPLAN = "TestPlan.md"
F_FEATURES = "Features.md"
F_TEAM = "Team.md"

DIR_WORKTREES = "Worktrees"

F_SETTINGS = "Settings.json"

F_REPO_CONFIG = "teamwork.config.json"

DEFAULT_IDENTITY_DOMAIN = "agents.example.com"


def project_root_for_config() -> Path:
    """The project whose ``teamwork.config.json`` this process acts on.

    A lane exports ``TEAMWORK_ROOT=<project>/.tw/Teams/<Team>`` (or legacy
    ``<project>/.pi/Teamwork/Teams/<Team>``); a CLI
    run uses the current checkout. Reading the package's own install directory
    made every adopter inherit this repository's identity and scan route.
    """
    raw = (os.environ.get("TEAMWORK_ROOT") or "").strip()
    if raw:
        root = Path(raw)
        project = root
        if root.parent.name == TEAMS_SUBDIR:
            if len(root.parents) >= 3 and root.parents[1].name == TEAM_ROOT_DIR:
                project = root.parents[2]
            elif (
                len(root.parents) >= 4
                and root.parent.parent.name == "Teamwork"
                and root.parents[2].name == ".pi"
            ):
                project = root.parents[3]
        try:
            Path.cwd().resolve().relative_to(project.resolve())
        except ValueError:
            pass
        else:
            return project
    return Path.cwd()


def repo_config(project: str | Path | None = None) -> dict[str, object]:
    """Read ``teamwork.config.json`` from ``project`` (or the acting project)."""
    path = (Path(project) if project is not None else project_root_for_config()) / F_REPO_CONFIG
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def _repo_config() -> dict[str, object]:
    """Read repo-local overrides; no file, bad JSON or a non-object is a no-op."""
    return repo_config()


_REPO_CONFIG = _repo_config()


def identity_domain_for(
    project: str | Path | None = None,
    repo_data: Mapping[str, object] | None = None,
) -> str:
    """Resolve the active identity domain for ``project`` (env override wins)."""
    override = os.environ.get("TEAMWORK_IDENTITY_DOMAIN")
    if override is not None:
        return override
    data = repo_config(project) if repo_data is None else repo_data
    return str(data.get("identity_domain", DEFAULT_IDENTITY_DOMAIN))


IDENTITY_DOMAIN = identity_domain_for(repo_data=_REPO_CONFIG)

TEST_LAYERS = (
    "goal",
    "requirements",
    "plan",
    "tech",
    "release",
    "data",
    "process",
    "cost",
    "system",
    "ui",
    "docs",
    "unit",
    "integration",
    "acceptance",
    "security",
    "feature",
)

LAYER_OWNER = {
    "goal": "ceo",
    "requirements": "product-manager",
    "plan": "project-manager",
    "tech": "cto",
    "release": "release-engineer",
    "data": "data-engineer",
    "process": "coo",
    "cost": "cfo",
    "system": "architect",
    "ui": "designer",
    "docs": "technical-writer",
    "unit": "developer",
    "integration": "tester",
    "acceptance": "reviewer",
    "security": "security-auditor",
    "feature": "team-leader",
}

LAYER_WHAT = {
    "goal": "black-box verification that the delivered result meets the user's objective",
    "requirements": "requirement coverage and traceability: every requirement maps to a passing check",
    "plan": "plan integrity: dependency graph, duplicate work, milestone exit criteria",
    "tech": "technology validation: toolchain and dependency upgrades, feasibility spikes, version drills",
    "release": "release tests: reproducible build, CI gates, packaging, upgrade and rollback",
    "data": "data tests: schema and migration correctness, backfill, backup and restore drills",
    "process": "process and automation tests: the documented workflow and tooling actually run",
    "cost": "cost and budget tests: metering, cap enforcement, unit-economics assertions",
    "system": "architecture-conformance tests (boundaries, dependency direction, contract, ADR)",
    "ui": "UI use-case tests (flows, component states, accessibility)",
    "docs": "documentation tests: every documented command and claim is executed as written",
    "unit": "unit tests for the code the Developer wrote",
    "integration": "integration / system / end-to-end tests",
    "acceptance": "acceptance tests over every role's output",
    "security": "security tests (auth, input handling, secrets, red lines)",
    "feature": "feature isolation: the slice's diff, its standalone build and its frozen interface",
}

DEFAULT_REQUIRED_LAYERS = ("unit", "integration", "acceptance")

ALL_LAYERS_SENTINEL = "__all__"

LAYER_CELL = {
    "goal": "goal",
    "requirements": "req",
    "plan": "plan",
    "tech": "tech",
    "release": "rel",
    "data": "data",
    "process": "proc",
    "cost": "cost",
    "system": "sys",
    "ui": "ui",
    "docs": "docs",
    "unit": "unit",
    "integration": "int",
    "acceptance": "acc",
    "security": "sec",
    "feature": "feat",
}

TEST_STATUSES = ("pending", "passing", "failing", "na")

F_LEDGER = "Ledger.jsonl"

F_HEAD = "LedgerHead.json"

F_MANIFEST = "AuditManifest.json"

F_AUDITREPORT = "AuditManifest.md"

F_SKILLS = "Skills.md"

F_LESSONS = "Lessons.md"

F_KNOWLEDGE = "Knowledge.md"

KNOWLEDGE_KINDS = ("fact", "experience", "preference", "gotcha", "rule")

KNOWLEDGE_TOPIC_MAX = 120
KNOWLEDGE_STATEMENT_MAX = 500

CONTEXT_ROOT = "ctx://"
CONTEXT_NAMESPACES = ("project", "role", "global")
CONTEXT_NODE_TYPES = ("dir", "doc", "skill", "knowledge", "lesson", "memory", "task")
CONTEXT_CHILD_CAP = 20
CONTEXT_HEADING_CAP = 20
CONTEXT_FIND_LIMIT = 10
CONTEXT_MEMORY_FILES = {"short": F_SHORT, "long": F_LONG, "archive": F_MEM_ARCHIVE}
CONTEXT_MEMORY_LAYERS = ("short", "long", "archive")

SKILLS_DIR = (".agents", "skills")

SKILL_PREFIX = "tw-"

DEFAULT_PROVIDER_LIMITS = {
    "ollama-cloud": 64,
    "deepseek": 2500,
    "openai": 64,
    "anthropic": 64,
    "default": 32,
}

KNOWN_ENV = frozenset(
    {
        "AGY_EXECUTOR_MODEL",
        "AIDER_MODEL",
        "TEAMWORK_AGENT",
        "TEAMWORK_ALLOW_EXPENSIVE",
        "TEAMWORK_EXEC_TOKEN",
        "TEAMWORK_SANDBOX_EXEC_ENV_ALLOWLIST",
        "TEAMWORK_AGENT_HOST",
        "TEAMWORK_ALLOW_FORCE",
        "TEAMWORK_ALLOW_MAIN",
        "TEAMWORK_ARCHIVE_CAP",
        "TEAMWORK_BUS",
        "TEAMWORK_CAPABILITY_KEY",
        "TEAMWORK_CAPABILITY_SECRET",
        "TEAMWORK_CAPABILITY_TOKEN",
        "TEAMWORK_CLI",
        "TEAMWORK_COMMIT_IDENTITY",
        "TEAMWORK_CONTROLPLANE_TOKEN",
        "TEAMWORK_COST_GUARD",
        "TEAMWORK_COST_TOKENS",
        "TEAMWORK_COST_USD",
        "TEAMWORK_DREAM_BUDGET_SECONDS",
        "TEAMWORK_ENFORCE_CAPABILITIES",
        "TEAMWORK_FORGE",
        "TEAMWORK_GIT_TIMEOUT",
        "TEAMWORK_IDENTITY_DOMAIN",
        "TEAMWORK_IMAGE_MODEL",
        "TEAMWORK_IMAGE_PROVIDER",
        "TEAMWORK_LANE",
        "TEAMWORK_LANE_AGENT",
        "TEAMWORK_LANE_CMD",
        "TEAMWORK_LANE_GRACE",
        "TEAMWORK_LANE_ENV_ALLOWLIST",
        "TEAMWORK_LANE_HOST",
        "TEAMWORK_LANE_MINUTES",
        "TEAMWORK_LANE_POLL",
        "TEAMWORK_LEDGER_KEY_ENV",
        "TEAMWORK_LOCK_STALE_SECONDS",
        "TEAMWORK_LOCK_TIMEOUT",
        "TEAMWORK_LOG_LEVEL",
        "TEAMWORK_LONG_CAP",
        "TEAMWORK_MAX_DISPUTE_ROUNDS",
        "TEAMWORK_MAX_EXPENSIVE_RUNS",
        "TEAMWORK_MAX_PLANNER_SHARE",
        "TEAMWORK_MAX_REPLANS",
        "TEAMWORK_MEMORY_ARBITER",
        "TEAMWORK_MEMORY_LEASE_MINUTES",
        "TEAMWORK_MEMORY_STALL_MINUTES",
        "TEAMWORK_MODEL_ALT",
        "TEAMWORK_MODEL_ECONOMY",
        "TEAMWORK_MODEL_EXECUTOR",
        "TEAMWORK_MODEL_PLANNER",
        "TEAMWORK_MODEL_PROVIDER",
        "TEAMWORK_MODEL_STRONG",
        "TEAMWORK_OFFLINE",
        "TEAMWORK_ORCHESTRATOR",
        "TEAMWORK_PI_MANIFEST",
        "TEAMWORK_PLAN_MINUTES",
        "TEAMWORK_PLAN_TOOL_BUDGET",
        "TEAMWORK_POLICY",
        "TEAMWORK_POLICY_ORG",
        "TEAMWORK_POLICY_REPO",
        "TEAMWORK_POSTGRES_DSN",
        "TEAMWORK_PRESET",
        "TEAMWORK_PRIVATE_DOMAINS",
        "TEAMWORK_PROMOTE_MIN_IMPORTANCE",
        "TEAMWORK_PROMOTE_USES",
        "TEAMWORK_PROVIDER",
        "TEAMWORK_PROVIDER_LIMITS",
        "TEAMWORK_READYZ_UNAUTHENTICATED",
        "TEAMWORK_REDIS_URL",
        "TEAMWORK_REQUIRE_WEBHOOK_TIMESTAMP",
        "TEAMWORK_REVIEW_FAIL_LIMIT",
        "TEAMWORK_REVIEW_LEASE_MINUTES",
        "TEAMWORK_ROOT",
        "TEAMWORK_SANDBOX",
        "TEAMWORK_SANDBOX_MODE",
        "TEAMWORK_SHORT_CAP",
        "TEAMWORK_SKILL_DIR",
        "TEAMWORK_SKIP_GIT_CHECK",
        "TEAMWORK_SKIP_HOOKS",
        "TEAMWORK_SLO_MERGE_STALL_HOURS",
        "TEAMWORK_SLO_REVIEW_P90_MINUTES",
        "TEAMWORK_SLO_REWORK_RATE",
        "TEAMWORK_SLOT_TTL_MINUTES",
        "TEAMWORK_STALE_AFTER_DAYS",
        "TEAMWORK_STALE_DAYS",
        "TEAMWORK_STAR_ONCE",
        "TEAMWORK_TEAM",
        "TEAMWORK_TERMINATE_GRACE",
        "TEAMWORK_TRUSTED_PROXIES",
        "TEAMWORK_UI",
        "TEAMWORK_WEBHOOK_KEY",
        "TEAMWORK_WIKI_BUDGET_BYTES",
        "TEAMWORK_WIKI_MAX_PAGES",
        "AMP_MODEL",
        "AMP_THREAD_ID",
        "AMP_URL",
        "CLAUDE_SESSION_ID",
        "CLINE_MODEL",
        "CLINE_VERSION",
        "CODEIUM_ENV",
        "CODEX_SANDBOX",
        "CODEX_THREAD_ID",
        "COPILOT_MODEL",
        "CURSOR_AGENT",
        "DROID_MODEL",
        "DSH_EXECUTOR_MODEL",
        "DSH_HOME",
        "DSH_MODEL",
        "DSH_PROFILE",
        "DSH_SESSION_ID",
        "FACTORY_MODEL",
        "GH_COPILOT_MODEL",
        "GOOSE_MODEL",
        "GOOSE_PROVIDER",
        "GOOSE_SESSION_ID",
        "GROK_BUILD",
        "GROK_EXECUTOR_MODEL",
        "GROK_HOME",
        "GROK_MODEL",
        "GROK_SESSION_ID",
        "KIRO_MODEL",
        "KIRO_SESSION_ID",
        "OPENCODE",
        "QWEN_CODE",
        "QWEN_MODEL",
        "ROO_CODE",
        "ROO_MODEL",
        "TEAMWORK_SESSION_FILE",
        "TEAMWORK_SESSION_ID",
        "WINDSURF_MODEL",
    }
)


ENV_ERRORS: list[dict[str, str]] = []


def _is_config_or_doctor_cli(argv: Sequence[str]) -> bool:
    """Return True when argv invokes ``config check``, ``config show``, or ``doctor``."""
    idx = 0
    total = len(argv)
    while idx < total:
        token = argv[idx]
        if token in ("--project", "--team"):
            idx += 2
            continue
        if token.startswith(("--project=", "--team=")):
            idx += 1
            continue
        break
    if idx >= total:
        return False
    command = argv[idx]
    if command == "doctor":
        return True
    if command != "config":
        return False
    idx += 1
    while idx < total:
        token = argv[idx]
        if token in ("--project", "--team"):
            idx += 2
            continue
        if token.startswith(("--project=", "--team=")):
            idx += 1
            continue
        return token in ("check", "show")
    return False


_DEFER_ENV_ERRORS = _is_config_or_doctor_cli(sys.argv[1:])


def _record_or_exit(name: str, message: str, *, defer: bool) -> None:
    if defer:
        ENV_ERRORS.append({"name": name, "error": message})
        return
    sys.stderr.write(f"teamwork.py: error: {message}\n")
    raise SystemExit(2) from None


def _validate_range_impl(
    name: str,
    raw: str,
    minimum: int,
    maximum: int | None = None,
    allowed: tuple[str, ...] | None = None,
    *,
    defer: bool = False,
) -> int | str | None:
    text = raw.strip()
    if allowed is not None:
        if text not in allowed:
            _record_or_exit(
                name,
                f"{name} must be one of {', '.join(allowed)}, got {text!r}",
                defer=defer,
            )
            return None
        return text
    try:
        value = int(text)
    except ValueError:
        _record_or_exit(name, f"{name} must be an integer, got {text!r}", defer=defer)
        return None
    if value < minimum:
        _record_or_exit(name, f"{name} must be at least {minimum}, got {value}", defer=defer)
        return None
    if maximum is not None and value > maximum:
        _record_or_exit(name, f"{name} must be at most {maximum}, got {value}", defer=defer)
        return None
    return value


def validate_range(
    name: str,
    raw: str,
    minimum: int,
    maximum: int | None = None,
    allowed: tuple[str, ...] | None = None,
) -> int | str:
    """Parse one raw config value, returning an int or an allowed enum string.

    A malformed, out-of-range or unknown value prints one line naming the
    variable and exits 2 (usage), the same failure shape as ``_env_int``.
    """
    parsed = _validate_range_impl(name, raw, minimum, maximum, allowed, defer=False)
    assert parsed is not None
    return parsed


def _env_int(
    name: str,
    default: int,
    minimum: int = 1,
    maximum: int | None = None,
    *,
    _defer: bool = False,
) -> int:
    """Read an integer from the environment, or fail as a usage error.

    A malformed value used to raise ``ValueError`` while this module was still
    being imported, so every command died with a traceback that named neither
    the variable nor a fix (M19 engine audit, finding 5). The failure is now one
    line naming the variable and exit 2 (usage). A blank value counts as unset;
    a value below ``minimum`` or above ``maximum`` is refused by name. All
    shipped numeric settings are TTLs, caps, budgets or thresholds, so the
    default lower bound is one.
    """
    raw = os.environ.get(name, "").strip()
    if not raw:
        return default
    parsed = _validate_range_impl(name, raw, minimum, maximum, defer=_defer)
    return default if parsed is None else int(parsed)


def _env_float(
    name: str,
    default: float,
    minimum: float = 0.0,
    maximum: float | None = None,
    *,
    _defer: bool = False,
) -> float:
    """Read a strictly positive finite fractional threshold, or fail as a usage error."""
    raw = os.environ.get(name, "").strip()
    if not raw:
        return default
    try:
        value = float(raw)
    except ValueError:
        _record_or_exit(name, f"{name} must be a number, got {raw!r}", defer=_defer)
        return default
    if not math.isfinite(value):
        _record_or_exit(name, f"{name} must be a finite number, got {raw!r}", defer=_defer)
        return default
    if value <= minimum:
        _record_or_exit(name, f"{name} must be greater than {minimum}, got {value}", defer=_defer)
        return default
    if maximum is not None and value > maximum:
        _record_or_exit(name, f"{name} must be at most {maximum}, got {value}", defer=_defer)
        return default
    return value


def _env_enum(
    name: str,
    default: str,
    allowed: tuple[str, ...],
    *,
    _defer: bool = False,
) -> str:
    raw = os.environ.get(name, "").strip().lower()
    if not raw:
        return default
    parsed = _validate_range_impl(name, raw, 0, allowed=allowed, defer=_defer)
    return default if parsed is None else str(parsed)


SLOT_TTL_MINUTES = _env_int("TEAMWORK_SLOT_TTL_MINUTES", 90, _defer=_DEFER_ENV_ERRORS)

REVIEW_FAIL_LIMIT = _env_int("TEAMWORK_REVIEW_FAIL_LIMIT", 3, _defer=_DEFER_ENV_ERRORS)

REVIEW_LEASE_MINUTES = _env_int("TEAMWORK_REVIEW_LEASE_MINUTES", 20, _defer=_DEFER_ENV_ERRORS)

MEMORY_LEASE_MINUTES = _env_int("TEAMWORK_MEMORY_LEASE_MINUTES", 30, _defer=_DEFER_ENV_ERRORS)

MEMORY_STALL_MINUTES = _env_int("TEAMWORK_MEMORY_STALL_MINUTES", 15, _defer=_DEFER_ENV_ERRORS)

SHORT_CAP = _env_int("TEAMWORK_SHORT_CAP", 24, _defer=_DEFER_ENV_ERRORS)

LONG_CAP = _env_int("TEAMWORK_LONG_CAP", 64, _defer=_DEFER_ENV_ERRORS)

ARCHIVE_CAP = _env_int("TEAMWORK_ARCHIVE_CAP", 256, _defer=_DEFER_ENV_ERRORS)

STALE_DAYS = _env_int("TEAMWORK_STALE_DAYS", 3, _defer=_DEFER_ENV_ERRORS)

PROMOTE_USES = _env_int("TEAMWORK_PROMOTE_USES", 2, _defer=_DEFER_ENV_ERRORS)

PROMOTE_MIN_IMPORTANCE = _env_int("TEAMWORK_PROMOTE_MIN_IMPORTANCE", 2, _defer=_DEFER_ENV_ERRORS)

STALE_AFTER_DAYS = _env_int("TEAMWORK_STALE_AFTER_DAYS", 90, _defer=_DEFER_ENV_ERRORS)

DREAM_BUDGET_SECONDS = _env_int("TEAMWORK_DREAM_BUDGET_SECONDS", 2, _defer=_DEFER_ENV_ERRORS)

WIKI_BUDGET_BYTES = _env_int("TEAMWORK_WIKI_BUDGET_BYTES", 1200, _defer=_DEFER_ENV_ERRORS)

WIKI_MAX_PAGES = _env_int("TEAMWORK_WIKI_MAX_PAGES", 20, _defer=_DEFER_ENV_ERRORS)

TEAMWORK_SLO_REVIEW_P90_MINUTES = _env_int(
    "TEAMWORK_SLO_REVIEW_P90_MINUTES", 15, _defer=_DEFER_ENV_ERRORS
)

TEAMWORK_SLO_MERGE_STALL_HOURS = _env_int(
    "TEAMWORK_SLO_MERGE_STALL_HOURS", 2, _defer=_DEFER_ENV_ERRORS
)

TEAMWORK_SLO_REWORK_RATE = _env_float(
    "TEAMWORK_SLO_REWORK_RATE", 0.30, 0.0, 1.0, _defer=_DEFER_ENV_ERRORS
)

SLO_ENV_KEYS = (
    "TEAMWORK_SLO_REVIEW_P90_MINUTES",
    "TEAMWORK_SLO_MERGE_STALL_HOURS",
    "TEAMWORK_SLO_REWORK_RATE",
)

DOCS = {
    "Project.md": "CEO",
    "Plan.md": "ProjectManager",
    "Board.md": "ProjectManager",
    "Decisions.md": "Architect",
    "Architecture.md": "Architect",
    "Research.md": "ProductManager",
    "Design.md": "Designer",
    "Risks.md": "COO",
    "Costs.md": "CFO",
    "Release.md": "Release Engineer",
    "Archive.md": "CEO",
    "Features.md": "ProjectManager",
}


FEATURE_STATES = ("proposed", "ready", "active", "done", "dropped")

FEATURE_OPEN_STATES = ("ready", "active")

FEATURE_TERMINAL_STATES = ("done", "dropped")

FEATURE_TEAM_LEADER = "team-leader"

FEATURE_SQUAD_ROLES = (
    "data-engineer",
    "designer",
    "developer",
    "technical-writer",
    "tester",
)

INDEPENDENT_LANES = (
    "reviewer",
    "security-auditor",
    "cfo",
)

FEATURE_SHARED_ROLES = (
    "architect",
    "ceo",
    "cfo",
    "coo",
    "cto",
    "project-manager",
    "release-engineer",
    "reviewer",
    "security-auditor",
)

FEATURE_GENERATED_ARTIFACTS = (
    "docs/Team/Archive.md",
    "docs/Team/AuditManifest.json",
    "docs/Team/AuditManifest.md",
    "docs/Team/Board.md",
)

FEATURE_CHECKOUT_STATE = (
    ".pi/",
    ".pytest_cache/",
    ".tw/",
    ".venv/",
    "Runtime/",
    "Scratch/",
    "__pycache__/",
    "build/",
    "dist/",
    "node_modules/",
    "site/",
)

FEATURE_RECORDS_REL = "docs/Team/Features.md"

CODE_DIRS = ("src", "lib", "cmd", "internal", "app", "packages", "crates", "rust")

TEST_HINTS = ("test", "tests", "spec", "specs", "e2e", "integration")

GITIGNORE_LINES = (
    "# --- teamwork: local working state (never commit) ---",
    ".tw/",
    ".pi/",
    "# --- teamwork: scratch and editor noise ---",
    "*.tmp",
    "*.temp",
    "*.bak",
    "*.orig",
    "*.rej",
    "*.swp",
    "*~",
    ".DS_Store",
    "Thumbs.db",
    "# --- teamwork: secrets ---",
    ".env",
    ".env.local",
    ".env.*.local",
    "*.pem",
    "*.key",
    "# --- teamwork: caches / build output (keep them on disk, just uncommitted) ---",
    "__pycache__/",
    "*.py[cod]",
    ".pytest_cache/",
    ".mypy_cache/",
    ".ruff_cache/",
    "node_modules/",
    "dist/",
    "build/",
    "target/",
    ".venv/",
    "venv/",
    "coverage/",
    ".coverage",
)

SCRATCH_DIRS = (DIR_SCRATCH,)

SCRATCH_PATTERNS = ("*.tmp", "*.temp", "*.bak", "*.orig", "*.rej", "*.log")

EVIDENCE_DIRS = (DIR_ARTIFACTS, DIR_REPORTS, DIR_RUNS)

MAX_ROUNDS = _env_int("TEAMWORK_MAX_DISPUTE_ROUNDS", 3, _defer=_DEFER_ENV_ERRORS)

TRIBUNAL = ("ceo", "cto", "cfo")

MEMORY_ARBITER_ROLE = _env_enum(
    "TEAMWORK_MEMORY_ARBITER",
    "cto",
    TRIBUNAL,
    _defer=_DEFER_ENV_ERRORS,
)

ROLE_PARENT = {
    "ceo": None,
    "cto": "ceo",
    "coo": "ceo",
    "cfo": "ceo",
    "product-manager": "ceo",
    "reviewer": "ceo",
    "security-auditor": "ceo",
    "architect": "cto",
    "team-leader": "cto",
    "developer": "cto",
    "tester": "cto",
    "release-engineer": "cto",
    "data-engineer": "cto",
    "project-manager": "coo",
    "designer": "product-manager",
    "technical-writer": "product-manager",
}

ROLE_REPORT_ORDER = (
    "ceo",
    "cto",
    "architect",
    "team-leader",
    "developer",
    "tester",
    "release-engineer",
    "data-engineer",
    "coo",
    "project-manager",
    "product-manager",
    "designer",
    "technical-writer",
    "reviewer",
    "security-auditor",
    "cfo",
)

TRIBUNAL_MIN_SIGNERS = 2

SCAN_OWNER_ROLE = "release-engineer"

DEFAULT_SCAN_ROUTE = (
    (".github/**", "release-engineer"),
    ("scripts/**", "developer"),
    ("src/**", "developer"),
    ("tests/**", "developer"),
    ("docs/**", "technical-writer"),
    ("templates/**", "ceo"),
    ("roles/**", "ceo"),
    ("references/**", "ceo"),
    ("README.md", "designer"),
    ("assets/**", "designer"),
)


def _scan_route(config: Mapping[str, object]) -> tuple[tuple[str, str], ...]:
    """Convert the repo's ordered pairs to the shipped tuple-of-tuples type."""
    raw = config.get("scan_route")
    if not isinstance(raw, list) or not raw:
        return DEFAULT_SCAN_ROUTE
    route: list[tuple[str, str]] = []
    for pair in raw:
        if (
            isinstance(pair, list)
            and len(pair) == 2
            and isinstance(pair[0], str)
            and isinstance(pair[1], str)
        ):
            route.append((pair[0], pair[1]))
        else:
            return DEFAULT_SCAN_ROUTE
    return tuple(route)


def scan_route_for(
    project: str | Path | None = None,
    repo_data: Mapping[str, object] | None = None,
) -> tuple[tuple[str, str], ...]:
    """Resolve the active scan route for ``project``."""
    data = repo_config(project) if repo_data is None else repo_data
    return _scan_route(data)


SCAN_ROUTE = _scan_route(_REPO_CONFIG)


def refresh_repo_config(project: str | Path | None = None) -> dict[str, object]:
    """Reload ``teamwork.config.json`` for ``project`` and refresh module values."""
    global _REPO_CONFIG, IDENTITY_DOMAIN, SCAN_ROUTE
    data = repo_config(project)
    _REPO_CONFIG = data
    IDENTITY_DOMAIN = identity_domain_for(repo_data=data)
    SCAN_ROUTE = _scan_route(data)
    return data


SCAN_BLOCKING = ("error", "critical", "high")

ROSTER_TIERS = {
    "slim": (
        "ceo",
        "architect",
        "developer",
        "tester",
        "reviewer",
    ),
    "standard": (
        "ceo",
        "architect",
        "team-leader",
        "product-manager",
        "project-manager",
        "developer",
        "tester",
        "reviewer",
        "release-engineer",
    ),
    "full": (
        "ceo",
        "cto",
        "coo",
        "cfo",
        "architect",
        "team-leader",
        "product-manager",
        "project-manager",
        "designer",
        "developer",
        "tester",
        "reviewer",
        "security-auditor",
        "release-engineer",
        "technical-writer",
        "data-engineer",
    ),
}

DEFAULT_ROSTER_TIER = "slim"

ROSTER_REQUIRED = ("ceo", "developer", "tester", "reviewer")

ROSTER_INSTANCE_COUNT = {"reviewer": 2, "developer": 1, "tester": 1, "team-leader": 1}

SETTINGS_NON_PROVIDER = (
    "AllowExpensive",
    "SandboxMode",
    "PulseMinutes",
    "PulseMode",
    "Criteria",
    "AlwaysOnBudgetKb",
    "ReviewLeaseMinutes",
    "ReviewLeaseMaxMinutes",
    "MemoryLeaseMinutes",
    "MemoryStallMinutes",
    "PreflightCommand",
    "LaneMinutes",
    "LaneAttempts",
    "LaneToolBudget",
    "LanePollSeconds",
    "LaneCommand",
    "LaneHost",
    "LaneMax",
    "LaneEnvAllowlist",
    "SwarmMinutes",
    "AutoStar",
    "Models",
    "SignCommits",
    "TeamId",
    "Orchestrator",
    "OrchestratorMode",
    "PlanMinutes",
    "PlanToolBudget",
    "MaxExpensiveRuns",
    "MaxPlannerTokenShare",
    "MaxReplans",
)

DEFAULT_ALWAYS_ON_BUDGET_KB = 104

DEFAULT_BASE = "main"

HOOK_STAGES = ("pre-commit", "pre-push")

HOOK_MARKER = "teamwork-managed hook"

LFS_MAX_BYTES = 1024 * 1024

REVIEW_STATUSES = ("open", "approved", "changes-requested", "merged", "closed")

PRIORITY_ORDER = {"P0": 0, "P1": 1, "P2": 2, "P3": 3}

STATUSES = ("todo", "doing", "paused", "selfcheck", "review", "blocked", "done", "dropped")
