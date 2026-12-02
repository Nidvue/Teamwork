"""Acceptance: P-0019 criteria proven through the shipped CLI and deployment files."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
CLI = ROOT / "scripts" / "teamwork.py"
TEAM_TREE = Path(".pi/Teamwork/Teams/Teamwork")


@pytest.fixture
def project(tmp_path: Path) -> Path:
    for candidate in (ROOT, *ROOT.parents):
        if (candidate / TEAM_TREE).is_dir():
            return candidate
    team_root = tmp_path / TEAM_TREE
    team_root.mkdir(parents=True)
    (team_root / "Ledger.jsonl").write_text("", encoding="utf-8")
    return tmp_path


def _cli(args: list[str], overrides: dict[str, str] | None = None):
    env = {key: value for key, value in os.environ.items() if not key.startswith("TEAMWORK_")}
    env["PYTHONPATH"] = str(ROOT / "src")
    env.update(overrides or {})
    return subprocess.run(
        [sys.executable, str(CLI), *args],
        capture_output=True,
        text=True,
        cwd=ROOT,
        env=env,
        timeout=60,
    )


def test_config_gate_is_fail_closed_and_names_the_key() -> None:
    bad = _cli(["config", "check", "--json"], {"TEAMWORK_SLO_REVIEW_P90_MINUTES": "0"})
    assert bad.returncode == 2
    assert "TEAMWORK_SLO_REVIEW_P90_MINUTES" in bad.stderr
    good = _cli(["config", "check", "--json"], {"TEAMWORK_SLO_REVIEW_P90_MINUTES": "30"})
    assert good.returncode == 0
    report = json.loads(good.stdout)
    assert report["status"] == "valid"
    assert good.stdout.find("TEAMWORK_SLO_REVIEW_P90_MINUTES") >= 0


def test_slo_uses_recorded_inputs_and_valid_json(project: Path) -> None:
    done = _cli(["--project", str(project), "slo", "evaluate", "--json"])
    assert done.returncode in (0, 2), done.stderr
    payload = json.loads(done.stdout)
    assert "open_tasks" in payload and "violations" in payload
    assert isinstance(payload["violations"], list)


def test_health_and_doctor_keep_machine_readable_shapes() -> None:
    health = _cli(["health", "--json"])
    assert health.returncode == 0, health.stderr
    report = json.loads(health.stdout)
    assert report["status"] in ("ok", "degraded", "fail")
    doctor = _cli(["doctor", "--json"], {"TEAMWORK_CAPABILITY_SECRET": "planted-secret"})
    payload = json.loads(doctor.stdout)
    assert payload["capability_secret"] == "<set>"
    assert "planted-secret" not in doctor.stdout


def test_deployment_gate_files_are_present_and_hardened() -> None:
    dockerfile = (ROOT / "Dockerfile").read_text(encoding="utf-8")
    assert "HEALTHCHECK" in dockerfile and "USER tw" in dockerfile
    ignore = (ROOT / ".dockerignore").read_text(encoding="utf-8").splitlines()
    assert {".env", ".env.*", "*.pem", "*.key", "Runtime/", "*.db"} <= set(ignore)
    compose = (ROOT / "docker-compose.yml").read_text(encoding="utf-8")
    assert "teamwork-pi:/srv/teamwork/.pi" in compose
    assert "no-new-privileges:true" in compose
    ci = (ROOT / ".github/workflows/ci.yml").read_text(encoding="utf-8")
    assert "container:" in ci and "trivy" in ci
    ghcr = (ROOT / ".github/workflows/ghcr.yml").read_text(encoding="utf-8")
    assert '- "v*"' in ghcr
    assert "workflow_dispatch" not in ghcr
