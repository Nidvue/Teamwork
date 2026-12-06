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
import time
from contextlib import redirect_stdout
from pathlib import Path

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


def alive(pid: int) -> bool:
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
        return not Path("/proc").is_dir()
    except OSError:
        return True
    fields = stat.rsplit(")", 1)[-1].split()
    return not fields or fields[0] != "Z"


def wait_dead(pid: int, seconds: float = 5.0) -> bool:
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        if not alive(pid):
            return True
        time.sleep(0.05)
    return False


def test_the_bounded_runner_kills_a_child_that_holds_the_pipe(tmp_path: Path) -> None:
    """The launcher times out; the surviving child can no longer park the reader."""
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

    with (
        tempfile.TemporaryFile("w+", encoding="utf-8", errors="replace") as out,
        tempfile.TemporaryFile("w+", encoding="utf-8", errors="replace") as err,
    ):
        process = gitutil._spawn([sys.executable, str(parent)], out, err)
        start = time.perf_counter()
        try:
            process.wait(timeout=1)
        except subprocess.TimeoutExpired:
            pass
        else:
            raise AssertionError("the parent exited before the budget; the fixture held no child")
        gitutil._kill_tree(process)
        elapsed = time.perf_counter() - start

    assert elapsed < 15, f"the tree kill took {elapsed:.1f}s"
    assert process.poll() is not None, "the launcher survived its tree kill"
    child = int(pid_file.read_text(encoding="utf-8"))
    assert wait_dead(child), "the surviving child still holds the pipe"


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
