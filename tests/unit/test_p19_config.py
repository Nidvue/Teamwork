"""Unit: P-0019 fail-closed config ranges, arbiter enum and SLO env keys.

Owner: architect. Task: T-0013. Layer: system-contract probe, executed as a unit
test so every lane can run it without a team tree.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
CLI = REPO_ROOT / "scripts" / "teamwork.py"
SRC = REPO_ROOT / "src"

NUMERIC_KEYS = (
    "TEAMWORK_SLOT_TTL_MINUTES",
    "TEAMWORK_REVIEW_FAIL_LIMIT",
    "TEAMWORK_REVIEW_LEASE_MINUTES",
    "TEAMWORK_MEMORY_LEASE_MINUTES",
    "TEAMWORK_MEMORY_STALL_MINUTES",
    "TEAMWORK_SHORT_CAP",
    "TEAMWORK_LONG_CAP",
    "TEAMWORK_ARCHIVE_CAP",
    "TEAMWORK_STALE_DAYS",
    "TEAMWORK_PROMOTE_USES",
    "TEAMWORK_PROMOTE_MIN_IMPORTANCE",
    "TEAMWORK_STALE_AFTER_DAYS",
    "TEAMWORK_DREAM_BUDGET_SECONDS",
    "TEAMWORK_WIKI_BUDGET_BYTES",
    "TEAMWORK_WIKI_MAX_PAGES",
    "TEAMWORK_MAX_DISPUTE_ROUNDS",
    "TEAMWORK_SLO_REVIEW_P90_MINUTES",
    "TEAMWORK_SLO_MERGE_STALL_HOURS",
)


def _env(overrides: dict[str, str], cwd: Path) -> dict[str, str]:
    env = {key: value for key, value in os.environ.items() if not key.startswith("TEAMWORK_")}
    env["PYTHONPATH"] = str(SRC)
    env["PYTHONPYCACHEPREFIX"] = str(cwd / "__pycache__")
    env.update(overrides)
    return env


def _probe(code: str, overrides: dict[str, str], cwd: Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, "-c", code],
        capture_output=True,
        text=True,
        env=_env(overrides, cwd),
        cwd=cwd,
        timeout=120,
    )


def _cli(args: list[str], overrides: dict[str, str], cwd: Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, str(CLI), *args],
        capture_output=True,
        text=True,
        env=_env(overrides, cwd),
        cwd=cwd,
        timeout=120,
    )


@pytest.mark.parametrize(
    ("key", "attribute", "expected"),
    [
        ("TEAMWORK_SHORT_CAP", "SHORT_CAP", "7"),
        ("TEAMWORK_SLOT_TTL_MINUTES", "SLOT_TTL_MINUTES", "1"),
        ("TEAMWORK_MEMORY_ARBITER", "MEMORY_ARBITER_ROLE", "ceo"),
    ],
)
def test_a_valid_value_is_parsed(key: str, attribute: str, expected: str, tmp_path: Path) -> None:
    done = _probe(
        f"from teamwork import config; print(config.{attribute})", {key: expected}, tmp_path
    )
    assert done.returncode == 0, done.stderr
    assert done.stdout.strip() == expected


@pytest.mark.parametrize("value", ["0", "-1"])
@pytest.mark.parametrize("name", NUMERIC_KEYS)
def test_zero_and_negative_are_rejected_by_name(name: str, value: str, tmp_path: Path) -> None:
    done = _cli(["version"], {name: value}, tmp_path)
    assert done.returncode == 2, (name, done.stderr)
    assert name in done.stderr
    assert "must be at least 1" in done.stderr
    assert "Traceback" not in done.stderr


def test_unknown_arbiter_is_rejected_by_name(tmp_path: Path) -> None:
    done = _cli(["version"], {"TEAMWORK_MEMORY_ARBITER": "reviewer"}, tmp_path)
    assert done.returncode == 2, done.stderr
    assert "TEAMWORK_MEMORY_ARBITER" in done.stderr
    assert "must be one of ceo, cto, cfo" in done.stderr
    assert "reviewer" in done.stderr
    assert "Traceback" not in done.stderr


def test_slo_defaults_match_the_shipped_thresholds(tmp_path: Path) -> None:
    done = _probe(
        "from teamwork import config, slo; "
        "print(config.TEAMWORK_SLO_REVIEW_P90_MINUTES, "
        "config.TEAMWORK_SLO_MERGE_STALL_HOURS, "
        "config.TEAMWORK_SLO_REWORK_RATE, "
        "slo.SLOConfig().max_review_p90_minutes, "
        "slo.SLOConfig().max_merge_stall_hours, "
        "slo.SLOConfig().max_rework_rate)",
        {},
        tmp_path,
    )
    assert done.returncode == 0, done.stderr
    assert done.stdout.split() == ["15", "2", "0.3", "15.0", "2.0", "0.3"]


def test_slo_env_overrides_drive_the_thresholds(tmp_path: Path) -> None:
    overrides = {
        "TEAMWORK_SLO_REVIEW_P90_MINUTES": "30",
        "TEAMWORK_SLO_MERGE_STALL_HOURS": "5",
        "TEAMWORK_SLO_REWORK_RATE": "0.45",
    }
    done = _probe(
        "from teamwork import config, slo; "
        "print(config.TEAMWORK_SLO_REVIEW_P90_MINUTES, "
        "config.TEAMWORK_SLO_MERGE_STALL_HOURS, "
        "config.TEAMWORK_SLO_REWORK_RATE, "
        "slo.SLOConfig().max_review_p90_minutes, "
        "slo.SLOConfig().max_merge_stall_hours, "
        "slo.SLOConfig().max_rework_rate)",
        overrides,
        tmp_path,
    )
    assert done.returncode == 0, done.stderr
    assert done.stdout.split() == ["30", "5", "0.45", "30.0", "5.0", "0.45"]


@pytest.mark.parametrize(
    ("name", "value"),
    [
        ("TEAMWORK_SHORT_CAP", "abc"),
        ("TEAMWORK_SLO_REVIEW_P90_MINUTES", "15m"),
        ("TEAMWORK_SLO_REWORK_RATE", "not-a-number"),
    ],
)
def test_invalid_number_is_a_usage_error_naming_the_variable(
    name: str, value: str, tmp_path: Path
) -> None:
    done = _cli(["version"], {name: value}, tmp_path)
    assert done.returncode == 2, done.stderr
    assert name in done.stderr
    assert "must be an integer" in done.stderr or "must be a number" in done.stderr
    assert "Traceback" not in done.stderr


def test_validate_range_checks_a_maximum_and_an_enum(capsys: pytest.CaptureFixture[str]) -> None:
    from teamwork import config

    assert config.validate_range("K", " 7 ", 1, 10) == 7
    assert config.validate_range("K", "cto", 0, allowed=("ceo", "cto", "cfo")) == "cto"
    with pytest.raises(SystemExit) as exc:
        config.validate_range("K_LIMIT", "11", 1, 10)
    assert exc.value.code == 2
    assert "K_LIMIT" in capsys.readouterr().err
    with pytest.raises(SystemExit) as exc:
        config.validate_range("K_ENUM", "reviewer", 0, allowed=("ceo", "cto", "cfo"))
    assert exc.value.code == 2
    assert "K_ENUM" in capsys.readouterr().err


def test_every_teamwork_env_token_in_shipped_source_is_known() -> None:
    """A new setting cannot be added without joining the config registry (T-0060)."""
    import re

    from teamwork import config

    names: set[str] = set()
    for folder in (REPO_ROOT / "src" / "teamwork", REPO_ROOT / "scripts"):
        for path in folder.rglob("*.py"):
            names.update(re.findall(r"TEAMWORK_[A-Z0-9_]+", path.read_text(encoding="utf-8")))
    assert names
    assert names <= config.KNOWN_ENV, f"unknown settings: {sorted(names - config.KNOWN_ENV)}"


def test_config_check_and_doctor_keep_their_json_shape_and_mask_secrets(tmp_path: Path) -> None:
    check = _cli(
        ["config", "check", "--json"],
        {"TEAMWORK_WEBHOOK_KEY": "planted-secret", "TEAMWORK_SHORT_CAP": "24"},
        tmp_path,
    )
    assert check.returncode == 0, check.stderr
    report = json.loads(check.stdout)
    assert set(report) == {"status", "unknown", "renamed", "invalid", "values", "effective"}
    assert report["status"] == "valid"
    assert report["values"]["TEAMWORK_WEBHOOK_KEY"] == "<set>"
    assert "planted-secret" not in check.stdout

    doctor = _cli(["doctor", "--json"], {"TEAMWORK_CAPABILITY_SECRET": "planted-secret"}, tmp_path)
    payload = json.loads(doctor.stdout)
    assert set(payload) == {"capability_secret", "config", "health", "ledger"}
    assert payload["capability_secret"] == "<set>"
    assert "planted-secret" not in doctor.stdout
