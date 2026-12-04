"""Unit: per-platform sandbox probe, best-backend selection and hardened plans."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import pytest

from teamwork import sandbox


def _which(mapping: dict[str, str]):
    return lambda name: mapping.get(name)


def _runner(*_args, **_kwargs):
    return SimpleNamespace(returncode=0, stdout="runtime 1.0", stderr="")


def test_linux_prefers_podman_then_bwrap_then_docker(tmp_path: Path) -> None:
    infos = sandbox.probe_backends(
        "Linux",
        "x86_64",
        which=_which({"podman": "/usr/bin/podman", "bwrap": "/usr/bin/bwrap"}),
        runner=_runner,
    )
    assert [info.name for info in infos] == ["podman", "bwrap", "docker"]
    assert sandbox.best_backend(infos, "Linux").name == "podman"

    only_bwrap = sandbox.probe_backends(
        "Linux", "x86_64", which=_which({"bwrap": "/usr/bin/bwrap"}), runner=_runner
    )
    assert sandbox.best_backend(only_bwrap, "Linux").name == "bwrap"


def test_macos_prefers_apple_container_only_on_macos_26_arm64() -> None:
    mapping = {"container": "/usr/local/bin/container", "podman": "/opt/homebrew/bin/podman"}
    infos = sandbox.probe_backends(
        "Darwin", "arm64", which=_which(mapping), runner=_runner, mac_version="26.0"
    )
    assert sandbox.best_backend(infos, "Darwin").name == "apple-container"

    old = sandbox.probe_backends(
        "Darwin", "arm64", which=_which(mapping), runner=_runner, mac_version="15.7"
    )
    apple = next(info for info in old if info.name == "apple-container")
    assert apple.available is False and "macOS 26" in apple.reason
    assert sandbox.best_backend(old, "Darwin").name == "podman"

    intel = sandbox.probe_backends(
        "Darwin", "x86_64", which=_which(mapping), runner=_runner, mac_version="26.0"
    )
    assert next(info for info in intel if info.name == "apple-container").available is False


def test_windows_requires_podman_or_docker_and_fails_closed_without_them() -> None:
    none = sandbox.probe_backends("Windows", "AMD64", which=_which({}), runner=_runner)
    with pytest.raises(sandbox.SandboxUnavailable, match="no sandbox backend"):
        sandbox.select_backend("auto", system="Windows", machine="AMD64", which=_which({}))

    docker = sandbox.probe_backends(
        "Windows", "AMD64", which=_which({"docker": "C:/Docker/docker.exe"}), runner=_runner
    )
    assert sandbox.best_backend(docker, "Windows").name == "docker"
    assert none


def test_explicit_unavailable_backend_is_an_error() -> None:
    with pytest.raises(sandbox.SandboxUnavailable, match="requested sandbox backend"):
        sandbox.select_backend(
            "podman", system="Linux", machine="x86_64", which=_which({}), runner=_runner
        )


def _plan(backend: str, tmp_path: Path) -> sandbox.SandboxPlan:
    worktree = tmp_path / "worktree"
    state = tmp_path / "state"
    worktree.mkdir()
    state.mkdir()
    return sandbox.plan_for(
        backend,
        worktree,
        state,
        ["pytest", "-q"],
        image="example/dev:1",
        env={"PATH": "/host/bin", "API_TOKEN": "secret", "SAFE": "yes"},
        allow_env=["SAFE"],
    )


@pytest.mark.parametrize("backend", ["podman", "docker", "apple-container"])
def test_oci_plan_mounts_only_worktree_and_state(backend: str, tmp_path: Path) -> None:
    plan = _plan(backend, tmp_path)
    argv = list(plan.argv)
    joined = " ".join(argv)

    assert plan.backend == backend
    assert plan.isolation == ("vm" if backend == "apple-container" else "container")
    assert "target=/workspace" in joined or f"{plan.worktree}:/workspace" in joined
    assert "target=/state" in joined or f"{plan.state}:/state" in joined
    assert str(tmp_path / ".pi") not in joined
    assert "API_TOKEN=secret" not in joined
    assert "HOME=/state/home" in joined
    assert "--network=none" in joined
    assert "--read-only" in joined
    if backend == "podman":
        assert "--userns=keep-id" in joined and "--cap-drop=ALL" in joined
    if backend == "docker":
        assert "--init" in joined and "--user" in joined
    if backend == "apple-container":
        assert "-v" in argv and "--init" in argv


def test_bwrap_plan_has_a_clean_environment_and_no_network(tmp_path: Path) -> None:
    plan = _plan("bwrap", tmp_path)
    joined = " ".join(plan.argv)
    assert "--unshare-all" in joined
    assert "--clearenv" in joined
    assert "--share-net" not in joined
    assert "--bind" in joined and plan.worktree in joined
    assert "--setenv" in joined
    assert "API_TOKEN" not in joined
    assert "SAFE" in joined

    shared = sandbox.plan_for(
        "bwrap",
        Path(plan.worktree),
        Path(plan.state),
        ["true"],
        env={},
        allow_env=["SAFE"],
        network="bridge",
    )
    assert "--share-net" in " ".join(shared.argv)


def test_the_legacy_docker_argv_keeps_its_contract(tmp_path: Path) -> None:
    argv = sandbox.build_docker_argv(
        "python:3.13-slim", ["pytest", "-q"], tmp_path, {"PYTHONUTF8": "1"}
    )
    assert argv[:2] == ["docker", "run"]
    assert "--read-only" in argv
    assert "--cap-drop=ALL" in argv
    assert argv[-3:] == ["python:3.13-slim", "pytest", "-q"]
