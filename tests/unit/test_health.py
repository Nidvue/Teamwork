"""Unit: enterprise health and readiness probe statuses and JSON output."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

from teamwork.health import STATUS_DEGRADED, STATUS_FAIL, STATUS_OK, run_health_check


def test_health_check_ok_on_clean_repo_and_wal_store(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    repo.mkdir()
    subprocess.run(["git", "-C", str(repo), "init", "-b", "main"], check=True, capture_output=True)
    team_root = tmp_path / "team"
    team_root.mkdir(parents=True)
    (team_root / "Ledger.jsonl").write_text('{"action":"init"}\n', encoding="utf-8")

    report = run_health_check(
        repo=repo,
        team_root=team_root,
        db_path=tmp_path / "state.sqlite",
    )
    assert report.status == STATUS_OK
    parsed = json.loads(report.to_json())
    assert parsed["status"] == STATUS_OK
    assert len(parsed["checks"]) == 4


def test_health_check_detects_corrupt_ledger_and_invalid_policy(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    repo.mkdir()
    team_root = tmp_path / "team"
    team_root.mkdir()
    (team_root / "Ledger.jsonl").write_text("{not-json\n", encoding="utf-8")
    bad_pol = tmp_path / "bad.toml"
    bad_pol.write_text('[security]\nsandbox_mode = "invalid"\n', encoding="utf-8")

    report = run_health_check(repo=repo, team_root=team_root, repo_policy=bad_pol)
    assert report.status == STATUS_FAIL
    by_name = {c.name: c.status for c in report.checks}
    assert by_name["ledger"] == STATUS_FAIL
    assert by_name["policy"] == STATUS_FAIL
    assert by_name["git"] == STATUS_DEGRADED
