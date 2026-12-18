"""Enterprise health and readiness probe for CI runners, operators, and service orchestration."""

from __future__ import annotations

import json
import sqlite3
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from . import policy

STATUS_OK = "ok"
STATUS_DEGRADED = "degraded"
STATUS_FAIL = "fail"


@dataclass(frozen=True)
class CheckResult:
    """Single subsystem health check result."""

    name: str
    status: str
    detail: str


@dataclass(frozen=True)
class HealthReport:
    """Aggregated enterprise health/readiness report."""

    status: str
    checks: tuple[CheckResult, ...]

    def to_dict(self) -> dict[str, Any]:
        return {
            "status": self.status,
            "checks": [
                {"name": c.name, "status": c.status, "detail": c.detail} for c in self.checks
            ],
        }

    def to_json(self) -> str:
        return json.dumps(self.to_dict(), sort_keys=True, ensure_ascii=False)


def _check_git(repo: Path) -> CheckResult:
    res = subprocess.run(
        ["git", "-C", str(repo), "status", "--porcelain"],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
        timeout=15,
    )
    if res.returncode != 0:
        return CheckResult("git", STATUS_DEGRADED, "not a git repository")
    dirty = [line for line in res.stdout.splitlines() if line.strip()]
    if dirty:
        return CheckResult("git", STATUS_DEGRADED, f"{len(dirty)} uncommitted path(s)")
    return CheckResult("git", STATUS_OK, "clean working tree")


def _check_policy(
    org_policy: Path | None,
    repo_policy: Path | None,
    repo: Path | None = None,
) -> CheckResult:
    resolved_org = org_policy if org_policy is not None else policy.org_policy_path()
    resolved_repo = (
        repo_policy
        if repo_policy is not None
        else (policy.repo_policy_path(repo) if repo is not None else None)
    )
    try:
        pol = policy.load_policy(resolved_org, resolved_repo)
    except (OSError, ValueError) as exc:
        return CheckResult("policy", STATUS_FAIL, str(exc))
    return CheckResult(
        "policy",
        STATUS_OK,
        f"v{pol.policy_version} sandbox={pol.sandbox_mode}",
    )


def _check_store(db_path: Path | None) -> CheckResult:
    if db_path is None:
        return CheckResult("store", STATUS_OK, "markdown backend")
    if not db_path.is_file():
        return CheckResult("store", STATUS_OK, "database not created yet")
    try:
        escaped = db_path.as_posix().replace("%", "%25").replace("?", "%3F").replace("#", "%23")
        uri = f"file:{escaped}?mode=ro"
        connection = sqlite3.connect(uri, uri=True, timeout=5.0)
        try:
            row = connection.execute("SELECT MAX(version) FROM schema_migrations").fetchone()
            ver = int(row[0]) if row and row[0] is not None else 0
            mode = str(connection.execute("PRAGMA journal_mode").fetchone()[0])
        finally:
            connection.close()
    except Exception as exc:
        return CheckResult("store", STATUS_FAIL, str(exc))
    if mode != "wal":
        return CheckResult("store", STATUS_DEGRADED, f"schema v{ver} journal={mode}")
    return CheckResult("store", STATUS_OK, f"sqlite wal schema v{ver}")


def _check_ledger(team_root: Path | None) -> CheckResult:
    if team_root is None:
        return CheckResult("ledger", STATUS_OK, "no team root specified")
    ledger = team_root / "Ledger.jsonl"
    if not ledger.is_file():
        return CheckResult("ledger", STATUS_DEGRADED, "Ledger.jsonl missing")
    from . import engine

    with engine._try_ledger_lock(team_root) as acquired:
        if not acquired:
            return CheckResult(
                "ledger",
                STATUS_DEGRADED,
                "not judged while a writer is appending",
            )
        if not ledger.is_file():
            return CheckResult("ledger", STATUS_DEGRADED, "Ledger.jsonl missing")
        count = 0
        records: list[dict] = []
        for line in ledger.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            try:
                records.append(json.loads(line))
            except ValueError as exc:
                return CheckResult(
                    "ledger", STATUS_FAIL, f"corrupt json at line {count + 1}: {exc}"
                )
            count += 1
        chained = any("hash" in rec or "sig" in rec or "prev" in rec for rec in records)
        if chained:
            problems = engine.ledger_verify(
                team_root,
                reconcile=False,
                _locked=True,
                records=records,
                report_cache_lag=False,
            )
            if problems:
                return CheckResult("ledger", STATUS_FAIL, f"{len(problems)} chain problem(s)")
            return CheckResult("ledger", STATUS_OK, f"{count} valid record(s), chain intact")
    return CheckResult("ledger", STATUS_OK, f"{count} valid record(s), unsigned")


def run_health_check(
    repo: Path,
    team_root: Path | None = None,
    db_path: Path | None = None,
    org_policy: Path | None = None,
    repo_policy: Path | None = None,
    skip_git_check: bool = False,
) -> HealthReport:
    """Run all subsystem checks and roll up status (`fail` > `degraded` > `ok`)."""
    effective_org = org_policy if org_policy is not None else policy.org_policy_path()
    effective_repo = repo_policy if repo_policy is not None else policy.repo_policy_path(repo)
    checks: tuple[CheckResult, ...]
    if skip_git_check:
        checks = (
            _check_policy(effective_org, effective_repo),
            _check_store(db_path),
            _check_ledger(team_root),
        )
    else:
        checks = (
            _check_git(repo),
            _check_policy(effective_org, effective_repo),
            _check_store(db_path),
            _check_ledger(team_root),
        )
    statuses = {c.status for c in checks}
    if STATUS_FAIL in statuses:
        overall = STATUS_FAIL
    elif STATUS_DEGRADED in statuses:
        overall = STATUS_DEGRADED
    else:
        overall = STATUS_OK
    return HealthReport(status=overall, checks=checks)
