"""Caller identity is the lane, not the string in `--by` (T-0068).

`validate_actor` answers "does this instance exist". It cannot answer "is this
process allowed to act as it". A Developer lane that sets `TEAMWORK_AGENT` is
bound to that name; naming Reviewer-1 in `--by` must not pass a review or merge
another role's work.
"""

from __future__ import annotations

from pathlib import Path

import pytest
from test_review_merges_on_pass import reviews, ship

from teamwork import engine, lanes


def test_bind_caller_accepts_the_lane_identity_and_refuses_another(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("TEAMWORK_AGENT", "Developer-1")
    assert engine.bind_caller("developer-1") == "developer-1"
    with pytest.raises(SystemExit) as exc:
        engine.bind_caller("Reviewer-1", "reviewer")
    assert exc.value.code == 2

    monkeypatch.delenv("TEAMWORK_AGENT")
    assert engine.bind_caller("Reviewer-1", "reviewer") == "Reviewer-1"


def test_a_lane_environment_carries_the_agent_and_no_signing_secret(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("TEAMWORK_LEDGER_KEY_ENV", "TWKEY")
    monkeypatch.setenv("TWKEY", "secret")
    monkeypatch.setenv("TEAMWORK_WEBHOOK_KEY", "secret")
    monkeypatch.setenv("TEAMWORK_POSTGRES_DSN", "postgresql://u:p@db/x")
    monkeypatch.setenv("TEAMWORK_REDIS_URL", "redis://:p@cache/0")

    env = lanes.child_env(tmp_path, "Developer-1", "L-0001")

    assert env["TEAMWORK_AGENT"] == "Developer-1"
    assert "TEAMWORK_LEDGER_KEY_ENV" not in env
    assert "TWKEY" not in env
    assert "TEAMWORK_WEBHOOK_KEY" not in env
    assert "TEAMWORK_POSTGRES_DSN" not in env
    assert "TEAMWORK_REDIS_URL" not in env


def test_a_review_lane_carries_the_ledger_key_and_an_author_lane_does_not(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("TEAMWORK_LEDGER_KEY_ENV", "TWKEY")
    monkeypatch.setenv("TWKEY", "secret")

    reviewer = lanes.child_env(tmp_path, "Reviewer-1", "L-0002", review=True)
    author = lanes.child_env(tmp_path, "Developer-1", "L-0001")

    assert reviewer["TEAMWORK_LEDGER_KEY_ENV"] == "TWKEY"
    assert reviewer["TWKEY"] == "secret"
    assert "TEAMWORK_WEBHOOK_KEY" not in reviewer
    assert "TEAMWORK_LEDGER_KEY_ENV" not in author
    assert "TWKEY" not in author


def test_a_review_lane_with_no_key_set_carries_none(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("TEAMWORK_LEDGER_KEY_ENV", raising=False)

    reviewer = lanes.child_env(tmp_path, "Reviewer-1", "L-0002", review=True)

    assert "TEAMWORK_LEDGER_KEY_ENV" not in reviewer


def test_a_review_lane_whose_named_key_is_empty_carries_none(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("TEAMWORK_LEDGER_KEY_ENV", "TWKEY")
    monkeypatch.delenv("TWKEY", raising=False)

    reviewer = lanes.child_env(tmp_path, "Reviewer-1", "L-0002", review=True)

    assert "TEAMWORK_LEDGER_KEY_ENV" not in reviewer
    assert "TWKEY" not in reviewer


def test_a_developer_lane_cannot_pass_a_review_as_a_reviewer(
    cli, project: Path, capsys, monkeypatch: pytest.MonkeyPatch
) -> None:
    ship(cli, project)
    monkeypatch.setenv("TEAMWORK_AGENT", "Developer-1")
    capsys.readouterr()

    code = cli(
        "--project",
        project,
        "review",
        "developer",
        "T-0001",
        "--by",
        "Reviewer-1",
        "--result",
        "pass",
        "--evidence",
        "pytest @HEAD -> 1 passed",
    )

    refused = capsys.readouterr().err
    assert code == 2, refused
    assert "this process runs as Developer-1" in refused
    assert reviews(project)[0]["status"] != "merged"


def test_a_developer_lane_cannot_change_another_roles_task(
    cli, project: Path, capsys, monkeypatch: pytest.MonkeyPatch
) -> None:
    assert cli("--project", project, "init", "--agents", "ceo,developer-1,tester") == 0
    assert cli("--project", project, "task", "add", "tester", "tester-owned work") == 0
    monkeypatch.setenv("TEAMWORK_AGENT", "Developer-1")
    capsys.readouterr()

    code = cli(
        "--project",
        project,
        "task",
        "set",
        "tester",
        "T-0001",
        "--status",
        "doing",
        "--by",
        "Developer-1",
    )

    refused = capsys.readouterr().err
    assert code == 2, refused
    assert "cannot change the tester queue" in refused
