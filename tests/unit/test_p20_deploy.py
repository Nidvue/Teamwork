"""Unit: P-0020 zero-install deployment manifests for three host OSes."""

from __future__ import annotations

import json
import os
import stat
import subprocess
import sys
from pathlib import Path

import pytest

from teamwork import deploy

ROOT = Path(__file__).resolve().parents[2]
CLI = ROOT / "scripts" / "teamwork.py"


@pytest.mark.parametrize(
    ("system", "kind", "fragment"),
    [
        ("Linux", "systemd-user", "EnvironmentFile="),
        ("Darwin", "launchd", "<key>RunAtLoad</key><true/>"),
        ("Windows", "schtasks", "schtasks /Create"),
    ],
)
def test_plan_generates_a_native_service_definition(
    tmp_path: Path, system: str, kind: str, fragment: str
) -> None:
    plan = deploy.plan(ROOT, "Teamwork", home=tmp_path, system=system)
    assert plan["service_kind"] == kind
    assert fragment in plan["service_text"]
    assert "--signing-key-env" in " ".join(plan["command"])
    assert str(ROOT) in plan["command"]
    assert not Path(plan["key_path"]).exists(), "plan must not write anything"


def test_the_windows_data_root_honors_the_home_seam(tmp_path: Path, monkeypatch) -> None:
    """An injected home wins over LOCALAPPDATA, so a test never reads the real host key."""
    decoy = tmp_path / "decoy-localappdata"
    (decoy / "Teamwork").mkdir(parents=True)
    (decoy / "Teamwork" / "webhook.key").write_text("real-host key", encoding="utf-8")
    monkeypatch.setenv("LOCALAPPDATA", str(decoy))
    home = tmp_path / "home"
    home.mkdir()

    plan = deploy.plan(ROOT, "Teamwork", home=home, system="Windows")
    key = Path(plan["key_path"])

    assert key == home / "AppData" / "Local" / "Teamwork" / "Teamwork" / "webhook.key"
    assert not key.exists(), "plan must not write anything under the injected home"


def test_the_windows_data_root_reads_localappdata_only_when_home_is_absent(
    tmp_path: Path, monkeypatch
) -> None:
    local = tmp_path / "local"
    monkeypatch.setenv("LOCALAPPDATA", str(local))
    assert deploy.data_root(home=None, system="Windows") == local / "Teamwork"


def test_the_linux_unit_is_under_the_users_config_tree(tmp_path: Path) -> None:
    plan = deploy.plan(ROOT, "Teamwork", home=tmp_path, system="Linux")
    expected = tmp_path / ".config" / "systemd" / "user" / "teamwork-Teamwork.service"
    assert Path(plan["service_path"]) == expected
    assert ".local/share/.config" not in plan["service_path"]


def test_the_cli_default_team_is_the_projects_team(tmp_path: Path) -> None:
    project = tmp_path / "Proj3"
    project.mkdir()
    done = subprocess.run(
        [
            sys.executable,
            str(CLI),
            "--project",
            str(project),
            "deploy",
            "--deploy-system",
            "Linux",
            "--home",
            str(tmp_path / "home"),
            "plan",
        ],
        capture_output=True,
        text=True,
        env={**os.environ, "PYTHONPATH": str(ROOT / "src")},
        timeout=60,
        check=False,
    )
    assert done.returncode == 0, done.stdout + done.stderr
    plan = json.loads(done.stdout)
    assert plan["team"] == "Proj3"
    assert Path(plan["service_path"]).name == "teamwork-Proj3.service"


def test_apply_creates_a_key_and_is_idempotent(tmp_path: Path) -> None:
    plan = deploy.plan(ROOT, "Teamwork", home=tmp_path, system="Linux", port=8765)
    verdict = deploy.apply(plan)
    assert verdict["ok"] is True
    key = Path(plan["key_path"])
    assert key.is_file()
    first = key.read_text(encoding="utf-8")
    assert len(first.strip()) == 64
    env = Path(plan["env_path"])
    assert first.strip() in env.read_text(encoding="utf-8")
    deploy.apply(plan)
    assert key.read_text(encoding="utf-8") == first
    assert deploy.status(plan)["ok"] is True


@pytest.mark.skipif(os.name == "nt", reason="Windows chmod only toggles the read-only bit")
def test_apply_writes_the_key_and_env_file_mode_0600(tmp_path: Path) -> None:
    plan = deploy.plan(ROOT, "Teamwork", home=tmp_path, system="Linux", port=8765)
    deploy.apply(plan)
    key = Path(plan["key_path"])
    env = Path(plan["env_path"])
    assert stat.S_IMODE(key.stat().st_mode) == 0o600
    assert stat.S_IMODE(env.stat().st_mode) == 0o600


def test_windows_launcher_sets_the_key_from_the_file(tmp_path: Path) -> None:
    plan = deploy.plan(ROOT, "Teamwork", home=tmp_path, system="Windows")
    deploy.apply(plan)
    launcher = Path(plan["launcher_path"])
    assert launcher.is_file()
    text = launcher.read_text(encoding="utf-8")
    assert "$env:TEAMWORK_WEBHOOK_KEY" in text
    assert "Get-Content" in text


def test_cli_plan_prints_json_without_writing(tmp_path: Path) -> None:
    done = subprocess.run(
        [
            sys.executable,
            str(CLI),
            "--project",
            str(ROOT),
            "deploy",
            "--deploy-system",
            "Darwin",
            "--home",
            str(tmp_path),
            "plan",
        ],
        capture_output=True,
        text=True,
        env=dict(os.environ, PYTHONPATH=str(ROOT / "src")),
        cwd=ROOT,
        timeout=60,
    )
    assert done.returncode == 0, done.stderr
    payload = json.loads(done.stdout)
    assert payload["service_kind"] == "launchd"
    assert not list(tmp_path.rglob("webhook.key"))
