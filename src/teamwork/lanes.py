"""The lane runtime: the engine's own supervisor for parallel agent lanes.

Why this exists: the team protocol never needed a host plugin to run lanes - it
needed six operations (spawn, one-shot, message, inspect, pulse, close). Every
host mapped them onto its private tool, which made the skill depend on that tool:
no ``subagent`` extension, no parallelism. This module owns the six operations in
the engine itself, so the only thing a host must provide is a headless CLI that
takes a prompt.

The mechanism is a process table on disk, not a live object:

* a **lane** is one child process (``teamwork.lanerun`` wrapping the host CLI) plus
  a JSON record under ``Runtime/Lanes/`` and a prompt packet under
  ``Agents/<Instance>/Runs/``;
* the **board** decides who works: a lane takes its work with ``task next`` or a
  review claim, so two lanes cannot silently take the same deliverable;
* the **supervisor** decides who runs: ``swarm run`` computes each wave from the
  current records (ready tasks, review queue, free provider slots, unfinished
  assignments) and starts the lanes it can afford. The default dispatch is
  asynchronous - it returns at once and the next wake reconciles and refills;
  ``--wait`` is the batch mode that waits for a lane to end and computes the next
  wave again. A wave is a fact about the board at that moment, never a plan
  written in advance - that is the dynamic part.

Nothing here is host-specific beyond :data:`HOST_BINARIES` (how to call a CLI
headlessly) and one escape hatch, ``TEAMWORK_LANE_CMD``, which is a template split
without a shell so a test, a wrapper or a new host can supply its own launcher.

State survives the supervisor: a lane keeps running when the CLI exits, the record
carries its pid, budget and outcome, and ``lane reap`` reconciles a lane that died
without writing an outcome. A re-entered supervisor resumes from the records.

The supervisor also enforces the clock: a lane past its deadline, or one that has
written no log byte for a third of it, is terminated, and every timeout opens its
own root-cause record and a P1 attention item naming the task
(D-20261117-CEO-7). A timed-out unit is not retried with the same shape.
"""

from __future__ import annotations

import datetime
import io
import json
import math
import os
import re
import shlex
import shutil
import signal
import subprocess
import sys
import time
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path

from . import config, engine, gitutil, host_adapters, lanerun, messages, policy, sandbox
from .attention import new_attention, parse_attention, write_attention
from .config import (
    DEFAULT_BASE,
    DIR_LOCKS,
    DIR_RUNTIME,
    DIR_WORKTREES,
    F_SETTINGS,
    F_SHORT,
    PRIORITY_ORDER,
    SCRATCH_DIRS,
)
from .io import atomic_write, die, lock, write_lf
from .layout import (
    agent_dir,
    attention_path,
    list_agents,
    list_roles,
    project_of,
    project_root,
    role_dir,
    shown_path,
    task_file,
)
from .names import one_line, pascal, resolve_role, safe_component
from .portable import IS_WINDOWS, pid_alive
from .protocols import LauncherAdapter
from .records import (
    claim_allows,
    executable,
    find_task,
    local_dep_map,
    new_entry,
    new_task,
    parse_memory,
    parse_tasks,
    today_iso,
    write_memory,
    write_tasks,
)
from .sandbox import launcher_for_mode

STARTING = "starting"
RUNNING = "running"
EXITED = "exited"
FAILED = "failed"
TIMEOUT = "timeout"
STOPPED = "stopped"
LOST = "lost"

LIVE = (STARTING, RUNNING)
TERMINAL = (EXITED, FAILED, TIMEOUT, STOPPED, LOST)

RESULT_MARKER = "LANE-RESULT:"
RESULT_RE = re.compile(
    r"^LANE-RESULT:[ \t]*(ok|replan|blocked|failed)\b[:,\s-]*(.*)$", re.IGNORECASE | re.MULTILINE
)
RUN_ID_RE = re.compile(r"^L-(\d{4,})$")
LOG_TAIL_BYTES = 65536
MAX_PROMPT_BYTES = 16000

DEFAULT_LANE_MINUTES = 25
DEFAULT_SWARM_MINUTES = 60
DEFAULT_ATTEMPTS = 2
DEFAULT_POLL_SECONDS = 2.0
DEFAULT_TOOL_BUDGET = 16

DEFAULT_LANE_MAX = 8

PROFILE_WEIGHT = {"fast": 1, "standard": 2, "deep": 3}

STALE_WAVE_LIMIT = 3

PROFILE_MINUTES_FACTOR = {"fast": 0.4, "standard": 1.0, "deep": 1.6}

PROFILE_TOOL_BUDGET = {"fast": 10, "standard": 16, "deep": 24}

SILENCE_DIVISOR = 3

WEIGHT_PER_LANE = 3

COMPLEXITY_BANDS = (
    (1, "trivial"),
    (3, "simple"),
    (7, "moderate"),
    (13, "complex"),
    (10**6, "large"),
)

REVIEW_BACKLOG_RATIO = 2

STARTING_GRACE_SECONDS = 120

MAX_CONCURRENT_PLANNERS = 2

MAX_ESCALATED_RUNS = 2

PLACEHOLDERS = ("prompt", "packet", "log", "agent", "model", "provider", "session", "cwd", "run")

PLACEHOLDER_TOKENS = frozenset("{" + name + "}" for name in PLACEHOLDERS)

HOST_BINARIES = host_adapters.default_host_binaries()


def lanes_dir(root: Path) -> Path:
    return root / DIR_RUNTIME / "Lanes"


def run_path(root: Path, run_id: str) -> Path:
    return lanes_dir(root) / f"{safe_component(run_id)}.json"


def packet_path(root: Path, agent: str, run_id: str) -> Path:
    return agent_dir(root, agent) / "Runs" / f"{run_id}.md"


def log_path(root: Path, agent: str, run_id: str) -> Path:
    return agent_dir(root, agent) / "Runs" / f"{run_id}.log"


def _settings(root: Path) -> dict:
    try:
        data = json.loads((root / F_SETTINGS).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def _setting(root: Path, key: str, default, env: str = ""):
    raw = os.environ.get(env, "").strip() if env else ""
    if raw:
        return raw
    value = _settings(root).get(key, default)
    return default if value in (None, "") else value


def _setting_int(root: Path, key: str, default: int, env: str = "") -> int:
    try:
        return int(_setting(root, key, default, env))
    except (TypeError, ValueError):
        return default


def lane_minutes(root: Path) -> int:
    return max(_setting_int(root, "LaneMinutes", DEFAULT_LANE_MINUTES, "TEAMWORK_LANE_MINUTES"), 1)


def silence_seconds(minutes: int) -> float:
    """How long a lane may hold its slot without burning a CPU tick."""
    return max(minutes * 60 / SILENCE_DIVISOR, 1.0)


def last_activity(run: dict) -> float:
    """When the lane last wrote, or when it started when the log never grew."""
    created = float(run.get("created") or 0)
    try:
        return max(os.path.getmtime(str(run.get("log") or "")), created)
    except OSError:
        return created


def _children(pid: int) -> list[int]:
    """Direct children of ``pid``, as the kernel lists them (empty when it does not)."""
    found: list[int] = []
    try:
        tasks = list(Path(f"/proc/{pid}/task").iterdir())
    except OSError:
        return found
    for task in tasks:
        try:
            raw = (task / "children").read_text(encoding="utf-8")
        except OSError:
            continue
        for token in raw.split():
            try:
                found.append(int(token))
            except ValueError:
                continue
    return found


def cpu_observable() -> bool:
    """Whether this host exposes per-process CPU time at all."""
    return Path("/proc/self/stat").exists()


def child_cpu(pid: int) -> float | None:
    """CPU seconds the lane's whole process tree has burned; ``None`` without /proc.

    The log is not a liveness signal: the launcher buffers its transcript until it
    exits, so a healthy lane leaves the log at 0 bytes for the entire run (K-0051)
    and the old rule killed it at a third of its budget. CPU time is activity the
    supervisor can actually observe - a streaming launcher and the tool calls it
    spawns burn ticks, a hung one burns none.
    """
    if pid <= 0 or not cpu_observable():
        return None
    ticks = os.sysconf("SC_CLK_TCK") if hasattr(os, "sysconf") else 100
    total = 0.0
    queue = [pid]
    seen: set[int] = set()
    while queue:
        current = queue.pop()
        if current in seen:
            continue
        seen.add(current)
        try:
            fields = (
                Path(f"/proc/{current}/stat").read_text(encoding="utf-8").rsplit(")", 1)[1].split()
            )
        except (OSError, IndexError):
            continue
        try:
            total += (int(fields[11]) + int(fields[12])) / ticks
        except (IndexError, ValueError):
            continue
        queue.extend(_children(current))
    return total


def activity(run: dict, now: float) -> tuple[float, float | None]:
    """When the lane was last seen working, and the CPU seconds that prove it.

    The tick that proves liveness lands on one poll, not every one: a live lane
    waiting on provider I/O burns no CPU between two samples, so the sample that
    did advance is remembered as ``activity_at`` and silence is measured from it.
    ``now`` when the tree advanced in this sample, and when no sample can be
    taken at all: an unobservable lane is never called silent.
    """
    if run.get("sandbox_mode") == "agent-container":
        return now, None
    when = max(last_activity(run), float(run.get("activity_at") or 0))
    cpu = child_cpu(int(run.get("pid") or 0))
    if cpu is None:
        return now, None
    previous = run.get("activity_cpu")
    if not isinstance(previous, (int, float)) or cpu > float(previous):
        run["activity_at"] = when = now
    return when, cpu


def lane_attempts(root: Path) -> int:
    return max(_setting_int(root, "LaneAttempts", DEFAULT_ATTEMPTS), 1)


def lane_tool_budget(root: Path) -> int:
    return max(_setting_int(root, "LaneToolBudget", DEFAULT_TOOL_BUDGET), 1)


def lane_poll(root: Path) -> float:
    try:
        raw = _setting(root, "LanePollSeconds", DEFAULT_POLL_SECONDS, "TEAMWORK_LANE_POLL")
        value = float(raw)
        if not math.isfinite(value):
            return DEFAULT_POLL_SECONDS
        return max(value, 0.05)
    except (TypeError, ValueError):
        return DEFAULT_POLL_SECONDS


def swarm_minutes(root: Path) -> int:
    return max(_setting_int(root, "SwarmMinutes", DEFAULT_SWARM_MINUTES), 0)


def lane_command(root: Path) -> str:
    return str(_setting(root, "LaneCommand", "", "TEAMWORK_LANE_CMD")).strip()


def lane_host(root: Path, override: str = "") -> str:
    host = (override or str(_setting(root, "LaneHost", "", "TEAMWORK_LANE_HOST"))).strip().lower()
    return host_adapters.normalize_host(host) if host else engine.detect_agent_host()


def _stamp() -> str:
    return datetime.datetime.now().isoformat(timespec="seconds")


def next_run_id(root: Path, *, reserve: bool = False) -> str:
    base = lanes_dir(root)
    base.mkdir(parents=True, exist_ok=True)
    with lock(root / DIR_RUNTIME / DIR_LOCKS / "lanes.lock"):
        top = 0
        for path in base.glob("L-*.json"):
            match = RUN_ID_RE.match(path.stem)
            if match:
                top = max(top, int(match.group(1)))
        counter_path = base / ".next_id"
        if reserve and counter_path.is_file():
            try:
                stored = int(counter_path.read_text(encoding="utf-8").strip())
                top = max(top, stored)
            except (OSError, ValueError):
                pass
        nxt = top + 1
        if reserve:
            atomic_write(counter_path, f"{nxt}\n")
        return f"L-{nxt:04d}"


def write_run(root: Path, run: dict) -> None:
    atomic_write(run_path(root, run["id"]), json.dumps(run, indent=2, sort_keys=True) + "\n")


def load_runs(root: Path) -> list:
    base = lanes_dir(root)
    if not base.is_dir():
        return []
    runs = []
    for path in sorted(base.glob("L-*.json")):
        if not RUN_ID_RE.match(path.stem):
            continue
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if isinstance(data, dict) and data.get("id"):
            runs.append(data)
    runs.sort(key=lambda run: str(run.get("id")))
    return runs


def find_run(root: Path, handle: str) -> dict:
    wanted = (handle or "").strip()
    runs = load_runs(root)
    for run in runs:
        if str(run.get("id")).lower() == wanted.lower():
            return run
    mine = [run for run in runs if pascal(str(run.get("agent") or "")) == pascal(wanted)]
    if mine:
        return mine[-1]
    die(f"no lane run matches {handle!r}. `teamwork lane list --all` shows them.", 2)


def live_runs(root: Path) -> list:
    """Runs that are still working: the record says so and no outcome file has landed.

    The wrapper writes ``<id>.outcome.json`` at exit and never rewrites the record, so a
    finished lane keeps ``state: running`` forever. The outcome file is the authority.
    """
    return [
        run for run in load_runs(root) if run.get("state") in LIVE and not read_outcome(root, run)
    ]


def read_outcome(root: Path, run: dict) -> dict:
    paths = [run_path(root, str(run.get("id"))).with_suffix(".outcome.json")]
    state = str(run.get("sandbox_state") or "")
    if state:
        paths.insert(0, Path(state) / "outcome.json")
    for path in paths:
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if isinstance(data, dict):
            return data
    return {}


def read_result(path: Path) -> dict:
    """The lane's own last word: the ``LANE-RESULT:`` line from its log."""
    try:
        with path.open("rb") as handle:
            handle.seek(0, os.SEEK_END)
            size = handle.tell()
            handle.seek(max(size - LOG_TAIL_BYTES, 0))
            text = handle.read().decode("utf-8", errors="replace")
    except OSError:
        return {}
    matches = RESULT_RE.findall(text)
    if not matches:
        return {}
    verdict, note = matches[-1]
    return {"verdict": verdict.lower(), "note": note.strip()}


def tail(path: Path, lines: int = 40) -> str:
    try:
        text = path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""
    return "\n".join(text.splitlines()[-max(lines, 1) :])


def cli_command() -> str:
    override = os.environ.get("TEAMWORK_CLI", "").strip()
    if override:
        return override
    script = Path(__file__).resolve().parents[2] / "scripts" / "teamwork.py"
    if script.is_file():
        if IS_WINDOWS:
            return f'"{sys.executable}" "{script}"'
        return f"{shlex.quote(sys.executable)} {shlex.quote(str(script))}"
    return "teamwork"


_HARD_DENIED_ENV = frozenset(
    {
        "AWS_SECRET_ACCESS_KEY",
        "AWS_ACCESS_KEY_ID",
        "AWS_SESSION_TOKEN",
        "TEAMWORK_LEDGER_KEY_ENV",
        "TEAMWORK_WEBHOOK_KEY",
        "TEAMWORK_POSTGRES_DSN",
        "TEAMWORK_REDIS_URL",
        "TEAMWORK_CAPABILITY_SECRET",
        "TEAMWORK_CAPABILITY_KEY",
        "TEAMWORK_CAPABILITY_TOKEN",
        "TEAMWORK_CONTROLPLANE_TOKEN",
    }
)


def _lane_env_allowlist(root: Path, raw_env: dict[str, str]) -> list[str]:
    entries: list[str] = []
    env_raw = str(raw_env.get("TEAMWORK_LANE_ENV_ALLOWLIST") or "").strip()
    if env_raw:
        entries.extend(item.strip() for item in env_raw.split(",") if item.strip())
    stored = _settings(root).get("LaneEnvAllowlist")
    if isinstance(stored, list):
        entries.extend(str(item).strip() for item in stored if str(item).strip())
    elif isinstance(stored, str) and stored.strip():
        entries.extend(item.strip() for item in stored.split(",") if item.strip())
    return entries


def _env_key_blocked(key: str, ledger_key_name: str) -> bool:
    upper = key.upper()
    if upper in _HARD_DENIED_ENV:
        return True
    if upper.startswith("TEAMWORK_" + "CAPABILITY_"):
        return True
    if ledger_key_name and key == ledger_key_name:
        return True
    return False


def _env_key_allowed(key: str, allowlist: list[str]) -> bool:
    upper = key.upper()
    for token in allowlist:
        norm = token.strip().upper()
        if not norm:
            continue
        if norm.endswith("*"):
            if upper.startswith(norm[:-1]):
                return True
        elif norm.endswith("_"):
            if upper.startswith(norm):
                return True
        elif upper == norm:
            return True
    return False


def child_env(root: Path, agent: str, run_id: str, *, review: bool = False) -> dict:
    raw_env = dict(os.environ)
    key_name = raw_env.get("TEAMWORK_LEDGER_KEY_ENV", "")
    key_value = raw_env.get(key_name, "") if key_name else ""
    env = sandbox.scrub_env(raw_env)
    if sandbox_mode(root) == "local":
        allowlist = _lane_env_allowlist(root, raw_env)
        if allowlist:
            for key, value in raw_env.items():
                if key in env or _env_key_blocked(key, key_name):
                    continue
                if _env_key_allowed(key, allowlist):
                    env[key] = value
    env["TEAMWORK_ROOT"] = str(root)
    env["TEAMWORK_TEAM"] = root.name
    env["TEAMWORK_LANE"] = run_id
    env["TEAMWORK_LANE_AGENT"] = agent
    env["TEAMWORK_AGENT"] = agent
    for secret in _HARD_DENIED_ENV:
        env.pop(secret, None)
    if key_name:
        env.pop(key_name, None)
    if review and key_name and key_value:
        env["TEAMWORK_LEDGER_KEY_ENV"] = key_name
        env[key_name] = key_value
    src = Path(__file__).resolve().parents[1]
    existing = env.get("PYTHONPATH", "")
    env["PYTHONPATH"] = str(src) + (os.pathsep + existing if existing else "")
    return env


def _builtin_argv(
    host: str, binary: str, prompt: str, model: str, provider: str, session: str
) -> list:
    """The launcher command line for a host CLI, with the host's own rules applied."""
    return host_adapters.build_host_argv(
        host_adapters.normalize_host(host),
        binary,
        prompt,
        model,
        provider,
        session,
    )


_ELIDABLE_FLAGS: dict[str, frozenset[str]] = {
    "model": frozenset({"--model", "-m"}),
    "provider": frozenset({"--provider"}),
    "session": frozenset({"--session", "--session-id", "-s"}),
}


def _template_argv(
    template: str,
    prompt: str,
    packet: Path,
    log: Path,
    agent: str,
    model: str,
    provider: str,
    run_id: str,
    cwd: Path,
    session: str = "",
) -> list:
    values = {
        "prompt": prompt,
        "packet": str(packet),
        "log": str(log),
        "agent": agent,
        "model": model,
        "provider": provider,
        "session": session,
        "cwd": str(cwd),
        "run": run_id,
    }
    argv: list[str] = []
    used = False
    for token in engine._split_command_tokens(template):
        if token in PLACEHOLDER_TOKENS:
            name = token[1:-1]
            val = values[name]
            if not val and name in _ELIDABLE_FLAGS:
                if argv and argv[-1] in _ELIDABLE_FLAGS[name]:
                    argv.pop()
                continue
            argv.append(val)
            used = True
        elif "=" in token:
            head, _, tail = token.partition("=")
            if tail in PLACEHOLDER_TOKENS:
                name = tail[1:-1]
                val = values[name]
                if not val and name in _ELIDABLE_FLAGS:
                    continue
                argv.append(f"{head}={val}")
                used = True
            else:
                argv.append(token)
        else:
            argv.append(token)
    if not used:
        argv.append(prompt)
    return argv


def launcher_ready(root: Path, override: str = "") -> tuple[bool, str]:
    """Whether a lane could be started here, and why not when it could not.

    ``pulse --commit`` runs the swarm by default, so a host with no agent CLI must
    degrade to the plan it printed instead of failing the wake: the protocol still
    completes with one agent wearing the hats, and an exit 2 would stop a loop over
    a missing launcher rather than over the work.
    """
    if sandbox_mode(root) == "agent-container":
        try:
            backend = sandbox.backend_for("auto")
        except sandbox.SandboxUnavailable as exc:
            return False, f"agent-container needs Podman or Docker: {exc}"
        runtime = sandbox.runtime_binary(backend.name)
        if not shutil.which(runtime) and not Path(runtime).is_file():
            return False, f"agent-container needs {backend.name} on PATH"
        try:
            done = subprocess.run(
                [runtime, "image", "inspect", sandbox.AGENT_IMAGE],
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                check=False,
                timeout=15,
            )
        except (OSError, subprocess.SubprocessError) as exc:
            return False, f"agent-container runtime probe failed: {exc}"
        if done.returncode != 0:
            return (
                False,
                f"agent image {sandbox.AGENT_IMAGE!r} is not built: "
                "run `teamwork sandbox auth --build`",
            )
        if not agent_auth_file(root).is_file():
            return False, "agent-container has no provider login: run `teamwork sandbox auth`"
        return True, ""
    if lane_command(root):
        return True, ""
    resolved = lane_host(root, override)
    if resolved not in HOST_BINARIES:
        return False, (
            f"no host launcher ({resolved!r} is not one of "
            f"{', '.join(sorted(HOST_BINARIES))}); set TEAMWORK_LANE_CMD or LaneHost"
        )
    if not host_adapters.resolve_host_binary(
        resolved, which=shutil.which, binary_map=HOST_BINARIES
    ):
        return (
            False,
            f"host {resolved!r} needs {HOST_BINARIES[resolved]!r} on PATH and it is not there",
        )
    return True, ""


def launcher_argv(
    root: Path,
    agent: str,
    prompt: str,
    packet: Path,
    log: Path,
    run_id: str,
    model: str,
    provider: str,
    session: str,
    host: str,
    print_only: bool = False,
    cwd: Path | None = None,
) -> list:
    """The launcher argv, or a refusal naming the escape hatch.

    ``print_only`` builds the command without starting anything, so a missing host
    binary is not a refusal there: a dry run must be able to show what it would
    run on a machine that does not have the CLI (a CI runner, a reviewer's host).
    """
    template = lane_command(root)
    if template:
        return _template_argv(
            template,
            prompt,
            packet,
            log,
            agent,
            model,
            provider,
            run_id,
            cwd or project_of(root),
            session=session,
        )
    host = lane_host(root, host)
    if host not in HOST_BINARIES:
        if print_only:
            return _template_argv(
                "{prompt}",
                prompt,
                packet,
                log,
                agent,
                model,
                provider,
                run_id,
                cwd or project_of(root),
                session=session,
            )
        die(
            f"no launcher for host {host!r}: it is not one of "
            f"{', '.join(sorted(HOST_BINARIES))}. Set TEAMWORK_LANE_CMD to a command "
            "template (placeholders: {prompt} {packet} {log} {agent} {model} {provider} "
            "{session} {cwd} {run}), or set LaneHost/TEAMWORK_AGENT_HOST to a supported host.",
            2,
        )
    found = host_adapters.resolve_host_binary(host, which=shutil.which, binary_map=HOST_BINARIES)
    if not found and print_only:
        return _builtin_argv(host, HOST_BINARIES[host], prompt, model, provider, session)
    if not found:
        die(
            f"host {host!r} needs {HOST_BINARIES[host]!r} on PATH and it is not there. "
            "Install it, set TEAMWORK_LANE_CMD to a launcher template, or set LaneHost to "
            "the host you do have.",
            2,
        )
    return _builtin_argv(host, found, prompt, model, provider, session)


def sandbox_mode(root: Path) -> str:
    """The configured sandbox mode: env override, then Settings.json, then policy."""
    override = str(_setting(root, "SandboxMode", "", "TEAMWORK_SANDBOX_MODE")).strip().lower()
    if override:
        return override
    project = engine.project_of(root)
    try:
        return policy.load_for(project).sandbox_mode
    except (OSError, UnicodeError, ValueError):
        return "readonly"


AGENT_CONTAINER_PROJECT = "/project"


def agent_auth_dir(root: Path) -> Path:
    """The persistent model-auth volume one hosted agent container logs into once."""
    path = root / DIR_RUNTIME / "AgentAuth"
    path.mkdir(parents=True, exist_ok=True)
    try:
        os.chmod(path, 0o700)
    except OSError:
        pass
    return path


def agent_auth_mount(root: Path) -> Path:
    """The OpenCode data directory a lane mounts at ``~/.local/share/opencode``."""
    path = agent_auth_dir(root) / ".local" / "share" / "opencode"
    path.mkdir(parents=True, exist_ok=True)
    return path


def agent_auth_file(root: Path) -> Path:
    """The credential file ``opencode auth login`` writes into the team volume."""
    return agent_auth_mount(root) / "auth.json"


def container_path(root: Path, path: Path | str) -> str:
    """A host path under the project as the agent container sees it (``/project``)."""
    project = project_of(root)
    target = Path(path)
    try:
        rel = target.resolve().relative_to(project.resolve())
    except (OSError, ValueError):
        return AGENT_CONTAINER_PROJECT
    return f"{AGENT_CONTAINER_PROJECT}/{rel.as_posix()}" if rel.parts else AGENT_CONTAINER_PROJECT


def _relative_gitfile(worktree: Path) -> None:
    """Keep a worktree's ``.git`` pointer portable across host and container mounts."""
    gitutil.relative_gitfile(worktree)


def _agent_container_backend(preferred: str = "") -> str:
    """Resolve the OCI backend for agent-container: explicit, or Podman then Docker."""
    if preferred:
        return preferred
    try:
        return sandbox.backend_for("auto").name
    except sandbox.SandboxUnavailable:
        return "docker"


def _agent_container_adapter(
    root: Path,
    worktree: Path,
    state: Path,
    *,
    backend: str = "",
) -> sandbox.SandboxLauncher:
    """The OCI launcher (Podman or Docker) that runs the agent CLI inside one lane container."""
    project = project_of(root)
    resolved_backend = _agent_container_backend(backend)
    auth = agent_auth_file(root)
    ro_binds: list[tuple[str, str]] = []
    if auth.is_file():
        ro_binds.append((str(auth), "/state/home/.local/share/opencode/auth.json"))
    auth_dir = root / DIR_RUNTIME / "AgentAuth"
    if auth_dir.is_dir():
        ro_binds.append((str(auth_dir), container_path(root, auth_dir)))
    git_dir = project / ".git"
    if git_dir.is_dir():
        hooks_dir = git_dir / "hooks"
        if hooks_dir.is_dir():
            ro_binds.append((str(hooks_dir), f"{AGENT_CONTAINER_PROJECT}/.git/hooks"))
        else:
            empty_hooks = state / "ro-empty-hooks"
            empty_hooks.mkdir(parents=True, exist_ok=True)
            ro_binds.append((str(empty_hooks), f"{AGENT_CONTAINER_PROJECT}/.git/hooks"))
        git_cfg = git_dir / "config"
        if git_cfg.is_file():
            ro_binds.append((str(git_cfg), f"{AGENT_CONTAINER_PROJECT}/.git/config"))
    extra_env = {
        "TEAMWORK_ROOT": container_path(root, root),
        "TEAMWORK_TEAM": root.name,
    }
    return sandbox.SandboxLauncher(
        sandbox_mode=resolved_backend,
        backend=resolved_backend,
        docker_image=sandbox.AGENT_IMAGE,
        network="bridge",
        worktree=project,
        state=state,
        ro_binds=ro_binds,
        extra_env=extra_env,
        worktree_target=AGENT_CONTAINER_PROJECT,
        container_cwd=container_path(root, worktree),
        team=root.name,
    )


def sandbox_adapter(
    root: Path,
    *,
    mode: str | None = None,
    launcher: LauncherAdapter | None = None,
    worktree: Path | None = None,
    state: Path | None = None,
    ro_binds: Sequence[tuple[str, str]] = (),
    rw_binds: Sequence[tuple[str, str]] = (),
    extra_env: Mapping[str, str] | None = None,
    backend: str = "",
) -> LauncherAdapter | None:
    """The launcher for a configured sandbox mode, or None for the direct path."""
    if mode is None:
        mode = sandbox_mode(root)
    if launcher is not None:
        return launcher_for_mode(mode, launcher=launcher)
    if mode == "local":
        return None
    if mode == "bwrap":
        return sandbox.SandboxLauncher(
            sandbox_mode="bwrap",
            backend="bwrap",
            network="host",
            worktree=worktree,
            state=state,
            ro_binds=ro_binds,
            rw_binds=rw_binds,
            extra_env=extra_env,
            die_with_parent=False,
        )
    if mode == "agent-container":
        if worktree is None or state is None:
            raise ValueError("agent-container needs the lane worktree and state")
        return _agent_container_adapter(root, worktree, state, backend=backend)
    if mode == "docker" and (worktree is not None or state is not None):
        return sandbox.SandboxLauncher(
            sandbox_mode="docker",
            backend="docker",
            worktree=worktree,
            state=state,
            team=root.name,
        )
    return launcher_for_mode(mode)


@dataclass(frozen=True)
class Assignment:
    """One unit of work handed to one lane: a task, or a review of a deliverable."""

    instance: str
    role: str
    task: str = ""
    title: str = ""
    review_owner: str = ""
    attempt: int = 1
    source_run: str = ""
    profile: str = "standard"
    adopted: bool = False

    @property
    def handle(self) -> str:
        return f"{self.review_owner}/{self.task}" if self.review_owner else self.task


def _assignment_lines(assignments: list) -> list:
    lines = []
    for index, item in enumerate(assignments, start=1):
        if item.review_owner:
            lines.append(f"{index}. review `{item.review_owner}/{item.task}` - {item.title}")
        else:
            lines.append(f"{index}. task `{item.task}` - {item.title}")
    return lines


def _owned_files(root: Path, role: str, task: str) -> list:
    """The paths this task declared it owns, or nothing when it declared none."""
    tasks = parse_tasks(task_file(root, role))
    index = find_task(tasks, task)
    if index is None:
        return []
    declared = str(tasks[index].get("files") or "")
    return [item.strip() for item in declared.split(",") if item.strip()]


OPEN_LESSON_LINES = 8

SCOPE_RE = re.compile(r"scope:\s*([^|]+)", re.IGNORECASE)


def scope_of(findings: str) -> str:
    """The scope a failing review named, so a retried lane knows how far a fix may go."""
    match = SCOPE_RE.search(findings or "")
    return " ".join(match.group(1).split()) if match else ""


def returned_lines(root: Path, item: Assignment) -> list:
    """The findings a returned unit carries back into the lane that must fix it.

    A re-dispatched lane used to be told the task and nothing else: the review's
    findings lived in the record the reviewer wrote and reached the reviewer's next
    packet, never the author's. The unit therefore came back without the failing
    check, which is the one thing the article is unambiguous about - return the unit
    with the evidence and a scope, and the scope is what stops a one-line fix from
    becoming a four-file diff.
    """
    if item.review_owner:
        return []
    tasks = parse_tasks(task_file(root, item.role))
    index = find_task(tasks, item.task)
    if index is None:
        return []
    findings = " ".join(str(tasks[index].get("findings") or "").split())
    if not findings:
        return []
    scope = scope_of(findings)
    return [
        "## Why this came back: the unit, not the batch",
        "```text",
        findings[-1200:],
        "```",
        f"- fix {scope} and nothing else."
        if scope
        else "- fix the check that failed and nothing else.",
        "- re-run that check and quote its result; leave the parts that passed alone.",
        "",
    ]


def all_roles_rules(root: Path) -> list:
    """The all-roles blocks, read once from their single home.

    These three blocks are identical for every role, so they live in one file
    instead of fifteen charters. The charter carries the short form and points
    here; the lane gets the full text in its packet, because a rule that only a
    pointer carries is a rule no lane is guaranteed to read.
    """
    try:
        text = (config.SKILL_DIR / "references" / "AllRoles.md").read_text(encoding="utf-8")
    except OSError:
        return []
    lines = [
        line
        for line in text.splitlines()
        if line.strip() and not line.startswith(("# ", "Owner:", "Related:"))
    ]
    return ["", *lines, ""] if lines else []


def _open_lesson_lines(root: Path, role: str) -> list:
    """The role's open lessons, one rule per line, or nothing when there are none.

    A lesson is the correction the team already paid for; it must reach the lane
    without a second read. The injected memory pack ranks lessons by relevance to
    the task, so a rule that does not match the task's words can miss it - this
    block is unconditional and small (the rule, not the whole record).
    """
    lessons = engine.parse_lessons(engine.lessons_path(root, role))
    open_lessons = [item for item in lessons if item.get("status") == "open"]
    if not open_lessons:
        return []
    lines = [f"## Open lessons ({role}) - do not repeat these", "```text"]
    for item in open_lessons[:OPEN_LESSON_LINES]:
        rule = " ".join(str(item.get("rule") or item.get("mistake") or "").split())
        lines.append(f"{item['id']}: {rule[:240]}")
    hidden = len(open_lessons) - OPEN_LESSON_LINES
    if hidden > 0:
        lines.append(f"+{hidden} more: `teamwork lesson list --role {role}`")
    lines += ["```", ""]
    return lines


def _branch_engine_cli(root: Path, first) -> tuple:
    """(cli, note): the engine a lane should run, and why it is not the base copy.

    A lane runs `scripts/teamwork.py` from the base checkout, so a deliverable that
    changes the engine is gated by the engine it replaces: a fix to `grades.py` was
    judged by main's unfixed `grades.py`, which reported a false closed lane and cost
    one review lane its entire 25-minute budget. When the branch touches the engine,
    the lane gets the branch's own copy from the worktree that holds it.

    Only a project that *carries* the engine can have this problem - the skill's own
    checkout. In every other project the engine lives in the skill directory and is
    one copy for the whole team, so the base CLI is already correct.

    A tree that cannot be found falls back to the base copy with no note: a missing
    worktree is not a reason to refuse to start a lane.
    """
    task_id = str(first.task or "")
    if not task_id:
        return cli_command(), ""
    role = first.review_owner or first.role
    branch = ""
    try:
        for t in engine.parse_tasks(engine.task_file(root, role)):
            if t.get("id") == task_id:
                branch = str(t.get("branch") or "")
                break
    except OSError:
        return cli_command(), ""
    if not branch:
        return cli_command(), ""
    project = project_of(root)
    if not (project / "scripts" / "teamwork.py").is_file():
        return cli_command(), ""
    tree = engine.branch_worktree(project, branch)
    if tree is None:
        return cli_command(), ""
    script = Path(tree) / "scripts" / "teamwork.py"
    if not script.is_file():
        return cli_command(), ""
    touched = engine.run_git(project, "diff", "--name-only", f"{engine.DEFAULT_BASE}...{branch}")
    if touched.returncode != 0:
        return cli_command(), ""
    paths = touched.stdout.split()
    if not any(p.startswith(("src/teamwork/", "scripts/")) for p in paths):
        return cli_command(), ""
    quoted = (
        f'"{sys.executable}" "{script}"'
        if IS_WINDOWS
        else (f"{shlex.quote(sys.executable)} {shlex.quote(str(script))}")
    )
    note = (
        f"This branch changes the engine, so `teamwork` below is the branch's own copy at\n"
        f"`{shown_path(script)}`, not the base checkout's. A lane that ran the base\n"
        "copy would be gated by the engine this deliverable replaces. If that copy\n"
        "fails to start or misbehaves, run the base copy for the rest of the run and\n"
        "record the failure as a finding on the deliverable.\n"
    )
    return quoted, note


RETRY_LOG_LINES = 12
RETRY_LOG_CHARS = 800


def retry_delta_lines(root: Path, item: Assignment) -> list:
    """Bounded digest of the prior attempt when a lane retries after timeout/failure."""
    if item.attempt <= 1 or not item.source_run:
        return []
    prior_file = run_path(root, item.source_run)
    prior_run: dict = {}
    if prior_file.is_file():
        try:
            loaded = json.loads(prior_file.read_text(encoding="utf-8"))
            if isinstance(loaded, dict):
                prior_run = loaded
        except (OSError, ValueError):
            prior_run = {}
    outcome_file = lanerun.outcome_path(prior_file)
    outcome: dict = {}
    if outcome_file.is_file():
        try:
            loaded_out = json.loads(outcome_file.read_text(encoding="utf-8"))
            if isinstance(loaded_out, dict):
                outcome = loaded_out
        except (OSError, ValueError):
            outcome = {}
    state = str(outcome.get("state") or prior_run.get("state") or "unknown")
    exit_code = outcome.get("exit", prior_run.get("exit", "?"))
    seconds = outcome.get("seconds", prior_run.get("seconds", "?"))
    error = str(outcome.get("error") or prior_run.get("error") or "").strip()
    prior_agent = str(prior_run.get("agent") or item.instance)
    prior_log = log_path(root, prior_agent, item.source_run)
    tail: list[str] = []
    if prior_log.is_file():
        try:
            raw_lines = [
                line.rstrip()
                for line in prior_log.read_text(encoding="utf-8", errors="replace").splitlines()
                if line.strip()
            ]
            tail = raw_lines[-RETRY_LOG_LINES:]
        except OSError:
            tail = []
    out = [
        f"## Retry delta (from {item.source_run}, attempt {item.attempt - 1})",
        f"- prior outcome: state={state} exit={exit_code} seconds={seconds}"
        + (f" error={error}" if error else ""),
    ]
    if tail:
        snippet = "\n".join(tail)
        if len(snippet) > RETRY_LOG_CHARS:
            snippet = "..." + snippet[-RETRY_LOG_CHARS:]
        out += ["```text", snippet, "```"]
    out += [
        "- Do not repeat the same failing step unchanged; inspect the failure above first.",
        "",
    ]
    return out


def _sandbox_packet_lines(root: Path, run_id: str) -> list[str]:
    mode = sandbox_mode(root)
    if mode == "bwrap":
        return [
            "Sandbox: bwrap process jail. The agent runs inside; /workspace is the "
            "task worktree and /state is the lane state."
        ]
    if mode == "agent-container":
        return [
            "Sandbox: the agent runs inside a Docker container. The whole project is "
            f"mounted at `{AGENT_CONTAINER_PROJECT}` (git, `.pi` team tree and your "
            "worktree), so every path below is the in-container form. Run repository "
            "commands directly; there is no `sandbox exec` hop."
        ]
    if mode != "container":
        return []
    container = sandbox.container_name(root.name, run_id)
    return [
        f"Sandbox: container {container}. Run every repository command through: "
        f"teamwork sandbox exec --lane {run_id} -- <command>"
    ]


CLI_PACKET_RE = re.compile(r"The CLI for every command is `[^`]*`;")


def containerize_packet(text: str, root: Path) -> str:
    """Rewrite host paths in a lane packet to the mounted container paths.

    The packet is written on the host but executed inside the container, where the
    project is mounted at ``/project``. Every generated path sits under the project,
    so one prefix replacement covers the workspace, the team tree, the task files
    and the worktree. The CLI line is rewritten on its own: a branch engine under the
    project becomes ``python /project/.../scripts/teamwork.py``, and any other host
    copy becomes the image's installed ``teamwork`` entry point.
    """
    project = project_of(root)
    prefix = shown_path(project)
    text = text.replace(prefix + "/", AGENT_CONTAINER_PROJECT + "/")
    text = re.sub(re.escape(prefix) + r"(?![A-Za-z0-9_.-])", AGENT_CONTAINER_PROJECT, text)

    def cli_line(match: re.Match) -> str:
        found = re.search(r"/project/[^`\"]*scripts/teamwork\.py", match.group(0))
        command = f"python {found.group(0)}" if found else "teamwork"
        return f"The CLI for every command is `{command}`;"

    text = CLI_PACKET_RE.sub(cli_line, text)
    text = text.replace(shown_path(Path(sys.executable)), "python")
    return text


def _owned_files_union(root: Path, assignments: list) -> list:
    seen: set[str] = set()
    out: list[str] = []
    for item in assignments:
        if not item.task or item.review_owner:
            continue
        for path in _owned_files(root, item.role, item.task):
            if path not in seen:
                seen.add(path)
                out.append(path)
    return out


def _open_lesson_ids(root: Path, role: str) -> set[str]:
    lessons = engine.parse_lessons(engine.lessons_path(root, role))
    return {
        str(item.get("id") or "").strip()
        for item in lessons
        if item.get("status") == "open" and str(item.get("id") or "").strip()
    }


def _task_review_fails(root: Path, role: str, task_id: str) -> int:
    if not task_id:
        return 0
    try:
        tasks = parse_tasks(task_file(root, role))
        index = find_task(tasks, task_id)
        if index is None:
            return 0
        return int(tasks[index].get("review_fails") or 0)
    except (OSError, ValueError):
        return 0


def _load_task_row(root: Path, role: str, task_id: str) -> dict:
    if not task_id:
        return {}
    try:
        tasks = parse_tasks(task_file(root, role))
        index = find_task(tasks, task_id)
        return dict(tasks[index]) if index is not None else {}
    except OSError:
        return {}


def _returned_lines_for_row(item: Assignment, task_row: dict) -> list:
    if item.review_owner or not task_row:
        return []
    findings = " ".join(str(task_row.get("findings") or "").split())
    if not findings:
        return []
    scope = scope_of(findings)
    return [
        "## Why this came back: the unit, not the batch",
        "```text",
        findings[-1200:],
        "```",
        f"- fix {scope} and nothing else."
        if scope
        else "- fix the check that failed and nothing else.",
        "- re-run that check and quote its result; leave the parts that passed alone.",
        "",
    ]


def build_packet(
    root: Path,
    assignments: list,
    run_id: str,
    attempt: int,
    attempts: int,
    minutes: int,
    tool_budget: int,
    host: str,
    model: str,
    provider: str,
    *,
    phase: str = "",
    tier: str = "",
    plan_text: str = "",
    touch_by: str | None = None,
    print_only: bool = False,
    replan_reason: str = "",
) -> str:
    """The prompt a lane actually executes: identity, work, commands, budget, result."""
    from . import orchestrator as _orchestrator

    first = assignments[0]
    instance, role = first.instance, first.role
    query_role = first.review_owner or role
    cli, engine_note = _branch_engine_cli(root, first)
    project = project_of(root)
    task = first.task or "<T-id>"
    task_row = _load_task_row(root, query_role, first.task) if first.task else {}
    if len(assignments) == 1 and first.task and not first.review_owner:
        declared = str(task_row.get("files") or "")
        owned = [item.strip() for item in declared.split(",") if item.strip()]
    else:
        owned = _owned_files_union(root, assignments)
    returned = [] if first.review_owner else _returned_lines_for_row(first, task_row)
    retry_delta = retry_delta_lines(root, first)
    msg_lines = messages.packet_lines(root, instance)
    sandbox_lines = _sandbox_packet_lines(root, run_id)
    orch_rejected: list[str] = []
    if first.task and not first.review_owner:
        orch_rejected = list(
            _orchestrator.load_state(root, query_role, first.task).get("rejected") or []
        )
    if phase in ("plan", "replan") and not first.review_owner and first.task:
        text = _orchestrator.build_planner_packet(
            run_id=run_id,
            instance=instance,
            role=role,
            task_id=first.task,
            title=first.title,
            cli=cli,
            minutes=minutes,
            tool_budget=tool_budget,
            host=host,
            model=model,
            provider=provider,
            phase=phase,
            reason=replan_reason,
            workspace=shown_path(root),
            project=shown_path(project),
            engine_note=engine_note,
            sandbox_lines=sandbox_lines,
            task_body=str(task_row.get("body") or ""),
            owned_files=owned,
            open_lessons=_open_lesson_lines(root, role),
            message_lines=msg_lines,
            returned=returned,
            retry_delta=retry_delta,
            rejected=orch_rejected,
        )
        if sandbox_mode(root) == "agent-container":
            text = containerize_packet(text, root)
        return text
    if phase == "execute" and plan_text and not first.review_owner and first.task:
        text = _orchestrator.build_executor_packet(
            run_id=run_id,
            instance=instance,
            role=role,
            task_id=first.task,
            title=first.title,
            cli=cli,
            minutes=minutes,
            tool_budget=tool_budget,
            host=host,
            model=model,
            provider=provider,
            plan_text=plan_text,
            owned_files=owned,
            returned=returned,
            retry_delta=retry_delta,
            workspace=shown_path(root),
            project=shown_path(project),
            engine_note=engine_note,
            sandbox_lines=sandbox_lines,
            message_lines=msg_lines,
            rejected=orch_rejected,
        )
        if sandbox_mode(root) == "agent-container":
            text = containerize_packet(text, root)
        return text
    try:
        review_fails = 0 if first.review_owner else int(task_row.get("review_fails") or 0)
    except ValueError:
        review_fails = 0
    is_delta = not first.review_owner and (attempt > 1 or review_fails > 0 or phase == "escalated")
    if is_delta:
        out = [
            f"# Lane packet (delta) · {run_id} · {instance} ({role})",
            f"Workspace: `{shown_path(root)}`. Project: `{shown_path(project)}`.",
            f"Host: `{host}`. Model: `{model or '(host default)'}`. Provider: `{provider}`.",
            *sandbox_lines,
            f"CLI: `{cli}`",
            *(["", engine_note] if engine_note else []),
            "",
            f"## Assignments (attempt {attempt} of {attempts})",
            *_assignment_lines(assignments),
            "",
            *returned,
            *retry_delta,
            *([*msg_lines, ""] if msg_lines else []),
        ]
        if orch_rejected:
            out += [
                "## Rejected approaches (do not repeat)",
                "```text",
                *[f"- {entry}" for entry in orch_rejected],
                "```",
                "",
            ]
        if owned and "## 2. Owned Files & Symbol Targets" not in (plan_text or ""):
            out += [
                "## Files you own (do not touch any other)",
                "```text",
                *[f"- {path}" for path in owned],
                "```",
                "",
            ]
        if (plan_text or "").strip():
            out += [
                "## Frozen plan",
                (plan_text or "").strip(),
                "",
            ]
        out += [
            "## Re-submit",
            "```sh",
            f"teamwork commit --role {role} --task {task} --type fix --area <area> \\",
            "    --goal '<fix scope>' --deliverable '<files>' --why '<finding>' \\",
            "    --status '<now>' --result '<cmd @<sha> -> result>' --paths <p1>,<p2>",
            f"teamwork selfcheck {role} {task} --by {instance} --note '<proof>' --test '<cmd @<sha> -> result>'",
            f"teamwork pr open --agent {instance} --task {task} --title '<one line>'",
            "```",
            "",
            "## Budget",
            f"- at most {tool_budget} tool calls and {minutes} minutes.",
            "",
            "## Report back",
            "End with one line, no leading space:",
            f"`{RESULT_MARKER} <ok|replan|blocked|failed> <one sentence naming revision or blocker>`",
            "",
        ]
        text = "\n".join(out)
        if sandbox_mode(root) == "agent-container":
            text = containerize_packet(text, root)
        return text
    out = [
        f"# Lane packet · {run_id} · {instance} ({role})",
        engine.memory_dream_line(root),
        "",
        f"You are the lane **{instance}**, acting as the **{role}** role of the **{root.name}**",
        f"team. Workspace: `{shown_path(root)}`. Project: `{shown_path(project)}`.",
        f"Host: `{host}`. Model: `{model or '(host default)'}`. Provider: `{provider}`.",
        *sandbox_lines,
        "",
        "This is a bounded run: finish the assignments below, record the evidence, and exit.",
        f"The CLI for every command is `{cli}`.",
        *(["", engine_note] if engine_note else []),
        "",
        f"## Assignments (attempt {attempt} of {attempts})",
        *_assignment_lines(assignments),
        "",
        *returned,
        *retry_delta,
        *([*msg_lines, ""] if msg_lines else []),
        "## Read first, in this order",
        "- The memory pack and your open lessons are **injected below** (docs/Team/Memory.md",
        "  4.1/4.5): lessons and knowledge ranked for this task, inside a byte budget, instead",
        "  of the same static top-10 for every lane. Do not re-read them with `teamwork load`: run it",
        '  only when you need the full role memory, and `teamwork recall "<query>"` for long-term.',
        f"- `{shown_path(role_dir(root, role) / 'Role.md')}` - your charter (read it, do not skim it).",
        "- Sparse reading: `teamwork read <path> --query '<needle>'` returns only the matching",
        "  line ranges with `path:line` provenance, inside a byte budget; `--lines A-B`",
        "  verifies an exact range, `--full` is the native read. Never read a whole",
        "  document, a whole log or the archive.",
        "",
    ]
    if first.review_owner:
        owner = first.review_owner
        out += [
            "## Review the deliverable",
            "```sh",
            f"teamwork review {owner} {task} --claim --by {instance}",
            f"teamwork review {owner} {task} --packet",
            f"teamwork review {owner} {task} --by {instance} --result pass \\",
            "    --evidence '<cmd @<sha> -> result>'",
            f"teamwork review {owner} {task} --by {instance} --result fail \\",
            "    --findings '<defect + the command that shows it>' \\",
            "    --detects '<the failure this finding catches>'",
            "# a pass merges at once; a fail returns the task with findings -",
            "# and you never review, merge or credit your own work.",
            "```",
            "",
            "Judge the requirement and the acceptance layer, not the diff style: the",
            "author's self-check answers the boundary, the contract surface, concurrency",
            "and the exact scope. Cite a peer's passing record for a check already green",
            "at this revision instead of re-running it.",
            "",
        ]
    else:
        if owned:
            out += [
                "## Files you own (do not touch any other)",
                "```text",
                *[f"- {path}" for path in owned],
                "```",
                "Two lanes editing one file is the collision this brief exists to stop.",
                "A path outside this list makes preflight warn: declare it with",
                "`teamwork task set --files '<a,b>'` or leave it for its owner.",
                "",
            ]
        out += [
            "## Produce",
            "```sh",
            f"teamwork branch start --agent {instance} --task {task} --worktree",
            "# your own worktree under Runtime/Worktrees: two lanes never share one",
            "# checkout, so a parallel wave cannot check out over another lane.",
            "# ... the work: one coherent change-set, the test first where a defect is proved ...",
            f"teamwork commit --role {role} --task {task} --type feat --area <area> \\",
            "    --goal '<what and why, one line>' --deliverable '<the files or behaviour>' \\",
            "    --why '<the reason the task exists>' --status '<what is true now>' \\",
            "    --result '<cmd @<sha> -> observed result>' --paths <path>,<path>",
            f"teamwork selfcheck {role} {task} --by {instance} \\",
            "    --note '<what you proved: boundary, contract, concurrency, scope>' \\",
            "    --test '<exact command @<sha> -> observed result>'",
            f"teamwork pr open --agent {instance} --task {task} --title '<one line>'",
            "```",
            "",
            "The self-check note is what the Reviewer reads first: answer the empty,",
            "duplicate and second-call case, the contract surface, the shared writes,",
            "and the exact scope you did and did not touch.",
            "",
        ]
    lesson_ids = _open_lesson_ids(root, role)
    short_items = engine.memorypack.short_entries(
        root,
        role,
        task,
        engine.memorypack.SHORT_INJECT_BYTES,
        query_role=query_role,
    )
    seen_ids = lesson_ids | {
        str(entry.get("id") or "").strip()
        for entry in short_items
        if str(entry.get("id") or "").strip()
    }
    effective_touch = "" if print_only else (instance if touch_by is None else touch_by)
    short, pack = engine.memorypack.injected_layer(
        root,
        role,
        task,
        engine.memorypack.injected_budget(root, role, task, query_role=query_role),
        effective_touch,
        exclude_ids=seen_ids,
        filter_zero_overlap=True,
        query_role=query_role,
    )
    injected = [
        engine.memorypack.index_block(root, role, task, query_role=query_role),
        *([short] if short else []),
        pack,
    ]
    out += [
        *(_open_lesson_lines(root, role)),
        "## Memory pack for this assignment (injected)",
        "```",
        *injected,
        "```",
        "",
        "## Rules that are not negotiable",
        *all_roles_rules(root),
        "- One task, one branch; never commit on the default branch.",
        "- Evidence is a command and its observed result at a revision:",
        "  `<cmd> @<sha> -> <result>`. A claim you cannot reproduce is not evidence.",
        "- Never merge your own work, never weaken or delete a test, never force-push,",
        "  never touch another lane's files or uncommitted work.",
        "- A fact only the CEO or a person holds is not yours to invent: record it with",
        f"  `teamwork attention add --by {instance} --topic '<blocker>' --ask '<what you need>'`,",
        "  leave the task `blocked`, and stop.",
        "",
        "## Budget",
        f"- at most {tool_budget} tool calls and {minutes} minutes: the supervisor kills this",
        "  run at the minute budget, so stop early rather than rush the end.",
        "- re-running a gate another role already recorded green at this revision is waste:",
        "  cite that record instead.",
        "",
        "## Report back",
        "End with exactly one line, no leading space:",
        f"`{RESULT_MARKER} <ok|blocked|failed> <one sentence naming the revision or the blocker>`",
        "",
        "- `ok` - the assignment is on the board: self-checked + PR open, or a verdict recorded.",
        "- `blocked` - a named fact outside your authority; name it and its attention item.",
        "- `failed` - the work does not hold; name the check that fails.",
        "",
    ]
    text = "\n".join(out)
    if sandbox_mode(root) == "agent-container":
        text = containerize_packet(text, root)
    return text


def slot_cap(root: Path, provider: str) -> int:
    limits = engine.load_providers(root)
    return int(limits.get(provider, limits.get("default", 8)))


def acquire_slot(root: Path, agent: str, provider: str, task: str) -> tuple:
    """Take the provider lease this lane will run under; ``(ok, cap)``."""
    cap = slot_cap(root, provider)
    with lock(root / DIR_RUNTIME / DIR_LOCKS / f"slots-{provider}.lock"):
        engine.reap_slots(root, provider, _locked=True)
        used = engine.used_slots(root, provider)
        name = safe_component(agent)
        now = f"{time.time():.3f}"
        if name in used:
            path = engine.slot_file(root, provider, agent)
            parts = path.read_text(encoding="utf-8").strip().split("|")
            while len(parts) < 4:
                parts.append("-")
            parts[2] = now
            atomic_write(path, "|".join(parts) + "\n")
            return True, cap
        if len(used) >= cap:
            return False, cap
        atomic_write(
            engine.slot_file(root, provider, agent),
            f"{name}|{now}|{now}|{task or '-'}\n",
        )
        return True, cap


def release_slot(root: Path, provider: str, agent: str, finished: float) -> bool:
    """Hand the lease back, unless a newer one was taken in the same second."""
    if not provider:
        return False
    with lock(root / DIR_RUNTIME / DIR_LOCKS / f"slots-{provider}.lock"):
        path = engine.slot_file(root, provider, agent)
        if not path.exists():
            return False
        renewed = engine.slot_renewed(root, provider, agent)
        if renewed and finished and renewed > finished + 1:
            return False
        try:
            path.unlink()
        except OSError:
            return False
        return True


def slot_holders(root: Path, provider: str = "") -> list:
    """Agents currently holding a lease: one provider, or every provider."""
    limits = engine.load_providers(root)
    providers = [provider] if provider else [p for p in sorted(limits) if p != "default"]
    out = []
    for prov in providers:
        out.extend(engine.used_slots(root, prov))
    return out


def _pid_is_zombie(pid: int) -> bool:
    try:
        stat_text = Path(f"/proc/{pid}/stat").read_text(encoding="utf-8", errors="replace")
    except OSError:
        return False
    rest = stat_text.rsplit(")", 1)[-1].lstrip()
    return rest.startswith("Z")


def _terminate_grace() -> float:
    raw = os.environ.get("TEAMWORK_TERMINATE_GRACE", "0.5")
    try:
        parsed = float(raw)
    except (TypeError, ValueError):
        parsed = 0.5
    if not math.isfinite(parsed):
        parsed = 0.5
    max_grace = max(1.0, float(getattr(lanerun, "TERMINATE_GRACE", 5.0)) + 1.0)
    return min(max_grace, max(0.05, parsed))


def terminate(pid: int) -> bool:
    """Signal the lane and its process group; escalate to SIGKILL after grace."""
    if not pid_alive(pid):
        return False
    if IS_WINDOWS or os.name == "nt":
        try:
            subprocess.run(
                ["taskkill", "/F", "/T", "/PID", str(pid)],
                capture_output=True,
                check=False,
                timeout=10,
            )
            return True
        except (OSError, subprocess.TimeoutExpired):
            return False
    sigterm = getattr(signal, "SIGTERM", 15)
    sigkill = getattr(signal, "SIGKILL", 9)
    killpg = getattr(os, "killpg", None)
    sent = False
    if killpg is not None:
        try:
            killpg(pid, sigterm)
            sent = True
        except ProcessLookupError:
            pass
        except OSError:
            return False
    if not sent:
        try:
            os.kill(pid, sigterm)
        except OSError:
            return False
    grace = _terminate_grace()
    deadline = time.monotonic() + grace
    while time.monotonic() < deadline:
        if not pid_alive(pid) or _pid_is_zombie(pid):
            return True
        time.sleep(0.05)
    if killpg is not None:
        try:
            killpg(pid, sigkill)
            return True
        except ProcessLookupError:
            pass
        except OSError:
            pass
    try:
        os.kill(pid, sigkill)
    except OSError:
        pass
    return True


class LaneSandboxError(RuntimeError):
    """The task has no worktree a container can mount; the lane must fail closed."""


def _sandbox_session(run: dict, container: str = "") -> sandbox.SandboxSession:
    backend = str(run.get("sandbox_backend") or "")
    return sandbox.SandboxSession(
        backend=backend,
        isolation=sandbox.ISOLATION.get(backend, "container"),
        container=container or str(run.get("sandbox_container") or ""),
        lane=str(run.get("id") or ""),
        worktree="",
        state=str(run.get("sandbox_state") or ""),
        image=sandbox.DEFAULT_IMAGE,
        network=sandbox.DEFAULT_NETWORK,
    )


def _has_lane_sandbox(run: dict) -> bool:
    return bool(
        run.get("sandbox_container") or run.get("sandbox_backend") or run.get("sandbox_state")
    )


def _stop_lane_sandbox(root: Path, run: dict) -> bool:
    """Stop the lane's container by its recorded name, deriving it when empty."""
    backend_name = str(run.get("sandbox_backend") or "")
    if backend_name and backend_name not in sandbox.PHASE2_BACKENDS:
        return False
    container = str(run.get("sandbox_container") or "")
    if not container:
        if not _has_lane_sandbox(run):
            return False
        lane = str(run.get("id") or "")
        if not lane:
            return False
        container = sandbox.container_name(root.name, lane)
    try:
        backend = sandbox.backend_for(backend_name or "auto")
    except sandbox.SandboxUnavailable:
        return False
    try:
        return backend.stop(_sandbox_session(run, container))
    except (sandbox.SandboxExecError, OSError):
        return False


def _task_branch(root: Path, owner: str, task_id: str) -> str:
    for task in parse_tasks(task_file(root, owner)):
        if task.get("id") == task_id:
            return str(task.get("branch") or "")
    return ""


def _review_worktree(root: Path, owner: str, task_id: str) -> Path:
    branch = _task_branch(root, owner, task_id)
    if not branch:
        raise LaneSandboxError(
            f"{owner}/{task_id} has no branch, so there is no task worktree to mount"
        )
    tree = engine.branch_worktree(engine.project_of(root), branch)
    if tree is None or not Path(tree).is_dir():
        raise LaneSandboxError(
            f"{owner}/{task_id} branch {branch} has no worktree; start it before the review lane"
        )
    return Path(tree)


def _start_task_worktree(root: Path, agent: str, task_id: str):
    project = engine.project_of(root)
    script = Path(__file__).resolve().parents[2] / "scripts" / "teamwork.py"
    command = [
        sys.executable,
        str(script),
        "--project",
        str(project),
        "branch",
        "start",
        "--agent",
        agent,
        "--task",
        task_id,
    ]
    try:
        return subprocess.run(
            command,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=120,
            check=False,
            env=os.environ.copy(),
        )
    except (OSError, subprocess.SubprocessError) as exc:
        return subprocess.CompletedProcess(command, 1, "", str(exc))


def _ensure_lane_worktree(root: Path, run: dict) -> Path:
    owner = str(run.get("review_owner") or "")
    task_id = str(run.get("task") or "")
    agent = str(run.get("agent") or "")
    if owner:
        return _review_worktree(root, owner, task_id)
    if not task_id:
        raise LaneSandboxError(
            f"lane {run.get('id')} has no task, so container mode has no worktree to mount"
        )
    tree = engine.lane_worktree(root, agent, task_id)
    if tree.is_dir():
        return tree
    done = _start_task_worktree(root, agent, task_id)
    if done.returncode != 0 or not tree.is_dir():
        detail = (done.stderr or done.stdout or "").strip().splitlines()
        reason = detail[-1] if detail else f"exit {done.returncode}"
        raise LaneSandboxError(
            f"{task_id} has no worktree at {tree} for {agent}; branch start failed: {reason}"
        )
    return tree


def _lane_cwd(root: Path, agent: str, task_id: str, review_owner: str = "") -> Path:
    """The task worktree for a work lane, the project root for a review lane.

    A work lane edits its own worktree, so it runs there. A review lane only reads
    the author's worktree and writes records, and the host treats everything
    outside its cwd as an external directory it refuses: from a worktree cwd every
    team path is external, so the review lane runs from the project root instead.
    """
    if not task_id or review_owner:
        return project_of(root)
    try:
        candidate = engine.lane_worktree(root, agent, task_id)
    except (LaneSandboxError, OSError, ValueError):
        return project_of(root)
    return candidate if candidate.is_dir() else project_of(root)


def _bwrap_agent_binds(
    state: Path,
    packet: Path,
) -> tuple[list[tuple[str, str]], list[tuple[str, str]], dict[str, str]]:
    """The read-only toolchain and the lane's own runs dir for the bwrap jail."""
    home = Path.home()
    ro: list[tuple[str, str]] = []
    found = shutil.which("opencode")
    if found:
        prefix = Path(found).parents[1]
        if prefix.is_dir():
            ro.append((str(prefix), str(prefix)))
    config = home / ".config" / "opencode"
    (state / "home" / ".config").mkdir(parents=True, exist_ok=True)
    if config.is_dir():
        ro.append((str(config), "/state/home/.config/opencode"))
    venv = Path(sys.executable).parent.parent
    if venv.is_dir():
        ro.append((str(venv), str(venv)))
    base = Path(sys.executable).resolve().parent.parent
    uv_root = home / ".local" / "share" / "uv" / "python"
    if uv_root.is_dir():
        ro.append((str(uv_root), str(uv_root)))
    elif base.is_dir() and base != venv:
        ro.append((str(base), str(base)))
    src = Path(__file__).resolve().parents[1]
    if src.is_dir():
        ro.append((str(src), str(src)))
    packet.parent.mkdir(parents=True, exist_ok=True)
    rw = [(str(packet.parent), str(packet.parent))]
    return ro, rw, {"PYTHONPATH": f"/workspace/src:{src}"}


def _create_lane_sandbox(root: Path, run: dict) -> sandbox.SandboxSession:
    """Write the three keys before create, then start the session, fail closed."""
    lane = str(run.get("id") or "")
    container = sandbox.container_name(root.name, lane)
    state = sandbox.lane_state_dir(root, lane)
    run["sandbox_backend"] = ""
    run["sandbox_container"] = container
    run["sandbox_state"] = str(state)
    try:
        backend = sandbox.backend_for("auto")
    except sandbox.SandboxUnavailable:
        write_run(root, run)
        raise
    run["sandbox_backend"] = backend.name
    write_run(root, run)
    worktree = _ensure_lane_worktree(root, run)
    provisional = sandbox.SandboxSession(
        backend=backend.name,
        isolation=sandbox.ISOLATION.get(backend.name, "container"),
        container=container,
        lane=lane,
        worktree=str(worktree),
        state=str(state),
        image=sandbox.DEFAULT_IMAGE,
        network=sandbox.DEFAULT_NETWORK,
    )
    try:
        return backend.create(
            lane=lane,
            worktree=worktree,
            state=state,
            team=root.name,
        )
    except sandbox.SandboxCreateError:
        try:
            backend.stop(provisional)
        except (sandbox.SandboxExecError, OSError):
            pass
        raise


def _fail_lane_sandbox(root: Path, run: dict, provider: str, exc: Exception) -> None:
    agent = str(run.get("agent") or "")
    run["state"] = FAILED
    run["finished"] = _stamp()
    run["error"] = str(exc)
    write_run(root, run)
    release_slot(root, provider, agent, time.time())
    engine.ledger_append(
        root,
        "lane.sandbox.create-failed",
        agent,
        str(run.get("id") or ""),
        one_line(str(exc))[:200],
        "",
        str(run.get("role") or ""),
    )
    die(f"lane {run.get('id')} ({agent}) failed closed in container mode: {exc}", 2)


def spawn(
    root: Path,
    assignments: list,
    *,
    model: str = "",
    provider: str = "",
    minutes: int = 0,
    attempt: int = 1,
    attempts: int = 0,
    resume: bool = False,
    tool_budget: int = 0,
    prompt: str = "",
    host: str = "",
    print_only: bool = False,
) -> dict:
    """Start one lane for ``assignments``; return its record, or ``{}`` when not started."""
    first = assignments[0]
    agent = first.instance
    for live in live_runs(root):
        if pascal(str(live.get("agent") or "")) == pascal(agent):
            print(
                f"# {agent} already runs lane {live['id']} - one lane per instance; "
                f"wait for it (`lane wait {live['id']}`) or stop it first"
            )
            return {}
    if not print_only and not engine._cost_gate(root):
        print(engine.COST_REFUSAL)
        return {}
    from . import orchestrator as _orchestrator

    run_id = next_run_id(root, reserve=not print_only)
    packet = packet_path(root, agent, run_id)
    log = log_path(root, agent, run_id)
    host = lane_host(root, host)
    profile = first.profile if first.profile in PROFILE_WEIGHT else "standard"
    attempts = attempts or lane_attempts(root)
    if not minutes:
        minutes = (
            sum(
                unit_minutes(root, item.profile if item.profile in PROFILE_WEIGHT else "standard")
                for item in assignments
            )
            if len(assignments) > 1
            else unit_minutes(root, profile)
        )
    if not tool_budget:
        tool_budget = (
            sum(
                unit_tool_budget(
                    root, item.profile if item.profile in PROFILE_WEIGHT else "standard"
                )
                for item in assignments
            )
            if len(assignments) > 1
            else unit_tool_budget(root, profile)
        )
    phase = ""
    tier = ""
    plan_text = ""
    plan_version = 0
    replan_reason = ""
    downgraded_reason = ""
    orch_cfg = _orchestrator.load_orchestrator_config(root)
    two_tier_active = _orchestrator.can_route_two_tier(root, orch_cfg, host)
    explicit_model = bool(model)
    explicit_provider = bool(provider)
    use_orch = (
        orch_cfg["enabled"]
        and not first.review_owner
        and bool(first.task)
        and (orch_cfg["mode"] == "roles" or two_tier_active)
    )
    if use_orch:
        task_row = _load_task_row(root, first.role, first.task)
        if print_only:
            orch_state = _orchestrator.load_state(root, first.role, first.task)
            if not orch_state:
                if orch_cfg["mode"] == "two-phase" and not _orchestrator.should_skip_plan(
                    profile, task_row, role=first.role
                ):
                    orch_state = {
                        "phase": "plan",
                        "tier": "planner",
                        "plan_path": "",
                        "plan_version": 0,
                    }
                else:
                    orch_state = {
                        "phase": "execute",
                        "tier": "executor",
                        "plan_path": "",
                        "plan_version": 0,
                    }
        else:
            orch_state = _orchestrator.ensure_state(
                root, first.role, task_row or {"id": first.task}, profile
            )
            if orch_state.get("phase") == "execute":
                trigger, trigger_reason = _orchestrator.should_trigger_replan(
                    root, task_row, orch_state
                )
                if trigger:
                    orch_state = _orchestrator.transition_handoff(
                        root, first.role, first.task, "replan", reason=trigger_reason
                    )
        phase = str(orch_state.get("phase") or "execute")
        plan_version = int(orch_state.get("plan_version") or 0)
        tier = str(
            orch_state.get("tier")
            or ("planner" if phase in ("plan", "replan", "escalated") else "executor")
        )
        replan_reason = str(orch_state.get("last_reason") or "")
        if phase in ("plan", "replan") and not print_only:
            active_planners = sum(
                1 for live in live_runs(root) if str(live.get("phase") or "") in ("plan", "replan")
            )
            if active_planners >= MAX_CONCURRENT_PLANNERS:
                print(
                    f"# {agent}: planner concurrency cap ({MAX_CONCURRENT_PLANNERS}) reached - "
                    "left queued for the next wave"
                )
                return {}
        if phase == "escalated" and not print_only:
            prior_escalated = sum(
                1
                for rec in load_runs(root)
                if str(rec.get("role") or "") == first.role
                and str(rec.get("task") or "") == first.task
                and str(rec.get("phase") or "") == "escalated"
            )
            if prior_escalated >= MAX_ESCALATED_RUNS:
                print(
                    f"# {agent}: {first.task} hit escalated run cap ({MAX_ESCALATED_RUNS}) - "
                    "left for CEO intervention"
                )
                return {}
        if phase in ("plan", "replan"):
            minutes = int(orch_cfg["plan_minutes"])
            tool_budget = int(orch_cfg["plan_tool_budget"])
        elif phase in ("execute", "escalated"):
            plan_text = _orchestrator.read_plan_text(orch_state)
        if not explicit_model:
            t_prov, t_model = _orchestrator.resolve_tier_model(root, tier, host=host)
            if t_model:
                model = t_model
            if not explicit_provider and t_prov:
                provider = t_prov
            if model:
                from . import costguard as _costguard

                tier_decision = _costguard.evaluate_tier_guard(
                    root,
                    tier,
                    model,
                    max_expensive_runs=int(orch_cfg.get("max_expensive_runs") or 0),
                    max_planner_share=float(orch_cfg.get("max_planner_share") or 0.0),
                )
                if tier_decision.action == "downgrade":
                    downgraded_reason = "; ".join(tier_decision.reasons)
                    if tier_decision.downgrade_tier == "economy":
                        d_prov, d_model = _orchestrator.resolve_tier_model(
                            root, "executor", host=host
                        )
                    else:
                        disc = _orchestrator.discover_available_models(
                            root, host=host, allow_expensive=False
                        )
                        d_spec = str(disc.get("planner") or disc.get("executor") or "")
                        d_prov, d_model = _orchestrator.split_model_spec(d_spec, host=host)
                    if d_model:
                        model = d_model
                        if not explicit_provider and d_prov:
                            provider = d_prov
    resolved = engine.resolved_model(root, agent)
    model = model or str(resolved.get("model") or "")
    provider = (
        provider
        or str(resolved.get("provider") or "")
        or os.environ.get("TEAMWORK_PROVIDER", "")
        or "default"
    )
    if "/" in model and (use_orch or (not explicit_provider and provider == "default")):
        split_prov, split_mod = _orchestrator.split_model_spec(
            model, default_provider=provider, host=host
        )
        if split_prov and not explicit_provider and provider == "default":
            provider = split_prov
        model = split_mod
    cost_tier = _orchestrator.classify_model_cost(model, provider) if model else ""
    session = f"teamwork-{root.name}-{agent}".lower() if resume else ""
    mode = sandbox_mode(root)
    text = prompt or build_packet(
        root,
        assignments,
        run_id,
        attempt,
        attempts,
        minutes,
        tool_budget,
        host,
        model,
        provider,
        phase=phase,
        tier=tier,
        plan_text=plan_text,
        touch_by="" if print_only else None,
        print_only=print_only,
        replan_reason=replan_reason,
    )
    if prompt and mode == "agent-container":
        text = containerize_packet(prompt, root)
    packet_payload = text if text.endswith("\n") else text + "\n"
    packet_bytes = len(packet_payload.encode("utf-8"))
    write_lf(packet, packet_payload)
    cli_prompt = text
    if packet_bytes > MAX_PROMPT_BYTES and not prompt:
        shown_packet = container_path(root, packet) if mode == "agent-container" else packet
        cli_prompt = (
            f"Read the lane packet at {shown_packet} and execute it exactly as written. "
            f"End the run with a `{RESULT_MARKER} <ok|replan|blocked|failed> <sentence>` line."
        )
    lane_cwd = _lane_cwd(root, agent, first.task, first.review_owner)
    if mode == "agent-container":
        argv = _builtin_argv("opencode", "opencode", cli_prompt, model, provider, session)
    else:
        argv = launcher_argv(
            root,
            agent,
            cli_prompt,
            packet,
            log,
            run_id,
            model,
            provider,
            session,
            host,
            print_only,
            cwd=lane_cwd,
        )
    if print_only:
        print(f"# packet: {packet}")
        print(f"# log:    {log}")
        print(f"# argv:   {argv}")
        return {}
    ok, cap = acquire_slot(root, agent, provider, first.task)
    if not ok:
        print(f"# {agent}: no free {provider} slot (cap {cap}) - left queued for the next wave")
        return {}
    if mode == "agent-container":
        wrapper = [
            "python",
            "-m",
            "teamwork.lanerun",
            "--run",
            container_path(root, run_path(root, run_id)),
            "--timeout",
            str(minutes * 60),
            "--outcome",
            "/state/outcome.json",
            "--",
            *argv,
        ]
    else:
        wrapper = [
            sys.executable,
            "-m",
            "teamwork.lanerun",
            "--run",
            str(run_path(root, run_id)),
            "--timeout",
            str(minutes * 60),
        ]
        if mode == "bwrap":
            wrapper += ["--outcome", "/state/outcome.json"]
        wrapper += ["--", *argv]
    run = {
        "id": run_id,
        "agent": pascal(agent),
        "role": first.role,
        "task": first.task,
        "title": first.title,
        "review_owner": first.review_owner,
        "attempt": attempt,
        "attempts": attempts,
        "source_run": first.source_run,
        "profile": profile,
        "state": STARTING,
        "host": host,
        "model": model,
        "provider": provider,
        "cost_tier": cost_tier,
        "phase": phase,
        "tier": tier,
        "plan_version": plan_version,
        "packet_bytes": packet_bytes,
        "argv": argv,
        "packet": str(packet),
        "log": str(log),
        "started": _stamp(),
        "created": time.time(),
        "deadline": time.time() + minutes * 60,
        "minutes": minutes,
        "tool_budget": tool_budget,
    }
    if downgraded_reason:
        run["downgraded_reason"] = downgraded_reason
    state: Path | None = None
    ro_binds: list[tuple[str, str]] = []
    rw_binds: list[tuple[str, str]] = []
    extra_env: dict[str, str] = {}
    agent_backend = ""
    if mode == "bwrap":
        state = sandbox.lane_state_dir(root, run_id)
        run["sandbox_backend"] = "bwrap"
        run["sandbox_state"] = str(state)
        ro_binds, rw_binds, extra_env = _bwrap_agent_binds(state, packet)
    elif mode == "agent-container":
        state = sandbox.lane_state_dir(root, run_id)
        (state / "home" / ".local" / "share" / "opencode").mkdir(parents=True, exist_ok=True)
        run["sandbox_mode"] = "agent-container"
        run["sandbox_container"] = sandbox.container_name(root.name, run_id)
        run["sandbox_state"] = str(state)
        try:
            agent_backend = sandbox.backend_for("auto").name
            run["sandbox_backend"] = agent_backend
            if first.task and (project_of(root) / ".git").exists():
                lane_cwd = _ensure_lane_worktree(root, run)
        except (sandbox.SandboxUnavailable, LaneSandboxError, ValueError, OSError) as exc:
            _fail_lane_sandbox(root, run, provider, exc)
        _relative_gitfile(lane_cwd)
        if first.review_owner and mode == "agent-container":
            lane_cwd = project_of(root)
    elif mode == "docker":
        state = sandbox.lane_state_dir(root, run_id)
        (state / "home").mkdir(parents=True, exist_ok=True)
        run["sandbox_backend"] = "docker"
        run["sandbox_container"] = sandbox.container_name(root.name, run_id)
        run["sandbox_state"] = str(state)
    write_run(root, run)
    log.parent.mkdir(parents=True, exist_ok=True)
    if mode == "container":
        try:
            session_obj = _create_lane_sandbox(root, run)
            lane_cwd = Path(session_obj.worktree)
        except (sandbox.SandboxUnavailable, LaneSandboxError, ValueError, OSError) as exc:
            _fail_lane_sandbox(root, run, provider, exc)
        write_run(root, run)
    adapter = (
        None
        if mode in ("container", "local")
        else sandbox_adapter(
            root,
            mode=mode,
            worktree=lane_cwd,
            state=state,
            ro_binds=ro_binds,
            rw_binds=rw_binds,
            extra_env=extra_env,
            backend=agent_backend,
        )
    )
    env = child_env(root, agent, run_id, review=bool(first.review_owner))
    cwd = lane_cwd
    run["cwd"] = str(cwd)
    handle = io.FileIO(log, "a")
    try:
        if adapter is None:
            pid = lanerun.detach(wrapper, handle, env, str(cwd))
        elif mode in ("bwrap", "readonly"):
            prepared, prepared_env = adapter.prepare_command(wrapper, cwd, env)
            pid = lanerun.detach(prepared, handle, prepared_env, str(cwd))
        elif mode in ("agent-container", "docker"):
            prepared, _prepared_env = adapter.prepare_command(
                wrapper,
                cwd,
                env,
                name=str(run["sandbox_container"]),
            )
            pid = lanerun.detach(prepared, handle, os.environ.copy(), str(cwd))
        else:
            info = adapter.start(run_id, wrapper, cwd, env, float(minutes * 60))
            pid = int(info["pid"])
    except OSError as exc:
        _stop_lane_sandbox(root, run)
        release_slot(root, provider, agent, time.time())
        run["state"] = FAILED
        run["finished"] = _stamp()
        run["error"] = f"{type(exc).__name__}: {exc}"
        write_run(root, run)
        die(f"could not start lane {run_id} ({agent}): {exc}", 2)
    finally:
        handle.close()
    run["pid"] = pid
    run["state"] = RUNNING
    run["heartbeat"] = _stamp()
    write_run(root, run)
    engine.ledger_append(
        root,
        "lane.start",
        agent,
        run_id,
        f"{first.handle or 'lane'} attempt {attempt}/{attempts} on {provider} "
        f"({minutes}m, host {host})",
        "",
        first.role,
    )
    return run


def _task_branch_head(root: Path, role: str, task_id: str) -> str:
    """The revision a task's own branch is at, or ``""`` when it has no branch yet."""
    tasks = parse_tasks(task_file(root, role))
    index = find_task(tasks, task_id)
    if index is None:
        return ""
    branch = str(tasks[index].get("branch") or "")
    if not branch:
        return ""
    result = gitutil.run_git(project_of(root), "rev-parse", "--verify", "--quiet", branch)
    return result.stdout.strip() if result.returncode == 0 else ""


def capture_short_layer(root: Path, run: dict) -> dict:
    """The harness writer of the short layer: one note per finished lane (Memory.md 15.1)."""
    task = str(run.get("task") or "")
    role = str(run.get("role") or "")
    instance = str(run.get("agent") or "")
    result = run.get("result") or {}
    verdict = str(result.get("verdict") or "")
    if not (task and role and instance and verdict):
        return {}
    note = " ".join(str(result.get("note") or "").split())
    body = f"{task} {verdict}: {note}" if note else f"{task} {verdict}"
    path = role_dir(root, role) / F_SHORT
    with engine.memory_session(
        root, role, instance, reason=f"lane exit {task}", strict=False
    ) as claim:
        if claim is None:
            return {}
        entries = parse_memory(path)
        if any(str(entry.get("src") or "") == task for entry in entries):
            return {}
        entry = new_entry(
            body,
            f"lane:{task}",
            2,
            by=instance,
            src=task,
            rev=_task_branch_head(root, role, task),
        )
        entries.append(entry)
        write_memory(path, entries, F_SHORT, role)
        engine.ledger_append(
            root,
            "memory.add",
            instance,
            f"lane:{task}",
            f"lane exit note: {task} {verdict}",
            entry["rev"],
            role,
        )
        return parse_memory(path)[-1]


ABORTED_REQUEST = ("request was aborted", "this operation was aborted")


def transcript_aborted(log: object) -> str:
    """The whole transcript is one of the host's aborted-request lines: no call ran."""
    try:
        text = Path(str(log or "")).read_text(errors="ignore").strip().lower()
    except OSError:
        return ""
    return text if text in ABORTED_REQUEST else ""


ABORT_NOTE = (
    "the whole transcript is an aborted request: no tool call ran, so the packet "
    "goes back smaller, not longer"
)


def name_the_abort(run: dict) -> None:
    """Say what ended the lane: a request that never ran, not a clock."""
    run["state"] = FAILED
    run["cause"] = "request aborted"
    run["error"] = ABORT_NOTE


def _read_run_record(root: Path, run_id: str) -> dict | None:
    if not run_id:
        return None
    path = run_path(root, run_id)
    if not path.is_file():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def refresh(root: Path, run: dict) -> dict:
    """Reconcile one record with its process, its outcome file and its budget."""
    if run.get("state") not in LIVE:
        return run
    with lock(root / DIR_RUNTIME / DIR_LOCKS / "lanes.lock"):
        latest = _read_run_record(root, str(run.get("id") or ""))
        if latest is not None:
            run.clear()
            run.update(latest)
        if run.get("state") not in LIVE:
            return run
        outcome = read_outcome(root, run)
        finished = time.time()
        if outcome:
            state = str(outcome.get("state") or "")
            if state in ("timeout", "interrupted"):
                run["state"] = TIMEOUT if state == "timeout" else STOPPED
            else:
                run["state"] = EXITED if int(outcome.get("exit") or 0) == 0 else FAILED
            run["exit"] = outcome.get("exit")
            run["finished"] = outcome.get("at") or _stamp()
            run["seconds"] = outcome.get("seconds")
            if outcome.get("error"):
                run["error"] = outcome["error"]
            if transcript_aborted(run.get("log")):
                name_the_abort(run)
        elif not int(run.get("pid") or 0) and run.get("state") == STARTING:
            created = float(run.get("created") or 0)
            if not created or time.time() - created < STARTING_GRACE_SECONDS:
                run["heartbeat"] = _stamp()
                write_run(root, run)
                return run
            run["state"] = LOST
            run["finished"] = _stamp()
            run["error"] = "never produced a pid inside the start grace window"
        elif not pid_alive(int(run.get("pid") or 0)):
            run["finished"] = _stamp()
            if transcript_aborted(run.get("log")):
                name_the_abort(run)
            else:
                run["state"] = LOST
                run["error"] = (
                    "the process ended without writing an outcome file (crash or kill -9)"
                )
        else:
            minutes = int(run.get("minutes") or 0) or lane_minutes(root)
            deadline = float(run.get("deadline") or 0)
            if not deadline:
                created = float(run.get("created") or 0)
                if created:
                    deadline = created + minutes * 60
            when, cpu = activity(run, finished)
            aborted = transcript_aborted(run.get("log"))
            if cpu is not None:
                run["activity_cpu"] = cpu
            silent_for = finished - when
            if aborted:
                terminate(int(run.get("pid") or 0))
                run["finished"] = _stamp()
                name_the_abort(run)
            elif deadline and finished > deadline:
                terminate(int(run.get("pid") or 0))
                run["state"] = TIMEOUT
                run["cause"] = "budget"
                run["finished"] = _stamp()
                run["error"] = "the supervisor killed it at the minute budget"
            elif cpu is not None and silent_for >= silence_seconds(minutes):
                terminate(int(run.get("pid") or 0))
                run["state"] = TIMEOUT
                run["cause"] = "silent"
                run["finished"] = _stamp()
                run["error"] = (
                    f"silent for {int(silent_for)}s of its {minutes}m budget: no CPU tick for "
                    f"a third of the clock, killed early"
                )
            else:
                run["heartbeat"] = _stamp()
                if cpu is None:
                    run["silence"] = "not judgeable: this host has no per-process CPU time"
                write_run(root, run)
                return run
        if _has_lane_sandbox(run):
            _stop_lane_sandbox(root, run)
        run["result"] = read_result(Path(str(run.get("log") or "")))
        for key in (
            "packet_bytes",
            "log_bytes",
            "input_tokens",
            "output_tokens",
            "total_tokens",
            "cost_usd",
            "estimated_cost_usd",
            "cost_tier",
            "tokens_estimated",
        ):
            if outcome and key in outcome:
                run[key] = outcome[key]
        if "total_tokens" not in run:
            from . import orchestrator as _orchestrator

            pkt_bytes = int(run.get("packet_bytes") or 0)
            pkt_path = Path(str(run.get("packet") or ""))
            if not pkt_bytes and pkt_path.is_file():
                try:
                    pkt_bytes = pkt_path.stat().st_size
                except OSError:
                    pkt_bytes = 0
            run.update(
                _orchestrator.estimate_tokens_and_cost_from_file(
                    pkt_bytes,
                    Path(str(run.get("log") or "")),
                    tier=str(run.get("tier") or ""),
                    model=str(run.get("model") or ""),
                )
            )
        res_verdict = str((run.get("result") or {}).get("verdict") or "").lower()
        res_note = str((run.get("result") or {}).get("note") or "")
        if res_verdict == "replan" and run.get("task") and run.get("role"):
            from . import orchestrator as _orchestrator

            if _orchestrator.orchestrator_enabled(root) or _orchestrator.load_state(
                root, str(run["role"]), str(run["task"])
            ):
                new_state = _orchestrator.transition_handoff(
                    root,
                    str(run["role"]),
                    str(run["task"]),
                    "replan",
                    reason=res_note or "LANE-RESULT: replan",
                )
                run["replan_requested"] = True
                run["next_phase"] = new_state.get("phase") or "replan"
                if run.get("state") == FAILED:
                    run["state"] = EXITED
        elif (
            str(run.get("phase") or "") in ("plan", "replan")
            and run.get("task")
            and run.get("role")
            and not run.get("plan_stall_escalated")
        ):
            from . import orchestrator as _orchestrator

            run_role = str(run["role"])
            run_task = str(run["task"])
            run_phase = str(run["phase"])
            run_pv = int(run.get("plan_version") or 0)
            orch_state = _orchestrator.load_state(root, run_role, run_task)
            froze_plan = (
                str(orch_state.get("phase") or "") == "execute"
                and int(orch_state.get("plan_version") or 0) > run_pv
            )
            if (
                orch_state
                and not froze_plan
                and str(orch_state.get("phase") or "") in ("plan", "replan")
            ):
                prior_unfrozen = sum(
                    1
                    for rec in load_runs(root)
                    if str(rec.get("id") or "") != str(run.get("id") or "")
                    and str(rec.get("role") or "") == run_role
                    and str(rec.get("task") or "") == run_task
                    and str(rec.get("phase") or "") == run_phase
                    and int(rec.get("plan_version") or 0) == run_pv
                    and str(rec.get("state") or "") in TERMINAL
                )
                if prior_unfrozen + 1 >= 2:
                    esc = _orchestrator.transition_handoff(
                        root,
                        run_role,
                        run_task,
                        "escalated",
                        reason=f"{run_phase} exited {prior_unfrozen + 1} times without freezing a plan",
                    )
                    run["plan_stall_escalated"] = True
                    run["next_phase"] = esc.get("phase") or "escalated"
        elif (
            str(run.get("phase") or "") == "execute"
            and run.get("task")
            and run.get("role")
            and not run.get("review_owner")
            and res_verdict not in ("ok", "replan")
            and not run.get("exec_stall_replanned")
        ):
            from . import orchestrator as _orchestrator
            from .layout import task_file as _task_file
            from .records import find_task as _find_task
            from .records import parse_tasks as _parse_tasks

            run_role = str(run["role"])
            run_task = str(run["task"])
            task_status = ""
            qpath = _task_file(root, run_role)
            if qpath.is_file():
                try:
                    trows = _parse_tasks(qpath)
                    tidx = _find_task(trows, run_task)
                    if tidx is not None:
                        task_status = str(trows[tidx].get("status") or "").strip().lower()
                except (OSError, ValueError):
                    task_status = ""
            orch_state = _orchestrator.load_state(root, run_role, run_task)
            if (
                task_status not in ("selfcheck", "review", "done")
                and orch_state
                and str(orch_state.get("phase") or "") == "execute"
            ):
                note_text = res_note or str(run.get("error") or "")
                fail_match = re.search(
                    r"\b([1-9]\d*)\s+(?:failed|failures?|errors?)\b", note_text, re.IGNORECASE
                )
                failure_count = int(fail_match.group(1)) if fail_match else None
                one_line = " ".join(note_text.split())[:120]
                sig = (
                    f"{res_verdict or str(run.get('state') or '')}|"
                    f"{one_line}|"
                    f"{_task_branch_head(root, run_role, run_task)}"
                )
                run_pv = int(run.get("plan_version") or orch_state.get("plan_version") or 0)
                stalled, stall_why, _updated = _orchestrator.record_execute_attempt(
                    root,
                    run_role,
                    run_task,
                    plan_version=run_pv,
                    failure_count=failure_count,
                    signature=sig,
                )
                if stalled:
                    new_state = _orchestrator.transition_handoff(
                        root,
                        run_role,
                        run_task,
                        "replan",
                        reason=f"execution stalled: {stall_why}",
                    )
                    run["exec_stall_replanned"] = True
                    run["next_phase"] = new_state.get("phase") or "replan"
        capture_short_layer(root, run)
        if release_slot(
            root, str(run.get("provider") or ""), str(run.get("agent") or ""), finished
        ):
            run["slot_released"] = True
        engine.ledger_append(
            root,
            "lane.finish",
            str(run.get("agent") or ""),
            str(run.get("id") or ""),
            f"{run.get('state')} exit={run.get('exit', '-')} "
            f"result={(run.get('result') or {}).get('verdict', '-')} "
            f"task={run.get('task') or run.get('review_owner') or '-'}",
            "",
            str(run.get("role") or ""),
        )
        write_run(root, run)
        should_open_cause = not run.get("cause_opened") and (
            run.get("state") == TIMEOUT or run.get("cause") == "request aborted"
        )
        if should_open_cause:
            run["cause_opened"] = True
            write_run(root, run)
    if should_open_cause:
        open_timeout_cause(root, run)
    return run


def open_timeout_cause(root: Path, run: dict) -> dict:
    """One root-cause record and one P1 attention item per timeout (D-20261117-CEO-7).

    A timeout is not a retry trigger: the budget the unit was given was wrong, or
    the unit was, so the record asks for that cause and the attention item names the
    timed-out task, which is what holds it for a person in `stage`.
    """
    agent = str(run.get("agent") or "")
    role = str(run.get("role") or "") or resolve_role(agent)
    task = str(run.get("task") or run.get("review_owner") or "")
    cause = str(run.get("cause") or "budget")
    minutes = int(run.get("minutes") or 0)
    reason = str(run.get("error") or "no cause recorded")
    what = "timed out" if run.get("state") == TIMEOUT else "ended"
    title = f"Root cause: {task or run.get('id')} {what} ({cause}) on {agent}"
    body = (
        f"Lane {run.get('id')} ({agent}, {role}, {minutes}m budget) ended {cause}: {reason}. "
        f"Task: {task or '-'}. Name why the unit did not fit its profile budget and fix "
        f"that cause; a second timeout on the same task is not retried with the same "
        f"shape."
    )
    record: dict = {}
    if role:
        path = task_file(root, role)
        with lock(root / DIR_RUNTIME / DIR_LOCKS / f"role-{role}.lock"):
            tasks = parse_tasks(path)
            entry = new_task(title, "P1", tags="lanes,timeout", body=body, review="na")
            entry["area"] = "lanes"
            entry["kind"] = "bug"
            tasks.append(entry)
            write_tasks(path, tasks, role)
            record = tasks[-1]
        engine.ledger_append(
            root,
            "task.add",
            agent,
            str(record.get("id") or ""),
            f"[P1] {title} (timeout cause of {run.get('id')})",
            "",
            role,
        )
    text = (
        f"{agent} lane {run.get('id')} {what} ({cause}) on {task or 'no task'} "
        f"after {minutes}m: {reason}. Root cause dug out in {record.get('id') or 'the queue'}."
    )
    named = task.upper() if re.fullmatch(r"T-\d+", task.upper()) else ""
    with lock(root / DIR_RUNTIME / DIR_LOCKS / "attention.lock"):
        items = parse_attention(attention_path(root))
        item = new_attention(text, "blocker", agent, named)
        items.append(item)
        write_attention(attention_path(root), items)
    engine.ledger_append(
        root,
        "attention.add",
        agent,
        item["id"],
        f"[blocker] {task} {one_line(text)[:90]}",
    )
    return {"record": str(record.get("id") or ""), "attention": item["id"]}


def settle(root: Path, fold: bool = False) -> list:
    """Reconcile every live record. Cheap enough to call before each wave.

    ``fold`` is opt-in: only a command that already moves seats (a swarm wave,
    `lane reap`) may fold a finished one, so `status`, `status --json`,
    `status_snapshot` and `lane status` stay read-only (Design.md 10.9). The same
    flag retires what a finished lane left behind (T-0088), so every wake cleans
    up instead of waiting for a human to run `lane reap`.
    """
    runs = [refresh(root, run) for run in load_runs(root)]
    if fold:
        from . import engine

        cleanup_finished(root)
        engine.fold_finished_seats(root)
    return runs


def wait_any(root: Path, live: list, poll: float, deadline: float) -> bool:
    """Sleep until one live lane ends (or the deadline). True when something ended."""
    while True:
        for run in live:
            if refresh(root, run).get("state") not in LIVE:
                return True
        if deadline and time.monotonic() > deadline:
            return False
        time.sleep(poll)


def work_handle(run: dict) -> str:
    """What this lane was handed, in the one form every listing prints."""
    task = str(run.get("task") or "")
    owner = str(run.get("review_owner") or "")
    if owner and task:
        return f"{owner}/{task}"
    return task or "packet"


def format_run(run: dict, full: bool = False) -> str:
    result = run.get("result") or {}
    bits = [
        f"{run.get('id')}",
        f"{str(run.get('agent') or ''):14s}",
        f"{str(run.get('state') or ''):9s}",
        f"task={work_handle(run)}",
        f"attempt={run.get('attempt')}/{run.get('attempts')}",
        f"pid={run.get('pid', '-')}",
    ]
    if result.get("verdict"):
        bits.append(f"result={result['verdict']}")
    if full:
        bits.append(f"log={run.get('log')}")
    return " ".join(bits)


def _claim_task(root: Path, assignment: Assignment) -> bool:
    path = task_file(root, assignment.role)
    with lock(root / DIR_RUNTIME / DIR_LOCKS / f"role-{assignment.role}.lock"):
        tasks = parse_tasks(path)
        index = find_task(tasks, assignment.task)
        if index is None:
            return False
        task = tasks[index]
        raw_holder = str(task.get("claimed_by") or "").strip()
        holder = pascal(raw_holder) if raw_holder else ""
        if holder and holder != pascal(assignment.instance):
            return False
        if task["status"] not in ("todo", "doing"):
            return False
        task["status"] = "doing"
        task["claimed_by"] = assignment.instance
        task["updated"] = today_iso()
        write_tasks(path, tasks, assignment.role)
    engine.ledger_append(
        root,
        "task.claim",
        assignment.instance,
        assignment.task,
        f"lane dispatch: {assignment.title}",
        "",
        assignment.role,
    )
    return True


def ready_tasks(root: Path, role: str) -> list:
    tasks = parse_tasks(task_file(root, role))
    lookup = local_dep_map(tasks)
    cache: dict = {}
    mode, _source = engine.load_pulse_mode(root)
    ready = [task for task in tasks if executable(task, lookup, cache, root)]
    if mode != "auto":
        ready = [task for task in ready if not engine.task_is_inferred(task)]
    ready.sort(
        key=lambda task: (PRIORITY_ORDER.get(task["priority"], 9), task["created"], task["id"])
    )
    return ready


@dataclass(frozen=True)
class Measurement:
    """How much work is in hand, measured from records, and what it justifies.

    ``score`` is a unit weight, not a count: a prose unit is 1, a code unit 2 and a
    security/release/data unit 3, plus one for a bug fix (proving the failure costs
    a cycle). The lane count is ``ceil(score / WEIGHT_PER_LANE)`` bounded by the
    free provider slots and ``LaneMax``, so a single prose task runs one lane and a
    board full of code fans out - the swarm is sized by the work, never by a number
    a caller had to guess.
    """

    score: int
    band: str
    lanes: int
    ready: int
    reviews: int
    adopted: int
    profiles: dict
    profile_minutes: dict
    open_tasks: int
    queues: int
    features: int
    deps: int
    in_flight: int
    free_slots: int
    lane_max: int
    capped_by: str
    tool_budget_override: int

    def lines(self) -> list:
        profiles = (
            ", ".join(f"{name} {count}" for name, count in sorted(self.profiles.items()) if count)
            or "none"
        )
        return [
            f"## complexity (score {self.score} -> {self.band})",
            f"- ready: {self.ready} task unit(s) ({profiles}) from {self.queues} queue(s)",
            f"- reviews: {self.reviews} unclaimed deliverable(s)",
            f"- assigned: {self.adopted} unit(s) claimed with no live lane",
            f"- queue: {self.open_tasks} open task(s), {self.features} open feature(s), "
            f"{self.deps} dependency edge(s)",
            f"- in flight: {self.in_flight} lane(s), {self.free_slots} free provider slot(s)",
            f"- policy: up to {self.lanes} lane(s) this wave, bound by {self.capped_by} "
            f"(LaneMax {self.lane_max}); " + self.budget_text(),
        ]

    def budget_text(self) -> str:
        if self.tool_budget_override:
            return (
                f"budget per unit: {self.tool_budget_override} call(s) "
                "(LaneToolBudget overrides the profile table)"
            )
        used = [name for name in ("fast", "standard", "deep") if self.profiles.get(name)]
        if not used:
            return "no unit to budget"
        return "budget per unit: " + ", ".join(
            f"{name} {PROFILE_TOOL_BUDGET[name]} call(s)/{self.profile_minutes[name]}m"
            for name in used
        )


def unit_minutes(root: Path, profile: str) -> int:
    """The wall clock a unit of this profile gets, scaled from ``LaneMinutes``."""
    factor = PROFILE_MINUTES_FACTOR.get(profile, 1.0)
    return max(int(round(lane_minutes(root) * factor)), 5)


def unit_tool_budget(root: Path, profile: str) -> int:
    """Tool calls a unit of this profile gets; ``LaneToolBudget`` overrides the table."""
    if "LaneToolBudget" in _settings(root):
        return lane_tool_budget(root)
    return PROFILE_TOOL_BUDGET.get(profile, DEFAULT_TOOL_BUDGET)


def complexity_band(score: int) -> str:
    for ceiling, name in COMPLEXITY_BANDS:
        if score <= ceiling:
            return name
    return COMPLEXITY_BANDS[-1][1]


def lane_max(root: Path) -> int:
    return max(_setting_int(root, "LaneMax", DEFAULT_LANE_MAX), 1)


def _active_provider_names(root: Path, limits: Mapping[str, int]) -> list[str]:
    from . import orchestrator as _orchestrator

    raw_settings = _settings(root)
    active: set[str] = set()
    for key in raw_settings:
        name = str(key)
        if name in config.SETTINGS_NON_PROVIDER or name == "default":
            continue
        if name in limits:
            active.add(name)
    for live in live_runs(root):
        prov = str(live.get("provider") or "").strip()
        if prov and prov in limits:
            active.add(prov)
    models = raw_settings.get("Models")
    if isinstance(models, dict):
        for scope in ("roles", "agents"):
            bucket = models.get(scope)
            if not isinstance(bucket, dict):
                continue
            for entry in bucket.values():
                if not isinstance(entry, dict):
                    continue
                prov = str(entry.get("provider") or "").strip()
                if prov and prov in limits:
                    active.add(prov)
    orch_cfg = raw_settings.get("Orchestrator")
    if isinstance(orch_cfg, dict) and orch_cfg.get("enabled"):
        for field in ("planner", "executor", "reviewer_alt"):
            spec = str(orch_cfg.get(field) or "").strip()
            if spec:
                prov, _mod = _orchestrator.split_model_spec(spec)
                if prov and prov in limits:
                    active.add(prov)
    env_prov = (os.environ.get("TEAMWORK_PROVIDER") or "").strip()
    if env_prov and env_prov in limits:
        active.add(env_prov)
    if active:
        return sorted(active)
    if "default" in limits:
        return ["default"]
    return [prov for prov in sorted(limits) if prov != "default"]


def measure(root: Path, limit: int = 0) -> Measurement:
    """Read the board and decide how many lanes this wave justifies."""
    open_reviews = list(engine.open_review_items(root))
    units = []
    profiles = {"fast": 0, "standard": 0, "deep": 0}
    ready_count = 0
    open_tasks = 0
    queues = 0
    deps = 0
    for role in list_roles(root):
        tasks = parse_tasks(task_file(root, role))
        open_tasks += sum(1 for task in tasks if task["status"] in ("todo", "doing", "selfcheck"))
        deps += sum(
            len([part for part in (task.get("deps") or "").split(",") if part.strip()])
            for task in tasks
        )
        ready = ready_tasks(root, role)
        if ready:
            queues += 1
        for task in ready:
            profile, _reason = engine.review_profile_for(root, role, task)
            units.append((profile, task))
            ready_count += 1
    for owner, task in open_reviews:
        profile, _reason = engine.review_profile_for(root, owner, task)
        units.append((profile, task))
    adopted = adopted_plan(root)
    for item in adopted:
        units.append((item.profile, {"kind": ""}))
    for profile, _task in units:
        profiles[profile] = profiles.get(profile, 0) + 1
    score = sum(
        PROFILE_WEIGHT.get(profile, 2) + (1 if task.get("kind") == "bug" else 0)
        for profile, task in units
    )
    limits = engine.load_providers(root)
    active_providers = _active_provider_names(root, limits)
    free_slots = sum(
        max(limits[prov] - len(engine.used_slots(root, prov)), 0) for prov in active_providers
    )
    ceiling = lane_max(root)
    capped_by = "the complexity score"
    lanes = 0 if not units else max(1, -(-score // WEIGHT_PER_LANE))
    if limit and lanes > limit:
        lanes = limit
        capped_by = "--lanes"
    if lanes > ceiling:
        lanes = ceiling
        capped_by = "LaneMax"
    if lanes > free_slots:
        lanes = free_slots
        capped_by = "free provider slots"
    features = sum(
        1 for record in engine.visible_feature_records(root) if record.get("state") != "done"
    )
    return Measurement(
        score=score,
        band=complexity_band(score),
        lanes=max(lanes, 0),
        ready=ready_count,
        reviews=len(open_reviews),
        adopted=len(adopted),
        profiles=profiles,
        profile_minutes={name: unit_minutes(root, name) for name in PROFILE_WEIGHT},
        open_tasks=open_tasks,
        queues=queues,
        features=features,
        deps=deps,
        in_flight=len(live_runs(root)),
        free_slots=free_slots,
        lane_max=ceiling,
        capped_by=capped_by,
        tool_budget_override=(lane_tool_budget(root) if "LaneToolBudget" in _settings(root) else 0),
    )


def _capacity(root: Path) -> dict:
    """One lane, one assignment: which instances may take work in this wave.

    A lane is a process with its own context, so a wave hands it exactly one unit
    and lets the other idle instances take the rest - that is where the parallelism
    comes from. ``LANE_WIP`` stays the pulse's rule: one lane may hold two tasks in
    one run it starts itself, which is a different shape from a supervised wave.
    """
    claims = engine.held_review_items(root)
    claim_holders = {
        pascal(lane) for _owner, task, lane, _age in claims if engine.review_is_held(task)
    }
    out: dict = {}
    for agent in list_agents(root):
        role = resolve_role(agent)
        if role == "reviewer":
            out[agent] = 0 if pascal(agent) in claim_holders else 1
            continue
        held = sum(
            1
            for task in parse_tasks(task_file(root, role))
            if task["status"] in ("doing", "selfcheck")
            and str(task.get("claimed_by") or "").strip()
            and pascal(str(task.get("claimed_by"))) == pascal(agent)
        )
        out[agent] = 0 if held else 1
    return out


def _profile_of(root: Path, role: str, task: dict) -> str:
    profile, _reason = engine.review_profile_for(root, role, task)
    return profile if profile in PROFILE_WEIGHT else "standard"


def timed_out(runs: list, task: str) -> bool:
    """A task that already burned a timeout is a root-cause job, not a retry."""
    return any(str(run.get("task") or "") == task and run.get("state") == TIMEOUT for run in runs)


def _attempts_used(
    runs: list,
    agent: str,
    task: str,
    *,
    phase: str = "",
    plan_version: int | None = None,
) -> int:
    """The highest attempt any run of this lane spent on this task within the phase slice."""
    used = 0
    for run in runs:
        if str(run.get("task") or "") != task:
            continue
        if pascal(str(run.get("agent") or "")) != pascal(agent):
            continue
        if phase and str(run.get("phase") or "") != phase:
            continue
        if plan_version is not None and int(run.get("plan_version") or 0) != plan_version:
            continue
        used = max(used, int(run.get("attempt") or 1))
    return used


def _phase_runs_count(
    runs: list,
    role: str,
    task: str,
    phase: str,
    plan_version: int | None = None,
) -> int:
    count = 0
    for run in runs:
        if str(run.get("task") or "") != task:
            continue
        if str(run.get("role") or "") != role:
            continue
        if str(run.get("phase") or "") != phase:
            continue
        if plan_version is not None and int(run.get("plan_version") or 0) != plan_version:
            continue
        count += 1
    return count


def adopted_plan(root: Path, attempts: int = 0) -> list:
    """Work the board already assigned to a lane that is not running.

    ``pulse --commit`` claims tasks and review claims before any process exists, and
    a lane can die after claiming. Both leave the same shape: a record saying an
    instance owns the work, and no live process behind it. The supervisor adopts
    that work instead of planning around it, which is what lets one command
    (`pulse --commit`, the default mode) hand the dispatch to the lanes without
    losing it.

    Every such claim is adopted while an attempt is left, and each adoption spends
    one: the lane starts at ``used + 1``, so a claim whose lane died is restarted
    rather than left stalled (T-0089). :func:`reconcile_stalled` releases the claim
    once :func:`lane_attempts` is spent, so adoption cannot re-plan the same task
    forever - the runaway measured at 783 waves in one run came from a bound that
    skipped every claim with a spent attempt and left it stalled with nothing to
    reconcile it.
    """
    from . import orchestrator as _orchestrator

    limit = attempts or lane_attempts(root)
    live = {pascal(str(run.get("agent") or "")) for run in live_runs(root)}
    runs = load_runs(root)
    out: list = []
    for role in list_roles(root):
        for task in parse_tasks(task_file(root, role)):
            if task["status"] not in ("doing", "selfcheck"):
                continue
            holder = str(task.get("claimed_by") or "").strip()
            if not holder or pascal(holder) in live:
                continue
            orch_state = _orchestrator.load_state(root, role, task["id"])
            phase = str(orch_state.get("phase") or "") if orch_state else ""
            pv = int(orch_state.get("plan_version") or 0) if orch_state else None
            if phase == "escalated":
                if _phase_runs_count(runs, role, task["id"], "escalated") >= MAX_ESCALATED_RUNS:
                    continue
            used = _attempts_used(runs, holder, task["id"], phase=phase, plan_version=pv)
            if used >= limit:
                continue
            if timed_out(runs, task["id"]):
                continue
            out.append(
                Assignment(
                    holder,
                    role,
                    task["id"],
                    task["title"],
                    attempt=used + 1,
                    profile=_profile_of(root, role, task),
                    adopted=True,
                )
            )
    for owner, task, claim, _age in engine.held_review_items(root):
        lane = str(claim or task.get("review_claim") or "").strip()
        if not lane or pascal(lane) in live:
            continue
        used = _attempts_used(runs, lane, task["id"])
        if used >= 1 or used >= limit:
            continue
        out.append(
            Assignment(
                lane,
                resolve_role(lane),
                task["id"],
                task["title"],
                owner,
                attempt=1,
                profile=_profile_of(root, owner, task),
                adopted=True,
            )
        )
    return out


def _run_covered_task(run: dict, task_id: str, claimed_at: str = "") -> bool:
    """Did this run take the claim being released?

    A lane started with `--review-owner` and no `--task` records an empty task: its
    whole job was that review, and it holds the claim all the same. Matching only on
    the id left such a claim held by a lost lane until its lease ran out.

    Matching on "no recorded task" alone is worse, and was: the lane history keeps
    every earlier prompt lane, so a stale empty-task run released a **fresh** claim
    before its own lane had started - a duplicate review of a live deliverable. So an
    empty-task run only covers a claim it started after, which ties the run to the
    claim instead of to the task id. A run that recorded the id still matches on it.
    """
    recorded = str(run.get("task") or "").strip()
    if recorded:
        return recorded.endswith(task_id)
    started = str(run.get("started") or "").strip()
    return bool(claimed_at and started and started >= claimed_at)


def release_dead_review_claims(root: Path) -> list:
    """Release a review claim whose lane is gone, without waiting out the lease.

    A lease exists so a slow review is not stolen, not so a dead lane keeps holding
    the deliverable. The lease is 40 minutes for a standard profile; a lane that dies
    at minute 25 leaves the queue blocked for 15 more with no live process behind the
    claim, and re-dispatching is refused until someone releases it by hand. So a
    claim whose holder has no live lane and at least one terminal run is released on
    the same reconcile that folds the seat.

    A claim with **no** run at all is kept: that is a lane about to start, not a dead
    one, and releasing it would let two lanes take the same deliverable.
    """
    live = {pascal(str(run.get("agent") or "")) for run in live_runs(root)}
    runs = load_runs(root)
    released: list = []
    for role, task, lane, _age in engine.held_review_items(root):
        holder = pascal(lane)
        if not holder or holder in live:
            continue
        if not any(
            pascal(str(run.get("agent") or "")) == holder
            and _run_covered_task(run, task["id"], str(task.get("review_claim_ts") or ""))
            and str(run.get("state") or "") in TERMINAL
            for run in runs
        ):
            continue
        if engine.review_claim_clear(root, role, task["id"], by=holder):
            released.append(f"{role}/{task['id']}")
    if released:
        print(
            "# reconcile: released "
            f"{len(released)} review claim(s) whose lane is gone: " + ", ".join(released)
        )
        engine.ledger_append(
            root,
            "review.claim.released",
            "reconcile",
            ", ".join(released),
            "the holder has no live lane and its run is terminal: released without waiting out the lease",
            "",
            "",
        )
    return released


def reconcile_stalled(root: Path, attempts: int = 0) -> list:
    """Restart or release a claimed task whose lane is gone (T-0089).

    A stalled seat is a claim (``doing``/``selfcheck``) whose instance holds no live
    lane. :func:`adopted_plan` restarts it while an attempt is left; once
    :func:`lane_attempts` is spent nothing would ever touch it again, so the claim
    is released through :func:`release_assignment`: the claim clears, the task goes
    back to the board as ``blocked`` with the reason in its findings - ``todo`` would
    hand it straight back to the same swarm wave, which is the runaway the attempt
    bound exists to stop - and the seat folds on the same reconcile.

    Returns the handles released. Called from the fold path only
    (``engine._foldable_instances``), so a wake and ``instance prune`` reconcile and
    ``status`` stays read-only; a second reconcile with nothing exhausted releases
    nothing and appends nothing.
    """
    from . import orchestrator as _orchestrator

    limit = attempts or lane_attempts(root)
    live = {pascal(str(run.get("agent") or "")) for run in live_runs(root)}
    runs = load_runs(root)
    released: list = []
    for role in list_roles(root):
        for task in parse_tasks(task_file(root, role)):
            if task["status"] not in ("doing", "selfcheck"):
                continue
            holder = str(task.get("claimed_by") or "").strip()
            if not holder or pascal(holder) in live:
                continue
            orch_state = _orchestrator.load_state(root, role, task["id"])
            phase = str(orch_state.get("phase") or "") if orch_state else ""
            pv = int(orch_state.get("plan_version") or 0) if orch_state else None
            escalated_capped = (
                phase == "escalated"
                and _phase_runs_count(runs, role, task["id"], "escalated") >= MAX_ESCALATED_RUNS
            )
            if not escalated_capped and (
                _attempts_used(runs, holder, task["id"], phase=phase, plan_version=pv) < limit
            ):
                continue
            reason = (
                f"released by reconcile: {MAX_ESCALATED_RUNS} escalated run(s) spent and no live lane"
                if escalated_capped
                else f"released by reconcile: {limit} lane attempt(s) spent and no live lane"
            )
            assignment = Assignment(holder, role, task["id"], task["title"])
            if release_assignment(
                root,
                assignment,
                status="blocked",
                note=reason,
            ):
                released.append(f"{holder}/{task['id']}")
    if released:
        names = ", ".join(released)
        engine.ledger_append(
            root,
            "task.release",
            "reconcile",
            ", ".join(released),
            f"{limit} attempt(s) spent and no live lane: blocked, claim cleared",
            "",
            "",
        )
        print(f"# reconcile: released {len(released)} stalled claim(s): {names}")
    return released


def dispatch_plan(root: Path, limit: int = 0) -> list:
    """The next wave, computed from the board: ready tasks, then unclaimed reviews."""
    mode, _source = engine.load_pulse_mode(root)
    if mode != "auto":
        return []
    capacity = _capacity(root)
    records = engine.visible_feature_records(root)
    open_reviews = list(engine.open_review_items(root))
    plan: list = []
    by_role: dict = {}
    for agent in sorted(capacity):
        by_role.setdefault(resolve_role(agent), []).append(agent)
    suite_first: set = set()
    for role, instances in sorted(by_role.items()):
        if role == "reviewer":
            for instance in instances:
                if not open_reviews or capacity[instance] <= 0:
                    continue
                owner, task = open_reviews.pop(0)
                if not _review_can_credit(root, owner, task):
                    suite_first.add(f"{owner}/{task['id']}")
                plan.append(
                    Assignment(
                        instance,
                        role,
                        task["id"],
                        task["title"],
                        owner,
                        profile=_profile_of(root, owner, task),
                    )
                )
                capacity[instance] -= 1
            continue
        items = ready_tasks(root, role)
        for instance in instances:
            while items and capacity[instance] > 0:
                index = next(
                    (
                        at
                        for at, candidate in enumerate(items)
                        if claim_allows(candidate, instance)
                        and engine.feature_executable_by(root, instance, candidate, records)
                    ),
                    None,
                )
                if index is None:
                    break
                item = items.pop(index)
                plan.append(
                    Assignment(
                        instance,
                        role,
                        item["id"],
                        item["title"],
                        profile=_profile_of(root, role, item),
                    )
                )
                capacity[instance] -= 1
    backlogged = _review_backlogged(root, open_reviews)

    def rank(item) -> tuple:
        """Cheap work first, and a review that must run the suite starts last.

        A code deliverable with no creditable record at its revision makes its
        Reviewer pay the full suite; the Tester's own record is what makes the
        second run unnecessary (`SKILL.md` 5h/5i, `Throughput` 6). So a lane that
        can produce that record goes out ahead of the review that needs it, and
        the review that must run the suite goes last - ordered, never blocked, so
        a missing Tester record cannot deadlock a review.
        """
        if not item.review_owner:
            return (1, 0) if backlogged else (0, 0)
        tier = 2 if f"{item.review_owner}/{item.task}" in suite_first else 1
        return (0, tier) if backlogged else (1, tier)

    plan.sort(key=rank)
    return plan[:limit] if limit else plan


def _review_can_credit(root: Path, owner: str, task: dict) -> bool:
    """True when another role already recorded a passing result at this revision."""
    credits, _stale, _context_stale = engine.creditable_tests(root, owner, task)
    return bool(credits)


def _review_backlogged(root: Path, unclaimed: list) -> bool:
    """The documented fan-out trigger: more unclaimed reviews than 2x the lanes."""
    lanes = max(len(engine.instances_of(root, "reviewer")), 1)
    return len(unclaimed) > REVIEW_BACKLOG_RATIO * lanes


def retry_plan(root: Path, attempts: int = 0) -> list:
    """Assignments a finished lane did not progress, inside the attempt budget.

    A retry is decided from the record, never from an exit code: a lane that exits
    0 having claimed nothing, and a lane that crashes after claiming, both leave the
    same board state and get the same second attempt.
    """
    from . import orchestrator as _orchestrator

    limit = attempts or lane_attempts(root)
    all_runs = load_runs(root)
    out: list = []
    for run in all_runs:
        if run.get("retried") or run.get("state") not in TERMINAL:
            continue
        if run.get("state") == TIMEOUT:
            continue
        if not run.get("task") or run.get("review_owner"):
            continue
        agent = str(run.get("agent") or "")
        role = resolve_role(agent)
        task_id = str(run.get("task"))
        run_phase = str(run.get("phase") or "")
        run_pv = int(run.get("plan_version") or 0)
        orch_state = _orchestrator.load_state(root, role, task_id)
        if orch_state:
            cur_phase = str(orch_state.get("phase") or "")
            cur_pv = int(orch_state.get("plan_version") or 0)
            if run_phase in ("plan", "replan") and cur_phase == "execute" and cur_pv > run_pv:
                continue
            if run_phase and run_phase != cur_phase:
                continue
            if run_pv != cur_pv and cur_phase == "execute":
                continue
            attempt = _attempts_used(all_runs, agent, task_id, phase=cur_phase, plan_version=cur_pv)
            if cur_phase == "escalated":
                if _phase_runs_count(all_runs, role, task_id, "escalated") >= MAX_ESCALATED_RUNS:
                    continue
        else:
            attempt = int(run.get("attempt") or 1)
        if attempt >= limit:
            continue
        tasks = parse_tasks(task_file(root, role))
        index = find_task(tasks, task_id)
        if index is None:
            continue
        task = tasks[index]
        raw_holder = str(task.get("claimed_by") or "").strip()
        holder = pascal(raw_holder) if raw_holder else ""
        progressed = (
            task.get("self_check") == "passed"
            or task.get("pr")
            or task["status"] in ("review", "done", "dropped", "blocked")
            or (holder and holder != pascal(agent))
        )
        if progressed:
            continue
        out.append(
            Assignment(
                agent,
                role,
                task["id"],
                task["title"],
                attempt=attempt + 1,
                source_run=str(run.get("id") or ""),
                profile=str(run.get("profile") or _profile_of(root, role, task)),
            )
        )
    return out


def release_assignment(
    root: Path, assignment: Assignment, status: str = "todo", note: str = ""
) -> bool:
    """Undo a claim this supervisor made when the lane could not start.

    A claim with no process behind it is worse than no claim: the instance looks
    busy, the task never becomes ready again, and the next wave plans around work
    nobody is doing. Only the fields this dispatcher wrote are cleared.

    ``status`` and ``note`` let a reconcile give the task back as ``blocked`` with
    its reason, instead of ``todo`` where the next wave would take it again.
    """
    if assignment.review_owner:
        path = task_file(root, assignment.review_owner)
        with lock(root / DIR_RUNTIME / DIR_LOCKS / f"role-{assignment.review_owner}.lock"):
            tasks = parse_tasks(path)
            index = find_task(tasks, assignment.task)
            if index is None:
                return False
            task = tasks[index]
            if pascal(str(task.get("review_claim") or "")) != pascal(assignment.instance):
                return False
            for field in (
                "review_claim",
                "review_claim_ts",
                "review_claim_profile",
                "review_claim_lease",
            ):
                task.pop(field, None)
            write_tasks(path, tasks, assignment.review_owner)
        return True
    path = task_file(root, assignment.role)
    with lock(root / DIR_RUNTIME / DIR_LOCKS / f"role-{assignment.role}.lock"):
        tasks = parse_tasks(path)
        index = find_task(tasks, assignment.task)
        if index is None:
            return False
        task = tasks[index]
        holder = pascal(str(task.get("claimed_by") or ""))
        if holder != pascal(assignment.instance) or task["status"] not in ("doing", "selfcheck"):
            return False
        if task.get("self_check") == "passed" or task.get("pr"):
            return False
        task["status"] = status
        task["claimed_by"] = ""
        if note:
            task["findings"] = note
        task["updated"] = today_iso()
        write_tasks(path, tasks, assignment.role)
    return True


def _claim(root: Path, assignment: Assignment) -> bool:
    if assignment.review_owner:
        return engine._pulse_review_claim(
            root, assignment.review_owner, assignment.task, assignment.instance
        )
    return _claim_task(root, assignment)


def lane_status_payload(root: Path, live_only: bool = False) -> list:
    """The lane table as data: one dict per record, reconciled with its process.

    The host UI (a pi extension, a dashboard) renders this; the engine owns the
    reconciliation, so the display cannot disagree with `lane status`. Fields are
    the ones a person watching a wave needs: who, what, since when, how long is
    left, and how it ended.
    """
    runs = settle(root)
    if live_only:
        runs = [run for run in runs if run.get("state") in LIVE]
    out = []
    now = time.time()
    for run in runs:
        result = run.get("result") or {}
        deadline = float(run.get("deadline") or 0)
        out.append(
            {
                "id": run.get("id"),
                "agent": run.get("agent"),
                "role": run.get("role"),
                "task": work_handle(run),
                "title": run.get("title") or "",
                "state": run.get("state"),
                "live": run.get("state") in LIVE,
                "pid": run.get("pid"),
                "started": run.get("started"),
                "finished": run.get("finished"),
                "elapsed_seconds": round(max(now - float(run.get("created") or now), 0), 1),
                "minutes": run.get("minutes"),
                "seconds_left": max(round(deadline - now), 0) if deadline else None,
                "attempt": run.get("attempt"),
                "attempts": run.get("attempts"),
                "profile": run.get("profile"),
                "review_owner": run.get("review_owner") or "",
                "model": run.get("model") or "",
                "provider": run.get("provider") or "",
                "phase": run.get("phase") or "",
                "tier": run.get("tier") or "",
                "packet_bytes": int(run.get("packet_bytes") or 0),
                "total_tokens": int(run.get("total_tokens") or 0),
                "cost_usd": float(run.get("cost_usd") or 0.0),
                "verdict": result.get("verdict") or "",
                "note": result.get("note") or "",
                "error": run.get("error") or "",
                "log": run.get("log") or "",
            }
        )
    return out


def cmd_lane(args) -> int:
    root = project_root(args)
    verb = args.lane_cmd
    if verb == "list":
        if getattr(args, "json", False):
            payload = lane_status_payload(root, live_only=not args.all)
            if args.limit:
                payload = payload[-args.limit :]
            print(json.dumps(payload, indent=2, sort_keys=True))
            return 0 if payload else 3
        runs = load_runs(root)
        if not args.all:
            runs = [run for run in runs if run.get("state") in LIVE]
        if args.limit:
            runs = runs[-args.limit :]
        print(f"# Lane runs ({len(runs)}) @ {root}")
        if not runs:
            print("- none")
            return 3
        for run in runs:
            print("- " + format_run(refresh(root, run), full=args.full))
        return 0
    if verb == "logs":
        run = find_run(root, args.handle)
        refresh(root, run)
        body = tail(Path(str(run.get("log") or "")), args.lines)
        print(f"# {run['id']} {run['agent']} [{run['state']}] {run.get('log')}")
        print(body or "# (no output yet)")
        return 0
    if verb == "status":
        if getattr(args, "json", False):
            payload = lane_status_payload(root, live_only=args.live)
            print(json.dumps(payload, indent=2, sort_keys=True))
            return 0 if payload else 3
        if args.handle:
            runs = [refresh(root, find_run(root, args.handle))]
        else:
            runs = settle(root)
        if args.live:
            runs = [run for run in runs if run.get("state") in LIVE]
        print(f"# Lane status ({len(runs)})")
        if not runs:
            print("- no lane record")
            return 3
        for run in runs:
            result = run.get("result") or {}
            print(f"- {format_run(run, full=True)}")
            if result.get("note"):
                print(f"    {result.get('verdict')}: {result['note']}")
            if run.get("error"):
                print(f"    error: {run['error']}")
        return 0
    if verb == "wait":
        deadline = time.monotonic() + (args.timeout if args.timeout > 0 else 0)
        pending = [find_run(root, handle) for handle in args.handles]
        while True:
            live = [run for run in pending if refresh(root, run).get("state") in LIVE]
            if not live:
                break
            if args.timeout > 0 and time.monotonic() > deadline:
                print(f"# {len(live)} lane(s) still running after {args.timeout}s")
                return 3
            time.sleep(min(lane_poll(root), 5.0))
        print(f"# {len(pending)} lane(s) ended")
        for run in pending:
            print("- " + format_run(run, full=True))
        return 0 if all(run.get("state") == EXITED for run in pending) else 1
    if verb == "stop":
        run = find_run(root, args.handle)
        refresh(root, run)
        if run.get("state") not in LIVE:
            _stop_lane_sandbox(root, run)
            print(f"# {run['id']} already {run.get('state')}")
            return 0
        reason = (args.reason or "").strip()
        terminate(int(run.get("pid") or 0))
        for _ in range(100):
            if not pid_alive(int(run.get("pid") or 0)):
                break
            time.sleep(0.05)
        run["state"] = STOPPED
        _stop_lane_sandbox(root, run)
        run["finished"] = _stamp()
        run["stopped_by"] = args.by or "operator"
        run["reason"] = reason or "operator stop"
        release_slot(root, str(run.get("provider") or ""), str(run.get("agent") or ""), time.time())
        engine.ledger_append(
            root,
            "lane.stop",
            run["stopped_by"],
            str(run["id"]),
            f"{run['agent']} {run.get('task') or '-'}: {run['reason']}",
            "",
            str(run.get("role") or ""),
        )
        write_run(root, run)
        print(f"# stopped {run['id']} ({run['agent']}): {run['reason']}")
        return 0
    if verb == "reap":
        touched = 0
        for run in load_runs(root):
            before = run.get("state")
            after = refresh(root, run).get("state")
            if after not in LIVE and _has_lane_sandbox(run):
                _stop_lane_sandbox(root, run)
            if before in LIVE and after not in LIVE:
                touched += 1
                print(f"- reaped {run['id']} ({run['agent']}) -> {after}")
        for path in lanes_dir(root).glob("*.tmp"):
            try:
                path.unlink()
            except OSError:
                pass
        print(f"# reaped {touched} lane(s); {len(live_runs(root))} still running")
        if not getattr(args, "keep", False):
            recycled = _recycle_finished(root, getattr(args, "by", "") or "ceo")
            if recycled:
                print("# recycled " + ", ".join(recycled))
            cleaned = cleanup_finished(root, getattr(args, "by", "") or "supervisor")
            for line in cleaned:
                print(line)
        return 0
    if verb == "preempt":
        return _lane_preempt(root, args)
    if verb == "resume":
        return _lane_resume(root, args)
    return _lane_start(root, args)


def _lane_preempt(root: Path, args) -> int:
    """Stop a lane for an urgent message and pause the task it was working on.

    Preemption is the supervisor's action, never a peer's: one process cannot
    interrupt another agent mid-turn, so the lane is stopped, its task is marked
    ``paused`` with the message that displaced it, and the next wave runs the
    urgent work. ``lane resume`` puts the task back on the queue.
    """
    run = find_run(root, args.handle)
    refresh(root, run)
    message_id = (args.message or "").strip()
    agent = str(run.get("agent") or "")
    task_id = str(run.get("task") or "")
    if run.get("state") not in LIVE:
        _stop_lane_sandbox(root, run)
        print(f"# {run['id']} already {run.get('state')}; nothing to preempt")
        return 0
    reason = (args.reason or "").strip() or f"urgent message {message_id or '(unnamed)'}"
    terminate(int(run.get("pid") or 0))
    for _ in range(100):
        if not pid_alive(int(run.get("pid") or 0)):
            break
        time.sleep(0.05)
    run["state"] = STOPPED
    _stop_lane_sandbox(root, run)
    run["finished"] = _stamp()
    run["stopped_by"] = args.by or "supervisor"
    run["reason"] = reason
    run["preempted_by"] = message_id
    release_slot(root, str(run.get("provider") or ""), agent, time.time())
    write_run(root, run)
    paused = None
    if task_id:
        note = f"paused for {message_id} ({reason})" if message_id else f"paused ({reason})"
        paused = engine.set_task_status(
            root, task_id, "paused", note=note, by=run["stopped_by"], paused_by=message_id
        )
    engine.ledger_append(
        root,
        "lane.preempt",
        str(run["stopped_by"]),
        str(run["id"]),
        f"{agent} {task_id or '-'} paused for {message_id or reason}",
        "",
        str(run.get("role") or ""),
    )
    print(f"# {run['id']} stopped; {agent}" + (f" task {task_id} paused" if paused else " freed"))
    print(f"#   next: run the urgent message, then `teamwork lane resume {task_id}`")
    return 0


def _lane_resume(root: Path, args) -> int:
    """Put a paused task back on its queue at `doing`, which is where preemption found it."""
    task = engine.set_task_status(root, args.task, "doing", note="", by=args.by or "supervisor")
    if task is None:
        print(f"# no task '{args.task}' on any queue")
        return 2
    print(f"# {args.task} resumed: doing ({task.get('claimed_by') or 'unclaimed'})")
    return 0


def _lane_start(root: Path, args) -> int:
    agent = engine.validate_actor(root, args.agent, "lane")[0]
    role = resolve_role(agent)
    if args.prompt_file and args.prompt:
        die("pass --prompt or --prompt-file, not both", 2)
    prompt = args.prompt or ""
    if args.prompt_file:
        prompt = Path(args.prompt_file).read_text(encoding="utf-8")
    claimed_here = False
    if args.review_owner:
        if not args.task:
            die("--review-owner needs --task <T-id> (the deliverable to review)", 2)
        owner = resolve_role(args.review_owner)
        tasks = parse_tasks(task_file(root, owner))
        index = find_task(tasks, args.task)
        if index is None:
            die(f"no task {args.task} on the {owner} queue", 2)
        assignment = Assignment(
            agent,
            role,
            args.task,
            tasks[index]["title"],
            owner,
            args.attempt,
            profile=_profile_of(root, owner, tasks[index]),
        )
        if not args.print and not engine._pulse_review_claim(root, owner, args.task, agent):
            die(
                f"{owner}/{args.task} is not reviewable for {agent}: it is already "
                "passed, held by another lane, or not in review",
                2,
            )
    elif args.task:
        matches = engine.matching_tasks(root, args.task, role)
        if not matches:
            die(f"no task {args.task} on the {role} queue", 2)
        task = matches[0][0]
        claimed_here = task["status"] == "todo"
        assignment = Assignment(
            agent,
            role,
            task["id"],
            task["title"],
            attempt=args.attempt,
            profile=_profile_of(root, role, task),
        )
        if not args.print and not _claim_task(root, assignment):
            die(
                f"{task['id']} is not claimable by {agent}: it is done, blocked, or held "
                f"by {task.get('claimed_by') or 'another lane'}",
                2,
            )
    else:
        assignment = Assignment(agent, role, attempt=args.attempt)
    assignments = [assignment]
    run = spawn(
        root,
        assignments,
        model=args.model,
        provider=args.provider,
        minutes=args.minutes if args.minutes is not None else 0,
        attempt=args.attempt,
        attempts=args.attempts or lane_attempts(root),
        resume=args.resume,
        tool_budget=args.tool_budget or 0,
        prompt=prompt,
        host=args.host,
        print_only=args.print,
    )
    if not run:
        if claimed_here and not args.print:
            release_assignment(root, assignment)
        return 0 if args.print else 3
    print(
        f"# lane {run['id']} started: {run['agent']} ({run['role']})"
        f" <- {assignment.handle or 'packet'} on {run['provider']}"
        f" for {run['minutes']}m (pid {run['pid']})"
    )
    print(f"# packet {run['packet']}")
    print(f"# log    {run['log']}")
    print(f"# follow `teamwork lane status {run['id']}` / `teamwork lane logs {run['id']}`")
    return 0


def _swarm_dry_run(root: Path, measurement, cap: int, fixed: bool, attempts: int) -> int:
    retries = retry_plan(root, attempts)
    adopted = adopted_plan(root, attempts)
    planned = len(retries) + len(adopted)
    target = cap if fixed else max(measurement.lanes, min(planned, measurement.lane_max))
    target = max(min(target, measurement.lane_max, measurement.free_slots), 0)
    taken = {pascal(item.instance) for item in [*retries, *adopted]}
    fresh = dispatch_plan(root, max(target - planned, 0)) if target > planned else []
    next_wave = [*retries, *adopted] + [
        item for item in fresh if pascal(item.instance) not in taken
    ]
    next_wave = next_wave[:target] if target else []
    print(f"## wave 1 (dry run, {len(next_wave)} lane(s) would start)")
    for item in next_wave:
        origin = (
            f"retry of {item.source_run}"
            if item.source_run
            else ("adopted claim" if item.adopted else "ready")
        )
        print(
            f"- {item.instance:14s} <- {item.handle or 'packet'}"
            f" attempt {item.attempt}/{attempts} profile {item.profile} ({origin})"
        )
    if not next_wave:
        print("- nothing runnable: no ready task, no unclaimed review, no adopted claim, no retry")
        return 3
    return 0


def _is_two_phase_assignment(root: Path, item: Assignment) -> bool:
    if not item.task or item.review_owner:
        return False
    from . import orchestrator as _orchestrator

    orch_cfg = _orchestrator.load_orchestrator_config(root)
    if not orch_cfg.get("enabled") or orch_cfg.get("mode") != "two-phase":
        return False
    task_row = _load_task_row(root, item.role, item.task)
    return not _orchestrator.should_skip_plan(item.profile, task_row, role=item.role)


def group_launches(launches: list, root: Path | None = None) -> list:
    """One lane per instance: at most two units, retry-first, no duplicate handle.

    Two-phase orchestrator tasks stay single-unit (one task per lane) so plan/execute
    state never mixes two deliverables on one process.
    """
    groups: dict = {}
    seen: set = set()
    single_unit: set = set()
    for item in launches:
        agent_key = pascal(item.instance)
        key = (agent_key, item.handle)
        if key in seen:
            continue
        seen.add(key)
        is_single = root is not None and _is_two_phase_assignment(root, item)
        bucket = groups.setdefault(agent_key, [])
        if bucket and (agent_key in single_unit or is_single):
            continue
        if len(bucket) >= 2:
            continue
        bucket.append(item)
        if is_single:
            single_unit.add(agent_key)
    return list(groups.values())


def _wave_target(measurement, retries: int, cap: int, fixed: bool) -> int:
    """Lanes this wave: the policy, or the caller's fixed count, never over the caps."""
    if fixed:
        target = cap
    else:
        target = max(measurement.lanes, min(retries, measurement.lane_max))
    target = min(target, measurement.lane_max, measurement.free_slots)
    return max(target, 0)


def cmd_swarm(args) -> int:
    root = project_root(args)
    if not (root / DIR_RUNTIME).is_dir() and not (root / "Roles").is_dir():
        die(f"no workspace at {root}: run `teamwork.py init` first (or fix TEAMWORK_ROOT)")
    mode, source = engine.load_pulse_mode(root, args.mode or "")
    minutes = args.minutes if args.minutes is not None else swarm_minutes(root)
    poll = args.poll if args.poll else lane_poll(root)
    attempts = lane_attempts(root)
    cap = max(int(args.lanes or 0), 0)
    fixed = bool(getattr(args, "fixed", False))
    quiet_header = bool(getattr(args, "quiet_header", False))
    if fixed and not cap:
        die("--fixed needs --lanes N: it turns the complexity policy off", 2)
    measurement = measure(root, cap)
    if not quiet_header:
        print(f"# Swarm ({root})")
        print(
            f"# accept mode: {mode} (from {source}) | attempts {attempts}"
            f" | swarm budget {minutes or 'none'}m | sizing: "
            + ("fixed" if fixed else "complexity")
        )
        for line in measurement.lines():
            print(line)
        print(engine.memory_dream_line(root))
        scale_plan = engine._scale_plan(root) if getattr(args, "scale", True) else []
        if scale_plan:
            print(
                "## scale plan ("
                + ", ".join(f"{role} +{count}" for role, count in scale_plan)
                + ")"
            )
        print()
    else:
        scale_plan = engine._scale_plan(root) if getattr(args, "scale", True) else []
    if args.dry_run:
        return _swarm_dry_run(root, measurement, cap, fixed, attempts)
    if not engine._cost_gate(root):
        print(engine.COST_REFUSAL)
        return 3
    if mode != "auto":
        die(
            f"swarm dispatch needs the accept mode auto, and it is {mode} (from {source}). "
            "Set PulseMode to auto in Settings.json or pass --mode auto when you mean it.",
            2,
        )
    if scale_plan:
        added = engine._apply_scale(root, scale_plan, args.by or "ceo")
        if added:
            print(f"# scaled to the work: added {', '.join(added)}")
            measurement = measure(root, cap)
            for line in measurement.lines():
                print(line)
            print()
    engine.reap_slots(root)
    actor = engine.validate_actor(root, args.by or "ceo", "lane supervisor")[0]
    deadline = time.monotonic() + minutes * 60 if minutes else 0.0
    engine.ledger_append(
        root,
        "swarm.start",
        actor,
        "-",
        f"complexity={measurement.score}/{measurement.band} "
        f"lanes<={cap or measurement.lanes} attempts={attempts} budget={minutes or 'none'}m"
        f" sizing={'fixed' if fixed else 'complexity'}",
    )
    started: list = []
    wave = 0
    previous = -1
    stalled = 0
    last_signature = None
    streaming = not bool(getattr(args, "wait", False)) and not args.waves
    if streaming:
        print(
            "# async: dispatch this wave and return; the lanes run independently. "
            "Reconcile and refill with the next `pulse --commit --spawn` wake."
        )
    while True:
        if deadline and time.monotonic() > deadline:
            print(f"# swarm budget of {minutes}m reached")
            break
        if args.waves and wave >= args.waves:
            break
        settle(root, fold=True)
        bus_keys = messages.bus_keys_for(os.environ.get("PI_SESSION_ID", "").strip(), root.name)
        preempt_urgent(root, actor, bus_keys=bus_keys)
        busy_now = {
            pascal(str(run.get("agent") or ""))
            for run in live_runs(root)
            if run.get("state") in LIVE
        }
        urgent_now = urgent_instances(root, bus_keys=bus_keys)
        for name in urgent_now:
            if pascal(name) in busy_now:
                continue
            role = resolve_role(name)
            started_message = spawn(
                root,
                [
                    Assignment(
                        instance=name,
                        role=role,
                        task="",
                        title="drain the urgent mailbox",
                        profile="standard",
                    )
                ],
                prompt=message_packet(
                    root, name, unit_minutes(root, "standard"), bus_keys=bus_keys
                ),
                minutes=unit_minutes(root, "standard"),
            )
            if started_message:
                print(f"- {name:14s} <- urgent mailbox ({started_message['id']})")
        resumed = resume_paused_tasks(root, actor, bus_keys=bus_keys)
        for task_id in resumed:
            print(f"- resumed {task_id} (urgent mailbox drained)")
        measurement = measure(root, cap)
        retries = retry_plan(root, attempts)
        target = _wave_target(measurement, len(retries), cap, fixed)
        if previous >= 0 and target != previous:
            rising = "up" if target > previous else "down"
            print(
                f"# scale {rising}: {previous} -> {target} lane(s) "
                f"(score {measurement.score} -> {measurement.band}, "
                f"bound by {measurement.capped_by})"
            )
            engine.ledger_append(
                root,
                "swarm.scale",
                actor,
                "-",
                f"{previous} -> {target} lane(s) at score {measurement.score} ({measurement.band})",
            )
        previous = target
        launches = list(retries) + adopted_plan(root)
        taken = {pascal(item.instance) for item in launches}
        need = target - len(taken)
        if need > 0:
            for item in dispatch_plan(root, need):
                if pascal(item.instance) in taken:
                    continue
                taken.add(pascal(item.instance))
                launches.append(item)
        groups = group_launches(launches, root=root)[:target] if target else []
        launches = [item for group in groups for item in group]
        signature = (
            tuple(sorted(item.handle for item in launches)),
            tuple(sorted(f"{item.instance}:{item.attempt}" for item in launches)),
        )
        stalled = stalled + 1 if signature == last_signature else 0
        last_signature = signature
        if stalled >= STALE_WAVE_LIMIT:
            print(
                "# three waves planned the same assignments: the board did not move, "
                "so the swarm stops and leaves them to the CEO"
            )
            break
        if not launches:
            live_now = live_runs(root)
            if not live_now:
                print("# no runnable work and no live lane: swarm idle - stopping")
                break
            if streaming:
                print(
                    f"# async: {len(live_now)} lane(s) still running and nothing to add; "
                    "returning - the next wake reconciles them"
                )
                break
            wait_any(root, live_now, poll, deadline)
            continue
        wave += 1
        print(
            f"## wave {wave}: {len(groups)} lane(s), {len(launches)} unit(s)"
            f" [score {measurement.score} -> {measurement.band}, target {target} lane(s)]"
        )
        started_now = []
        for group in groups:
            fresh = [item for item in group if not item.source_run and not item.adopted]
            claimed = []
            lost = False
            for item in fresh:
                if _claim(root, item):
                    claimed.append(item)
                else:
                    print(f"- {item.instance:14s} <- {item.handle}: claim lost, skipped")
                    lost = True
            if lost and not claimed:
                continue
            units = sorted(
                [item for item in group if item not in fresh] + claimed,
                key=lambda item: -PROFILE_WEIGHT.get(item.profile, 2),
            )
            run = spawn(
                root,
                units,
                minutes=args.lane_minutes if args.lane_minutes is not None else 0,
                attempt=max(item.attempt for item in units),
                attempts=attempts,
                host=args.host,
            )
            if not run:
                for item in claimed:
                    release_assignment(root, item)
                continue
            started_now.append(run)
            started.append(run)
            for item in units:
                if item.source_run:
                    source_run = find_run(root, item.source_run)
                    source_run["retried"] = True
                    write_run(root, source_run)
                origin = (
                    f"retry {item.source_run}"
                    if item.source_run
                    else ("adopted" if item.adopted else "ready")
                )
                print(
                    f"- {run['id']} {run['agent']:14s} <- {item.handle or 'packet'}"
                    f" attempt {item.attempt}/{attempts} profile {item.profile}"
                    f" ({origin})"
                )
            print(
                f"  {run['minutes']}m, {run['tool_budget']} call(s), pid {run['pid']},"
                f" packet {run['packet']}"
            )
        engine.ledger_append(
            root,
            "swarm.wave",
            actor,
            "-",
            f"wave {wave}: started {len(started_now)} lane(s) at score "
            f"{measurement.score} ({measurement.band}), target {target}: "
            + ", ".join(str(run["id"]) for run in started_now),
        )
        if streaming:
            print(
                "# async: wave dispatched, nothing is waited on; "
                "`lane status --live` shows it, the next wake refills"
            )
            break
        live = live_runs(root)
        if live:
            wait_any(root, live, poll, deadline)
    settled = {str(run.get("id")): run for run in settle(root)}
    started = [settled.get(str(run.get("id")), run) for run in started]
    print()
    print(f"## swarm summary ({len(started)} lane(s) started in {wave} wave(s))")
    if not started:
        print("- nothing ran")
    for run in started:
        result = run.get("result") or {}
        print(f"- {format_run(run)}" + (f"  {result.get('note', '')}" if result else ""))
    blocked = [run for run in started if (run.get("result") or {}).get("verdict") == "blocked"]
    failed = [run for run in started if run.get("state") in (FAILED, TIMEOUT, LOST)]
    if blocked:
        print(f"# {len(blocked)} lane(s) reported blocked: read `teamwork attention list`")
    if failed:
        print(f"# {len(failed)} lane(s) died without finishing: `teamwork lane logs <id>`")
    engine.ledger_append(
        root,
        "swarm.stop",
        actor,
        "-",
        f"{wave} wave(s), {len(started)} lane(s), blocked={len(blocked)} failed={len(failed)}",
    )
    return 0


def add_parsers(sub, common) -> None:
    """`lane` and `swarm` command surface."""
    s = sub.add_parser("lane", parents=[common], help="start/inspect/stop one agent lane")
    lsub = s.add_subparsers(dest="lane_cmd", required=True)
    p = lsub.add_parser("start", parents=[common], help="start one lane process")
    p.add_argument("--agent", required=True, help="the instance that will act (developer-1)")
    p.add_argument("--task", default="", help="task to claim and hand to the lane")
    p.add_argument("--review-owner", default="", help="role whose task this lane reviews")
    p.add_argument("--prompt", default="", help="override the generated packet")
    p.add_argument("--prompt-file", default="", help="read the packet from a file")
    p.add_argument("--model", default="", help="model override (default: the agent's)")
    p.add_argument("--provider", default="", help="provider whose slot this lane leases")
    p.add_argument("--minutes", type=int, default=None, help="wall-clock budget in minutes")
    p.add_argument("--tool-budget", type=int, default=0, help="tool calls the packet allows")
    p.add_argument("--attempt", type=int, default=1, help="attempt number, for the packet")
    p.add_argument("--attempts", type=int, default=0, help="attempt budget, for the packet")
    p.add_argument("--resume", action="store_true", help="reuse the lane's host session")
    p.add_argument("--host", default="", help="host CLI to launch (default: detected)")
    p.add_argument("--print", action="store_true", help="print packet and argv, start nothing")
    p.set_defaults(func=cmd_lane)
    p = lsub.add_parser("list", parents=[common], help="live lane records (--all: history)")
    p.add_argument("--all", action="store_true", help="include ended lanes")
    p.add_argument("--limit", type=int, default=0, help="show the last N records")
    p.add_argument("--full", action="store_true", help="include the log path")
    p.add_argument("--json", action="store_true", help="machine-readable rows for a host UI")
    p.set_defaults(func=cmd_lane)
    p = lsub.add_parser("status", parents=[common], help="reconcile and print lane state")
    p.add_argument("handle", nargs="?", default="", help="run id or instance name")
    p.add_argument("--json", action="store_true", help="machine-readable rows for a host UI")
    p.add_argument("--live", action="store_true", help="only lanes still running")
    p.set_defaults(func=cmd_lane)
    p = lsub.add_parser("logs", parents=[common], help="tail a lane's log")
    p.add_argument("handle")
    p.add_argument("--lines", type=int, default=40)
    p.set_defaults(func=cmd_lane)
    p = lsub.add_parser("wait", parents=[common], help="block until lanes end")
    p.add_argument("handles", nargs="+")
    p.add_argument("--timeout", type=int, default=0, help="seconds to wait, 0 = forever")
    p.set_defaults(func=cmd_lane)
    p = lsub.add_parser("stop", parents=[common], help="stop a live lane and free its slot")
    p.add_argument("handle")
    p.add_argument("--reason", default="", help="why it is stopped (recorded)")
    p.add_argument("--by", default="", help="who stopped it")
    p.set_defaults(func=cmd_lane)
    p = lsub.add_parser(
        "reap",
        parents=[common],
        help="reconcile dead lanes, free their slots and recycle their instances",
    )
    p.add_argument(
        "--keep",
        action="store_true",
        help="reconcile the lanes but leave the finished instances staffed",
    )
    p.add_argument("--by", default="ceo", help="who recycles them (provenance)")
    p.set_defaults(func=cmd_lane)
    p = lsub.add_parser(
        "preempt",
        parents=[common],
        help="stop a lane for an urgent message and pause the task it was working on",
    )
    p.add_argument("handle")
    p.add_argument("--message", default="", help="the urgent message id that displaces it")
    p.add_argument("--reason", default="", help="why (recorded)")
    p.add_argument("--by", default="", help="who preempted it")
    p.set_defaults(func=cmd_lane)
    p = lsub.add_parser(
        "resume", parents=[common], help="put a paused task back on its queue at doing"
    )
    p.add_argument("task")
    p.add_argument("--by", default="", help="who resumed it")
    p.set_defaults(func=cmd_lane)

    s = sub.add_parser(
        "swarm",
        parents=[common],
        help="dynamic wave supervisor: dispatch, spawn, retry, review, stop",
    )
    ssub = s.add_subparsers(dest="swarm_cmd", required=True)
    p = ssub.add_parser(
        "run",
        parents=[common],
        help="dispatch the next wave asynchronously and return (or --wait to drain)",
    )
    p.add_argument(
        "--lanes",
        type=int,
        default=0,
        help="cap on lanes per wave (default: the complexity policy, LaneMax)",
    )
    p.add_argument(
        "--fixed",
        action="store_true",
        help="turn the complexity policy off and run exactly --lanes every wave",
    )
    p.add_argument("--waves", type=int, default=0, help="max waves in --wait mode, 0 = until idle")
    p.add_argument(
        "--wait",
        action="store_true",
        help="block: wait for a lane to end, re-measure and dispatch the next wave until the "
        "board drains (the batch mode; the default dispatches one wave and returns)",
    )
    p.add_argument("--minutes", type=int, default=None, help="swarm budget, 0 = none")
    p.add_argument("--lane-minutes", type=int, default=None, help="per-lane budget override")
    p.add_argument("--poll", type=float, default=0.0, help="seconds between supervisor polls")
    p.add_argument("--mode", default="", help="accept mode override for this run")
    p.add_argument("--host", default="", help="host CLI to launch (default: detected)")
    p.add_argument("--by", default="", help="supervisor identity (default: ceo)")
    p.add_argument("--dry-run", action="store_true", help="print the next wave only")
    p.add_argument(
        "--no-scale",
        dest="scale",
        action="store_false",
        help="dispatch to the current roster only; never add instances for the wave",
    )
    p.set_defaults(func=cmd_swarm)


def _recycle_finished(root: Path, by: str) -> list:
    """Retire the seat of every finished lane, under the roster's own fold policy.

    A finished lane is a job that is done: its slot and lease are already released,
    and the seat it occupied is pure cost once the queue has nothing for that role.
    The policy is not re-implemented here - it is ``engine._foldable_instances``
    (never the CEO, one instance of each gate role kept), so a reap can never retire
    the CEO's seat or leave a gate role unstaffed. Only instances that actually ran
    a lane are touched, and retirement is the existing move-only path
    (``Runtime/Retired/<Instance>/``); the lane record is repointed by
    ``engine._move_to_retired``. An instance that still claims a task, holds the pen,
    a slot or a review claim, or whose role has ready work, is kept.
    """
    fold, _keep = engine._foldable_instances(root, keep_required=True)
    finished = {
        pascal(str(run.get("agent") or ""))
        for run in load_runs(root)
        if run.get("state") not in LIVE
    }
    retired = []
    for name, role in fold:
        if pascal(name) not in finished:
            continue
        source = agent_dir(root, name)
        if not source.is_dir():
            continue
        shown = engine._move_to_retired(
            root, name, source, role, by, "lane finished; instance recycled", []
        )
        retired.append(f"{name} -> {shown}")
    return retired


def _task_branches(root: Path) -> dict:
    """Every task's recorded branch, by id: the branch a finished lane may leave."""
    out: dict = {}
    for role in list_roles(root):
        for task in parse_tasks(task_file(root, role)):
            branch = str(task.get("branch") or "").strip()
            if branch:
                out[str(task.get("id") or "")] = branch
    return out


def empty_lane_scratch(root: Path, agent: str) -> list:
    """Delete one lane's own Scratch files, and nothing outside that directory."""
    base = agent_dir(root, agent)
    if not base.is_dir():
        return []
    removed = []
    for scratch in (base / sub for sub in SCRATCH_DIRS):
        if scratch.is_symlink():
            try:
                scratch.unlink()
                removed.append(shown_path(scratch.relative_to(root)))
            except OSError:
                continue
            continue
        if not scratch.is_dir():
            continue
        for dirpath, dirnames, filenames in os.walk(scratch, followlinks=False):
            current = Path(dirpath)
            dirnames[:] = [name for name in dirnames if not (current / name).is_symlink()]
            for filename in filenames:
                path = current / filename
                if path.is_symlink() or not path.is_file():
                    continue
                try:
                    path.unlink()
                except OSError:
                    continue
                removed.append(shown_path(path.relative_to(root)))
    return removed


def _worktree_keep_reason(root: Path, path: Path) -> str:
    """'' when the lane's own worktree can go, else the reason it must be kept."""
    project = project_of(root)
    wt_root = (root / DIR_RUNTIME / DIR_WORKTREES).resolve()
    try:
        inside = path.resolve().is_relative_to(wt_root)
    except OSError:
        inside = False
    if not inside:
        return f"worktree {path.name}: not under {DIR_RUNTIME}/{DIR_WORKTREES}"
    if engine._worktree_is_busy(root, str(path)):
        return f"worktree {path.name}: a live lane still holds it"
    status = gitutil.run_git(path, "status", "--porcelain", "--ignored")
    if status.returncode != 0:
        return f"worktree {path.name}: git status failed"
    if status.stdout.strip():
        return f"worktree {path.name}: uncommitted work"
    head = gitutil.run_git(path, "rev-parse", "HEAD").stdout.strip()
    if not head:
        return f"worktree {path.name}: no HEAD"
    merged = gitutil.run_git(project, "merge-base", "--is-ancestor", head, DEFAULT_BASE).returncode
    if merged != 0:
        return f"worktree {path.name}: commits are not in {DEFAULT_BASE}"
    return ""


def cleanup_finished(root: Path, by: str = "supervisor") -> list:
    """Retire what a finished lane left: its worktree, its merged branch, its Scratch."""
    project = project_of(root)
    branches = _task_branches(root)
    busy = {pascal(str(run.get("agent") or "")) for run in live_runs(root)}
    lines = []
    for run in load_runs(root):
        if run.get("state") not in TERMINAL:
            continue
        if run.get("cleaned"):
            continue
        agent = str(run.get("agent") or "")
        task_id = str(run.get("task") or "")
        if not agent:
            continue
        removed: list = []
        kept: list = []
        path = engine.lane_worktree(root, agent, task_id) if task_id else None
        if path is not None and path.is_dir():
            reason = _worktree_keep_reason(root, path)
            if reason:
                kept.append(reason)
            else:
                result = gitutil.run_git(project, "worktree", "remove", str(path))
                if result.returncode == 0 and not path.exists():
                    removed.append(f"worktree {path.name}")
                else:
                    kept.append(f"worktree {path.name}: remove failed")
        branch = branches.get(task_id, "")
        if branch and branch != DEFAULT_BASE:
            if not gitutil.branch_exists(project, branch):
                pass
            elif not gitutil.branch_merged(project, branch, DEFAULT_BASE):
                kept.append(f"branch {branch}: not merged into {DEFAULT_BASE}")
            elif path is not None and path.is_dir():
                kept.append(f"branch {branch}: its worktree is still there")
            elif engine.retire_branch(root, project, branch):
                removed.append(f"branch {branch}")
            else:
                kept.append(f"branch {branch}: git refused the delete")
        if pascal(agent) in busy:
            kept.append(f"Scratch {agent}: a live lane of it still holds it")
        else:
            gone = empty_lane_scratch(root, agent)
            if gone:
                removed.append(f"{len(gone)} scratch file(s)")
        if not removed:
            if not kept:
                run["cleaned"] = True
                write_run(root, run)
            continue
        engine.ledger_append(
            root,
            "lane.cleanup",
            by,
            str(run.get("id") or ""),
            f"{agent} {task_id or '-'}: removed {', '.join(removed)}; "
            f"kept {', '.join(kept) or '-'}",
            "",
            str(run.get("role") or ""),
        )
        run["cleanup"] = {"removed": removed, "kept": kept}
        if not kept:
            run["cleaned"] = True
        write_run(root, run)
        lines.append(f"{run.get('id')} ({agent}): removed {', '.join(removed)}")
        lines.extend(f"  kept {reason}" for reason in kept)
    return lines


def urgent_instances(root: Path, bus_keys: tuple = ()) -> list:
    """Instances holding a pending urgent message: they preempt, then run."""
    out = []
    for name in engine.list_agents(root):
        if messages.urgent_for(root, name, bus_keys=bus_keys):
            out.append(name)
    return out


def resume_paused_tasks(root: Path, actor: str, bus_keys: tuple = ()) -> list[str]:
    """Resume ``paused`` tasks back to ``doing`` once their urgent messages are drained."""
    resumed: list[str] = []
    for role in list_roles(root):
        tasks = parse_tasks(task_file(root, role))
        for task in tasks:
            if task.get("status") != "paused":
                continue
            owner = str(task.get("claimed_by") or "").strip()
            candidates = [owner] if owner else list(engine.instances_of(root, role))
            if any(messages.urgent_for(root, name, bus_keys=bus_keys) for name in candidates):
                continue
            task_id = str(task.get("id") or "")
            if not task_id:
                continue
            updated = engine.set_task_status(
                root,
                task_id,
                "doing",
                note="resumed after urgent mailbox drained",
                by=actor,
            )
            if updated is not None:
                resumed.append(task_id)
    return resumed


def preempt_urgent(root: Path, actor: str, bus_keys: tuple = ()) -> list:
    """Stop the live lane of every instance with an urgent message; pause its task."""
    freed = []
    for name in urgent_instances(root, bus_keys=bus_keys):
        live = [
            run for run in live_runs(root) if pascal(str(run.get("agent") or "")) == pascal(name)
        ]
        if not live:
            continue
        run = live[0]
        message = messages.urgent_for(root, name, bus_keys=bus_keys)[0]
        print(
            f"# preempt: {name} is on {run['id']} ({run.get('task') or '-'}) and holds "
            f"{message['id']} [urgent] {message['subject']}"
        )
        terminate(int(run.get("pid") or 0))
        for _ in range(100):
            if not pid_alive(int(run.get("pid") or 0)):
                break
            time.sleep(0.05)
        if _has_lane_sandbox(run):
            _stop_lane_sandbox(root, run)
        run["state"] = STOPPED
        run["finished"] = _stamp()
        run["stopped_by"] = actor
        run["reason"] = f"preempted by {message['id']} [urgent]"
        run["preempted_by"] = message["id"]
        release_slot(root, str(run.get("provider") or ""), name, time.time())
        write_run(root, run)
        if run.get("task"):
            engine.set_task_status(
                root,
                str(run["task"]),
                "paused",
                note=f"paused for {message['id']} [urgent]: {message['subject']}",
                by=actor,
                paused_by=message["id"],
            )
        engine.ledger_append(
            root,
            "lane.preempt",
            actor,
            str(run["id"]),
            f"{name} {run.get('task') or '-'} paused for {message['id']} [urgent]",
            "",
            str(run.get("role") or ""),
        )
        freed.append(name)
    return freed


def message_packet(root: Path, instance: str, minutes: int, bus_keys: tuple = ()) -> str:
    """The packet for a lane that exists only to drain an urgent mailbox."""
    role = resolve_role(instance)
    pending = messages.urgent_for(root, instance, bus_keys=bus_keys)
    cli = cli_command()
    lines = [
        f"# Mailbox lane · {instance} ({role})",
        "",
        f"You are **{instance}** of the **{root.name}** team. The supervisor stopped your "
        "previous assignment because an urgent message arrived; that task is `paused` and "
        "resumes when this mailbox is empty.",
        "",
        f"The CLI is `{cli}`.",
        "",
        "## Do this, in priority order",
    ]
    for message in pending:
        lines.append(
            f"1. `teamwork message take {message['id']} --for {instance} --by {instance}` - "
            f"from {message['from']}, task {message['task'] or '-'}: {message['subject']}"
        )
        if message.get("body"):
            lines.append(f"   body: {message['body']}")
    lines += [
        "",
        "Do the work each message asks for, then close it:",
        f"`teamwork message done <id> --for {instance} --by {instance} --result '<what you did + evidence>'`",
        "",
        "If a message needs a code change, do it on a task branch as usual "
        f"(`teamwork branch start --agent {instance} --task <T-id>`, commit, self-check, PR). "
        "A message that asks for a fact is answered with `teamwork message send` back to its sender.",
        "",
        "When the mailbox is empty, print the result line and exit; the supervisor resumes the "
        "paused task on its next wave.",
        "",
        f"## Budget\n- at most 10 tool calls and {minutes} minutes.",
        "",
        "## Report back",
        f"`{RESULT_MARKER} <ok|blocked|failed> <one sentence naming the messages you closed>`",
        "",
    ]
    return "\n".join(lines)
