"""Integration: the task lifecycle, the clean scope and preflight, through the CLI.

The unit layers next to this one call the engine in-process against fakes. These
tests do the opposite: every assertion below goes through a real ``python
scripts/teamwork.py`` subprocess against a real throwaway git repository whose
project path contains a space, because that is the shape a lane actually has on a
host like this one. The three surfaces were chosen where the fakes and reality had
already diverged:

* the lifecycle a lane runs (``init`` -> ``task add``/``next`` -> ``branch start``
  -> ``commit`` -> ``identity --audit`` -> ``ledger verify`` -> ``loop``);
* ``clean``, whose whole contract is *scope* - what it refuses to touch - so a
  test that only counts removed files cannot certify it (developer T-0005: a
  team-wide ``--all`` wiped every lane's Scratch from the base checkout);
* ``preflight``, which is fail-closed by design: an unreachable ``@<sha>`` or a
  gate this host cannot start must be a red check with a fix, never a pass and
  never a traceback.

Owner: tester. Task: T-0001.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from support import lane_tree
from teamwork import engine

REPO_ROOT = Path(__file__).resolve().parents[2]
ENGINE = REPO_ROOT / "scripts" / "teamwork.py"
ROSTER = "ceo,architect,developer,tester,reviewer-1"
TEAM = "Fixture"
GIT_IDENTITY = ("Fixture", "fixture@example.invalid")


def _env() -> dict:
    """A child environment that cannot inherit the caller's team tree."""
    env = dict(os.environ)
    for name in ("TEAMWORK_ROOT", "TEAMWORK_TEAM"):
        env.pop(name, None)
    env["TEAMWORK_SKILL_DIR"] = str(REPO_ROOT)
    env["PYTHONIOENCODING"] = "utf-8"
    return env


def git(
    project: Path, *args: str, identity: tuple[str, str] = GIT_IDENTITY, quiet: bool = False
) -> str:
    name, email = identity
    proc = subprocess.run(
        ["git", "-c", f"user.name={name}", "-c", f"user.email={email}", *args],
        cwd=str(project),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    if not quiet:
        assert proc.returncode == 0, f"git {' '.join(args)} -> {proc.returncode}: {proc.stderr}"
    return proc.stdout


def engine_cli(project: Path, *args: str, cwd: Path | None = None) -> subprocess.CompletedProcess:
    """The real CLI as a subprocess, addressing ``project`` by absolute path."""
    return subprocess.run(
        [sys.executable, str(ENGINE), "--project", str(project), "--team", TEAM, *args],
        cwd=str(cwd or project),
        env=_env(),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=300,
    )


def output(proc: subprocess.CompletedProcess) -> str:
    return proc.stdout + proc.stderr


@pytest.fixture
def fixture_project(tmp_path: Path) -> Path:
    """A git repository with one commit, in a directory whose name has a space."""
    project = tmp_path / "Portable Space" / "Project"
    project.mkdir(parents=True)
    (project / "teamwork.config.json").write_text(
        json.dumps({"identity_domain": engine.IDENTITY_DOMAIN}) + "\n", encoding="utf-8"
    )
    git(project, "init", "-b", "main", "--quiet")
    (project / "app.txt").write_text("hello\n", encoding="utf-8")
    git(project, "add", "app.txt")
    git(project, "commit", "-qm", "init")
    return project


def init_workspace(project: Path) -> Path:
    """``init`` on a real repository, committed, and asserted clean by git itself.

    ``git add -A`` in an already-initialised repository is only a claim: it reports
    success while a checkout can still carry the bootstrap set (``.gitattributes``,
    ``.gitignore``, ``AGENTS.md``, ``docs/``) in an index nothing committed. The
    Windows integration shards reached the commit gate under test in exactly that
    state and it read the primary checkout as dirty and refused the lane commit
    (CI run 46691064452, ``integration-a-l`` and ``integration-git-heavy``). So the
    staging is repeated until ``--untracked-files=all`` reports nothing left, every
    command says why when it fails, and the status must be empty after the commit:
    a later test in the shard then never observes these paths as uncommitted.
    """
    proc = engine_cli(project, "init", "--agents", ROSTER)
    assert proc.returncode == 0, output(proc)
    _stage_everything(project)
    _commit_workspace(project)
    assert git(project, "status", "--porcelain", "--untracked-files=all") == "", (
        "the workspace commit left the checkout dirty"
    )
    return project / ".pi" / "Teamwork" / "Teams" / TEAM


def _stage_everything(project: Path) -> None:
    """Stage the workspace and prove nothing is left untracked.

    Staged-but-not-committed is the expected state here, so the proof is on the
    untracked set alone and the commit that follows empties the index.
    """
    for _attempt in range(5):
        assert git(project, "add", "-A").strip() == ""
        pending = git(project, "status", "--porcelain", "--untracked-files=all")
        untracked = [line for line in pending.splitlines() if line.startswith("??")]
        if not untracked:
            return
    raise AssertionError(f"git add -A left paths untracked: {untracked}")


def _commit_workspace(project: Path) -> None:
    """Commit the staged workspace; the whole porcelain status must then be empty."""
    identity = ("Developer", "developer@agents.nidvue.com")
    for _attempt in range(5):
        made = git(project, "commit", "-qm", "workspace", identity=identity, quiet=True)
        if made.strip() == "":
            return
    raise AssertionError(f"git commit -qm workspace failed: {made}")


def start_task(project: Path) -> subprocess.CompletedProcess:
    added = engine_cli(project, "task", "add", "developer", "Build the widget", "--priority", "P0")
    assert added.returncode == 0, output(added)
    claimed = engine_cli(project, "task", "next", "Developer")
    assert claimed.returncode == 0, output(claimed)
    started = engine_cli(project, "branch", "start", "--agent", "developer", "--task", "T-0001")
    assert started.returncode == 0, output(started)
    return started


def commit_widget(project: Path, *paths: str) -> subprocess.CompletedProcess:
    tree = lane_tree(project, "T-0001")
    (tree / "widget.py").write_text("WIDGET = 1\n", encoding="utf-8")
    staging = ("--paths", ",".join(paths)) if paths else ("--all",)
    return engine_cli(
        project,
        "commit",
        "--role",
        "developer",
        "--type",
        "feat",
        "--area",
        "widget",
        "--task",
        "T-0001",
        "--goal",
        "build the widget",
        "--deliverable",
        "widget.py",
        "--why",
        "the task asks for it",
        "--status",
        "done",
        "--result",
        "unit @HEAD -> ok",
        *staging,
        cwd=tree,
    )


def test_the_lifecycle_runs_end_to_end_on_a_real_repository(fixture_project: Path) -> None:
    """Every step a lane takes, as the lane takes it: separate processes, real git."""
    team = init_workspace(fixture_project)
    for role in ("CEO", "Architect", "Developer", "Tester", "Reviewer"):
        assert (team / "Roles" / role / "TaskQueue.md").is_file(), role
    assert (team / "Global" / "GlobalMemory.md").is_file()
    assert (fixture_project / "AGENTS.md").is_file()

    empty_write = engine_cli(fixture_project, "board", "--write")
    assert empty_write.returncode == 0, output(empty_write)
    empty_check = engine_cli(fixture_project, "board", "--check")
    assert empty_check.returncode == 0, output(empty_check)

    start_task(fixture_project)

    open_write = engine_cli(fixture_project, "board", "--write")
    assert open_write.returncode == 0, output(open_write)
    open_check = engine_cli(fixture_project, "board", "--check")
    assert open_check.returncode == 0, output(open_check)

    queue = (team / "Roles" / "Developer" / "TaskQueue.md").read_text(encoding="utf-8")
    assert "T-0001" in queue and "P0" in queue
    assert "claimed_by: Developer" in queue and "status: doing" in queue

    board = engine_cli(fixture_project, "board")
    assert board.returncode == 0, output(board)
    assert "developer" in board.stdout and "doing=1" in board.stdout

    committed = commit_widget(fixture_project)
    assert committed.returncode == 0, output(committed)
    who = engine.task_commit_identity("developer", fixture_project)
    expected = f"{who[0]} <{who[1]}>"
    assert expected in committed.stdout
    log = git(lane_tree(fixture_project, "T-0001"), "log", "-1", "--format=%an <%ae>|%s")
    assert log.startswith(f"{expected}|feat(widget):")
    body = git(lane_tree(fixture_project, "T-0001"), "log", "-1", "--format=%B")
    subject = log.split("|", 1)[1].strip()
    assert body.partition("\n\n")[0].strip() == subject, "one scannable subject line"
    for label in engine.COMMIT_FIELDS:
        assert f"{label}: " in body, (label, body)
    assert "Acting role" not in body

    audit = engine_cli(fixture_project, "identity", "--audit", "--range", "main..HEAD")
    assert audit.returncode == 0, output(audit)
    assert "problems: 0" in audit.stdout

    ledger = engine_cli(fixture_project, "ledger", "verify")
    assert ledger.returncode == 0, output(ledger)
    assert "chain intact" in ledger.stdout

    far = engine_cli(fixture_project, "ledger", "verify", cwd=fixture_project.parent)
    assert far.returncode == 0, output(far)
    assert "chain intact" in far.stdout

    loop = engine_cli(fixture_project, "loop")
    assert loop.returncode == 1, output(loop)
    assert "CONTINUE" in loop.stdout


def test_the_clean_scope_contract_holds_through_the_cli(fixture_project: Path) -> None:
    """A bare clean refuses; ``--agent`` reaches one lane's Scratch and nothing else."""
    team = init_workspace(fixture_project)
    agents = team / "Agents"
    (agents / "Developer" / "Scratch").mkdir(parents=True, exist_ok=True)
    (agents / "Tester" / "Scratch").mkdir(parents=True, exist_ok=True)
    (agents / "Developer" / "Scratch" / "junk.tmp").write_text("x", encoding="utf-8")
    (agents / "Developer" / "Scratch" / "notes.md").write_text("x", encoding="utf-8")
    (agents / "Tester" / "Scratch" / "peer.tmp").write_text("x", encoding="utf-8")
    (agents / "Developer" / "keep-me.txt").write_text("x", encoding="utf-8")

    bare = engine_cli(fixture_project, "clean")
    assert bare.returncode == 2, output(bare)
    assert "clean needs a scope" in output(bare)
    assert (agents / "Developer" / "Scratch" / "junk.tmp").is_file(), "a refusal removed a file"

    scoped = engine_cli(fixture_project, "clean", "--agent", "Developer")
    assert scoped.returncode == 0, output(scoped)
    assert not (agents / "Developer" / "Scratch" / "junk.tmp").exists()
    assert (agents / "Tester" / "Scratch" / "peer.tmp").is_file(), "--agent reached a peer lane"
    assert (agents / "Developer" / "Scratch" / "notes.md").is_file()
    assert (agents / "Developer" / "keep-me.txt").is_file()

    conflicting = engine_cli(fixture_project, "clean", "--agent", "Developer", "--team-wide")
    assert conflicting.returncode == 2, output(conflicting)
    assert "pick one" in output(conflicting)

    emptied = engine_cli(fixture_project, "clean", "--agent", "Developer", "--all")
    assert emptied.returncode == 0, output(emptied)
    assert not (agents / "Developer" / "Scratch" / "notes.md").exists()
    assert (agents / "Developer" / "Inbox.md").is_file()
    assert (agents / "Tester" / "Scratch" / "peer.tmp").is_file()


def test_team_wide_clean_reaches_the_shared_dirs_and_prints_the_scope_first(
    fixture_project: Path,
) -> None:
    """The positive half: ``--team-wide`` is the only scope that reaches Global/ and Roles/.

    The refund of developer T-0005 is asymmetric: the lane default must not touch a
    peer, and the deliberate flag must actually reach the team-shared state - and say
    so *before* the first unlink. A test that only asserts the refusal cannot tell a
    working ``--team-wide`` from a flag that does nothing.
    """
    team = init_workspace(fixture_project)
    agents = team / "Agents"
    (agents / "Developer" / "Scratch").mkdir(parents=True, exist_ok=True)
    (agents / "Tester" / "Scratch").mkdir(parents=True, exist_ok=True)
    (agents / "Developer" / "Scratch" / "lane.tmp").write_text("x", encoding="utf-8")
    (agents / "loose.tmp").write_text("x", encoding="utf-8")
    (team / "Global" / "shared.tmp").write_text("x", encoding="utf-8")
    (team / "Global" / "keep.md").write_text("x", encoding="utf-8")
    (team / "Roles" / "Developer" / "queue.tmp").write_text("x", encoding="utf-8")
    (team / "Roles" / "Developer" / "keep.md").write_text("x", encoding="utf-8")

    lane = engine_cli(fixture_project, "clean", "--agent", "Developer")
    assert lane.returncode == 0, output(lane)
    assert not (agents / "Developer" / "Scratch" / "lane.tmp").exists()
    assert (team / "Global" / "shared.tmp").is_file(), "--agent reached Global/"
    assert (team / "Roles" / "Developer" / "queue.tmp").is_file(), "--agent reached Roles/"

    (agents / "Developer" / "Scratch" / "lane.tmp").write_text("x", encoding="utf-8")
    wide = engine_cli(fixture_project, "clean", "--team-wide")
    assert wide.returncode == 0, output(wide)
    at = output(wide)
    lines = wide.stdout.splitlines()
    announced = next((i for i, line in enumerate(lines) if "team-wide clean:" in line), None)
    assert announced is not None, f"no scope announcement before the removals: {at}"
    summary = next((i for i, line in enumerate(lines) if "removed " in line), None)
    assert summary is not None, f"no removal summary: {at}"
    locations = [line.strip() for line in lines[announced + 1 : summary] if line.startswith("  - ")]
    assert announced < summary, f"the scope must be printed before the first removal: {at}"
    assert any(path.endswith("Global") for path in locations), locations
    assert any(path.endswith("Roles") for path in locations), locations
    assert not (team / "Global" / "shared.tmp").exists(), "--team-wide missed Global/"
    assert not (team / "Roles" / "Developer" / "queue.tmp").exists(), "--team-wide missed Roles/"
    assert not (agents / "Developer" / "Scratch" / "lane.tmp").exists()
    assert (agents / "loose.tmp").is_file(), "a file sitting directly in Agents/ has no lane"
    assert (team / "Global" / "GlobalMemory.md").is_file()
    assert (team / "Roles" / "Developer" / "TaskQueue.md").is_file()

    (team / "Global" / "last.tmp").write_text("x", encoding="utf-8")
    (team / "Roles" / "Developer" / "queue.tmp").write_text("x", encoding="utf-8")
    (agents / "Developer" / "Scratch" / "note.md").write_text("x", encoding="utf-8")
    emptied = engine_cli(fixture_project, "clean", "--team-wide", "--all")
    assert emptied.returncode == 0, output(emptied)
    assert not (team / "Global" / "last.tmp").exists(), "--all left a temp file in Global/"
    assert not (team / "Roles" / "Developer" / "queue.tmp").exists(), "--all left a temp in Roles/"
    assert not (agents / "Developer" / "Scratch" / "note.md").exists(), "--all left a lane Scratch"
    assert (team / "Global" / "GlobalMemory.md").is_file(), "--all emptied GlobalMemory.md"
    assert (team / "Roles" / "Developer" / "TaskQueue.md").is_file(), "--all emptied a queue"
    assert (team / "Global" / "keep.md").is_file(), "--all removed non-temp content in Global/"
    assert (team / "Roles" / "Developer" / "keep.md").is_file(), "--all removed non-temp in Roles/"
    assert (agents / "loose.tmp").is_file(), "--all reached a file with no lane"


def test_preflight_fails_closed_and_goes_green_on_a_real_branch(fixture_project: Path) -> None:
    """Green control first, then each red check, then green again on the same revision."""
    team = init_workspace(fixture_project)
    start_task(fixture_project)
    committed = commit_widget(fixture_project, "widget.py")
    assert committed.returncode == 0, output(committed)
    sha = git(lane_tree(fixture_project, "T-0001"), "rev-parse", "HEAD").strip()

    settings = team / "Settings.json"
    data = json.loads(settings.read_text(encoding="utf-8"))
    data["PreflightCommand"] = f'"{sys.executable}" -c "print(1)"'
    settings.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
    evidence = f"pytest @{sha[:12]} -> 1 passed"
    assert (
        engine_cli(
            fixture_project, "task", "set", "Developer", "T-0001", "--evidence", evidence
        ).returncode
        == 0
    )

    green = engine_cli(
        fixture_project,
        "preflight",
        "Developer",
        "T-0001",
        "--run",
        cwd=lane_tree(fixture_project, "T-0001"),
    )
    assert green.returncode == 0, output(green)
    assert "PREFLIGHT pass" in green.stdout and "0 failed" in green.stdout

    unreachable = "pytest @deadbeefdeadbeef -> 1 passed"
    assert (
        engine_cli(
            fixture_project, "task", "set", "Developer", "T-0001", "--evidence", unreachable
        ).returncode
        == 0
    )
    red = engine_cli(
        fixture_project,
        "preflight",
        "Developer",
        "T-0001",
        "--run",
        cwd=lane_tree(fixture_project, "T-0001"),
    )
    assert red.returncode == 1, output(red)
    assert "evidence" in red.stdout and "@deadbeefdeadbeef" in red.stdout
    assert (
        engine_cli(
            fixture_project, "task", "set", "Developer", "T-0001", "--evidence", evidence
        ).returncode
        == 0
    )

    data["PreflightCommand"] = "teamwork-no-such-gate-command --check"
    settings.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
    absent = engine_cli(
        fixture_project,
        "preflight",
        "Developer",
        "T-0001",
        "--run",
        cwd=lane_tree(fixture_project, "T-0001"),
    )
    assert absent.returncode == 1, output(absent)
    assert "could not start" in absent.stdout and "teamwork-no-such-gate-command" in absent.stdout

    data["PreflightCommand"] = "git rev-parse --verify refs/heads/no-such-branch"
    settings.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
    failing = engine_cli(
        fixture_project,
        "preflight",
        "Developer",
        "T-0001",
        "--run",
        cwd=lane_tree(fixture_project, "T-0001"),
    )
    assert failing.returncode == 1, output(failing)
    assert "-> exit" in failing.stdout and "gate" in failing.stdout

    data["PreflightCommand"] = f'"{sys.executable}" -c "print(1)"'
    settings.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
    again = engine_cli(
        fixture_project,
        "preflight",
        "Developer",
        "T-0001",
        "--run",
        cwd=lane_tree(fixture_project, "T-0001"),
    )
    assert again.returncode == 0, output(again)
    assert "PREFLIGHT pass" in again.stdout


def test_preflight_refuses_a_team_domain_author_with_the_wrong_display_name(
    fixture_project: Path,
) -> None:
    """An inside contributor does not get the external-contributor skip."""
    init_workspace(fixture_project)
    start_task(fixture_project)
    tree = lane_tree(fixture_project, "T-0001")
    (tree / "widget.py").write_text("WIDGET = 2\n", encoding="utf-8")
    git(tree, "add", "widget.py")
    git(
        tree,
        "commit",
        "-qm",
        "feat: widget",
        identity=("Wrong Name", "developer@agents.nidvue.com"),
    )
    red = engine_cli(
        fixture_project,
        "preflight",
        "Developer",
        "T-0001",
        cwd=lane_tree(fixture_project, "T-0001"),
    )
    assert red.returncode == 1, output(red)
    assert "identity" in red.stdout
    assert "does not match role 'Developer'" in red.stdout


def test_a_staged_workspace_never_blocks_a_lane_commit(fixture_project: Path) -> None:
    """The CI failure replayed: the bootstrap set left uncommitted, then the lane commits.

    CI run 46691064452 read ``.gitattributes, .gitignore, AGENTS.md, docs/`` as
    uncommitted in the primary checkout while a lane committed. The set reaches
    the gate in two states, both red before this fixture was closed: untracked
    because the workspace staging did not run, and staged into an index that
    still holds it - the state a fix that only re-ran ``add -A`` would leave at
    the very boundary the engine's own ``check_lfs`` and ``diff --cached`` read
    (measured: either state -> the lane commit exits 2). ``init_workspace`` must
    return with neither, so the status is asserted before and after
    ``start_task`` and the lane commit is the same one CI runs.
    """
    init_workspace(fixture_project)
    staged = git(fixture_project, "diff", "--cached", "--name-only")
    assert staged == "", f"the fixture left a staged workspace: {staged}"
    assert git(fixture_project, "ls-files") != "", "the workspace commit tracked nothing"

    start_task(fixture_project)
    assert git(fixture_project, "status", "--porcelain", "--untracked-files=all") == ""
    committed = commit_widget(fixture_project)
    assert committed.returncode == 0, output(committed)
    tree = lane_tree(fixture_project, "T-0001")
    assert git(tree, "log", "-1", "--format=%s").strip() == "feat(widget): widget.py"


def test_a_generated_board_dirty_in_the_primary_checkout_does_not_block_a_lane_commit(
    fixture_project: Path,
) -> None:
    """The realistic dirt is the team's own board render, and the gate lets it through.

    ``board --write`` is what a records pass runs on the primary branch while a lane
    is working; it rewrites ``docs/Team/Board.md`` and nothing else. The regression
    this pins is the inverse of a narrowed gate: after the fixture has committed its
    bootstrap set, a board render is the *only* uncommitted path, and a lane commit
    from the task's worktree still lands.
    """
    team = init_workspace(fixture_project)
    start_task(fixture_project)
    rendered = engine_cli(fixture_project, "board", "--write")
    assert rendered.returncode == 0, output(rendered)
    dirty = git(fixture_project, "status", "--porcelain", "--untracked-files=all").splitlines()
    assert [line[3:] for line in dirty] == ["docs/Team/Board.md"], dirty
    assert (team / "Roles" / "Developer" / "TaskQueue.md").is_file()

    committed = commit_widget(fixture_project)
    assert committed.returncode == 0, output(committed)
    tree = lane_tree(fixture_project, "T-0001")
    assert git(tree, "log", "-1", "--format=%s").strip() == "feat(widget): widget.py"
    assert git(fixture_project, "status", "--porcelain").splitlines() == [" M docs/Team/Board.md"]


def test_a_lane_commit_still_refuses_a_primary_checkout_with_a_lane_edit(
    fixture_project: Path,
) -> None:
    """The gate is not weakened: a non-generated primary path is still refused."""
    init_workspace(fixture_project)
    start_task(fixture_project)
    (fixture_project / "widget.py").write_text("WIDGET = 0\n", encoding="utf-8")

    refused = commit_widget(fixture_project)
    assert refused.returncode == 2, output(refused)
    assert "uncommitted path(s): widget.py" in output(refused)
    assert git(lane_tree(fixture_project, "T-0001"), "log", "-1", "--format=%s").strip() == (
        "workspace"
    )
    assert "widget.py" not in git(fixture_project, "ls-tree", "-r", "--name-only", "HEAD")
