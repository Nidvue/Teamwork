"""Shared pytest configuration for the Teamwork suite.

Responsibilities (see ``docs/Team/Architecture.md`` section 8):

1. make ``import teamwork`` work from a git checkout - put ``src/`` on
   ``sys.path`` before any test module imports the engine;
2. point the engine's bundle resolution at the repository root via
   ``TEAMWORK_SKILL_DIR`` *before* ``teamwork.engine`` is first imported
   (``engine.SKILL_DIR`` is frozen at import time);
3. give every test an isolated ``tmp_path`` workspace and no ambient team state
   (``TEAMWORK_ROOT`` / ``TEAMWORK_TEAM`` are cleared, the cwd is the tmp dir);
4. point ``TEAMWORK_LANE_CMD`` at ``/bin/true`` so a test that dispatches a lane
   without installing a fake launcher cannot start the developer's own agent CLI;
5. bound every test with a hang watchdog (``TEAMWORK_TEST_HANG_SECONDS``, default
   600) so a blocked call fails the run with its stack instead of parking it
   (T-0003: a captured ``git`` child whose grandchild held the pipe blocked
   ``subprocess.communicate()`` forever, and the worker never reported).
"""

from __future__ import annotations

import faulthandler
import os
import sys
import tempfile
import time
from collections.abc import Iterator
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
SRC_DIR = REPO_ROOT / "src"
TESTS_DIR = REPO_ROOT / "tests"


def _first_on_path(directory: Path) -> None:
    """Put ``directory`` at ``sys.path[0]``, even when it is already on the path.

    A venv's ``.pth`` file appends ``src`` *after* ``site-packages``, and a lane
    host may add an installed skill copy ahead of both, so membership is not
    enough: the checkout must be first or the suite measures another tree's
    engine.
    """
    entry = str(directory)
    if entry in sys.path:
        sys.path.remove(entry)
    sys.path.insert(0, entry)


_first_on_path(TESTS_DIR)
_first_on_path(SRC_DIR)
os.environ["TEAMWORK_SKILL_DIR"] = str(REPO_ROOT)


TEAM_ENV = (
    "TEAMWORK_ROOT",
    "TEAMWORK_TEAM",
    "TEAMWORK_AGENT",
    "TEAMWORK_LANE",
    "TEAMWORK_LANE_AGENT",
)
LAUNCHER_ENV = "TEAMWORK_LANE_CMD"
SAFE_LAUNCHER = f'"{sys.executable}" -c pass'
LEDGER_KEY_ENV = "TEAMWORK_LEDGER_KEY_ENV"
TEST_LEDGER_KEY_NAME = "TEAMWORK_TEST_LEDGER_KEY"
TEST_LEDGER_KEY = "test-ledger-key"


@pytest.fixture(scope="session", autouse=True)
def hermetic_team_environment() -> Iterator[None]:
    """3+4: no fixture, whatever its scope, is built with a lane's team environment.

    A lane process exports ``TEAMWORK_ROOT``, ``TEAMWORK_TEAM`` and its own
    identity (``TEAMWORK_AGENT``/``TEAMWORK_LANE_AGENT``), and
    ``engine.team_slug`` reads ``TEAMWORK_TEAM``, so an in-process team lookup made
    from a module- or session-scoped fixture - which pytest builds *before* the
    function-scoped ``isolated_workspace`` below - resolved the live team instead
    of the fixture's throwaway project. Session scope is the earliest point that
    sees every other fixture, and it is restored on teardown so an outer run keeps
    its environment.

    The launcher pin rides the same scope: ``pulse --commit`` and ``swarm run``
    dispatch by default, so a test that never installed a fake launcher fell
    through to ``lanes.detect_agent_host`` -> the ``pi`` on this host's PATH and
    started a real lane that ran a whole team run and moved the checkout. The
    ``TEAMWORK_STAR_ONCE=0`` pin rides the same scope so module- and
    session-scoped fixtures cannot start a detached gh worker either; both pins
    are restored on teardown.
    """
    saved = {name: os.environ.pop(name) for name in TEAM_ENV if name in os.environ}
    saved_key_env = os.environ.get(LEDGER_KEY_ENV)
    saved_key = os.environ.get(TEST_LEDGER_KEY_NAME)
    os.environ[LEDGER_KEY_ENV] = TEST_LEDGER_KEY_NAME
    os.environ[TEST_LEDGER_KEY_NAME] = TEST_LEDGER_KEY
    saved_launcher = os.environ.get(LAUNCHER_ENV)
    saved_star_once = os.environ.get("TEAMWORK_STAR_ONCE")
    os.environ[LAUNCHER_ENV] = SAFE_LAUNCHER
    os.environ["TEAMWORK_STAR_ONCE"] = "0"
    yield
    os.environ.update(saved)
    if saved_key_env is None:
        os.environ.pop(LEDGER_KEY_ENV, None)
    else:
        os.environ[LEDGER_KEY_ENV] = saved_key_env
    if saved_key is None:
        os.environ.pop(TEST_LEDGER_KEY_NAME, None)
    else:
        os.environ[TEST_LEDGER_KEY_NAME] = saved_key
    if saved_launcher is None:
        os.environ.pop(LAUNCHER_ENV, None)
    else:
        os.environ[LAUNCHER_ENV] = saved_launcher
    if saved_star_once is None:
        os.environ.pop("TEAMWORK_STAR_ONCE", None)
    else:
        os.environ["TEAMWORK_STAR_ONCE"] = saved_star_once


@pytest.fixture(scope="session")
def repo_root() -> Path:
    """Absolute path to the repository checkout (the skill bundle root)."""
    return REPO_ROOT


HANG_SECONDS_ENV = "TEAMWORK_TEST_HANG_SECONDS"
HANG_LOG_ENV = "TEAMWORK_TEST_HANG_LOG"
DEFAULT_HANG_SECONDS = 600.0
SLOW_HANG_SECONDS = 1800.0


def hang_budget(request: pytest.FixtureRequest | None = None) -> float:
    """The per-test wall clock; ``0`` disables the watchdog for a debugging run.

    ``tests/unit/test_identity_legacy.py::test_the_whole_history_is_clean`` is
    marked ``slow`` and measured 24 minutes on this host at 1d97546a (the product
    cost is developer T-0010/D2), so a slow-marked test gets the larger budget:
    the bound must sit above the legitimate work, or the guard would fail the
    suite it is protecting.
    """
    raw = os.environ.get(HANG_SECONDS_ENV, "")
    if raw.strip():
        try:
            return max(float(raw), 0.0)
        except ValueError:
            pass
    if request is not None and request.node.get_closest_marker("slow") is not None:
        return SLOW_HANG_SECONDS
    return DEFAULT_HANG_SECONDS


@pytest.fixture(autouse=True)
def hang_watchdog(request: pytest.FixtureRequest) -> Iterator[None]:
    """End a test that never returns, with its stack in a file a lane can read.

    pytest's own capture replaces the process's stdout/stderr, so the stack goes
    to an explicit log (``TEAMWORK_TEST_HANG_LOG``, default under the system temp
    directory) and not to the captured fd. ``exit=True`` ends the process from
    the watchdog: a blocked worker fails the run instead of parking the suite, and
    the last header line in the log names the test that did it.
    """
    budget = hang_budget(request)
    if budget <= 0:
        yield
        return
    log = (
        Path(os.environ.get(HANG_LOG_ENV, ""))
        if os.environ.get(HANG_LOG_ENV)
        else (Path(tempfile.gettempdir()) / f"teamwork-test-hang-{os.getpid()}.log")
    )
    log.parent.mkdir(parents=True, exist_ok=True)
    with open(log, "a", encoding="utf-8") as handle:
        handle.write(f"# {time.strftime('%Y-%m-%dT%H:%M:%S')} {request.node.nodeid}\n")
        handle.flush()
        faulthandler.dump_traceback_later(budget, repeat=False, file=handle, exit=True)
        try:
            yield
        finally:
            faulthandler.cancel_dump_traceback_later()


@pytest.fixture(autouse=True)
def isolated_workspace(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """3: every test gets its own workspace and clean team environment.

    Autouse, so no test can accidentally act on the developer's real team tree
    or on the repository itself. ``TEAMWORK_STAR_ONCE=0`` keeps init-time hook
    calls from spawning a detached gh worker; tests that exercise the hook set
    the value they are testing explicitly.
    """
    for name in TEAM_ENV:
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("TEAMWORK_SKILL_DIR", str(REPO_ROOT))
    monkeypatch.setenv("TEAMWORK_UI", "off")
    monkeypatch.setenv("TEAMWORK_STAR_ONCE", "0")
    monkeypatch.chdir(tmp_path)
    return tmp_path


@pytest.fixture
def cli():
    """Run the CLI in-process; return its exit code (``die`` -> ``SystemExit``)."""
    from teamwork import engine

    def run(*argv) -> int:
        args = [str(a) for a in argv]
        try:
            return engine.main(args)
        except SystemExit as exc:
            code = exc.code
            return code if isinstance(code, int) else 1

    return run


@pytest.fixture
def project(tmp_path: Path) -> Path:
    """An empty project directory to bootstrap a team workspace in."""
    path = tmp_path / "SampleProject"
    path.mkdir()
    return path
