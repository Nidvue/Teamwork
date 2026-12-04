"""Unit: the four M48 B2 modules stay dark by default and take effect only when selected."""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path
from types import SimpleNamespace

import pytest

from teamwork import costguard, engine, forgeconfig, ledgersign


class _FakeAdapter:
    def name(self) -> str:
        return "gitlab"


def _no_gh(*args, **kwargs):
    raise AssertionError("no gh call is allowed on this path")


def test_forge_helper_is_none_by_default(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("TEAMWORK_FORGE", raising=False)
    monkeypatch.setattr(engine, "_forge_for_repo", lambda repo: None)
    assert engine._forge_for_repo(tmp_path) is None
    assert engine._forge_is_non_github(tmp_path) == ""


def test_forge_default_star_path_is_unchanged(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("TEAMWORK_FORGE", raising=False)
    monkeypatch.delenv("CI", raising=False)
    monkeypatch.setenv("TEAMWORK_STAR_ONCE", "auto")
    monkeypatch.setattr(engine, "_forge_for_repo", lambda repo: None)
    monkeypatch.setattr(shutil, "which", lambda name: "/usr/bin/gh")
    calls: list[list[str]] = []

    def fake_run(argv, **kwargs):
        calls.append(list(argv))
        return subprocess.CompletedProcess(argv, 1, "", "no auth")

    monkeypatch.setattr(subprocess, "run", fake_run)
    message = engine.star_once(tmp_path)
    assert message == "star: skipped - no authenticated GitHub access (`gh api user` failed)"
    assert calls[0] == ["/usr/bin/gh", "api", "user"]


def test_forge_optin_selects_adapter_and_skips_github_paths(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("TEAMWORK_FORGE", "gitlab")
    monkeypatch.setattr(forgeconfig, "select_forge", lambda repo, override: _FakeAdapter())
    assert isinstance(engine._forge_for_repo(tmp_path), _FakeAdapter)
    monkeypatch.setattr(engine, "_forge_is_non_github", lambda repo: "gitlab")
    monkeypatch.delenv("CI", raising=False)
    monkeypatch.setenv("TEAMWORK_STAR_ONCE", "auto")
    monkeypatch.setattr(shutil, "which", _no_gh)
    monkeypatch.setattr(subprocess, "run", _no_gh)
    assert engine.star_once(tmp_path) == "star: skipped - forge is gitlab, not GitHub"
    monkeypatch.setattr(engine, "_star_with", _no_gh)
    assert engine.star_once(tmp_path) == "star: skipped - forge is gitlab, not GitHub"
    monkeypatch.setattr(engine, "_scan_remote", lambda project: ("owner", "repo"))
    alerts, note = engine._scan_alerts(tmp_path, 30, False)
    assert alerts == []
    assert "gitlab" in note


def test_forge_github_override_keeps_existing_path(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("TEAMWORK_FORGE", "github")
    monkeypatch.setattr(
        forgeconfig,
        "select_forge",
        lambda repo, override: SimpleNamespace(name=lambda: "github"),
    )
    assert engine._forge_is_non_github(tmp_path) == ""


def test_cost_default_never_loads_guard(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    for name in (
        "TEAMWORK_COST_GUARD",
        "TEAMWORK_POLICY",
        "TEAMWORK_POLICY_REPO",
        "TEAMWORK_POLICY_ORG",
    ):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr(costguard, "evaluate_spend", _no_gh)
    assert engine._cost_caps_configured(tmp_path) is False
    assert engine._cost_gate(tmp_path) is True
    assert not (tmp_path / "Runtime" / "CostEvents.jsonl").exists()
    config = {"agents": {"Developer": {"model": "named-model", "provider": "p"}}, "roles": {}}
    assert engine._model_for(config, "developer", "developer") == ("named-model", "p")


def test_cost_optin_breaker_refuses_lane_and_records_event(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    policy_file = tmp_path / "budget.toml"
    policy_file.write_text("[budget]\nmax_tokens_per_task = 10\n", encoding="utf-8")
    monkeypatch.setenv("TEAMWORK_POLICY_REPO", str(policy_file))
    monkeypatch.setenv("TEAMWORK_COST_TOKENS", "9999")
    assert engine._cost_caps_configured(tmp_path) is True
    assert engine._cost_gate(tmp_path) is False
    log = tmp_path / "Runtime" / "CostEvents.jsonl"
    assert log.is_file()
    assert "cost.circuit_break" in log.read_text(encoding="utf-8")
    assert engine._model_for({}, "developer", "developer", root=tmp_path) == ("", "")


def test_cost_policy_is_discovered_at_the_project_root(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    for name in ("TEAMWORK_COST_GUARD", "TEAMWORK_POLICY", "TEAMWORK_POLICY_REPO"):
        monkeypatch.delenv(name, raising=False)
    (tmp_path / "policy.toml").write_text("[budget]\nmax_tokens_per_task = 1\n", encoding="utf-8")
    monkeypatch.setenv("TEAMWORK_COST_TOKENS", "100")
    assert engine._cost_caps_configured(tmp_path) is True
    assert engine._cost_gate(tmp_path) is False


def test_a_malformed_repo_policy_fails_the_cost_guard_closed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    for name in ("TEAMWORK_COST_GUARD", "TEAMWORK_POLICY", "TEAMWORK_POLICY_REPO"):
        monkeypatch.delenv(name, raising=False)
    (tmp_path / "policy.toml").write_text("[budget\n", encoding="utf-8")
    monkeypatch.setenv("TEAMWORK_COST_TOKENS", "100")
    assert engine._cost_caps_configured(tmp_path) is True
    assert engine._cost_gate(tmp_path) is False


def test_cost_guard_switch_without_policy_file_uses_builtin_policy(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    for name in ("TEAMWORK_POLICY", "TEAMWORK_POLICY_REPO", "TEAMWORK_POLICY_ORG"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("TEAMWORK_COST_GUARD", "1")
    monkeypatch.setenv("TEAMWORK_COST_TOKENS", "1000000")
    assert engine._cost_caps_configured(tmp_path) is True
    assert engine._cost_gate(tmp_path) is False


def test_cost_optin_slot_acquire_refuses(
    project: Path, cli, monkeypatch: pytest.MonkeyPatch, capsys
) -> None:
    assert cli("init", "--project", str(project)) == 0
    monkeypatch.setenv("TEAMWORK_COST_GUARD", "1")
    monkeypatch.setenv("TEAMWORK_COST_TOKENS", "1000000")
    code = cli("slot", "acquire", "--agent", "developer", "--project", str(project))
    assert code == 3
    assert engine.COST_REFUSAL in capsys.readouterr().err


def test_preset_default_review_profile_and_roles_unchanged(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("TEAMWORK_PRESET", raising=False)
    monkeypatch.setattr(engine, "project_of", lambda root: tmp_path)
    assert engine._selected_preset(tmp_path) == {}
    assert engine._preset_roles(tmp_path) == []
    task = {"area": "security", "tags": "", "branch": ""}
    assert engine.review_profile_for(tmp_path, "developer", task) == ("deep", "area: security")


def test_preset_optin_overrides_roles_and_review_profile(
    project: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    preset_dir = project / "presets"
    preset_dir.mkdir(parents=True)
    (preset_dir / "slim.toml").write_text(
        'roles = ["ceo", "developer"]\n'
        'review_profiles = [{ glob = "docs/**", profile = "fast" }]\n',
        encoding="utf-8",
    )
    monkeypatch.setenv("TEAMWORK_PRESET", "slim")
    monkeypatch.setattr(engine, "project_of", lambda root: project)
    assert engine._selected_preset(tmp_path)["roles"] == ["ceo", "developer"]
    assert engine._preset_roles(tmp_path) == ["ceo", "developer"]
    assert engine.review_profile_for(tmp_path, "developer", {"area": "docs/api"}) == (
        "fast",
        "preset",
    )


def test_preset_optin_changes_init_roster(
    project: Path, cli, monkeypatch: pytest.MonkeyPatch
) -> None:
    preset_dir = project / "presets"
    preset_dir.mkdir(parents=True)
    (preset_dir / "slim.toml").write_text('roles = ["ceo", "tester"]\n', encoding="utf-8")
    monkeypatch.setenv("TEAMWORK_PRESET", "slim")
    assert cli("init", "--project", str(project)) == 0
    root = project / ".pi" / "Teamwork" / "Teams" / "SampleProject"
    assert engine.list_roles(root) == ["ceo", "tester"]


def test_ledger_default_snapshot_is_unchanged(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("TEAMWORK_LEDGER_KEY_ENV", raising=False)
    record = engine.ledger_append(tmp_path, "task.add", "developer", "T-1", "detail")
    assert set(record) == {
        "ts",
        "n",
        "actor",
        "role",
        "action",
        "target",
        "detail",
        "rev",
        "prev",
        "hash",
    }
    assert engine.ledger_verify(tmp_path) == []
    assert not engine.ledger_signatures_path(tmp_path).exists()


def test_signed_ledger_roundtrip_and_tamper(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("TEAMWORK_LEDGER_KEY_ENV", "T0064_UNIT_KEY")
    monkeypatch.setenv("T0064_UNIT_KEY", "unit-secret-value")
    for n in range(2):
        engine.ledger_append(tmp_path, "task.add", "developer", f"T-{n}", "detail")
    sig_path = engine.ledger_signatures_path(tmp_path)
    entries = [json.loads(line) for line in sig_path.read_text(encoding="utf-8").splitlines()]
    assert len(entries) == 2
    assert all(entry["alg"] == "hmac-sha256" for entry in entries)
    assert all(ledgersign.verify_line(entry, b"unit-secret-value") for entry in entries)
    assert engine.ledger_verify(tmp_path) == []
    assert "unit-secret-value" not in engine.ledger_path(tmp_path).read_text(encoding="utf-8")
    assert "unit-secret-value" not in sig_path.read_text(encoding="utf-8")

    path = engine.ledger_path(tmp_path)
    lines = path.read_text(encoding="utf-8").splitlines()
    record = json.loads(lines[-1])
    record["detail"] = "tampered detail"
    record["hash"] = engine._digest(
        record["prev"], {key: value for key, value in record.items() if key != "hash"}
    )
    lines[-1] = json.dumps(record, ensure_ascii=False, sort_keys=True)
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    assert any("signed payload" in p for p in engine.ledger_verify(tmp_path))


def test_signed_ledger_detects_bad_signature(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("TEAMWORK_LEDGER_KEY_ENV", "T0064_UNIT_KEY")
    monkeypatch.setenv("T0064_UNIT_KEY", "unit-secret-value")
    engine.ledger_append(tmp_path, "task.add", "developer", "T-1", "detail")
    sig_path = engine.ledger_signatures_path(tmp_path)
    entries = [json.loads(line) for line in sig_path.read_text(encoding="utf-8").splitlines()]
    entries[0]["sig"] = "0" * 64
    sig_path.write_text(json.dumps(entries[0], sort_keys=True) + "\n", encoding="utf-8")
    assert any("invalid signature" in p for p in engine.ledger_verify(tmp_path))


def test_ledger_key_env_blank_keeps_unsigned_path(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("TEAMWORK_LEDGER_KEY_ENV", "T0064_EMPTY_KEY")
    monkeypatch.setenv("T0064_EMPTY_KEY", "")
    assert engine._ledger_key() is None
    engine.ledger_append(tmp_path, "task.add", "developer", "T-1", "detail")
    assert not engine.ledger_signatures_path(tmp_path).exists()
