"""Run pytest one file at a time under a hard wall clock.

Why this exists: a test that blocks in a captured ``git`` child never returns,
and a worker that never returns parks the whole suite (T-0003). This runner
gives each file its own process, kills the process *tree* at the budget, and
reports which file timed out, so a hang is one named line instead of a morning.

Usage::

    python tests/bounded_run.py tests/unit --timeout 180 --pool 4 --json out.json
    python tests/bounded_run.py tests/unit/test_io.py --pytest-arg -p --pytest-arg no:cacheprovider

Exit code is 0 only when every file passed inside its budget.
"""

from __future__ import annotations

import argparse
import json
import os
import signal
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict, dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


@dataclass
class Outcome:
    target: str
    returncode: int | None
    timed_out: bool
    seconds: float
    tail: str = ""
    log: str = field(default="")


def expand(paths: list[str]) -> list[Path]:
    """Every test file named by ``paths``, in a stable order."""
    found: list[Path] = []
    for raw in paths:
        path = Path(raw)
        absolute = path if path.is_absolute() else (Path.cwd() / path)
        if absolute.is_dir():
            found.extend(sorted(child for child in absolute.rglob("test_*.py")))
        else:
            found.append(absolute)
    return found


def kill_tree(process: subprocess.Popen) -> None:
    if os.name == "nt":
        subprocess.run(
            ["taskkill", "/F", "/T", "/PID", str(process.pid)],
            capture_output=True,
            check=False,
        )
    else:
        try:
            os.killpg(os.getpgid(process.pid), signal.SIGKILL)
        except OSError:
            process.kill()


def log_name(logs: Path, target: Path) -> Path:
    return logs / ("__".join(target.parts[-3:]) + ".log")


def run_one(target: Path, logs: Path, timeout: float, extra: list[str]) -> Outcome:
    log = log_name(logs, target)
    log.parent.mkdir(parents=True, exist_ok=True)
    env = {key: value for key, value in os.environ.items() if key != "PYTHONUTF8"}
    env["PYTHONIOENCODING"] = "utf-8"
    command = [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", str(target), *extra]
    started = time.monotonic()
    with open(log, "wb") as handle:
        process = subprocess.Popen(
            command,
            cwd=str(ROOT),
            env=env,
            stdout=handle,
            stderr=subprocess.STDOUT,
            start_new_session=os.name != "nt",
            creationflags=getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0),
        )
        try:
            code = process.wait(timeout=timeout)
            timed_out = False
        except subprocess.TimeoutExpired:
            timed_out = True
            code = None
            kill_tree(process)
            try:
                process.wait(timeout=15)
            except subprocess.TimeoutExpired:
                process.kill()
    elapsed = round(time.monotonic() - started, 1)
    text = log.read_bytes().decode("utf-8", "replace")
    tail = "\n".join(text.strip().splitlines()[-3:])
    return Outcome(str(target), code, timed_out, elapsed, tail, str(log))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Bounded per-file pytest runner")
    parser.add_argument("paths", nargs="+", help="test files or directories")
    parser.add_argument("--timeout", type=float, default=180.0, help="seconds per file")
    parser.add_argument("--pool", type=int, default=1, help="files run at once")
    parser.add_argument("--json", default="", help="write the outcomes here")
    parser.add_argument("--log-dir", default="", help="per-file pytest output directory")
    parser.add_argument(
        "--pytest-arg", action="append", default=[], help="one extra pytest argument"
    )
    args = parser.parse_args(argv)

    targets = expand(args.paths)
    if not targets:
        print("no test files matched", file=sys.stderr)
        return 2
    logs = Path(args.log_dir) if args.log_dir else (Path.cwd() / ".bounded-pytest-logs")
    print(
        f"{len(targets)} file(s), pool={args.pool}, timeout={args.timeout:g}s",
        flush=True,
    )

    with ThreadPoolExecutor(max_workers=max(args.pool, 1)) as pool:
        outcomes = list(
            pool.map(lambda t: run_one(t, logs, args.timeout, args.pytest_arg), targets)
        )

    for outcome in outcomes:
        label = "HANG" if outcome.timed_out else ("ok  " if outcome.returncode == 0 else "FAIL")
        print(
            f"{label} {outcome.seconds:8.1f}s rc={outcome.returncode} {outcome.target}", flush=True
        )
    timed_out = [o for o in outcomes if o.timed_out]
    failed = [o for o in outcomes if not o.timed_out and o.returncode != 0]
    print(f"\nhung={len(timed_out)} failed={len(failed)} done={len(outcomes)}")
    for outcome in timed_out:
        print(f"HANG {outcome.target}\n  {outcome.tail}")
    for outcome in failed:
        print(f"FAIL {outcome.target} rc={outcome.returncode}\n  {outcome.tail}")
    if args.json:
        Path(args.json).write_text(
            json.dumps([asdict(outcome) for outcome in outcomes], indent=1),
            encoding="utf-8",
        )
    return 1 if timed_out or failed else 0


if __name__ == "__main__":
    sys.exit(main())
