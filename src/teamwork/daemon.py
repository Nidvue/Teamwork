"""Explicit local daemon lifecycle for the stdlib control plane."""

from __future__ import annotations

import argparse
import os
import signal
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

from .names import safe_component

PID_MODE = 0o600
CMDLINE_LIMIT = 4096
PS_TIMEOUT = 2.0
STOP_POLLS = 60
STOP_INTERVAL = 0.05


def _sleep(seconds: float) -> None:
    time.sleep(seconds)


def _alive(pid: int) -> bool:
    if pid <= 0:
        return False
    if os.name == "nt":
        try:
            result = subprocess.run(
                ["tasklist", "/FI", f"PID eq {pid}", "/FO", "CSV", "/NH"],
                capture_output=True,
                timeout=PS_TIMEOUT,
                check=False,
            )
        except (OSError, subprocess.SubprocessError):
            return False
        return f',"{pid}",' in result.stdout.decode("utf-8", "replace")
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    except OSError:
        return False
    return True


def _signal(pid: int, sig: int) -> bool:
    try:
        os.kill(pid, sig)
    except OSError:
        return False
    return True


def _cmdline(pid: int) -> str:
    path = Path("/proc") / str(pid) / "cmdline"
    try:
        with path.open("rb") as handle:
            raw = handle.read(CMDLINE_LIMIT)
    except OSError:
        raw = b""
    if raw:
        return raw.replace(b"\0", b" ").decode("utf-8", "replace")
    command = (
        [
            "powershell",
            "-NoProfile",
            "-NonInteractive",
            "-Command",
            f"(Get-CimInstance Win32_Process -Filter 'ProcessId={pid}').CommandLine",
        ]
        if os.name == "nt"
        else ["ps", "-p", str(pid), "-o", "args="]
    )
    try:
        result = subprocess.run(
            command,
            capture_output=True,
            timeout=PS_TIMEOUT,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return ""
    return result.stdout.decode("utf-8", "replace")[:CMDLINE_LIMIT]


def _spawn(root: Path, team: str, host: str, port: int) -> subprocess.Popen[bytes]:
    env = os.environ.copy()
    src = Path(__file__).resolve().parents[1]
    existing = env.get("PYTHONPATH", "")
    env["PYTHONPATH"] = str(src) + (os.pathsep + existing if existing else "")
    return subprocess.Popen(
        [
            sys.executable,
            "-m",
            "teamwork.daemon",
            "--worker",
            str(root),
            "--team",
            team,
            "--host",
            host,
            "--port",
            str(port),
        ],
        start_new_session=True,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        env=env,
        cwd=str(root),
    )


class Daemon:
    def __init__(self, root: Path, team: str | None = None) -> None:
        self.root = Path(root)
        self.team = safe_component(team if team is not None else self.root.name)
        self.team_root = self.root / ".pi" / "Teamwork" / "Teams" / self.team
        self.pid_path = self.team_root / "Runtime" / "Daemon" / f"{self.team}.pid"

    def _read_pid(self) -> int | None:
        try:
            raw = self.pid_path.read_bytes()
        except OSError:
            return None
        if len(raw) > 32:
            return None
        try:
            pid = int(raw.decode("ascii").strip())
        except (UnicodeDecodeError, ValueError):
            return None
        return pid if pid > 0 else None

    def _write_pid(self, pid: int) -> None:
        self.pid_path.parent.mkdir(parents=True, exist_ok=True)
        binary = getattr(os, "O_BINARY", 0)
        fd = os.open(self.pid_path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC | binary, PID_MODE)
        try:
            os.write(fd, f"{pid}\n".encode("ascii"))
        finally:
            os.close(fd)
        os.chmod(self.pid_path, PID_MODE)

    def _clear_pid(self) -> None:
        self.pid_path.unlink(missing_ok=True)

    def _owns(self, pid: int) -> bool:
        return any(self.team in token for token in _cmdline(pid).split())

    def _terminate(self, pid: int) -> str:
        if not _signal(pid, signal.SIGTERM):
            return "terminated"
        for _ in range(STOP_POLLS):
            if not _alive(pid):
                return "terminated"
            _sleep(STOP_INTERVAL)
        if not _alive(pid):
            return "terminated"
        kill_signal = getattr(signal, "SIGKILL", None)
        if kill_signal is None or not _signal(pid, kill_signal):
            return "terminated"
        return "killed"

    def _serve(self, *, host: str, port: int) -> dict:
        from . import controlplane, telemetry

        sink = telemetry.TelemetryCollector(service_name=f"teamwork-{self.team_root.name.lower()}")
        state = controlplane.ControlPlaneState(repo=self.root, team_root=self.team_root, sink=sink)
        server = controlplane.create_server(state, host=host, port=port)
        bound_port = int(server.server_address[1])
        self._write_pid(os.getpid())

        def on_sigterm(_signum: int, _frame: Any) -> None:
            controlplane.begin_shutdown(server, state)

        previous = signal.signal(signal.SIGTERM, on_sigterm)
        try:
            server.serve_forever(poll_interval=controlplane.SERVE_POLL_INTERVAL)
        except KeyboardInterrupt:
            state.request_stop()
        finally:
            controlplane.finish_shutdown(server, state)
            self._clear_pid()
            signal.signal(signal.SIGTERM, previous)
        return {"ok": True, "pid": os.getpid(), "host": host, "port": bound_port}

    def start(
        self,
        *,
        foreground: bool = False,
        host: str = "127.0.0.1",
        port: int = 0,
    ) -> dict:
        current = self.status()
        if current["running"]:
            return {"ok": False, "reason": "already_running", "pid": current["pid"]}
        if foreground:
            return self._serve(host=host, port=port)
        try:
            proc: Any = _spawn(self.root, self.team, host, port)
        except OSError:
            return {"ok": False, "reason": "spawn_failed", "pid": None}
        pid = int(getattr(proc, "pid", proc))
        self._write_pid(pid)
        return {"ok": True, "pid": pid, "host": host, "port": port}

    def stop(self) -> dict:
        pid = self._read_pid()
        if pid is None:
            return {"ok": True, "pid": None, "reason": "not_running"}
        if not _alive(pid):
            self._clear_pid()
            return {"ok": True, "pid": pid, "reason": "stale"}
        if not self._owns(pid):
            return {"ok": False, "pid": pid, "reason": "not_owned"}
        reason = self._terminate(pid)
        self._clear_pid()
        return {"ok": True, "pid": pid, "reason": reason}

    def status(self) -> dict:
        pid = self._read_pid()
        if pid is None:
            return {"running": False, "pid": None}
        if _alive(pid):
            return {"running": True, "pid": pid}
        try:
            self._clear_pid()
        except OSError:
            pass
        return {"running": False, "pid": None}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m teamwork.daemon")
    parser.add_argument("--worker", required=True)
    parser.add_argument("--team", required=True)
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=0)
    args = parser.parse_args(argv)
    Daemon(Path(args.worker), args.team)._serve(host=args.host, port=args.port)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
