"""Integration: a blocked test is ended and named, not left running (T-0003).

The measured hang: a worker blocked in ``subprocess.communicate()`` because the
real ``git.exe`` child survived the timeout kill of the launcher and kept the
captured pipe open. Both guards are proved here the way the suite meets them -
the watchdog that ends one stuck process with its stack, and the bounded runner
that reports which file timed out - so a future regression fails in seconds
instead of parking a 26-worker run.
"""

from __future__ import annotations

import json
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
RUNNER = ROOT / "tests" / "bounded_run.py"

BLOCKED = """
import faulthandler
import subprocess
import sys
import time

stack = open(sys.argv[1], "a", encoding="utf-8")
faulthandler.dump_traceback_later(2, repeat=False, file=stack, exit=True)
child = (
    "import subprocess, sys, time\\n"
    "subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(30)'])\\n"
    "time.sleep(600)\\n"
)
subprocess.run([sys.executable, "-c", child], capture_output=True, text=True)
"""

HANGING_TEST = """
import time


def test_never_returns() -> None:
    time.sleep(600)
"""

PASSING_TEST = """
def test_returns() -> None:
    assert True
"""


def test_the_watchdog_ends_a_process_blocked_in_a_captured_child(tmp_path: Path) -> None:
    """The class that hung the suite: ``communicate()`` waits on a pipe a helper holds."""
    stack = tmp_path / "hang.log"
    script = tmp_path / "blocked.py"
    script.write_text(BLOCKED, encoding="utf-8")
    started = time.monotonic()
    done = subprocess.run(
        [sys.executable, str(script), str(stack)],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        timeout=60,
        check=False,
    )
    elapsed = time.monotonic() - started

    assert done.returncode != 0, "the block was never ended"
    assert elapsed < 30, f"the watchdog did not end the block: {elapsed:.1f}s"
    text = stack.read_text(encoding="utf-8")
    assert "Timeout" in text, text
    assert "communicate" in text, text


def test_a_bounded_run_names_the_file_that_hangs(tmp_path: Path) -> None:
    """One file per process with a hard budget: the hang is a line, not a morning."""
    suite = tmp_path / "suite"
    suite.mkdir()
    (suite / "test_hangs.py").write_text(HANGING_TEST, encoding="utf-8")
    (suite / "test_ok.py").write_text(PASSING_TEST, encoding="utf-8")
    report = tmp_path / "outcomes.json"

    done = subprocess.run(
        [
            sys.executable,
            str(RUNNER),
            str(suite),
            "--timeout",
            "8",
            "--pool",
            "2",
            "--json",
            str(report),
            "--log-dir",
            str(tmp_path / "logs"),
        ],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=180,
        check=False,
    )

    assert done.returncode == 1, done.stdout + done.stderr
    rows = json.loads(report.read_text(encoding="utf-8"))
    hung = [row for row in rows if row["timed_out"]]
    passed = [row for row in rows if not row["timed_out"] and row["returncode"] == 0]
    assert [Path(row["target"]).name for row in hung] == ["test_hangs.py"], rows
    assert [Path(row["target"]).name for row in passed] == ["test_ok.py"], rows
    assert "HANG" in done.stdout, done.stdout
