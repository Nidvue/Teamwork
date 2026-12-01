"""Integration: P-0020 self-bootstrap through the shipped CLI on three targets."""

from __future__ import annotations

import json
import os
import stat
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
CLI = ROOT / "scripts" / "teamwork.py"


def _deploy(tmp_path: Path, system: str, verb: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [
            sys.executable,
            str(CLI),
            "--project",
            str(ROOT),
            "deploy",
            "--deploy-system",
            system,
            "--home",
            str(tmp_path),
            verb,
        ],
        capture_output=True,
        text=True,
        env=dict(os.environ, PYTHONPATH=str(ROOT / "src")),
        cwd=ROOT,
        timeout=60,
    )


def test_plan_apply_status_for_linux(tmp_path: Path) -> None:
    home = tmp_path / "linux-home"
    home.mkdir()
    planned = _deploy(home, "Linux", "plan")
    assert planned.returncode == 0, planned.stderr
    plan = json.loads(planned.stdout)
    assert plan["service_kind"] == "systemd-user"
    assert not Path(plan["key_path"]).exists()

    applied = _deploy(home, "Linux", "apply")
    assert applied.returncode == 0, applied.stderr

    status = _deploy(home, "Linux", "status")
    assert status.returncode == 0, status.stderr
    assert json.loads(status.stdout)["ok"] is True


@pytest.mark.skipif(os.name == "nt", reason="Windows chmod only toggles the read-only bit")
def test_apply_writes_the_key_mode_0600(tmp_path: Path) -> None:
    home = tmp_path / "linux-home"
    home.mkdir()
    plan = json.loads(_deploy(home, "Linux", "plan").stdout)
    assert _deploy(home, "Linux", "apply").returncode == 0
    key = Path(plan["key_path"])
    assert key.is_file()
    assert stat.S_IMODE(key.stat().st_mode) == 0o600


def test_plan_for_macos_and_windows_is_machine_local(tmp_path: Path) -> None:
    for system, kind in (("Darwin", "launchd"), ("Windows", "schtasks")):
        home = tmp_path / f"{system.lower()}-home"
        home.mkdir()
        done = _deploy(home, system, "plan")
        assert done.returncode == 0, done.stderr
        payload = json.loads(done.stdout)
        assert payload["service_kind"] == kind
        rendered = payload["service_text"] + (payload["launcher_text"] or "")
        assert "TEAMWORK_WEBHOOK_KEY" in rendered
        assert not list(home.rglob("webhook.key"))
