"""Unit: the explicit sandbox bootstrap plan and its consent gate."""

from __future__ import annotations

import json
from types import SimpleNamespace

import pytest

from teamwork import engine, sandbox


def _which(mapping: dict[str, str]):
    return lambda name: mapping.get(name)


def test_linux_uses_the_available_package_manager_without_a_shell() -> None:
    plan = sandbox.bootstrap_plan(
        "podman", system="Linux", which=_which({"apt-get": "/usr/bin/apt-get"})
    )
    assert plan.commands[0] == (
        "sudo",
        "-n",
        "apt-get",
        "install",
        "-y",
        "podman",
    )
    assert plan.requires_admin is True
    assert "network" not in " ".join(plan.notes).lower()


def test_macos_installs_podman_then_initialises_the_shared_machine() -> None:
    plan = sandbox.bootstrap_plan(
        "podman", system="Darwin", which=_which({"brew": "/opt/homebrew/bin/brew"})
    )
    assert plan.commands[:2] == (("brew", "install", "podman"), ("podman", "machine", "init"))
    assert plan.commands[2] == ("podman", "machine", "start")


def test_windows_uses_winget_and_wsl_machine_lifecycle() -> None:
    plan = sandbox.bootstrap_plan(
        "podman", system="Windows", which=_which({"winget": "C:/winget.exe"})
    )
    assert plan.commands[0][:2] == ("winget", "install")
    assert ("podman", "machine", "init") in plan.commands
    assert ("podman", "machine", "start") in plan.commands


def test_offline_and_vm_image_are_explicit_paths() -> None:
    plan = sandbox.bootstrap_plan(
        "podman",
        system="Darwin",
        which=_which({"brew": "/opt/homebrew/bin/brew"}),
        offline="/media/podman-installer",
        vm_image="/media/fedora-coreos.qcow2",
    )
    assert plan.commands == (("/media/podman-installer",),)
    assert "no network" in " ".join(plan.notes).lower()


def test_apple_container_is_a_manual_signed_installer() -> None:
    plan = sandbox.bootstrap_plan(
        "apple-container", system="Darwin", which=_which({"container": "/usr/local/bin/container"})
    )
    assert plan.commands == ()
    assert plan.manual_url.startswith("https://github.com/apple/container")
    assert "macOS 26" in " ".join(plan.notes)


def test_a_failed_install_stops_the_sequence() -> None:
    calls: list = []

    def runner(argv, **kwargs):
        calls.append(argv)
        return SimpleNamespace(returncode=1 if len(calls) == 1 else 0, stdout="no", stderr="no")

    plan = sandbox.bootstrap_plan(
        "podman", system="Darwin", which=_which({"brew": "/opt/homebrew/bin/brew"})
    )
    verdict = sandbox.run_bootstrap(plan, runner=runner)

    assert verdict["ok"] is False
    assert len(calls) == 1
    assert verdict["results"][0]["code"] == 1


def test_an_existing_podman_machine_is_not_a_failure() -> None:
    def runner(argv, **kwargs):
        if argv[:3] == ["podman", "machine", "init"]:
            return SimpleNamespace(returncode=125, stdout="", stderr="machine already exists")
        return SimpleNamespace(returncode=0, stdout="", stderr="")

    plan = sandbox.bootstrap_plan(
        "podman", system="Darwin", which=_which({"brew": "/opt/homebrew/bin/brew"})
    )
    verdict = sandbox.run_bootstrap(plan, runner=runner)

    assert verdict["ok"] is True
    assert verdict["results"][-1]["code"] == 0


def test_cli_dry_run_never_executes(monkeypatch: pytest.MonkeyPatch, capsys) -> None:
    def forbidden(*_args, **_kwargs):
        raise AssertionError("dry-run must not execute the bootstrap")

    monkeypatch.setattr(sandbox, "run_bootstrap", forbidden)
    code = engine.main(["sandbox", "bootstrap", "--backend", "podman", "--dry-run", "--json"])

    assert code == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["backend"] == "podman"


def test_yes_and_dry_run_cannot_be_combined(capsys) -> None:
    with pytest.raises(SystemExit) as exc:
        engine.main(["sandbox", "bootstrap", "--yes", "--dry-run"])
    assert exc.value.code == 2
    assert "not allowed with argument" in capsys.readouterr().err


def test_cli_yes_executes_only_with_consent(monkeypatch: pytest.MonkeyPatch, capsys) -> None:
    calls: list = []

    def fake_run(plan):
        calls.append(plan)
        return {"ok": True, "results": []}

    monkeypatch.setattr(sandbox, "run_bootstrap", fake_run)
    assert engine.main(["sandbox", "bootstrap", "--backend", "podman"]) == 0
    assert calls == []
    assert engine.main(["sandbox", "bootstrap", "--backend", "podman", "--yes"]) == 0
    assert len(calls) == 1
