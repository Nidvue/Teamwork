"""Unit: Policy-as-Code TOML layering, path protection, review profiles, and FinOps budget gates."""

from __future__ import annotations

import tomllib
from pathlib import Path

import pytest

from teamwork.policy import (
    evaluate_budget,
    is_protected_path,
    load_for,
    load_policy,
    repo_policy_path,
    review_profile_for_paths,
)


def test_load_policy_merges_org_baseline_and_repo_override(tmp_path: Path) -> None:
    org = tmp_path / "org.toml"
    org.write_text(
        "policy_version = 2\n"
        'protected_paths = [".github/workflows/**", "infra/**"]\n'
        "[budget]\n"
        "max_tokens_per_task = 100000\n"
        "max_usd_per_milestone = 10.0\n"
        "hard_stop = true\n"
        "[security]\n"
        "require_signed_ledger = true\n"
        'sandbox_mode = "container"\n',
        encoding="utf-8",
    )
    repo = tmp_path / "repo.toml"
    repo.write_text(
        "[budget]\nmax_usd_per_milestone = 15.0\n",
        encoding="utf-8",
    )

    pol = load_policy(org, repo)
    assert pol.policy_version == 2
    assert pol.max_tokens_per_task == 100000
    assert pol.max_usd_per_milestone == 15.0
    assert pol.require_signed_ledger is True
    assert pol.sandbox_mode == "container"
    assert is_protected_path(pol, "infra/k8s/deploy.yaml") is True
    assert is_protected_path(pol, "src/app.py") is False


def test_review_profile_for_paths_and_budget_verdict() -> None:
    pol = load_policy()
    assert review_profile_for_paths(pol, ["docs/guide/ci.md", "README.md"]) == "fast"
    assert review_profile_for_paths(pol, ["src/teamwork/store.py"]) == "standard"
    assert review_profile_for_paths(pol, ["docs/index.md", ".github/workflows/ci.yml"]) == "deep"

    ok = evaluate_budget(pol, tokens=50000, usd=5.0)
    assert ok.allowed is True
    assert ok.reasons == ()

    over = evaluate_budget(pol, tokens=300000, usd=30.0)
    assert over.allowed is False
    assert over.hard_stop is True
    assert len(over.reasons) == 2


def test_invalid_sandbox_mode_raises(tmp_path: Path) -> None:
    bad = tmp_path / "bad.toml"
    bad.write_text('[security]\nsandbox_mode = "untrusted"\n', encoding="utf-8")
    with pytest.raises(ValueError, match="sandbox_mode"):
        load_policy(repo_policy=bad)


def test_repo_policy_is_discovered_at_the_project_root_in_either_spelling(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("TEAMWORK_POLICY", raising=False)
    monkeypatch.delenv("TEAMWORK_POLICY_REPO", raising=False)
    assert repo_policy_path(tmp_path) is None

    lower = tmp_path / "policy.toml"
    lower.write_text("policy_version = 2\n", encoding="utf-8")
    found_lower = repo_policy_path(tmp_path)
    assert found_lower == lower
    assert found_lower.name == "policy.toml"

    lower.unlink()
    upper = tmp_path / "Policy.toml"
    upper.write_text("policy_version = 3\n", encoding="utf-8")
    found_upper = repo_policy_path(tmp_path)
    assert found_upper == upper
    assert found_upper.name == "Policy.toml"
    assert load_for(tmp_path).policy_version == 3


def test_an_explicit_repo_policy_beats_discovery(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("TEAMWORK_POLICY", raising=False)
    (tmp_path / "policy.toml").write_text("policy_version = 7\n", encoding="utf-8")
    explicit = tmp_path / "custom.toml"
    explicit.write_text("policy_version = 9\n", encoding="utf-8")
    assert repo_policy_path(tmp_path, explicit) == explicit
    assert load_for(tmp_path, repo=explicit).policy_version == 9


def test_a_policy_protected_path_and_review_profile_are_repo_overrides(tmp_path: Path) -> None:
    (tmp_path / "policy.toml").write_text(
        'protected_paths = ["db/**"]\n[review_profiles]\nfast = ["notes/**"]\ndeep = ["db/**"]\n',
        encoding="utf-8",
    )
    pol = load_for(tmp_path)
    assert is_protected_path(pol, "db/schema.sql") is True
    assert is_protected_path(pol, "src/app.py") is False
    assert review_profile_for_paths(pol, ["notes/todo.md"]) == "fast"
    assert review_profile_for_paths(pol, ["db/schema.sql"]) == "deep"


def test_a_malformed_repo_policy_raises_naming_the_file(tmp_path: Path) -> None:
    bad = tmp_path / "policy.toml"
    bad.write_text("[budget\n", encoding="utf-8")
    with pytest.raises(tomllib.TOMLDecodeError):
        load_for(tmp_path)
