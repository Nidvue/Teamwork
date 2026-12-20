"""Sandbox backends: per-platform probe, hardened OCI plans and the local launcher.

The lane workspace stays a git worktree. This module decides *where the commands
run*: a rootless OCI container (Podman preferred, Docker compatible), a
bubblewrap process jail on Linux, or an Apple container lightweight VM on macOS
26 Apple silicon. The host engine remains the control plane; a sandbox only ever
sees the task worktree and a per-lane state directory.

Containers isolate namespaces, mounts, PIDs and network; they share the host
kernel and are not a hard security boundary for actively hostile multi-tenant
code. The plan says so; a microVM (Kata/gVisor) is the hostile-code tier.
"""

from __future__ import annotations

import errno
import importlib
import os
import platform
import re
import shutil
import subprocess
import time
from collections.abc import Mapping, Sequence
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Protocol

from .protocols import LauncherAdapter

VALID_MODES: tuple[str, ...] = (
    "local",
    "docker",
    "container",
    "agent-container",
    "readonly",
    "bwrap",
)

READONLY_ENV = {"PYTHONDONTWRITEBYTECODE": "1", "GIT_OPTIONAL_LOCKS": "0"}

SENSITIVE_ENV_PREFIXES = (
    "AWS_",
    "AZURE_",
    "GCP_",
    "GOOGLE_",
    "GH_",
    "GITHUB_",
    "GITLAB_",
    "OPENAI_",
    "ANTHROPIC_",
    "DEEPSEEK_",
    "GEMINI_",
    "MISTRAL_",
    "COHERE_",
    "XAI_",
    "GROQ_",
    "GROK_",
    "DSH_",
    "DASHSCOPE_",
    "OPENROUTER_",
    "CURSOR_",
    "CODEIUM_",
    "FACTORY_",
    "AMP_",
    "KIRO_",
    "HF_",
    "CLOUDFLARE_",
    "STRIPE_",
    "SENTRY_",
    "SLACK_",
    "TEAMWORK" + "_LEDGER_",
    "TEAMWORK" + "_CAPABILITY_",
    "NPM_",
    "PYPI_",
    "SSH_",
    "GPG_",
)

SENSITIVE_ENV_SUBSTRINGS = (
    "TOKEN",
    "SECRET",
    "PASSWORD",
    "PASSWD",
    "PGPASS",
    "API_KEY",
    "ACCESS_KEY",
    "SIGNING_KEY",
    "ENCRYPTION_KEY",
    "MASTER_KEY",
    "WEBHOOK_KEY",
    "CREDENTIAL",
    "PRIVATE_KEY",
    "COOKIE",
    "KUBECONFIG",
    "VAULT_",
    "AUTH",
    "_KEY",
    "CERT",
    "BEARER",
    "DSN",
    "URL",
    "URI",
)

BACKEND_ORDER = {
    "Linux": ("podman", "bwrap", "docker"),
    "Darwin": ("apple-container", "podman", "docker"),
    "Windows": ("podman", "docker"),
}

ISOLATION = {
    "podman": "container",
    "docker": "container",
    "bwrap": "process",
    "apple-container": "vm",
}

RUNTIMES = {"podman": "podman", "docker": "docker", "apple-container": "container"}


def _runtime_candidates(exe: str) -> tuple[str, ...]:
    """Install locations a desktop install may use without putting the binary on PATH."""
    home = Path.home()
    local = os.environ.get("LOCALAPPDATA", str(home / "AppData" / "Local"))
    program = os.environ.get("ProgramFiles", "C:/Program Files")
    if exe == "docker":
        return (
            str(Path(local) / "Programs" / "DockerDesktop" / "resources" / "bin" / "docker.exe"),
            str(Path(program) / "Docker" / "Docker" / "resources" / "bin" / "docker.exe"),
            "/usr/local/bin/docker",
            "/usr/bin/docker",
            "/opt/homebrew/bin/docker",
            "/Applications/Docker.app/Contents/Resources/bin/docker",
        )
    if exe == "podman":
        return (
            str(Path(local) / "Programs" / "Podman" / "podman.exe"),
            str(Path(program) / "RedHat" / "Podman" / "podman.exe"),
            "/usr/local/bin/podman",
            "/usr/bin/podman",
            "/opt/homebrew/bin/podman",
        )
    return ()


def runtime_binary(backend: str) -> str:
    """The runtime command name, or an install path when PATH does not carry it."""
    exe = RUNTIMES.get(backend, backend)
    if shutil.which(exe):
        return exe
    for candidate in _runtime_candidates(exe):
        if Path(candidate).is_file():
            return candidate
    return exe


DEFAULT_IMAGE = "docker.io/library/python:3.12-slim"
AGENT_IMAGE = "teamwork-agent:local"
DEFAULT_NETWORK = "none"
DEFAULT_MEMORY = "2g"
DEFAULT_CPUS = "2"
DEFAULT_PIDS = 512


def scrub_env(env: Mapping[str, str]) -> dict[str, str]:
    """Strip every credential-named host variable; no allowlist overrides this."""
    cleaned: dict[str, str] = {}
    for key, value in env.items():
        upper = key.upper()
        if any(upper.startswith(prefix) for prefix in SENSITIVE_ENV_PREFIXES):
            continue
        if any(token in upper for token in SENSITIVE_ENV_SUBSTRINGS):
            continue
        cleaned[key] = value
    return cleaned


@dataclass(frozen=True)
class BackendInfo:
    """One runtime candidate on this host."""

    name: str
    isolation: str
    available: bool
    executable: str = ""
    version: str = ""
    rootless: bool = False
    requires_admin: bool = False
    reason: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "isolation": self.isolation,
            "available": self.available,
            "executable": self.executable,
            "version": self.version,
            "rootless": self.rootless,
            "requires_admin": self.requires_admin,
            "reason": self.reason,
        }


class SandboxUnavailable(RuntimeError):
    """The requested or best backend cannot be used on this host."""


def _version(executable: str, runner) -> str:
    try:
        done = runner(
            [executable, "--version"],
            capture_output=True,
            text=True,
            timeout=5,
        )
    except (OSError, subprocess.SubprocessError):
        return ""
    text = (getattr(done, "stdout", "") or getattr(done, "stderr", "") or "").strip()
    return text.splitlines()[0][:120] if text else ""


def _mac_version_at_least(version: str, major: int) -> bool:
    try:
        return int(str(version).split(".", 1)[0]) >= major
    except (TypeError, ValueError):
        return False


READINESS_ARGS = {
    "podman": ("info", "--format", "{{.Host.Security.Rootless}}"),
    "docker": ("info", "--format", "{{.ServerVersion}}"),
    "bwrap": ("--ro-bind", "/", "/", "true"),
}


def _readiness(name: str, executable: str, runner) -> tuple[bool, str, str]:
    args = READINESS_ARGS.get(name)
    if args is None:
        return True, "", ""
    try:
        done = runner(
            [executable, *args],
            capture_output=True,
            text=True,
            timeout=8,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        return False, f"{name} is installed but not reachable: {exc}"[:200], ""
    code = int(getattr(done, "returncode", 1))
    stdout = getattr(done, "stdout", "") or ""
    if code == 0:
        return True, "", stdout
    detail = (getattr(done, "stderr", "") or stdout or "").strip()
    tail = detail.splitlines()[-1] if detail else f"exit {code}"
    return False, f"{name} is installed but not ready: {tail}"[:200], stdout


def probe_backends(
    system: str | None = None,
    machine: str | None = None,
    *,
    which=None,
    runner=None,
    mac_version: str | None = None,
) -> list[BackendInfo]:
    """Every runtime candidate for ``system``, including the unavailable ones."""
    system = system or platform.system()
    machine = machine or platform.machine()
    which = which or shutil.which
    runner = runner or subprocess.run
    found: list[BackendInfo] = []

    names: tuple[str, ...]
    if system == "Linux":
        names = ("podman", "bwrap", "docker")
    elif system == "Darwin":
        names = ("apple-container", "podman", "docker")
    elif system == "Windows":
        names = ("podman", "docker")
    else:
        names = ("podman", "docker")

    for name in names:
        exe = RUNTIMES.get(name, name)
        path = which(exe) or ""
        if not path and which is shutil.which:
            candidate = runtime_binary(name)
            path = candidate if candidate != exe else ""
        available = bool(path)
        reason = "" if available else f"{exe} is not on PATH"
        readiness_stdout = ""
        if available:
            available, reason, readiness_stdout = _readiness(name, path, runner)
        if name == "apple-container":
            version = platform.mac_ver()[0] if mac_version is None else mac_version
            if machine.lower() not in ("arm64", "aarch64"):
                available = False
                reason = "Apple container requires Apple silicon"
            elif not _mac_version_at_least(version, 26):
                available = False
                reason = "Apple container requires macOS 26 or later"
        elif name == "bwrap" and system != "Linux":
            available = False
            reason = "bubblewrap is Linux-only"
        if name == "podman":
            is_rootless = available and readiness_stdout.strip().lower() == "true"
        else:
            is_rootless = name in ("bwrap", "apple-container")
        found.append(
            BackendInfo(
                name=name,
                isolation=ISOLATION.get(name, "container"),
                available=available,
                executable=path,
                version=_version(path, runner) if path else "",
                rootless=is_rootless,
                requires_admin=name in ("podman", "docker") and system in ("Darwin", "Windows"),
                reason=reason,
            )
        )
    return found


def best_backend(infos: Sequence[BackendInfo], system: str | None = None) -> BackendInfo:
    """The first available backend in the platform's preference order."""
    system = system or platform.system()
    order = BACKEND_ORDER.get(system, BACKEND_ORDER["Linux"])
    by_name = {info.name: info for info in infos}
    for name in order:
        info = by_name.get(name)
        if info is not None and info.available:
            return info
    raise SandboxUnavailable(
        "no sandbox backend is available; run `teamwork sandbox bootstrap --dry-run`"
    )


def select_backend(
    preferred: str = "auto",
    *,
    system: str | None = None,
    machine: str | None = None,
    which=None,
    runner=None,
    mac_version: str | None = None,
) -> BackendInfo:
    """Resolve ``auto`` or an explicit backend, fail-closed when unavailable."""
    system = system or platform.system()
    infos = probe_backends(system, machine, which=which, runner=runner, mac_version=mac_version)
    by_name = {info.name: info for info in infos}
    if preferred and preferred != "auto":
        wanted = "apple-container" if preferred in ("apple", "container-vm") else preferred
        info = by_name.get(wanted)
        if info is None or not info.available:
            reason = info.reason if info is not None else f"{wanted} is not a backend"
            raise SandboxUnavailable(
                f"requested sandbox backend {wanted!r} is unavailable: {reason}"
            )
        return info
    return best_backend(infos, system)


@dataclass(frozen=True)
class SandboxPlan:
    """The exact command and environment a backend will run."""

    backend: str
    isolation: str
    argv: tuple[str, ...]
    env: dict[str, str] = field(default_factory=dict)
    worktree: str = ""
    state: str = ""
    image: str = ""
    network: str = DEFAULT_NETWORK
    notes: tuple[str, ...] = ()

    def to_dict(self) -> dict[str, Any]:
        return {
            "backend": self.backend,
            "isolation": self.isolation,
            "argv": list(self.argv),
            "env": dict(self.env),
            "worktree": self.worktree,
            "state": self.state,
            "image": self.image,
            "network": self.network,
            "notes": list(self.notes),
        }


def _safe_name(value: str) -> str:
    clean = "".join(char if char.isalnum() or char in "._-" else "-" for char in value)
    return clean.strip(".-")[:80] or "teamwork-sandbox"


def _container_env(env: Mapping[str, str], allowlist: Sequence[str] = ()) -> dict[str, str]:
    """An allowlist-only environment: no host variable crosses unless named."""
    safe = {
        "HOME": "/state/home",
        "TMPDIR": "/tmp",
        "PATH": "/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin",
        "TEAMWORK_SANDBOX": "1",
    }
    for key in allowlist:
        if key in env and key not in safe and not _exec_env_denial(key):
            safe[key] = env[key]
    return safe


def _host_ids() -> tuple[int, int] | None:
    getuid = getattr(os, "getuid", None)
    getgid = getattr(os, "getgid", None)
    if getuid is None or getgid is None:
        return None
    return getuid(), getgid()


def _user_flag() -> list[str]:
    ids = _host_ids()
    if ids is None:
        return []
    return ["--user", f"{ids[0]}:{ids[1]}"]


_SAFE_LANE_EXTRA_ENV = frozenset(
    {"TEAMWORK_ROOT", "TEAMWORK_TEAM", "TEAMWORK_SANDBOX", "PYTHONPATH"}
)


def _validated_extra_env(extra_env: Mapping[str, str] | None) -> dict[str, str]:
    validated: dict[str, str] = {}
    for raw_key, value in (extra_env or {}).items():
        key = str(raw_key)
        if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", key):
            raise SandboxEnvDenied(key, "the name is not a valid environment variable")
        if key not in _SAFE_LANE_EXTRA_ENV:
            denial = _exec_env_denial(key)
            if denial:
                raise SandboxEnvDenied(key, denial)
        validated[key] = value
    return validated


def _validated_mount_path(label: str, path: str | Path, *, reject_colon: bool = False) -> str:
    text = str(path)
    if any(bad in text for bad in (",", "\n", "\r")):
        raise ValueError(f"invalid mount path for {label}: {text!r}")
    if reject_colon:
        has_drive = (
            len(text) >= 3
            and text[0].isascii()
            and text[0].isalpha()
            and text[1] == ":"
            and text[2] in ("/", "\\")
        )
        tail = text[2:] if has_drive else text
        if ":" in tail:
            raise ValueError(f"invalid mount path for {label}: {text!r}")
    return text


def build_container_argv(
    backend: str,
    worktree: Path,
    state: Path,
    image: str,
    command: Sequence[str],
    env: Mapping[str, str],
    *,
    allow_env: Sequence[str] = (),
    name: str = "teamwork-sandbox",
    network: str = DEFAULT_NETWORK,
    memory: str = DEFAULT_MEMORY,
    cpus: str = DEFAULT_CPUS,
    pids: int = DEFAULT_PIDS,
    readonly_root: bool = True,
    ro_binds: Sequence[tuple[str, str]] = (),
    rw_binds: Sequence[tuple[str, str]] = (),
    extra_env: Mapping[str, str] | None = None,
    worktree_target: str = "/workspace",
    container_cwd: str = "",
) -> SandboxPlan:
    """Hardened Podman/Docker/Apple-container argv: only worktree and state are mounted."""
    runtime = RUNTIMES.get(backend)
    if runtime is None:
        raise SandboxUnavailable(f"{backend!r} is not an OCI backend")
    safe_name = _safe_name(name)
    safe_env = _container_env(env, allow_env)
    safe_env.update(_validated_extra_env(extra_env))
    is_apple = backend == "apple-container"
    wt_src = _validated_mount_path("worktree source", worktree, reject_colon=is_apple)
    wt_dst = _validated_mount_path("worktree target", worktree_target, reject_colon=is_apple)
    st_src = _validated_mount_path("state source", state, reject_colon=is_apple)
    argv = [
        runtime,
        "run",
        "--rm",
        "--name",
        safe_name,
        f"--network={network}",
        "--pids-limit",
        str(pids),
        "--memory",
        memory,
        "--cpus",
        cpus,
    ]
    if backend == "podman":
        argv += [
            "--userns=keep-id",
            "--security-opt=no-new-privileges",
            "--cap-drop=ALL",
            "--ulimit",
            f"nofile={DEFAULT_NOFILE}:{DEFAULT_NOFILE}",
        ]
    elif backend == "docker":
        argv += [
            "--init",
            "--security-opt=no-new-privileges",
            "--cap-drop=ALL",
            "--ulimit",
            f"nofile={DEFAULT_NOFILE}:{DEFAULT_NOFILE}",
        ]
        argv += _user_flag()
    else:
        argv += ["--init"]
    if readonly_root:
        argv += ["--read-only", "--tmpfs", "/tmp", "--tmpfs", "/run"]
    if is_apple:
        argv += ["-v", f"{wt_src}:{wt_dst}", "-v", f"{st_src}:/state"]
    else:
        argv += [
            "--mount",
            f"type=bind,source={wt_src},target={wt_dst}",
            "--mount",
            f"type=bind,source={st_src},target=/state",
        ]
    for source, target in ro_binds:
        src = _validated_mount_path("ro_bind source", source, reject_colon=is_apple)
        dst = _validated_mount_path("ro_bind target", target, reject_colon=is_apple)
        if is_apple:
            argv += ["-v", f"{src}:{dst}:ro"]
        else:
            argv += ["--mount", f"type=bind,source={src},target={dst},readonly"]
    for source, target in rw_binds:
        src = _validated_mount_path("rw_bind source", source, reject_colon=is_apple)
        dst = _validated_mount_path("rw_bind target", target, reject_colon=is_apple)
        if is_apple:
            argv += ["-v", f"{src}:{dst}"]
        else:
            argv += ["--mount", f"type=bind,source={src},target={dst}"]
    argv += ["-w", container_cwd or worktree_target]
    for key in sorted(safe_env):
        argv += ["-e", f"{key}={safe_env[key]}"]
    argv.append(image)
    argv.extend(command)
    notes = [
        "OCI containers share the host kernel; use Kata/gVisor for hostile code.",
        "Only the task worktree and lane state are mounted; .pi, HOME and sockets are not.",
    ]
    if backend == "apple-container":
        notes.append("Apple container is a lightweight VM per container (macOS 26, Apple silicon).")
    return SandboxPlan(
        backend=backend,
        isolation=ISOLATION.get(backend, "container"),
        argv=tuple(argv),
        env=safe_env,
        worktree=str(worktree),
        state=str(state),
        image=image,
        network=network,
        notes=tuple(notes),
    )


def _existing(paths: Sequence[str]) -> list[str]:
    return [path for path in paths if Path(path).exists()]


def _bwrap_roots(env: Mapping[str, str], exists=None) -> list[str]:
    probe = exists or (lambda path: Path(path).exists())
    candidates = (
        "/usr",
        "/bin",
        "/lib",
        "/lib64",
        "/sbin",
        "/nix/store",
        "/nix/var/nix/profiles/default",
        "/run/current-system/sw",
        "/run/wrappers",
    )
    return [path for path in candidates if probe(path)]


LINUX_PATH_SEPARATOR = ":"


def _bwrap_path(env: Mapping[str, str], roots: Sequence[str]) -> str:
    host = [
        entry
        for entry in str(env.get("PATH", "")).split(LINUX_PATH_SEPARATOR)
        if entry.startswith("/")
    ]
    defaults = (
        "/run/current-system/sw/bin",
        "/run/wrappers/bin",
        "/usr/local/sbin",
        "/usr/local/bin",
        "/usr/sbin",
        "/usr/bin",
        "/sbin",
        "/bin",
    )
    ordered: list[str] = []
    for entry in (*host, *defaults):
        if entry in ordered:
            continue
        if any(entry == root or entry.startswith(root + "/") for root in roots):
            ordered.append(entry)
    return LINUX_PATH_SEPARATOR.join(ordered) or "/usr/bin:/bin"


def build_bwrap_argv(
    worktree: Path,
    state: Path,
    command: Sequence[str],
    env: Mapping[str, str],
    *,
    allow_env: Sequence[str] = (),
    network: str = DEFAULT_NETWORK,
    ro_binds: Sequence[tuple[str, str]] = (),
    rw_binds: Sequence[tuple[str, str]] = (),
    extra_env: Mapping[str, str] | None = None,
    die_with_parent: bool = True,
) -> SandboxPlan:
    """A no-daemon Linux process jail; the host toolchain is read-only bound."""
    bwrap = shutil.which("bwrap") or "bwrap"
    roots = _bwrap_roots(env)
    argv = [bwrap, "--unshare-all"]
    if die_with_parent:
        argv.append("--die-with-parent")
    argv += ["--new-session", "--clearenv"]
    if network != "none":
        argv.append("--share-net")
    for path in roots:
        argv += ["--ro-bind", path, path]
    for path in _existing(
        (
            "/etc/ssl",
            "/etc/resolv.conf",
            "/etc/passwd",
            "/etc/group",
            "/etc/nsswitch.conf",
            "/etc/hosts",
            "/etc/ld.so.cache",
            "/etc/ld.so.conf",
            "/etc/ld.so.conf.d",
            "/etc/alternatives",
        )
    ):
        argv += ["--ro-bind", path, path]
    argv += ["--proc", "/proc", "--dev", "/dev", "--tmpfs", "/tmp"]
    argv += ["--bind", str(worktree), "/workspace", "--bind", str(state), "/state"]
    for source, target in ro_binds:
        argv += ["--ro-bind", str(source), str(target)]
    for source, target in rw_binds:
        argv += ["--bind", str(source), str(target)]
    argv += ["--remount-ro", "/", "--chdir", "/workspace"]
    safe_env = _container_env(env, allow_env)
    safe_env["PATH"] = _bwrap_path(env, (*roots, *(target for _, target in ro_binds)))
    safe_env.update(_validated_extra_env(extra_env))
    for key in sorted(safe_env):
        argv += ["--setenv", key, safe_env[key]]
    argv.extend(command)
    return SandboxPlan(
        backend="bwrap",
        isolation="process",
        argv=tuple(argv),
        env=safe_env,
        worktree=str(worktree),
        state=str(state),
        network=network,
        notes=(
            "bubblewrap is Linux-only and shares the host kernel.",
            "The host toolchain is read-only bound; it is not a reproducible image.",
        ),
    )


def plan_for(
    backend: str,
    worktree: Path,
    state: Path,
    command: Sequence[str],
    *,
    image: str = DEFAULT_IMAGE,
    env: Mapping[str, str] | None = None,
    allow_env: Sequence[str] = (),
    network: str = DEFAULT_NETWORK,
    name: str = "teamwork-sandbox",
    memory: str = DEFAULT_MEMORY,
    cpus: str = DEFAULT_CPUS,
    pids: int = DEFAULT_PIDS,
    readonly_root: bool = True,
    ro_binds: Sequence[tuple[str, str]] = (),
    rw_binds: Sequence[tuple[str, str]] = (),
    extra_env: Mapping[str, str] | None = None,
    die_with_parent: bool = True,
    worktree_target: str = "/workspace",
    container_cwd: str = "",
) -> SandboxPlan:
    """Build the plan for one backend, without starting anything."""
    if backend in ("podman", "docker", "apple-container"):
        return build_container_argv(
            backend,
            worktree,
            state,
            image,
            command,
            env or {},
            allow_env=allow_env,
            name=name,
            network=network,
            memory=memory,
            cpus=cpus,
            pids=pids,
            readonly_root=readonly_root,
            ro_binds=ro_binds,
            rw_binds=rw_binds,
            extra_env=extra_env,
            worktree_target=worktree_target,
            container_cwd=container_cwd,
        )
    if backend == "bwrap":
        return build_bwrap_argv(
            worktree,
            state,
            command,
            env or {},
            allow_env=allow_env,
            network=network,
            ro_binds=ro_binds,
            rw_binds=rw_binds,
            extra_env=extra_env,
            die_with_parent=die_with_parent,
        )
    raise SandboxUnavailable(f"{backend!r} is not a sandbox backend")


@dataclass(frozen=True)
class BootstrapPlan:
    """The exact per-OS commands an operator may run to install a backend."""

    system: str
    backend: str
    commands: tuple[tuple[str, ...], ...]
    notes: tuple[str, ...] = ()
    requires_admin: bool = False
    manual_url: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "system": self.system,
            "backend": self.backend,
            "commands": [list(command) for command in self.commands],
            "notes": list(self.notes),
            "requires_admin": self.requires_admin,
            "manual_url": self.manual_url,
        }


def _linux_package_manager(which, package: str = "podman") -> tuple[str, list[str]]:
    choices = (
        ("apt-get", ["sudo", "-n", "apt-get", "install", "-y", package]),
        ("dnf", ["sudo", "-n", "dnf", "install", "-y", package]),
        ("pacman", ["sudo", "-n", "pacman", "-S", "--noconfirm", package]),
        ("apk", ["sudo", "-n", "apk", "add", package]),
        ("zypper", ["sudo", "-n", "zypper", "--non-interactive", "install", package]),
    )
    for binary, command in choices:
        if which(binary):
            return binary, command
    return "", []


def bootstrap_plan(
    backend: str = "auto",
    *,
    system: str | None = None,
    which=None,
    offline: str = "",
    vm_image: str = "",
) -> BootstrapPlan:
    """Plan the official install commands; never execute them here."""
    system = system or platform.system()
    which = which or shutil.which
    wanted = (backend or "auto").strip()
    if wanted in ("auto", "container"):
        wanted = "podman"
    notes: list[str] = []
    commands: list[tuple[str, ...]] = []
    requires_admin = False
    manual_url = ""

    if offline:
        commands.append((offline,))
        notes.append("offline installer: no network command is planned")
    elif wanted == "apple-container":
        manual_url = "https://github.com/apple/container/releases"
        notes.append(
            "Apple container is installed from Apple's signed package; macOS 26 Apple silicon only"
        )
    elif wanted == "docker":
        notes.append(
            "Docker Desktop may need a commercial subscription; install it from docker.com if licensed"
        )
        manual_url = "https://www.docker.com/products/docker-desktop/"
    elif wanted == "bwrap":
        if system != "Linux":
            notes.append("bubblewrap is Linux-only")
        else:
            manager, command = _linux_package_manager(which, package="bubblewrap")
            if command:
                commands.append(tuple(command))
                requires_admin = True
            else:
                notes.append(
                    "no supported Linux package manager found; install bubblewrap manually"
                )
    elif wanted == "podman":
        installed = bool(which("podman"))
        if not installed:
            if system == "Linux":
                manager, command = _linux_package_manager(which)
                if command:
                    commands.append(tuple(command))
                    requires_admin = True
                else:
                    notes.append(
                        "no supported Linux package manager found; install podman manually"
                    )
            elif system == "Darwin":
                if which("brew"):
                    commands.append(("brew", "install", "podman"))
                else:
                    manual_url = "https://podman-desktop.io/"
                    notes.append("install Homebrew or Podman Desktop, then run this command again")
            elif system == "Windows":
                if which("winget"):
                    commands.append(
                        (
                            "winget",
                            "install",
                            "--id",
                            "RedHat.Podman",
                            "-e",
                            "--accept-source-agreements",
                        )
                    )
                else:
                    manual_url = "https://podman-desktop.io/"
                    notes.append("install winget or Podman Desktop, then run this command again")
            else:
                notes.append(f"no automatic install path for {system}")
        if system in ("Darwin", "Windows") and (installed or commands):
            init = ["podman", "machine", "init"]
            if vm_image:
                init += ["--image-path", vm_image]
            commands.append(tuple(init))
            commands.append(("podman", "machine", "start"))
            notes.append(
                "podman machine is one shared Linux VM; its first start downloads the VM image"
            )
        if system == "Linux" and Path("/etc/NIXOS").exists():
            notes.append(
                "NixOS: enable `virtualisation.podman = true;` in configuration.nix "
                "so policy.json and registries.conf exist before the first pull"
            )
    else:
        notes.append(
            f"unknown backend {wanted!r}; expected podman, bwrap, docker or apple-container"
        )

    return BootstrapPlan(
        system=system,
        backend=wanted,
        commands=tuple(commands),
        notes=tuple(notes),
        requires_admin=requires_admin,
        manual_url=manual_url,
    )


def run_bootstrap(
    plan: BootstrapPlan,
    *,
    runner=None,
) -> dict[str, Any]:
    """Execute a bootstrap plan only after the caller has explicit consent."""
    runner = runner or subprocess.run
    results: list[dict[str, Any]] = []
    ok = True
    for command in plan.commands:
        try:
            done = runner(
                list(command),
                capture_output=True,
                text=True,
                timeout=1800,
                check=False,
            )
        except (OSError, subprocess.SubprocessError) as exc:
            results.append({"argv": list(command), "code": 1, "error": str(exc)})
            ok = False
            break
        code = int(getattr(done, "returncode", 1))
        output = (getattr(done, "stdout", "") or getattr(done, "stderr", "") or "").strip()
        if (
            code != 0
            and tuple(command[:3]) == ("podman", "machine", "init")
            and "already" in output.lower()
        ):
            code = 0
            output = "machine already exists; continuing"
        results.append({"argv": list(command), "code": code, "output": output[-500:]})
        if code != 0:
            ok = False
            break
    return {"ok": ok, "results": results}


def build_docker_argv(
    image: str,
    command: Sequence[str],
    cwd: Path,
    env: Mapping[str, str],
    readonly_root: bool = True,
    network: str = "none",
) -> list[str]:
    """Backward-compatible Docker argv used by the existing launcher tests."""
    plan = build_container_argv(
        "docker",
        Path(cwd),
        Path(cwd) / ".sandbox-state",
        image,
        command,
        env,
        network=network,
        readonly_root=readonly_root,
    )
    return list(plan.argv)


class SandboxLauncher:
    """Credential-scrubbing LauncherAdapter over a selected backend."""

    def __init__(
        self,
        sandbox_mode: str = "local",
        docker_image: str = "python:3.12-slim",
        allow_env: Sequence[str] = (),
        network: str = "none",
        readonly: bool = False,
        *,
        backend: str = "",
        worktree: Path | None = None,
        state: Path | None = None,
        memory: str = DEFAULT_MEMORY,
        cpus: str = DEFAULT_CPUS,
        pids: int = DEFAULT_PIDS,
        ro_binds: Sequence[tuple[str, str]] = (),
        rw_binds: Sequence[tuple[str, str]] = (),
        extra_env: Mapping[str, str] | None = None,
        die_with_parent: bool = True,
        worktree_target: str = "/workspace",
        container_cwd: str = "",
        team: str = "",
    ) -> None:
        resolved = backend or (
            sandbox_mode
            if sandbox_mode in ("docker", "podman", "apple-container", "bwrap")
            else "local"
        )
        if resolved not in ("local", "docker", "podman", "apple-container", "bwrap"):
            raise ValueError(f"unsupported sandbox backend: {resolved!r}")
        self._backend = resolved
        self._mode = "docker" if resolved == "docker" else resolved
        self.readonly = readonly
        self.docker_image = docker_image
        self.allow_env = tuple(allow_env)
        self.network = network
        self.worktree = worktree
        self.state = state
        self.memory = memory
        self.cpus = cpus
        self.pids = pids
        self.ro_binds = tuple(ro_binds)
        self.rw_binds = tuple(rw_binds)
        self.extra_env = dict(extra_env or {})
        self.die_with_parent = die_with_parent
        self.worktree_target = worktree_target
        self.container_cwd = container_cwd
        self.team = team
        self._procs: dict[str, subprocess.Popen[Any]] = {}
        self._plans: dict[str, SandboxPlan] = {}

    def mode(self) -> str:
        return self._mode

    def _prepare_with_plan(
        self,
        command: Sequence[str],
        cwd: Path,
        env: Mapping[str, str],
        *,
        name: str = "",
    ) -> tuple[list[str], dict[str, str], SandboxPlan | None]:
        safe_env = scrub_env(env)
        if self.readonly:
            safe_env.update(READONLY_ENV)
        if self._backend == "local":
            return list(command), safe_env, None
        worktree = self.worktree or cwd
        state = self.state or (cwd / ".sandbox-state")
        plan = plan_for(
            self._backend,
            worktree,
            state,
            command,
            image=self.docker_image,
            env=safe_env,
            allow_env=self.allow_env,
            network=self.network,
            name=name or "teamwork-sandbox",
            memory=self.memory,
            cpus=self.cpus,
            pids=self.pids,
            readonly_root=self.readonly or self._backend in ("podman", "docker"),
            ro_binds=self.ro_binds,
            rw_binds=self.rw_binds,
            extra_env=self.extra_env,
            die_with_parent=self.die_with_parent,
            worktree_target=self.worktree_target,
            container_cwd=self.container_cwd,
        )
        argv = list(plan.argv)
        if self.team and argv:
            argv[0] = runtime_binary(self._backend)
        return argv, dict(plan.env), plan

    def prepare_command(
        self,
        command: Sequence[str],
        cwd: Path,
        env: Mapping[str, str],
        *,
        name: str = "",
    ) -> tuple[list[str], dict[str, str]]:
        argv, safe_env, _plan = self._prepare_with_plan(command, cwd, env, name=name)
        return argv, safe_env

    def start(
        self,
        lane_id: str,
        command: Sequence[str],
        cwd: Path,
        env: Mapping[str, str],
        timeout_seconds: float,
    ) -> dict[str, Any]:
        merged_env = dict(os.environ)
        merged_env.update(env)
        name = container_name(self.team, lane_id) if self.team else f"teamwork-{lane_id}"
        argv, safe_env, plan = self._prepare_with_plan(command, cwd, merged_env, name=name)
        if plan is not None:
            self._plans[lane_id] = plan
        if self._backend != "local":
            state_dir = Path(self.state or (cwd / ".sandbox-state"))
            state_dir.mkdir(mode=0o700, parents=True, exist_ok=True)
            home_dir = state_dir / "home"
            home_dir.mkdir(mode=0o700, parents=True, exist_ok=True)
            if os.name == "posix":
                os.chmod(state_dir, 0o700)
                os.chmod(home_dir, 0o700)
        proc_env = safe_env if self._backend == "local" else None
        if self.state is not None:
            log_dir = Path(self.state)
            log_dir.mkdir(parents=True, exist_ok=True)
            log_path = log_dir / f"{_safe_name(lane_id)}.log"
            with log_path.open("ab") as log_handle:
                proc: subprocess.Popen[Any] = subprocess.Popen(
                    argv,
                    cwd=str(cwd),
                    env=proc_env,
                    stdout=log_handle,
                    stderr=subprocess.STDOUT,
                )
        else:
            proc = subprocess.Popen(
                argv,
                cwd=str(cwd),
                env=proc_env,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
        self._procs[lane_id] = proc
        return {
            "lane_id": lane_id,
            "pid": proc.pid,
            "mode": self._mode,
            "timeout_seconds": timeout_seconds,
            "state": "running",
        }

    def status(self, lane_id: str) -> dict[str, Any]:
        proc = self._procs.get(lane_id)
        if proc is None:
            return {"lane_id": lane_id, "state": "unknown"}
        code = proc.poll()
        if code is None:
            return {"lane_id": lane_id, "pid": proc.pid, "state": "running"}
        return {"lane_id": lane_id, "pid": proc.pid, "state": "exited", "exit_code": code}

    def stop(self, lane_id: str) -> bool:
        plan = self._plans.get(lane_id)
        if plan is not None and plan.backend in ("podman", "docker", "apple-container"):
            runtime = runtime_binary(plan.backend) if self.team else RUNTIMES[plan.backend]
            with_name = next(
                (
                    plan.argv[index + 1]
                    for index, token in enumerate(plan.argv[:-1])
                    if token == "--name"
                ),
                "",
            )
            if with_name:
                try:
                    subprocess.run(
                        [runtime, "stop", with_name],
                        capture_output=True,
                        text=True,
                        encoding="utf-8",
                        errors="replace",
                        timeout=15,
                        check=False,
                    )
                except (OSError, subprocess.SubprocessError):
                    pass
        proc = self._procs.get(lane_id)
        if proc is None:
            return False
        if proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait(timeout=5)
        if proc.stdout:
            proc.stdout.close()
        if proc.stderr:
            proc.stderr.close()
        return True


def launcher_for_mode(mode: str, *, launcher: LauncherAdapter | None = None) -> LauncherAdapter:
    if launcher is not None:
        return launcher
    resolved = str(mode).strip().lower()
    if resolved == "container":
        return SandboxLauncher(sandbox_mode="docker")
    if resolved == "agent-container":
        return SandboxLauncher(
            sandbox_mode="docker",
            docker_image=AGENT_IMAGE,
            network="bridge",
        )
    if resolved == "readonly":
        return SandboxLauncher(sandbox_mode="local", readonly=True)
    if resolved == "bwrap":
        return SandboxLauncher(
            sandbox_mode="bwrap",
            backend="bwrap",
            network="host",
            die_with_parent=True,
        )
    if resolved in ("local", "docker"):
        return SandboxLauncher(sandbox_mode=resolved)
    raise ValueError(f"unknown sandbox mode: {mode!r}; expected one of {VALID_MODES}")


DEFAULT_NOFILE = 1024
SESSION_STATE_CREATED = "created"
SESSION_STATE_RUNNING = "running"
SESSION_STATE_EXITED = "exited"
SESSION_STATE_ABSENT = "absent"
PHASE2_BACKENDS: tuple[str, ...] = ("podman", "docker")
CREATE_TIMEOUT = 30.0
NAME_LIMIT = 63
TEAM_PART_LIMIT = 20
EXEC_ENV_ALLOWLIST: tuple[str, ...] = (
    "CI",
    "LANG",
    "LC_ALL",
    "LC_CTYPE",
    "TZ",
    "NO_COLOR",
    "PYTHONHASHSEED",
    "PYTHONUNBUFFERED",
    "PYTHONDONTWRITEBYTECODE",
)
EXEC_ENV_DENIED: tuple[str, ...] = (
    "HOME",
    "PATH",
    "SHELL",
    "USER",
    "LOGNAME",
    "LD_PRELOAD",
    "LD_LIBRARY_PATH",
    "PYTHONPATH",
    "SSH_AUTH_SOCK",
    "DOCKER_HOST",
    "CONTAINER_HOST",
)
EXEC_LOCK_NAME = ".exec.lock"
EXEC_LOCK_WAIT = 5.0
EXEC_CLEANUP_NONE = "none"
EXEC_CLEANUP_STOPPED = "container-stopped"
EXEC_CLEANUP_STOP_FAILED = "container-stop-failed"


@dataclass(frozen=True)
class SandboxSession:
    backend: str
    isolation: str
    container: str
    lane: str
    worktree: str
    state: str
    image: str
    network: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "backend": self.backend,
            "isolation": self.isolation,
            "container": self.container,
            "lane": self.lane,
            "worktree": self.worktree,
            "state": self.state,
            "image": self.image,
            "network": self.network,
        }


@dataclass(frozen=True)
class ExecResult:
    exit_code: int
    stdout: str
    stderr: str
    duration_ms: int
    timed_out: bool
    cleanup: str = EXEC_CLEANUP_NONE

    def to_dict(self) -> dict[str, Any]:
        return {
            "exit_code": self.exit_code,
            "stdout": self.stdout,
            "stderr": self.stderr,
            "duration_ms": self.duration_ms,
            "timed_out": self.timed_out,
            "cleanup": self.cleanup,
        }


@dataclass(frozen=True)
class SessionStatus:
    backend: str
    container: str
    lane: str
    state: str
    exit_code: int | None
    started_at: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "backend": self.backend,
            "container": self.container,
            "lane": self.lane,
            "state": self.state,
            "exit_code": self.exit_code,
            "started_at": self.started_at,
        }


class SandboxCreateError(SandboxUnavailable):
    backend: str
    container: str
    stderr: str

    def __init__(
        self,
        message: str,
        *,
        backend: str = "",
        container: str = "",
        stderr: str = "",
    ) -> None:
        super().__init__(message)
        self.backend = backend
        self.container = container
        self.stderr = stderr


class SandboxExecError(RuntimeError):
    container: str
    exit_code: int
    stderr: str

    def __init__(
        self,
        message: str,
        *,
        container: str = "",
        exit_code: int = -1,
        stderr: str = "",
    ) -> None:
        super().__init__(message)
        self.container = container
        self.exit_code = exit_code
        self.stderr = stderr


class SandboxSessionMissing(LookupError):
    container: str

    def __init__(self, message: str, *, container: str = "") -> None:
        super().__init__(message)
        self.container = container


class SandboxEnvDenied(ValueError):
    name: str
    reason: str

    def __init__(self, name: str, reason: str) -> None:
        super().__init__(f"exec environment variable {name!r} is not allowed: {reason}")
        self.name = name
        self.reason = reason


class SandboxExecLocked(RuntimeError):
    """Another host process holds the lane's exec lock."""


def _exec_env_denial(name: str) -> str:
    upper = name.upper()
    if upper in EXEC_ENV_DENIED or upper == "TEAMWORK_EXEC_TOKEN":
        return "the name is reserved by the sandbox"
    if upper.startswith("TEAMWORK_"):
        return "teamwork control variables never cross into exec"
    if any(upper.startswith(prefix) for prefix in SENSITIVE_ENV_PREFIXES):
        return "the name matches a sensitive credential prefix"
    if any(token in upper for token in SENSITIVE_ENV_SUBSTRINGS):
        return "the name matches a sensitive credential substring"
    return ""


def validate_exec_env(
    pairs: Mapping[str, str],
    allowlist: Sequence[str] = (),
) -> dict[str, str]:
    """Literal-only exec environment: denial first, then the fixed/project union."""
    allowed = set(EXEC_ENV_ALLOWLIST) | {str(name) for name in allowlist}
    safe: dict[str, str] = {}
    for name, value in pairs.items():
        name = str(name)
        if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", name):
            raise SandboxEnvDenied(name, "the name is not a valid environment variable")
        denial = _exec_env_denial(name)
        if denial:
            raise SandboxEnvDenied(name, denial)
        if name not in allowed:
            raise SandboxEnvDenied(name, "the name is not in the exec environment allowlist")
        safe[name] = value
    return safe


def exec_lock_path(team_root: Path, lane: str) -> Path:
    lane_id = str(lane)
    if not lane_id or lane_id in (".", "..") or "/" in lane_id or "\\" in lane_id:
        raise ValueError(f"invalid lane id for an exec lock: {lane!r}")
    return Path(team_root).resolve() / "Runtime" / "Lanes" / lane_id / EXEC_LOCK_NAME


def _host_lock_module() -> Any:
    return importlib.import_module("msvcrt" if os.name == "nt" else "fcntl")


def _host_lock_contended(exc: OSError) -> bool:
    if os.name != "nt":
        return isinstance(exc, BlockingIOError)
    return exc.errno in {errno.EACCES, errno.EAGAIN}


def _try_host_lock(handle: Any) -> bool:
    """One non-blocking exclusive host lock attempt; True when this handle holds it."""
    module = _host_lock_module()
    try:
        if os.name == "nt":
            handle.seek(0)
            module.locking(handle.fileno(), module.LK_NBLCK, 1)
        else:
            module.flock(handle.fileno(), module.LOCK_EX | module.LOCK_NB)
    except OSError as exc:
        if _host_lock_contended(exc):
            return False
        raise
    return True


def _release_host_lock(handle: Any) -> None:
    module = _host_lock_module()
    if os.name == "nt":
        handle.seek(0)
        module.locking(handle.fileno(), module.LK_UNLCK, 1)
        return
    module.flock(handle.fileno(), module.LOCK_UN)


@contextmanager
def exec_lock(team_root: Path, lane: str, wait: float | None = None):
    """Host-only exclusive lock beside the lane state, outside every mount."""
    limited = EXEC_LOCK_WAIT if wait is None else wait
    path = exec_lock_path(team_root, lane)
    path.parent.mkdir(parents=True, exist_ok=True)
    os.chmod(path.parent, 0o700)
    handle = os.fdopen(os.open(path, os.O_CREAT | os.O_RDWR, 0o600), "a+")
    acquired = False
    try:
        deadline = time.monotonic() + max(limited, 0.0)
        while not _try_host_lock(handle):
            if time.monotonic() >= deadline:
                raise SandboxExecLocked("another exec is running")
            time.sleep(0.05)
        acquired = True
        yield path
    finally:
        if acquired:
            try:
                _release_host_lock(handle)
            except OSError:
                pass
        handle.close()


class SandboxBackend(Protocol):
    name: str

    def probe(self) -> BackendInfo: ...

    def create(
        self,
        *,
        lane: str,
        worktree: Path,
        state: Path,
        team: str,
        image: str = DEFAULT_IMAGE,
        network: str = DEFAULT_NETWORK,
        memory: str = DEFAULT_MEMORY,
        cpus: str = DEFAULT_CPUS,
        pids: int = DEFAULT_PIDS,
        nofile: int = DEFAULT_NOFILE,
        env_allowlist: Sequence[str] = (),
    ) -> SandboxSession: ...

    def exec(
        self,
        session: SandboxSession,
        argv: Sequence[str],
        *,
        timeout: float = 60.0,
        env: Mapping[str, str] | None = None,
        allowlist: Sequence[str] = (),
    ) -> ExecResult: ...

    def status(self, session: SandboxSession) -> SessionStatus: ...

    def stop(self, session: SandboxSession) -> bool: ...


def _slug(value: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", str(value).lower()).strip("-")


def container_name(team: str, lane: str) -> str:
    team_part = _slug(team)[:TEAM_PART_LIMIT].strip("-") or "team"
    prefix = f"teamwork-{team_part}-"
    lane_part = _slug(lane)
    if not lane_part:
        lane_part = "lane"
    room = NAME_LIMIT - len(prefix)
    if room < 1:
        prefix = prefix[: NAME_LIMIT - 1]
        room = 1
    name = (prefix + lane_part[:room]).rstrip("-")
    if not re.fullmatch(r"[a-z0-9][a-z0-9-]*[a-z0-9]", name):
        raise ValueError(f"cannot build a valid container name from {team!r} and {lane!r}")
    return name


def lane_state_dir(team_root: Path, lane: str) -> Path:
    lane_id = str(lane)
    if not lane_id or lane_id in (".", "..") or "/" in lane_id or "\\" in lane_id:
        raise ValueError(f"invalid lane id for a state directory: {lane!r}")
    state = Path(team_root).resolve() / "Runtime" / "Lanes" / lane_id / "state"
    state.mkdir(parents=True, exist_ok=True)
    os.chmod(state, 0o700)
    return state


def _session_paths(lane: str, worktree: Path, state: Path) -> tuple[Path, Path]:
    worktree_path = Path(worktree).expanduser().resolve()
    state_path = Path(state).expanduser().resolve()
    if state_path.name != "state" or state_path.parent.name != str(lane):
        raise ValueError(f"state {state_path} is not {lane}'s Runtime/Lanes state directory")
    if (
        state_path.parent.parent.name != "Lanes"
        or state_path.parent.parent.parent.name != "Runtime"
    ):
        raise ValueError(f"state {state_path} is outside the team Runtime/Lanes tree")
    team_root = state_path.parent.parent.parent.parent
    worktrees = team_root / "Runtime" / "Worktrees"
    try:
        worktree_path.relative_to(worktrees)
    except ValueError:
        raise ValueError(f"worktree {worktree_path} is outside {worktrees}") from None
    if not worktree_path.is_dir():
        raise ValueError(f"worktree {worktree_path} does not exist")
    return worktree_path, state_path


def _session_env(allowlist: Sequence[str]) -> dict[str, str]:
    env = {
        "HOME": "/state/home",
        "TMPDIR": "/tmp",
        "PATH": "/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin",
        "TEAMWORK_SANDBOX": "1",
    }
    for name in allowlist:
        if name in env or _exec_env_denial(name):
            continue
        value = os.environ.get(name)
        if value is not None:
            env[name] = value
    return env


def _text(value: object) -> str:
    if value is None:
        return ""
    if isinstance(value, bytes):
        return value.decode(errors="replace")
    return str(value)


class _OciBackend:
    name = ""
    runtime = ""

    def __init__(self, runner=None, which=None) -> None:
        self._runner = runner or subprocess.run
        self._which = which or shutil.which

    def probe(self) -> BackendInfo:
        infos = probe_backends(which=self._which, runner=self._runner)
        for info in infos:
            if info.name == self.name:
                return info
        return BackendInfo(
            name=self.name,
            isolation="container",
            available=False,
            reason=f"{self.runtime} is not on PATH",
        )

    def _identity(self) -> list[str]:
        if self.name == "podman":
            return ["--userns=keep-id"]
        return _user_flag()

    def _create_argv(
        self,
        *,
        lane: str,
        worktree: Path,
        state: Path,
        team: str,
        image: str,
        network: str,
        memory: str,
        cpus: str,
        pids: int,
        nofile: int,
        env_allowlist: Sequence[str],
    ) -> tuple[str, list[str]]:
        if network != "none":
            raise ValueError(f"Phase 2 only allows --network=none, not {network!r}")
        container = container_name(team, lane)
        argv = [
            self.runtime,
            "run",
            "-d",
            "--name",
            container,
            "--read-only",
            "--tmpfs",
            "/tmp",
            "--tmpfs",
            "/run",
            "--cap-drop=ALL",
            "--security-opt=no-new-privileges",
            *self._identity(),
        ]
        if self.name == "docker":
            argv.append("--init")
        wt_src = _validated_mount_path("worktree", str(worktree))
        st_src = _validated_mount_path("state", str(state))
        argv += [
            "--cpus",
            cpus,
            "--memory",
            memory,
            "--pids-limit",
            str(pids),
            "--ulimit",
            f"nofile={nofile}:{nofile}",
            f"--network={network}",
            "--mount",
            f"type=bind,source={wt_src},target=/workspace",
            "--mount",
            f"type=bind,source={st_src},target=/state",
            "-w",
            "/workspace",
        ]
        env = _session_env(env_allowlist)
        for key in sorted(env):
            argv += ["-e", f"{key}={env[key]}"]
        argv += [image, "sleep", "infinity"]
        return container, argv

    def _run(self, argv: Sequence[str], *, timeout: float):
        command = list(argv)
        if (
            self._runner is subprocess.run
            and command
            and command[0] == self.runtime
            and shutil.which(self.runtime) is None
        ):
            command[0] = runtime_binary(self.name)
        return self._runner(
            command,
            capture_output=True,
            text=True,
            timeout=timeout,
        )

    def create(
        self,
        *,
        lane: str,
        worktree: Path,
        state: Path,
        team: str,
        image: str = DEFAULT_IMAGE,
        network: str = DEFAULT_NETWORK,
        memory: str = DEFAULT_MEMORY,
        cpus: str = DEFAULT_CPUS,
        pids: int = DEFAULT_PIDS,
        nofile: int = DEFAULT_NOFILE,
        env_allowlist: Sequence[str] = (),
    ) -> SandboxSession:
        worktree_path, state_path = _session_paths(lane, worktree, state)
        state_path.mkdir(parents=True, exist_ok=True)
        os.chmod(state_path, 0o700)
        (state_path / "home").mkdir(parents=True, exist_ok=True)
        container, argv = self._create_argv(
            lane=lane,
            worktree=worktree_path,
            state=state_path,
            team=team,
            image=image,
            network=network,
            memory=memory,
            cpus=cpus,
            pids=pids,
            nofile=nofile,
            env_allowlist=env_allowlist,
        )
        session = SandboxSession(
            backend=self.name,
            isolation=ISOLATION.get(self.name, "container"),
            container=container,
            lane=str(lane),
            worktree=str(worktree_path),
            state=str(state_path),
            image=image,
            network=network,
        )
        try:
            done = self._run(argv, timeout=CREATE_TIMEOUT)
        except subprocess.TimeoutExpired:
            raise SandboxCreateError(
                f"{self.name} create timed out after {CREATE_TIMEOUT:.0f}s for {container}",
                backend=self.name,
                container=container,
                stderr="timed out",
            ) from None
        except (OSError, subprocess.SubprocessError) as exc:
            raise SandboxCreateError(
                f"{self.name} create failed for {container}: {exc}",
                backend=self.name,
                container=container,
                stderr=str(exc),
            ) from None
        code = int(getattr(done, "returncode", 1))
        stderr = _text(getattr(done, "stderr", "")).strip()
        if code != 0:
            raise SandboxCreateError(
                f"{self.name} create failed for {container} (exit {code}): {stderr or 'no stderr'}",
                backend=self.name,
                container=container,
                stderr=stderr,
            )
        for _ in range(40):
            if self.status(session).state == SESSION_STATE_RUNNING:
                return session
            time.sleep(0.05)
        raise SandboxCreateError(
            f"{self.name} container {container} did not reach running",
            backend=self.name,
            container=container,
            stderr=stderr,
        )

    def exec(
        self,
        session: SandboxSession,
        argv: Sequence[str],
        *,
        timeout: float = 60.0,
        env: Mapping[str, str] | None = None,
        allowlist: Sequence[str] = (),
    ) -> ExecResult:
        if not argv:
            raise ValueError("exec needs a non-empty argv")
        safe_env = validate_exec_env(env or {}, allowlist)
        current = self.status(session)
        if current.state != SESSION_STATE_RUNNING:
            raise SandboxExecError(
                f"container {session.container} is {current.state}",
                container=session.container,
                exit_code=-1,
                stderr=f"container {session.container} is {current.state}",
            )
        command = [self.runtime, "exec", "-w", "/workspace"]
        flag = "-e" if self.name == "podman" else "--env"
        for key in sorted(safe_env):
            command += [flag, f"{key}={safe_env[key]}"]
        command.append(session.container)
        command.extend(str(part) for part in argv)
        started = time.monotonic()
        try:
            done = self._run(command, timeout=timeout)
        except subprocess.TimeoutExpired as exc:
            stdout = _text(getattr(exc, "stdout", ""))
            stderr = _text(getattr(exc, "stderr", ""))
            cleanup = self._cleanup_timed_out(session)
            return ExecResult(
                exit_code=-1,
                stdout=stdout,
                stderr=stderr,
                duration_ms=int((time.monotonic() - started) * 1000),
                timed_out=True,
                cleanup=cleanup,
            )
        except (OSError, subprocess.SubprocessError) as exc:
            raise SandboxExecError(
                f"{self.name} exec failed for {session.container}: {exc}",
                container=session.container,
                exit_code=-1,
                stderr=str(exc),
            ) from None
        return ExecResult(
            exit_code=int(getattr(done, "returncode", 1)),
            stdout=_text(getattr(done, "stdout", "")),
            stderr=_text(getattr(done, "stderr", "")),
            duration_ms=int((time.monotonic() - started) * 1000),
            timed_out=False,
        )

    def _cleanup_timed_out(self, session: SandboxSession) -> str:
        try:
            self._remove(session, force=True)
            current = self.status(session)
        except SandboxExecError as exc:
            raise SandboxExecError(
                f"exec timed out and cleanup failed for {session.container}: {exc}",
                container=session.container,
                exit_code=-1,
                stderr=str(exc),
            ) from None
        if current.state == SESSION_STATE_RUNNING:
            raise SandboxExecError(
                f"exec timed out and {session.container} is still running",
                container=session.container,
                exit_code=-1,
                stderr=f"container {session.container} is still running",
            )
        return EXEC_CLEANUP_STOPPED

    def _inspect(self, session: SandboxSession) -> tuple[SessionStatus, str]:
        argv = [
            self.runtime,
            "inspect",
            "--format",
            "{{.State.Status}}|{{.State.ExitCode}}|{{.State.StartedAt}}",
            session.container,
        ]
        try:
            done = self._run(argv, timeout=10)
        except (OSError, subprocess.SubprocessError) as exc:
            return self._absent(session), str(exc)
        if int(getattr(done, "returncode", 1)) != 0:
            return self._absent(session), _text(getattr(done, "stderr", "")).strip()
        line = _text(getattr(done, "stdout", "")).strip().splitlines()
        if not line:
            return self._absent(session), "empty inspect output"
        parts = line[0].split("|")
        raw = parts[0].strip().lower()
        if not raw or raw in ("absent", "missing", "removed"):
            return self._absent(session), ""
        if raw in ("running", "up"):
            state = SESSION_STATE_RUNNING
        elif raw in ("created", "configured", "initialized", "paused"):
            state = SESSION_STATE_CREATED
        else:
            state = SESSION_STATE_EXITED
        exit_code: int | None = None
        if state == SESSION_STATE_EXITED and len(parts) > 1:
            try:
                exit_code = int(parts[1].strip())
            except (TypeError, ValueError):
                exit_code = None
        started_at = ""
        if len(parts) > 2:
            started_at = parts[2].strip()
            if not re.match(r"^\d{4}-\d{2}-\d{2}T", started_at):
                started_at = ""
        return (
            SessionStatus(
                backend=self.name,
                container=session.container,
                lane=session.lane,
                state=state,
                exit_code=exit_code,
                started_at=started_at,
            ),
            "",
        )

    def status(self, session: SandboxSession) -> SessionStatus:
        return self._inspect(session)[0]

    def _absent(self, session: SandboxSession) -> SessionStatus:
        return SessionStatus(
            backend=self.name,
            container=session.container,
            lane=session.lane,
            state=SESSION_STATE_ABSENT,
            exit_code=None,
            started_at="",
        )

    def _remove(self, session: SandboxSession, *, force: bool = False) -> bool:
        current, detail = self._inspect(session)
        if current.state == SESSION_STATE_ABSENT:
            lowered = detail.lower()
            if not lowered or any(
                marker in lowered
                for marker in (
                    "no such container",
                    "no such object",
                    "no container with",
                    "not found",
                    "does not exist",
                )
            ):
                return False
            raise SandboxExecError(
                f"{self.name} could not inspect {session.container}: {detail}",
                container=session.container,
                exit_code=-1,
                stderr=detail,
            )
        argv = [self.runtime, "rm", "-f"]
        if force and self.name == "podman":
            argv += ["--time", "0"]
        argv.append(session.container)
        try:
            done = self._run(argv, timeout=30)
        except (OSError, subprocess.SubprocessError) as exc:
            raise SandboxExecError(
                f"{self.name} stop failed for {session.container}: {exc}",
                container=session.container,
                exit_code=-1,
                stderr=str(exc),
            ) from None
        code = int(getattr(done, "returncode", 1))
        if code == 0:
            return True
        stderr = _text(getattr(done, "stderr", "")).strip()
        lowered = stderr.lower()
        if any(
            marker in lowered
            for marker in (
                "no such container",
                "no container with",
                "not found",
                "does not exist",
            )
        ):
            return False
        raise SandboxExecError(
            f"{self.name} stop failed for {session.container} (exit {code}): {stderr or 'no stderr'}",
            container=session.container,
            exit_code=code,
            stderr=stderr,
        )

    def stop(self, session: SandboxSession) -> bool:
        return self._remove(session)


class PodmanBackend(_OciBackend):
    name = "podman"
    runtime = "podman"


class DockerBackend(_OciBackend):
    name = "docker"
    runtime = "docker"


def backend_for(backend: str = "auto") -> SandboxBackend:
    requested = str(backend or "auto").strip().lower()
    infos = probe_backends()
    by_name = {info.name: info for info in infos}
    if requested == "auto":
        reasons: list[str] = []
        for name in PHASE2_BACKENDS:
            info = by_name.get(name)
            if info is not None and info.available:
                return PodmanBackend() if name == "podman" else DockerBackend()
            reason = info.reason if info is not None else "not probed"
            reasons.append(f"{name}: {reason}")
        raise SandboxUnavailable("no Phase 2 backend is ready: " + "; ".join(reasons))
    if requested not in PHASE2_BACKENDS:
        raise SandboxUnavailable(
            f"requested sandbox backend {requested!r} is unavailable: "
            f"it is not one of {', '.join(PHASE2_BACKENDS)}"
        )
    info = by_name.get(requested)
    if info is None or not info.available:
        reason = info.reason if info is not None else f"{requested} is not on PATH"
        raise SandboxUnavailable(
            f"requested sandbox backend {requested!r} is unavailable: {reason}"
        )
    return PodmanBackend() if requested == "podman" else DockerBackend()
