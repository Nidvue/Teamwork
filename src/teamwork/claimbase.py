"""The cheap base check a lane runs before it claims work (T-0047).

A red base is invisible until preflight, so a lane can build a whole change on a
revision whose identity test or ledger was already broken and only discover it at
the end. Three checks are cheap enough to run at claim time and cover the measured
failure - main failed `tests/unit/test_personal_identity.py` from an archive leak:

* `ledger verify` - the record chain must be intact before new records extend it;
* `tests/unit/test_personal_identity.py` - the shipped identity contract, when the
  checkout carries it (a project without that file has no such contract to verify);
* the doctor checks - git health, policy, store and ledger.

Nothing here looks at branches or reviews: a peer's live lane is not a red base.
"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path
from typing import NamedTuple

from .health import STATUS_FAIL, run_health_check


class BaseFailure(NamedTuple):
    command: str
    observed: str
    fix: str


IDENTITY_TEST = "tests/unit/test_personal_identity.py"


def _observed(output: str, code: int) -> str:
    lines = [line.strip() for line in (output or "").splitlines() if line.strip()]
    return lines[-1] if lines else f"exit {code}"


def _src_dir() -> str:
    from . import engine

    return str(Path(engine.__file__).resolve().parent.parent)


def _identity_cache_key(project: Path, test: Path) -> str:
    import hashlib

    from . import gitutil

    try:
        test_mtime = test.stat().st_mtime_ns
    except OSError:
        return ""
    if not gitutil.is_git_repo(project):
        return ""
    head = gitutil.run_git(project, "rev-parse", "HEAD")
    refs = gitutil.run_git(project, "for-each-ref")
    status = gitutil.run_git(project, "status", "--porcelain", "-uno")
    if head.returncode != 0 or refs.returncode != 0 or status.returncode != 0:
        return ""
    refs_sha = hashlib.sha256(refs.stdout.encode("utf-8", errors="replace")).hexdigest()
    status_sha = hashlib.sha256(status.stdout.encode("utf-8", errors="replace")).hexdigest()
    return f"{head.stdout.strip()}|{refs_sha}|{status_sha}|{test_mtime}"


def _run_identity_test(root: Path, project: Path, test: Path) -> BaseFailure | None:
    import json

    from .io import atomic_write

    cache_path = root / "Runtime" / "HealthCache.json"
    cache_key = _identity_cache_key(project, test)
    if cache_key and cache_path.is_file():
        try:
            cached = json.loads(cache_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            cached = {}
        if (
            isinstance(cached, dict)
            and cached.get("identity_key") == cache_key
            and cached.get("ok")
        ):
            return None

    env = dict(os.environ)
    env["PYTHONPATH"] = os.pathsep.join(
        part for part in (_src_dir(), env.get("PYTHONPATH", "")) if part
    )
    try:
        done = subprocess.run(
            [sys.executable, "-m", "pytest", "-q", IDENTITY_TEST, "-p", "no:cacheprovider"],
            cwd=str(project),
            env=env,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=120,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        return BaseFailure(
            f"pytest -q {IDENTITY_TEST}",
            f"{type(exc).__name__}: {exc}",
            "make the identity test runnable offline before claiming",
        )
    if done.returncode != 0:
        return BaseFailure(
            f"pytest -q {IDENTITY_TEST}",
            _observed(done.stdout + done.stderr, done.returncode),
            "remove the personal identity from the tracked tree (or fix the test) before claiming",
        )
    if cache_key:
        try:
            cache_path.parent.mkdir(parents=True, exist_ok=True)
            atomic_write(
                cache_path,
                json.dumps({"identity_key": cache_key, "ok": True}, indent=2, sort_keys=True)
                + "\n",
            )
        except OSError:
            pass
    return None


def check_base(root: Path, project: Path) -> BaseFailure | None:
    from . import engine

    problems = engine.ledger_verify(root)
    if problems:
        return BaseFailure(
            "teamwork.py ledger verify",
            problems[0],
            "repair the record chain before claiming: `teamwork.py ledger verify`",
        )

    report = run_health_check(repo=project, team_root=root, skip_ledger=True)
    if report.status == STATUS_FAIL:
        bad = next(
            (check for check in report.checks if check.status == STATUS_FAIL),
            report.checks[0] if report.checks else None,
        )
        observed = (
            f"health={report.status} {bad.name}: {bad.detail}"
            if bad is not None
            else f"health={report.status}"
        )
        return BaseFailure(
            "teamwork.py doctor",
            observed,
            "run `teamwork.py doctor` and fix the failing check before claiming",
        )

    test = project / IDENTITY_TEST
    if not test.is_file():
        return None
    return _run_identity_test(root, project, test)


def require_green_base(root: Path, project: Path | None = None) -> None:
    from . import engine

    failure = check_base(root, project or engine.project_of(root))
    if failure is None:
        return
    engine.die(
        f"refusing to claim on a red base: {failure.command}\n"
        f"  observed: {failure.observed}\n"
        f"  fix: {failure.fix}",
        2,
    )
