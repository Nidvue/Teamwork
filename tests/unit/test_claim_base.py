"""A lane refuses to claim work on a red base (T-0047).

Main failed `tests/unit/test_personal_identity.py` from an archive leak and no lane
saw it before preflight. The claim now runs three cheap checks first - the ledger
chain, the identity contract when the checkout carries it, and the doctor checks -
and claims nothing when one fails. A peer branch or a pending review is not a red
base.
"""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

from support import team_root
from teamwork import engine

AGENTS = "ceo,developer-1,reviewer-1"
PERSONAL = "ping" + " " + "zhao"


def git(project: Path, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        ["git", "-C", str(project), *args], capture_output=True, text=True, check=False
    )


def make_root(cli, project: Path, *, personal: bool = False) -> Path:
    assert git(project, "init", "-q", "-b", "main").returncode == 0
    assert git(project, "config", "user.name", "Developer").returncode == 0
    assert git(project, "config", "user.email", "developer@agents.nidvue.com").returncode == 0
    seed = "seed\n" + (PERSONAL + "\n" if personal else "")
    (project / "seed.txt").write_text(seed, encoding="utf-8")
    tests = project / "tests" / "unit"
    tests.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(
        Path(__file__).resolve().parent / "test_personal_identity.py",
        tests / "test_personal_identity.py",
    )
    assert cli("--project", project, "init", "--agents", AGENTS) == 0
    root = team_root(project)
    assert cli("--project", project, "task", "add", "developer", "ship it", "--priority", "P0") == 0
    return root


def task(root: Path) -> dict:
    return next(
        item
        for role in engine.list_roles(root)
        for item in engine.parse_tasks(engine.task_file(root, role))
        if item["id"] == "T-0001"
    )


def test_a_red_base_refuses_the_claim_and_claims_nothing(cli, project: Path, capsys) -> None:
    root = make_root(cli, project, personal=True)
    capsys.readouterr()

    code = cli("--project", project, "task", "next", "developer-1")

    err = capsys.readouterr().err
    assert code != 0
    assert "pytest -q tests/unit/test_personal_identity.py" in err, err
    assert "1 failed" in err, err
    assert "fix:" in err, err
    assert task(root)["status"] == "todo"
    assert not (task(root).get("claimed_by") or "").strip()


def test_a_green_base_claims_as_before(cli, project: Path) -> None:
    root = make_root(cli, project)

    assert cli("--project", project, "task", "next", "developer-1") == 0

    claimed = task(root)
    assert claimed["status"] == "doing"
    assert claimed["claimed_by"].lower() == "developer-1"


def test_a_peer_branch_and_a_pending_review_are_not_a_red_base(cli, project: Path) -> None:
    root = make_root(cli, project)
    assert git(project, "branch", "peer/t-9999").returncode == 0
    assert (
        cli("--project", project, "task", "add", "developer", "in review", "--priority", "P2") == 0
    )
    path = engine.task_file(root, "developer")
    tasks = engine.parse_tasks(path)
    for item in tasks:
        if item["id"] == "T-0002":
            item["status"] = "review"
            item["review_status"] = "pending"
    engine.write_tasks(path, tasks, "developer")

    assert cli("--project", project, "task", "next", "developer-1") == 0
    assert task(root)["status"] == "doing"


def test_a_corrupted_ledger_refuses_the_claim(cli, project: Path, capsys) -> None:
    root = make_root(cli, project)
    ledger = engine.ledger_path(root)
    ledger.write_text(ledger.read_text(encoding="utf-8") + "{not json}\n", encoding="utf-8")
    capsys.readouterr()

    code = cli("--project", project, "task", "next", "developer-1")

    assert code != 0
    assert "ledger verify" in capsys.readouterr().err
    assert task(root)["status"] == "todo"
