"""The lane runner: one child process, one wall-clock budget, one outcome file.

A lane outlives the CLI call that starts it - an agent run is minutes long while
``teamwork lane start`` must return at once. So the lane is detached into its own
session (``start_new_session``) and the supervisor that started it can no longer
observe the exit status: the child is reparented away and ``wait`` belongs to
someone else. This module is the small process in between. It starts the real
launcher, enforces the budget, and writes the only fact the supervisor needs:

``<run>.outcome.json`` = ``{"state": ..., "exit": ..., "at": ..., "seconds": ...}``

``state`` is ``exited`` when the launcher returned on its own, ``timeout`` when the
budget killed it and ``interrupted`` when the operator did. A missing outcome file
with a dead pid is read by the supervisor as ``lost`` - a crash the wrapper could
not report. The wrapper never interprets the lane's work: whether the assignment
was finished is a fact about the board, not about an exit code.
"""

from __future__ import annotations

import argparse
import datetime
import json
import math
import os
import signal
import subprocess
import sys
import threading
import time
from pathlib import Path

from .io import atomic_write


def _parse_grace(raw: str, default: float = 5.0) -> float:
    try:
        value = float(raw)
    except (TypeError, ValueError):
        return default
    return value if math.isfinite(value) and value >= 0 else default


TERMINATE_GRACE = _parse_grace(os.environ.get("TEAMWORK_LANE_GRACE", "5"), 5.0)

TIMEOUT_EXIT = 124

INTERRUPTED_EXIT = 130

MISSING_BINARY_EXIT = 127

DEFAULT_LANE_TIMEOUT = 25 * 60

UNBOUNDED_TIMEOUT = -1.0


class _Interrupted(BaseException):
    """Raised from the SIGTERM handler so ``child.wait`` exits promptly."""


def outcome_path(run_path: Path) -> Path:
    """Where the wrapper records how the launcher ended."""
    return run_path.with_suffix(".outcome.json")


def _stamp() -> str:
    return datetime.datetime.now().isoformat(timespec="seconds")


def write_outcome_at(path: Path, payload: dict) -> None:
    """Write the outcome at an explicit path, atomically."""
    atomic_write(path, json.dumps(payload, indent=2) + "\n")


def write_outcome(run_path: Path, payload: dict) -> None:
    """Write the run's sibling outcome file."""
    write_outcome_at(outcome_path(run_path), payload)


def detach(argv: list[str], stdout, env: dict, cwd: str) -> int:
    """Start ``argv`` in its own session and return its pid, owning nothing.

    A lane outlives the CLI call by design: the wrapper writes its own outcome and
    the supervisor reaps it from the record. Setting ``returncode`` before the
    handle is dropped is what stops garbage collection from reporting a
    deliberately un-waited process as a leaked resource - the handle was never
    ours to wait on.
    """
    proc = subprocess.Popen(
        argv,
        stdin=subprocess.DEVNULL,
        stdout=stdout,
        stderr=subprocess.STDOUT,
        start_new_session=True,
        env=env,
        cwd=cwd,
    )
    pid = proc.pid
    proc.returncode = 0
    return pid


def _signal_child(child: subprocess.Popen, sig: int) -> None:
    run_fn = getattr(subprocess, "run", None)
    if os.name == "nt" and callable(run_fn):
        try:
            run_fn(
                ["taskkill", "/F", "/T", "/PID", str(child.pid)],
                capture_output=True,
                check=False,
                timeout=10,
            )
            return
        except (OSError, subprocess.TimeoutExpired):
            pass
    killpg = getattr(os, "killpg", None)
    getpgid = getattr(os, "getpgid", None)
    getpgrp = getattr(os, "getpgrp", None)
    if killpg is not None and getpgid is not None and os.name != "nt":
        try:
            child_pgrp = getpgid(child.pid)
            own_pgrp = getpgrp() if getpgrp is not None else -1
            if child_pgrp != own_pgrp:
                killpg(child_pgrp, sig)
                return
        except ProcessLookupError:
            return
        except OSError:
            pass
    if sig == getattr(signal, "SIGTERM", 15):
        child.terminate()
    else:
        child.kill()


def _stop(child: subprocess.Popen) -> int:
    """Terminate the launcher and its process group, kill after grace, return its code."""
    _signal_child(child, getattr(signal, "SIGTERM", 15))
    try:
        return child.wait(timeout=TERMINATE_GRACE)
    except (subprocess.TimeoutExpired, KeyboardInterrupt, _Interrupted):
        _signal_child(child, getattr(signal, "SIGKILL", 9))
        return child.wait()


def _usage_telemetry(run_path: Path) -> dict[str, object]:
    packet_bytes = 0
    log_text = ""
    phase = ""
    tier = ""
    try:
        if run_path.is_file():
            data = json.loads(run_path.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                phase = str(data.get("phase") or "")
                tier = str(data.get("tier") or "")
                packet_val = str(data.get("packet") or "")
                if packet_val and Path(packet_val).is_file():
                    packet_bytes = Path(packet_val).stat().st_size
                elif data.get("packet_bytes"):
                    packet_bytes = int(data["packet_bytes"])
                log_val = str(data.get("log") or "")
                if log_val and Path(log_val).is_file():
                    with Path(log_val).open("rb") as handle:
                        handle.seek(0, os.SEEK_END)
                        size = handle.tell()
                        handle.seek(max(size - 65536, 0))
                        log_text = handle.read().decode("utf-8", errors="replace")
    except (OSError, ValueError):
        return {}
    from .orchestrator import estimate_tokens_and_cost

    usage = estimate_tokens_and_cost(packet_bytes, log_text)
    if phase:
        usage["phase"] = phase
    if tier:
        usage["tier"] = tier
    return usage


def run(
    run_path: Path,
    timeout: float,
    argv: list[str],
    outcome: Path | None = None,
) -> int:
    """Start ``argv``, enforce ``timeout``, and return the launcher's exit code.

    Zero and omitted budgets get the 25-minute lane default; only a negative
    :data:`UNBOUNDED_TIMEOUT` waits forever, and the CLI documents that opt-out.
    The outcome path defaults to the run record's sibling; a jailed lane writes
    it under its own state instead.
    """
    target = outcome or outcome_path(run_path)
    started = time.time()
    start_new_session = False
    if os.name != "nt":
        getpgrp = getattr(os, "getpgrp", None)
        if getpgrp is not None:
            start_new_session = getpgrp() != os.getpid()
        else:
            start_new_session = True
    got_sigterm = False
    prev_handler = None
    sigterm = getattr(signal, "SIGTERM", None)
    install_handler = sigterm is not None and threading.current_thread() is threading.main_thread()

    def _on_sigterm(_signum: int, _frame: object) -> None:
        nonlocal got_sigterm
        got_sigterm = True
        raise _Interrupted

    if install_handler and sigterm is not None:
        prev_handler = signal.getsignal(sigterm)
        signal.signal(sigterm, _on_sigterm)
    child: subprocess.Popen | None = None
    try:
        try:
            child = subprocess.Popen(
                argv,
                stdin=subprocess.DEVNULL,
                start_new_session=start_new_session,
            )
        except OSError as exc:
            write_outcome_at(
                target,
                {
                    "state": "failed",
                    "exit": MISSING_BINARY_EXIT,
                    "at": _stamp(),
                    "seconds": round(time.time() - started, 1),
                    "error": f"{type(exc).__name__}: {exc}",
                },
            )
            print(f"teamwork lane runner: cannot start {argv[0]!r}: {exc}", file=sys.stderr)
            return MISSING_BINARY_EXIT
        state = "exited"
        try:
            wait = None if timeout < 0 else (timeout if timeout > 0 else DEFAULT_LANE_TIMEOUT)
            code = child.wait(timeout=wait)
        except subprocess.TimeoutExpired:
            state = "timeout"
            code = _stop(child)
        except (KeyboardInterrupt, _Interrupted):
            state = "interrupted"
            code = _stop(child)
        if got_sigterm and state == "exited":
            state = "interrupted"
        payload: dict[str, object] = {
            "state": state,
            "exit": code,
            "at": _stamp(),
            "seconds": round(time.time() - started, 1),
        }
        payload.update(_usage_telemetry(run_path))
        write_outcome_at(target, payload)
        if state == "timeout":
            return TIMEOUT_EXIT
        if state == "interrupted":
            return INTERRUPTED_EXIT
        return code
    except _Interrupted:
        code = _stop(child) if child is not None else INTERRUPTED_EXIT
        write_outcome_at(
            target,
            {
                "state": "interrupted",
                "exit": code,
                "at": _stamp(),
                "seconds": round(time.time() - started, 1),
            },
        )
        return INTERRUPTED_EXIT
    finally:
        if install_handler and sigterm is not None and prev_handler is not None:
            signal.signal(sigterm, prev_handler)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="teamwork-lanerun", description=__doc__)
    parser.add_argument("--run", required=True, help="run record path")
    parser.add_argument("--outcome", help="outcome path override (jailed lanes write under /state)")
    parser.add_argument(
        "--timeout",
        type=float,
        default=DEFAULT_LANE_TIMEOUT,
        help="seconds (default 1500 = 25m); a negative value waits forever",
    )
    parser.add_argument("launcher", nargs=argparse.REMAINDER)
    args = parser.parse_args(argv)
    launcher = list(args.launcher)
    if launcher and launcher[0] == "--":
        launcher = launcher[1:]
    if not launcher:
        print("teamwork lane runner: no launcher command given", file=sys.stderr)
        return 2
    if args.outcome:
        return run(Path(args.run), args.timeout, launcher, Path(args.outcome))
    return run(Path(args.run), args.timeout, launcher)


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
