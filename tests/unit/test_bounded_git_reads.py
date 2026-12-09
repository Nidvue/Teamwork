"""Bounded reads and no per-commit git spawns in the identity path.

K-0008: on Windows ``git`` is the launcher ``cmd/git.exe``, which runs the real
``git.exe`` as a child. ``subprocess.run(capture_output=True, timeout=...)`` kills
only the launcher; the child keeps the pipe, so the second ``communicate()`` joins
its reader threads forever. ``gitutil.run_git`` writes to temporary files and kills
the whole tree. These tests prove that mechanism, prove the identity reads use it,
and prove the history audit reads the legacy boundary once instead of once per
commit.

Owner: developer. Layer: unit. Area: identity.
"""

from __future__ import annotations

import io
import os
import subprocess
import sys
import tempfile
import threading
import time
from contextlib import redirect_stdout
from pathlib import Path

import pytest

from teamwork import engine, gitutil, names

IDENTITY = ("Developer", "developer@agents.nidvue.com")


def git(repo: Path, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["git", "-C", str(repo), *args],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )


def make_repo(tmp_path: Path, name: str, commits: int, identity: tuple[str, str]) -> Path:
    repo = tmp_path / name
    repo.mkdir()
    assert subprocess.run(["git", "init", "-q", "-b", "main", str(repo)]).returncode == 0
    git(repo, "config", "user.name", identity[0])
    git(repo, "config", "user.email", identity[1])
    for index in range(commits):
        (repo / f"file-{index}.txt").write_text("x\n", encoding="utf-8")
        git(repo, "add", ".")
        assert (
            subprocess.run(
                [
                    "git",
                    "-C",
                    str(repo),
                    "-c",
                    f"user.name={identity[0]}",
                    "-c",
                    f"user.email={identity[1]}",
                    "commit",
                    "-q",
                    "-m",
                    f"chore: commit {index}",
                ]
            ).returncode
            == 0
        )
    return repo


def first_commit(repo: Path) -> str:
    done = git(repo, "rev-list", "--max-parents=0", "HEAD")
    return done.stdout.split()[0]


def proc_start(pid: int) -> int | None:
    """Field 22 of /proc/<pid>/stat: the boot-relative start time, a pid-reuse guard."""
    try:
        stat = Path(f"/proc/{pid}/stat").read_text(encoding="utf-8")
    except OSError:
        return None
    fields = stat.rsplit(")", 1)[-1].split()
    try:
        return int(fields[19])
    except (IndexError, ValueError):
        return None


def alive(pid: int, start: int | None = None) -> bool:
    if os.name == "nt":
        listed = subprocess.run(
            ["tasklist", "/FI", f"PID eq {pid}", "/NH"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
        ).stdout
        return str(pid) in listed
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    try:
        stat = Path(f"/proc/{pid}/stat").read_text(encoding="utf-8")
    except FileNotFoundError:
        return False
    except OSError:
        return True
    fields = stat.rsplit(")", 1)[-1].split()
    if not fields:
        return True
    if start is not None:
        try:
            if int(fields[19]) != start:
                return False
        except (IndexError, ValueError):
            return True
    return fields[0] not in ("Z", "X", "x")


def test_a_reaped_pid_is_not_alive() -> None:
    child = subprocess.Popen([sys.executable, "-c", "pass"])
    child.wait(timeout=10)
    assert not alive(child.pid)


@pytest.mark.skipif(os.name == "nt", reason="POSIX /proc liveness probe")
def test_a_dead_state_is_not_alive(monkeypatch: pytest.MonkeyPatch) -> None:
    def dead(*_args, **_kwargs):
        return "123 (python) X 1 1 1 0 -1 0 0 0 0 0 0 0 0 0 20 0 1 0 650466572 0 0\n"

    monkeypatch.setattr(Path, "read_text", dead)
    assert not alive(os.getpid())


@pytest.mark.skipif(os.name == "nt", reason="POSIX /proc liveness probe")
def test_a_vanished_proc_read_is_not_alive(monkeypatch: pytest.MonkeyPatch) -> None:
    def gone(*_args, **_kwargs):
        raise FileNotFoundError("no such process")

    monkeypatch.setattr(Path, "read_text", gone)
    assert not alive(os.getpid())


def test_the_bounded_runner_kills_a_child_that_holds_the_pipe(tmp_path: Path) -> None:
    """The launcher times out; a survivor cannot keep the pipe open."""
    pid_file = tmp_path / "child.pid"
    parent = tmp_path / "parent.py"
    parent.write_text(
        "import subprocess, sys, time\n"
        "from pathlib import Path\n"
        "child = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(120)'])\n"
        f"Path({str(pid_file)!r}).write_text(str(child.pid), encoding='utf-8')\n"
        "time.sleep(120)\n",
        encoding="utf-8",
    )

    read_fd, write_fd = os.pipe()
    out = os.fdopen(write_fd, "w", encoding="utf-8", errors="replace")
    result: dict[str, bool] = {}

    def reader() -> None:
        while True:
            chunk = os.read(read_fd, 4096)
            if chunk == b"":
                result["eof"] = True
                return

    with tempfile.TemporaryFile("w+", encoding="utf-8", errors="replace") as err:
        process = gitutil._spawn([sys.executable, str(parent)], out, err)
        deadline = time.monotonic() + 15
        while not pid_file.exists() and time.monotonic() < deadline:
            time.sleep(0.02)
        assert pid_file.exists(), "the fixture spawned no child"
        assert process.poll() is None, "the launcher exited before it could be killed"
        start = time.perf_counter()
        gitutil._kill_tree(process)
        process.wait(timeout=15)
        elapsed = time.perf_counter() - start

    out.close()
    thread = threading.Thread(target=reader, daemon=True)
    thread.start()
    thread.join(timeout=15)
    os.close(read_fd)

    assert not thread.is_alive(), "the pipe reader never reached EOF"
    assert elapsed < 15, f"the tree kill took {elapsed:.1f}s"
    assert process.poll() is not None, "the launcher survived its tree kill"
    assert result.get("eof"), "a surviving child still holds the pipe"


def test_name_reads_go_through_the_bounded_runner(tmp_path: Path, monkeypatch) -> None:
    """No identity read may use a captured ``subprocess.run``; a git call there hangs."""
    repo = make_repo(tmp_path, "identity", 1, IDENTITY)
    git(repo, "config", "teamwork.forge.name", "Forge")
    git(repo, "config", "teamwork.forge.email", "forge@example.com")
    git(repo, "config", "teamwork.identity.name", "Operator")
    git(repo, "config", "teamwork.identity.email", "operator@example.com")

    real_run = subprocess.run

    def refuse_captured_git(argv, *args, **kwargs):
        if argv and str(argv[0]) == "git" and kwargs.get("capture_output"):
            raise AssertionError(f"identity read used a captured subprocess.run: {argv}")
        return real_run(argv, *args, **kwargs)

    monkeypatch.setattr(subprocess, "run", refuse_captured_git)

    assert names.preset_identity(repo) == IDENTITY
    assert names.forge_identity(repo) == ("Forge", "forge@example.com")
    assert names.declared_identity(repo) == ("Operator", "operator@example.com")


def audit_spawns(monkeypatch, repo: Path, boundary: str) -> tuple[int, int, str]:
    monkeypatch.setattr(engine, "LEGACY_IDENTITY_BEFORE", boundary)
    calls: list[list[str]] = []
    real_spawn = gitutil._spawn

    def counting_spawn(command, *args, **kwargs):
        calls.append(command)
        return real_spawn(command, *args, **kwargs)

    monkeypatch.setattr(gitutil, "_spawn", counting_spawn)
    buffer = io.StringIO()
    with redirect_stdout(buffer):
        code = engine.audit_commit_identities(repo, "HEAD")
    monkeypatch.setattr(gitutil, "_spawn", real_spawn)
    return code, len(calls), buffer.getvalue()


def test_the_audit_reads_the_boundary_once_and_does_not_scale(tmp_path: Path, monkeypatch) -> None:
    """Eight commits must not cost four times the git calls of two commits."""
    small = make_repo(tmp_path, "small", 2, IDENTITY)
    large = make_repo(tmp_path, "large", 8, IDENTITY)

    small_code, small_spawns, small_output = audit_spawns(monkeypatch, small, first_commit(small))
    large_code, large_spawns, large_output = audit_spawns(monkeypatch, large, first_commit(large))

    assert (small_code, large_code) == (0, 0), (small_output, large_output)
    assert "predates the role-mailbox rule" in small_output
    assert "predates the role-mailbox rule" in large_output
    assert small_spawns == large_spawns, (
        f"git spawns scale with the commit count: 2 commits -> {small_spawns}, "
        f"8 commits -> {large_spawns}"
    )
