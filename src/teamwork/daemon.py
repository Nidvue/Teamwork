"""Explicit local daemon lifecycle for the stdlib control plane."""

from __future__ import annotations

import argparse
import json
import os
import secrets
import shlex
import signal
import socket
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path
from typing import Any, cast

from . import io as io_util
from . import portable
from .names import safe_component

PID_MODE = 0o600
CMDLINE_LIMIT = 4096
PS_TIMEOUT = 15.0
STOP_POLLS = 60
STOP_INTERVAL = 0.05
START_TIMEOUT = 15.0
START_POLL_INTERVAL = 0.02


def _sleep(seconds: float) -> None:
    time.sleep(seconds)


def _alive(pid: int) -> bool:
    return portable.pid_alive(pid)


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
        else ["ps", "-ww", "-p", str(pid), "-o", "command="]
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


def _spawn(
    root: Path,
    team: str,
    host: str,
    port: int,
    *,
    signing_key_env: str = "TEAMWORK_WEBHOOK_KEY",
    db: str | None = None,
) -> subprocess.Popen[bytes]:
    env = os.environ.copy()
    src = Path(__file__).resolve().parents[1]
    existing = env.get("PYTHONPATH", "")
    env["PYTHONPATH"] = str(src) + (os.pathsep + existing if existing else "")
    argv = [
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
        "--signing-key-env",
        signing_key_env,
    ]
    if db is not None:
        argv.extend(["--db", db])
    return subprocess.Popen(
        argv,
        start_new_session=True,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        env=env,
        cwd=str(root),
    )


def _probe_tcp(host: str, port: int) -> bool:
    if ":" in host:
        target_host = "::1"
    elif host in ("", "0.0.0.0"):
        target_host = "127.0.0.1"
    else:
        target_host = host
    try:
        with socket.create_connection((target_host, port), timeout=0.2):
            return True
    except OSError:
        return False


def _valid_port(port: int) -> bool:
    return not isinstance(port, bool) and isinstance(port, int) and 0 <= port <= 65535


class Daemon:
    def __init__(self, root: Path, team: str | None = None) -> None:
        self.root = Path(root)
        self.team = safe_component(team if team is not None else self.root.name)
        primary = self.root / ".tw" / "Teams" / self.team
        legacy = self.root / ".pi" / "Teamwork" / "Teams" / self.team
        self.team_root = primary if primary.exists() or not legacy.exists() else legacy
        self.pid_path = self.team_root / "Runtime" / "Daemon" / f"{self.team}.pid"
        self.meta_path = self.pid_path.with_name("Daemon.json")
        self.lock_path = self.pid_path.with_name(f"{self.team}.lock")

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
        fd, tmp_name = tempfile.mkstemp(
            dir=str(self.pid_path.parent),
            prefix=f".{self.pid_path.name}.",
            suffix=".tmp",
        )
        try:
            try:
                os.write(fd, f"{pid}\n".encode("ascii"))
            finally:
                os.close(fd)
            os.chmod(tmp_name, PID_MODE)
            os.replace(tmp_name, str(self.pid_path))
        except BaseException:
            try:
                os.unlink(tmp_name)
            except OSError:
                pass
            raise

    def _clear_pid(self) -> None:
        self.pid_path.unlink(missing_ok=True)

    def _write_meta(self, *, pid: int, host: str, port: int, token: str) -> None:
        payload = {
            "pid": pid,
            "host": host,
            "port": port,
            "token": token,
            "team": self.team,
            "repo": str(self.root),
        }
        data = (json.dumps(payload, sort_keys=True, ensure_ascii=False) + "\n").encode("utf-8")
        self.meta_path.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp_name = tempfile.mkstemp(
            dir=str(self.meta_path.parent),
            prefix=f".{self.meta_path.name}.",
            suffix=".tmp",
        )
        try:
            try:
                written = 0
                while written < len(data):
                    written += os.write(fd, data[written:])
            finally:
                os.close(fd)
            os.chmod(tmp_name, PID_MODE)
            os.replace(tmp_name, str(self.meta_path))
        except BaseException:
            try:
                os.unlink(tmp_name)
            except OSError:
                pass
            raise

    def _read_meta(self) -> dict[str, Any] | None:
        try:
            raw = self.meta_path.read_text(encoding="utf-8")
            data = json.loads(raw)
        except (OSError, ValueError):
            return None
        return data if isinstance(data, dict) else None

    def _clear_meta(self) -> None:
        self.meta_path.unlink(missing_ok=True)

    def _owns(self, pid: int) -> bool:
        cmdline = _cmdline(pid)
        if not cmdline:
            return False
        try:
            tokens = shlex.split(cmdline, posix=(os.name != "nt"))
        except ValueError:
            tokens = cmdline.split()
        if "teamwork.daemon" in tokens:
            for idx, tok in enumerate(tokens):
                if tok == "--team" and idx + 1 < len(tokens) and tokens[idx + 1] == self.team:
                    return True
                if tok == f"--team={self.team}":
                    return True
            return False
        if "daemon" in tokens and "start" in tokens and "--foreground" in tokens:
            meta = self._read_meta()
            if meta is not None and meta.get("pid") == pid:
                meta_repo = meta.get("repo")
                if isinstance(meta_repo, str) and meta_repo and meta_repo == str(self.root):
                    return True
        return False

    def _terminate(self, pid: int) -> str:
        if not _signal(pid, signal.SIGTERM):
            return "terminated"
        for _ in range(STOP_POLLS):
            if sys.platform != "win32":
                try:
                    waited_pid, _status = os.waitpid(pid, os.WNOHANG)
                    if waited_pid == pid:
                        return "terminated"
                except OSError:
                    pass
            if not _alive(pid):
                return "terminated"
            _sleep(STOP_INTERVAL)
        if sys.platform != "win32":
            try:
                waited_pid, _status = os.waitpid(pid, os.WNOHANG)
                if waited_pid == pid:
                    return "terminated"
            except OSError:
                pass
        if not _alive(pid):
            return "terminated"
        kill_signal = getattr(signal, "SIGKILL", None)
        if kill_signal is None or not _signal(pid, kill_signal):
            return "terminated"
        if sys.platform != "win32":
            for _ in range(STOP_POLLS):
                try:
                    waited_pid, _status = os.waitpid(pid, os.WNOHANG)
                    if waited_pid == pid:
                        return "killed"
                except OSError:
                    break
                if not _alive(pid):
                    break
                _sleep(STOP_INTERVAL)
        return "killed"

    def _serve(
        self,
        *,
        host: str,
        port: int,
        signing_key_env: str = "TEAMWORK_WEBHOOK_KEY",
        db: Path | str | None = None,
        token: str | None = None,
    ) -> dict:
        if not _valid_port(port):
            return {"ok": False, "reason": "invalid_port", "pid": None}
        from . import config, controlplane, telemetry

        if self.team_root.exists():
            ledger = self.team_root / config.F_LEDGER
            if not ledger.exists():
                try:
                    with ledger.open("x", encoding="utf-8", newline="\n"):
                        pass
                except FileExistsError:
                    pass

        sink = telemetry.TelemetryCollector(service_name=f"teamwork-{self.team_root.name.lower()}")
        raw_secret = os.environ.get(signing_key_env, "") if signing_key_env else ""
        if signing_key_env and signing_key_env != "TEAMWORK_WEBHOOK_KEY" and not raw_secret.strip():
            return {"ok": False, "reason": "missing_signing_key", "pid": None}
        signing_key = raw_secret.encode("utf-8") if raw_secret.strip() else None
        db_path = Path(db) if db is not None else None
        env_token = os.environ.get("TEAMWORK_CONTROLPLANE_TOKEN", "").strip()
        instance_token = (token or "").strip() or env_token or secrets.token_hex(16)
        state = controlplane.ControlPlaneState(
            repo=self.root,
            team_root=self.team_root,
            db_path=db_path,
            sink=sink,
            signing_key=signing_key,
            auth_token=instance_token,
        )

        server_ref: list[Any] = []
        stop_requested = threading.Event()

        def on_signal(_signum: int, _frame: Any) -> None:
            stop_requested.set()
            state.request_stop()
            if server_ref:
                controlplane.begin_shutdown(server_ref[0], state)

        is_main = threading.current_thread() is threading.main_thread()
        prev_term = signal.signal(signal.SIGTERM, on_signal) if is_main else None
        prev_int = signal.signal(signal.SIGINT, on_signal) if is_main else None

        bound_port = port
        my_pid = os.getpid()
        try:
            server = controlplane.create_server(state, host=host, port=port)
            server_ref.append(server)
            bound_port = int(server.server_address[1])
            self._write_pid(my_pid)
            self._write_meta(pid=my_pid, host=host, port=bound_port, token=instance_token)
            if not stop_requested.is_set():
                server.serve_forever(poll_interval=controlplane.SERVE_POLL_INTERVAL)
        except KeyboardInterrupt:
            state.request_stop()
        finally:
            if server_ref:
                controlplane.finish_shutdown(server_ref[0], state)
            if self._read_pid() == my_pid:
                self._clear_pid()
                self._clear_meta()
            if is_main:
                if prev_term is not None:
                    signal.signal(signal.SIGTERM, prev_term)
                if prev_int is not None:
                    signal.signal(signal.SIGINT, prev_int)
        return {"ok": True, "pid": my_pid, "host": host, "port": bound_port}

    def _wait_for_ready(self, proc: subprocess.Popen[bytes], host: str) -> tuple[bool, int, str]:
        deadline = time.monotonic() + START_TIMEOUT
        while time.monotonic() < deadline:
            if proc.poll() is not None:
                return False, 0, "bind_failed"
            meta = self._read_meta()
            if meta is not None and meta.get("pid") == proc.pid:
                try:
                    bound_port = int(meta.get("port") or 0)
                except (TypeError, ValueError):
                    bound_port = 0
                if bound_port > 0 and meta.get("token") and _probe_tcp(host, bound_port):
                    return True, bound_port, ""
            _sleep(START_POLL_INTERVAL)
        return False, 0, "bind_timeout"

    def start(
        self,
        *,
        foreground: bool = False,
        host: str = "127.0.0.1",
        port: int = 0,
        signing_key_env: str = "TEAMWORK_WEBHOOK_KEY",
        db: Path | str | None = None,
    ) -> dict:
        if not _valid_port(port):
            return {"ok": False, "reason": "invalid_port", "pid": None}
        if foreground:
            with io_util.lock(self.lock_path):
                current = self.status()
                if current["running"]:
                    return {"ok": False, "reason": "already_running", "pid": current["pid"]}
            return self._serve(
                host=host,
                port=port,
                signing_key_env=signing_key_env,
                db=db,
            )
        with io_util.lock(self.lock_path):
            current = self.status()
            if current["running"]:
                return {"ok": False, "reason": "already_running", "pid": current["pid"]}
            self._clear_meta()
            try:
                if signing_key_env == "TEAMWORK_WEBHOOK_KEY" and db is None:
                    proc: Any = _spawn(self.root, self.team, host, port)
                else:
                    proc = _spawn(
                        self.root,
                        self.team,
                        host,
                        port,
                        signing_key_env=signing_key_env,
                        db=str(db) if db is not None else None,
                    )
            except OSError:
                return {"ok": False, "reason": "spawn_failed", "pid": None}
            if callable(getattr(proc, "poll", None)):
                ready, bound_port, reason = self._wait_for_ready(proc, host)
                if not ready:
                    if proc.poll() is None:
                        self._terminate(proc.pid)
                        try:
                            proc.wait(timeout=1.0)
                        except subprocess.SubprocessError:
                            pass
                    self._clear_pid()
                    self._clear_meta()
                    return {"ok": False, "reason": reason, "pid": None}
                self._write_pid(proc.pid)
                if hasattr(proc, "_child_created"):
                    cast(Any, proc)._child_created = False
                return {"ok": True, "pid": proc.pid, "host": host, "port": bound_port}
            pid = int(getattr(proc, "pid", proc))
            self._write_pid(pid)
            env_token = os.environ.get("TEAMWORK_CONTROLPLANE_TOKEN", "").strip()
            self._write_meta(
                pid=pid, host=host, port=port, token=env_token or secrets.token_hex(16)
            )
            return {"ok": True, "pid": pid, "host": host, "port": port}

    def stop(self) -> dict:
        with io_util.lock(self.lock_path):
            pid = self._read_pid()
            if pid is None:
                if self.pid_path.exists():
                    self._clear_pid()
                    self._clear_meta()
                return {"ok": True, "pid": None, "reason": "not_running"}
            if not _alive(pid):
                self._clear_pid()
                self._clear_meta()
                return {"ok": True, "pid": pid, "reason": "stale"}
            if not self._owns(pid):
                return {"ok": False, "pid": pid, "reason": "not_owned"}
            reason = self._terminate(pid)
            self._clear_pid()
            self._clear_meta()
            return {"ok": True, "pid": pid, "reason": reason}

    def status(self) -> dict:
        pid = self._read_pid()
        if pid is None:
            if self.pid_path.exists():
                try:
                    self._clear_pid()
                    self._clear_meta()
                except OSError:
                    pass
            return {"running": False, "pid": None}
        if _alive(pid):
            if self._owns(pid):
                return {"running": True, "pid": pid}
            try:
                self._clear_pid()
                self._clear_meta()
            except OSError:
                pass
            return {"running": False, "pid": None}
        try:
            self._clear_pid()
            self._clear_meta()
        except OSError:
            pass
        return {"running": False, "pid": None}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m teamwork.daemon")
    parser.add_argument("--worker", required=True)
    parser.add_argument("--team", required=True)
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=0)
    parser.add_argument("--signing-key-env", default="TEAMWORK_WEBHOOK_KEY")
    parser.add_argument("--db", default=None)
    args = parser.parse_args(argv)
    if not _valid_port(args.port):
        print(f"teamwork: port must be between 0 and 65535, got {args.port!r}", file=sys.stderr)
        return 2
    verdict = Daemon(Path(args.worker), args.team)._serve(
        host=args.host,
        port=args.port,
        signing_key_env=args.signing_key_env,
        db=args.db,
    )
    return 0 if verdict.get("ok") else 2


if __name__ == "__main__":
    raise SystemExit(main())
