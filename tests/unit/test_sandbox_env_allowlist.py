"""Regression: a sandbox plan never forwards an unlisted host credential."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from teamwork import engine, sandbox


def _fixture(label: str) -> str:
    return f"{label}-fixture-value"


HOST_SECRETS = {
    "TEAMWORK_LEDGER_KEY": _fixture("ledger"),
    "BW_SESSION": _fixture("session"),
    "AWS_SECRET_ACCESS_KEY": _fixture("aws"),
    "GITHUB_" + "TOKEN": _fixture("github"),
    "ATLASSIAN_EMAIL": "person@example.com",
    "NIDVUE_FTP_USER": _fixture("ftp-user"),
    "API_" + "TOKEN": _fixture("api"),
}


def _assert_no_host_secret(plan: sandbox.SandboxPlan) -> None:
    joined = " ".join(plan.argv)
    for key, value in HOST_SECRETS.items():
        assert value not in joined, f"{key} value leaked into the plan"
        assert key not in joined, f"{key} name leaked into the plan"
    assert "ledger-secret-value" not in str(plan.env)
    assert "bw-session-value" not in str(plan.env)


@pytest.mark.parametrize("backend", ["podman", "docker", "apple-container", "bwrap"])
def test_plan_excludes_host_secrets_by_default(backend: str, tmp_path: Path) -> None:
    worktree = tmp_path / "tree"
    state = tmp_path / "state"
    worktree.mkdir()
    state.mkdir()

    plan = sandbox.plan_for(backend, worktree, state, ["true"], env=dict(HOST_SECRETS))

    _assert_no_host_secret(plan)
    assert plan.env["HOME"] == "/state/home"


def test_an_explicit_allowlist_is_the_only_way_to_forward_a_variable(tmp_path: Path) -> None:
    worktree = tmp_path / "tree"
    state = tmp_path / "state"
    worktree.mkdir()
    state.mkdir()
    env = {**HOST_SECRETS, "PROJECT_REGISTRY": "registry.example"}

    plan = sandbox.plan_for(
        "podman", worktree, state, ["true"], env=env, allow_env=["PROJECT_REGISTRY"]
    )

    joined = " ".join(plan.argv)
    assert "PROJECT_REGISTRY=registry.example" in joined
    for key, value in HOST_SECRETS.items():
        assert value not in joined
        assert key not in joined


def test_cli_dry_run_does_not_forward_the_process_environment(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys
) -> None:
    for key, value in HOST_SECRETS.items():
        monkeypatch.setenv(key, value)
    worktree = tmp_path / "tree"
    worktree.mkdir()
    monkeypatch.setattr(
        sandbox,
        "select_backend",
        lambda *a, **k: sandbox.BackendInfo(
            name="podman", isolation="container", available=True, executable="/usr/bin/podman"
        ),
    )

    code = engine.main(
        [
            "sandbox",
            "run",
            "--backend",
            "podman",
            "--worktree",
            str(worktree),
            "--state",
            str(tmp_path / "state"),
            "--dry-run",
            "--json",
            "--",
            "true",
        ]
    )

    assert code == 0
    plan = json.loads(capsys.readouterr().out)
    joined = " ".join(plan["argv"])
    for key, value in HOST_SECRETS.items():
        assert value not in joined
        assert key not in joined
