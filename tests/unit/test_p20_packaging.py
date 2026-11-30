"""Unit: P-0020 wheel payload and full-functionality parity.

Owner: developer. The installed wheel must ship the same engine capability as a
checkout: the privacy scanner is a functional requirement, not an optional asset.
"""

from __future__ import annotations

import os
import subprocess
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
BLOB = "A1b2C3d4" + "E5f6G7h8" + "I9j0K1l2" + "M3n4O5p6"
SECRET_LINE = '{"apiKey": "' + BLOB + '"}'


def _build_wheel(tmp_path: Path) -> Path:
    out = tmp_path / "wheels"
    out.mkdir()
    done = subprocess.run(
        [sys.executable, "-m", "build", "--wheel", "--outdir", str(out)],
        cwd=ROOT,
        capture_output=True,
        text=True,
        timeout=180,
    )
    assert done.returncode == 0, done.stderr
    wheels = list(out.glob("*.whl"))
    assert len(wheels) == 1
    return wheels[0]


def test_wheel_ships_the_full_skill_bundle(tmp_path: Path) -> None:
    wheel = _build_wheel(tmp_path)
    with zipfile.ZipFile(wheel) as archive:
        names = set(archive.namelist())
    for marker in (
        "teamwork/data/SKILL.md",
        "teamwork/data/roles/ceo.md",
        "teamwork/data/references/Adapters.md",
        "teamwork/data/templates/AGENTS.md",
        "teamwork/data/scripts/privacy_scan.py",
    ):
        assert marker in names, f"wheel is missing {marker}"


def test_installed_bundle_masks_a_credential(tmp_path: Path) -> None:
    wheel = _build_wheel(tmp_path)
    package = tmp_path / "package"
    with zipfile.ZipFile(wheel) as archive:
        archive.extractall(package)
    data = package / "teamwork" / "data"
    env = dict(os.environ, PYTHONPATH=str(package), TEAMWORK_SKILL_DIR=str(data))
    done = subprocess.run(
        [
            sys.executable,
            "-c",
            "from teamwork import engine; print(engine.mask_secret_shapes("
            + repr(SECRET_LINE)
            + "))",
        ],
        capture_output=True,
        text=True,
        env=env,
        cwd=tmp_path,
        timeout=60,
    )
    assert done.returncode == 0, done.stderr
    assert "<redacted-json-secret>" in done.stdout, done.stdout
    assert BLOB not in done.stdout


def test_no_runtime_dependency_is_added() -> None:
    import tomllib

    config = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    assert config["project"]["dependencies"] == []
