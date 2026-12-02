from __future__ import annotations

import argparse
import subprocess
import sys
from contextlib import nullcontext
from pathlib import Path
from types import SimpleNamespace

import pytest
from tests.gitenv import child_env

from teamwork import engine
from teamwork.commands import dispute as extracted
from teamwork.engine import (
    cmd_dispute_escalate,
    cmd_dispute_list,
    cmd_dispute_open,
    cmd_dispute_resolve,
    cmd_dispute_round,
    cmd_dispute_sign,
)

REPO_ROOT = Path(__file__).resolve().parents[2]
CLI_SHIM = REPO_ROOT / "scripts" / "teamwork.py"

COMMON_FLAGS = ("--project", "--team")
DISPUTE_FLAGS = {"--project", "--team"}
OPEN_FLAGS = {
    "--against",
    "--by",
    "--evidence",
    "--position",
    "--project",
    "--task",
    "--team",
    "--topic",
}
ROUND_FLAGS = {"--by", "--message", "--project", "--team"}
ESCALATE_FLAGS = {"--by", "--project", "--team"}
SIGN_FLAGS = {"--by", "--project", "--team"}
RESOLVE_FLAGS = {"--by", "--decision", "--force", "--project", "--team"}
LIST_FLAGS = {"--open", "--project", "--team"}
DISPUTE_SUBCOMMANDS = {"open", "round", "escalate", "sign", "resolve", "list"}
NO_DISPUTES = "teamwork: no disputes"
HELP_USAGE = "usage: teamwork.py dispute"


def dispute_subparser() -> argparse.ArgumentParser:
    parser = engine.build_parser()
    for action in parser._actions:
        if not isinstance(action, argparse._SubParsersAction):
            continue
        chosen = action.choices.get("dispute")
        if chosen is not None:
            return chosen
    raise AssertionError("dispute subparser not found")


def flags_of(parser: argparse.ArgumentParser) -> set[str]:
    return {
        option
        for action in parser._actions
        for option in action.option_strings
        if option not in ("-h", "--help")
    }


def positions_of(parser: argparse.ArgumentParser) -> tuple[str, ...]:
    return tuple(
        action.dest
        for action in parser._actions
        if not action.option_strings and action.dest != "help"
    )


def run_cli(project: Path, *argv: str) -> subprocess.CompletedProcess[str]:
    env = child_env(
        PYTHONPATH=str(REPO_ROOT / "src"),
        TEAMWORK_SKILL_DIR=str(REPO_ROOT),
        TEAMWORK_STAR_ONCE="0",
        TEAMWORK_UI="off",
        PYTHONIOENCODING="utf-8",
        PYTHONUTF8="1",
    )
    env.pop("TEAMWORK_ROOT", None)
    env.pop("TEAMWORK_TEAM", None)
    return subprocess.run(
        [sys.executable, str(CLI_SHIM), *argv],
        cwd=str(project),
        env=env,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        shell=False,
        check=False,
        timeout=120,
    )


def fresh_project(tmp_path: Path, name: str) -> Path:
    project = tmp_path / name
    project.mkdir()
    init = run_cli(project, "init", "--agents", "ceo,developer-1,reviewer-1", "--no-git")
    assert init.returncode == 0, (init.stdout, init.stderr)
    return project


def test_engine_reexports_the_dispute_command_family() -> None:
    assert cmd_dispute_open is extracted.cmd_dispute_open
    assert cmd_dispute_round is extracted.cmd_dispute_round
    assert cmd_dispute_escalate is extracted.cmd_dispute_escalate
    assert cmd_dispute_sign is extracted.cmd_dispute_sign
    assert cmd_dispute_resolve is extracted.cmd_dispute_resolve
    assert cmd_dispute_list is extracted.cmd_dispute_list


def test_dispute_subcommands_keep_their_original_flags() -> None:
    dispute = dispute_subparser()
    assert flags_of(dispute) == DISPUTE_FLAGS
    assert positions_of(dispute) == ("dispute_cmd",)
    nested = [a for a in dispute._actions if isinstance(a, argparse._SubParsersAction)]
    assert len(nested) == 1
    assert nested[0].dest == "dispute_cmd"
    assert set(nested[0].choices) == DISPUTE_SUBCOMMANDS
    expected: dict[str, set[str]] = {
        "open": OPEN_FLAGS,
        "round": ROUND_FLAGS,
        "escalate": ESCALATE_FLAGS,
        "sign": SIGN_FLAGS,
        "resolve": RESOLVE_FLAGS,
        "list": LIST_FLAGS,
    }
    for name, flags in expected.items():
        sub = nested[0].choices[name]
        assert flags_of(sub) == flags
        assert set(COMMON_FLAGS) <= flags
    for name in ("round", "escalate", "sign", "resolve"):
        assert positions_of(nested[0].choices[name]) == ("id",)
    for name in ("open", "list"):
        assert positions_of(nested[0].choices[name]) == ()


def test_dispute_family_cli_is_unchanged(tmp_path: Path) -> None:
    project = fresh_project(tmp_path, "DisputeFamily")
    listing = run_cli(project, "dispute", "list")
    assert listing.returncode == 0, (listing.stdout, listing.stderr)
    assert listing.stdout.strip() == NO_DISPUTES
    assert listing.stderr == ""
    assert "Traceback" not in listing.stderr

    help_run = run_cli(project, "dispute", "--help")
    assert help_run.returncode == 0, (help_run.stdout, help_run.stderr)
    assert help_run.stdout.startswith(HELP_USAGE)
    assert "{open,round,escalate,sign,resolve,list}" in help_run.stdout
    assert "--project PROJECT" in help_run.stdout
    assert "--team TEAM" in help_run.stdout
    assert "Traceback" not in help_run.stderr


def test_fourth_round_is_refused_by_three_round_cap(monkeypatch: pytest.MonkeyPatch) -> None:
    assert engine.MAX_ROUNDS == 3
    record = {
        "id": "D-0001",
        "status": "open",
        "round": 3,
        "escalated": False,
        "rounds": [
            {"n": n, "by": "developer-1", "date": "2026-01-01", "text": "x"} for n in (1, 2, 3)
        ],
    }
    args = SimpleNamespace(id="D-0001", by="developer-1", message="fourth")
    notices: list[dict] = []
    writes: list[list[dict]] = []

    monkeypatch.setattr(extracted, "project_root", lambda _a: Path("/unused"))
    monkeypatch.setattr(extracted, "validate_actor", lambda _root, who, _role: (who, None))
    monkeypatch.setattr(extracted, "disputes_path", lambda _root: Path("/unused/disputes"))
    monkeypatch.setattr(extracted, "lock", lambda _path: nullcontext())
    monkeypatch.setattr(extracted, "parse_disputes", lambda _path: [record])
    monkeypatch.setattr(extracted, "write_disputes", lambda _path, rows: writes.append(rows))
    monkeypatch.setattr(extracted, "_dispute_tribunal_notice", lambda _root, d: notices.append(d))
    monkeypatch.setattr(extracted, "ledger_append", lambda *a, **k: None)

    result = extracted.cmd_dispute_round(args)

    assert result == 2
    assert len(record["rounds"]) == 3
    assert not any(r["n"] == 4 for r in record["rounds"])
    assert record["escalated"] is True
    assert notices == [record]
    assert len(writes) == 1
    written = writes[0][0]
    assert written["round"] == 3
    assert not any(r["n"] == 4 for r in written["rounds"])


def test_earlier_criteria_remain_verified(repo_root: Path) -> None:
    criteria = repo_root / ".pi" / "Teamwork" / "Teams" / "Teamwork" / "Criteria.md"
    if not criteria.is_file():
        pytest.skip("no local team tree in CI")
    proc = run_cli(repo_root, "criteria", "list")
    assert proc.stdout.startswith("# Criteria"), (proc.stdout, proc.stderr)
    assert proc.stderr == ""
    count = sum(
        1
        for line in proc.stdout.splitlines()
        if "AC-P0-" in line
        or "AC-M33-" in line
        or "AC-M34-" in line
        or "AC-M35-" in line
        or "AC-M36-" in line
        or "AC-M37-" in line
        or "AC-M38-" in line
        or "AC-M39-" in line
    )
    assert count == 37
