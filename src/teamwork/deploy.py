"""Zero-install deployment bootstrap for Linux, macOS and Windows.

The product already requires a Python interpreter. This module uses only that
interpreter and each host's own service manager, so an operator does not have
to install Docker, Podman or any third-party tool. It writes files under a
user-writable root and never starts a service or contacts a network.
"""

from __future__ import annotations

import json
import os
import platform
import secrets
import shlex
from pathlib import Path
from typing import Any

from . import resources

KEY_NAME = "webhook.key"
ENV_NAME = "teamwork.env"
RUN_POSIX = "run.sh"
RUN_WINDOWS = "run.ps1"


def data_root(home: Path | None = None, system: str | None = None) -> Path:
    """Return the per-user configuration root for ``system``.

    ``home`` is the injection seam: when it is given the root is derived from it
    on every OS, so a test cannot read or write the real host's key. Windows
    reads ``LOCALAPPDATA`` only when no home is injected, which keeps the real
    data root unchanged for the product.
    """
    system = system or platform.system()
    if system == "Windows":
        if home is not None:
            return Path(home) / "AppData" / "Local" / "Teamwork"
        local = os.environ.get("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local")
        return Path(local) / "Teamwork"
    base = Path(home) if home is not None else Path.home()
    if system == "Darwin":
        return base / "Library" / "Application Support" / "Teamwork"
    return base / ".local" / "share" / "teamwork"


def _service_name(team: str) -> str:
    clean = "".join(char if char.isalnum() or char in "-_" else "-" for char in team)
    return f"teamwork-{clean or 'team'}"


def _command(root: Path, team: str, port: int) -> list[str]:
    prefix = resources.self_invocation_argv()
    return [
        *prefix,
        "--project",
        str(root),
        "--team",
        team,
        "serve",
        "--host",
        "127.0.0.1",
        "--port",
        str(port),
        "--signing-key-env",
        "TEAMWORK_WEBHOOK_KEY",
    ]


def _quoted(command: list[str]) -> str:
    return " ".join(shlex.quote(part) for part in command)


def _windows_command(command: list[str]) -> str:
    def quote(part: str) -> str:
        return "'" + part.replace("'", "''") + "'"

    return " ".join(quote(part) for part in command)


def plan(
    root: Path,
    team: str,
    *,
    home: Path | None = None,
    system: str | None = None,
    port: int = 8765,
) -> dict[str, Any]:
    """Build a deployment plan without writing anything."""
    system = system or platform.system()
    root = Path(root).resolve()
    base = data_root(home, system) / team
    key_path = base / KEY_NAME
    env_path = base / ENV_NAME
    command = _command(root, team, port)
    service = _service_name(team)
    log_dir = base / "logs"

    if system == "Linux":
        home_dir = Path(home) if home is not None else Path.home()
        service_path = home_dir / ".config" / "systemd" / "user" / f"{service}.service"
        service_text = "\n".join(
            [
                "[Unit]",
                f"Description={service} control plane",
                "After=network.target",
                "",
                "[Service]",
                f"EnvironmentFile={env_path}",
                f"ExecStart={_quoted(command)}",
                "Restart=on-failure",
                "RestartSec=5",
                "",
                "[Install]",
                "WantedBy=default.target",
                "",
            ]
        )
        launcher_path = None
        launcher_text = None
        apply_hint = f"systemctl --user enable --now {service}"
    elif system == "Darwin":
        launcher_path = base / RUN_POSIX
        launcher_text = "\n".join(
            [
                "#!/bin/sh",
                "set -eu",
                f'TEAMWORK_WEBHOOK_KEY=$(cat "{key_path}")',
                "export TEAMWORK_WEBHOOK_KEY",
                f"exec {_quoted(command)}",
                "",
            ]
        )
        service_path = (
            Path(home or Path.home()) / "Library" / "LaunchAgents" / f"com.nidvue.{service}.plist"
        )
        service_text = "\n".join(
            [
                '<?xml version="1.0" encoding="UTF-8"?>',
                '<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">',
                '<plist version="1.0"><dict>',
                f"<key>Label</key><string>com.nidvue.{service}</string>",
                f"<key>ProgramArguments</key><array><string>/bin/sh</string><string>{launcher_path}</string></array>",
                "<key>RunAtLoad</key><true/>",
                "<key>KeepAlive</key><true/>",
                f"<key>StandardOutPath</key><string>{log_dir / 'stdout.log'}</string>",
                f"<key>StandardErrorPath</key><string>{log_dir / 'stderr.log'}</string>",
                "</dict></plist>",
                "",
            ]
        )
        apply_hint = f"launchctl load {service_path}"
    elif system == "Windows":
        launcher_path = base / RUN_WINDOWS
        launcher_text = "\n".join(
            [
                f'$env:TEAMWORK_WEBHOOK_KEY = (Get-Content -Raw "{key_path}").Trim()',
                f"& {_windows_command(command)}",
                "",
            ]
        )
        service_path = base / "install.ps1"
        service_text = "\n".join(
            [
                f'$task = "{service}"',
                f'$action = "powershell -NoProfile -ExecutionPolicy Bypass -File \\"{launcher_path}\\""',
                "schtasks /Create /TN $task /TR $action /SC ONLOGON /F",
                "",
            ]
        )
        apply_hint = f"powershell -NoProfile -ExecutionPolicy Bypass -File {service_path}"
    else:
        raise ValueError(f"unsupported platform: {system!r}")

    return {
        "system": system,
        "team": team,
        "root": str(root),
        "port": port,
        "service": service,
        "service_kind": {"Linux": "systemd-user", "Darwin": "launchd", "Windows": "schtasks"}[
            system
        ],
        "data_dir": str(base),
        "key_path": str(key_path),
        "env_path": str(env_path),
        "service_path": str(service_path),
        "service_text": service_text,
        "launcher_path": str(launcher_path) if launcher_path else None,
        "launcher_text": launcher_text,
        "command": command,
        "apply_hint": apply_hint,
    }


def apply(plan: dict[str, Any]) -> dict[str, Any]:
    """Write the planned files. A missing key is generated once with mode 0600."""
    base = Path(plan["data_dir"])
    base.mkdir(parents=True, exist_ok=True, mode=0o700)
    key_path = Path(plan["key_path"])
    if not key_path.is_file():
        key_path.write_text(secrets.token_hex(32) + "\n", encoding="utf-8")
    key_path.chmod(0o600)
    env_path = Path(plan["env_path"])
    env_path.write_text(
        f"TEAMWORK_WEBHOOK_KEY={key_path.read_text(encoding='utf-8').strip()}\n",
        encoding="utf-8",
    )
    env_path.chmod(0o600)
    if plan["launcher_text"] is not None:
        launcher = Path(plan["launcher_path"])
        launcher.write_text(plan["launcher_text"], encoding="utf-8")
        launcher.chmod(0o700)
    service = Path(plan["service_path"])
    service.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    service.write_text(plan["service_text"], encoding="utf-8")
    service.chmod(0o600 if "TEAMWORK_WEBHOOK_KEY=" in plan["service_text"] else 0o644)
    return {
        "ok": True,
        "service_kind": plan["service_kind"],
        "key_path": str(key_path),
        "env_path": str(env_path),
        "service_path": str(service),
        "apply_hint": plan["apply_hint"],
    }


def status(plan: dict[str, Any]) -> dict[str, Any]:
    """Report which generated files exist, without starting or stopping anything."""
    checks = {
        "key": Path(plan["key_path"]).is_file(),
        "env": Path(plan["env_path"]).is_file(),
        "service": Path(plan["service_path"]).is_file(),
    }
    return {"ok": all(checks.values()), **checks}


def to_json(value: dict[str, Any]) -> str:
    return json.dumps(value, sort_keys=True, ensure_ascii=False)
