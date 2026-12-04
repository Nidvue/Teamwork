"""Production sandbox LauncherAdapter with credential scrubbing and Docker/local isolation."""

from __future__ import annotations

import os
import subprocess
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from .policy import VALID_SANDBOX_MODES
from .protocols import LauncherAdapter

VALID_MODES: tuple[str, ...] = (
    "local",
    "docker",
    *sorted(VALID_SANDBOX_MODES - {"local", "docker"}),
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
    "NPM_",
    "PYPI_",
    "SSH_",
    "GPG_",
)

SENSITIVE_ENV_SUBSTRINGS = (
    "TOKEN",
    "SECRET",
    "PASSWORD",
    "API_KEY",
    "CREDENTIAL",
    "PRIVATE_KEY",
    "DSN",
    "URL",
    "URI",
)


def scrub_env(
    env: Mapping[str, str],
    allowlist: Sequence[str] = (),
) -> dict[str, str]:
    """Strip host credentials from ``env`` unless explicitly named in ``allowlist``."""
    allowed = set(allowlist)
    cleaned: dict[str, str] = {}
    for key, value in env.items():
        if key in allowed:
            cleaned[key] = value
            continue
        upper = key.upper()
        if any(upper.startswith(prefix) for prefix in SENSITIVE_ENV_PREFIXES):
            continue
        if any(token in upper for token in SENSITIVE_ENV_SUBSTRINGS):
            continue
        cleaned[key] = value
    return cleaned


def build_docker_argv(
    image: str,
    command: Sequence[str],
    cwd: Path,
    env: Mapping[str, str],
    readonly_root: bool = True,
    network: str = "none",
) -> list[str]:
    """Build a hardened, deterministic `docker run` argv for isolated lane execution."""
    argv = [
        "docker",
        "run",
        "--rm",
        f"--network={network}",
        "--cap-drop=ALL",
        "--security-opt=no-new-privileges",
    ]
    if readonly_root:
        argv.append("--read-only")
    argv.extend(["-v", f"{cwd}:/workspace", "-w", "/workspace"])
    for key in sorted(env):
        argv.extend(["-e", f"{key}={env[key]}"])
    argv.append(image)
    argv.extend(command)
    return argv


class SandboxLauncher:
    """Credential-scrubbing LauncherAdapter supporting local and Docker sandbox modes."""

    def __init__(
        self,
        sandbox_mode: str = "local",
        docker_image: str = "python:3.12-slim",
        allow_env: Sequence[str] = (),
        network: str = "none",
        readonly: bool = False,
    ) -> None:
        if sandbox_mode not in ("local", "docker"):
            raise ValueError(f"unsupported sandbox_mode: {sandbox_mode!r}")
        self._mode = sandbox_mode
        self.readonly = readonly
        self.docker_image = docker_image
        self.allow_env = tuple(allow_env)
        self.network = network
        self._procs: dict[str, subprocess.Popen[str]] = {}

    def mode(self) -> str:
        return self._mode

    def prepare_command(
        self,
        command: Sequence[str],
        cwd: Path,
        env: Mapping[str, str],
    ) -> tuple[list[str], dict[str, str]]:
        safe_env = scrub_env(env, self.allow_env)
        if self.readonly:
            safe_env.update(READONLY_ENV)
        if self._mode == "docker":
            argv = build_docker_argv(
                image=self.docker_image,
                command=command,
                cwd=cwd,
                env=safe_env,
                readonly_root=True,
                network=self.network,
            )
            return argv, safe_env
        return list(command), safe_env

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
        argv, safe_env = self.prepare_command(command, cwd, merged_env)
        proc = subprocess.Popen(
            argv,
            cwd=str(cwd),
            env=safe_env if self._mode == "local" else None,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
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
    if resolved == "readonly":
        return SandboxLauncher(sandbox_mode="local", readonly=True)
    if resolved in ("local", "docker"):
        return SandboxLauncher(sandbox_mode=resolved)
    raise ValueError(f"unknown sandbox mode: {mode!r}; expected one of {VALID_MODES}")
