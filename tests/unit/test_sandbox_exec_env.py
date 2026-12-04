"""Unit: the Phase 3 exec environment allowlist and literal-only values."""

from __future__ import annotations

import subprocess

import pytest

from teamwork.sandbox import (
    EXEC_ENV_ALLOWLIST,
    PodmanBackend,
    SandboxEnvDenied,
    SandboxSession,
    validate_exec_env,
)


class NoRuntime:
    def __call__(self, *args, **kwargs):
        raise AssertionError("validation must fail before any runtime call")


class RecordingRuntime:
    def __init__(self) -> None:
        self.calls: list[list[str]] = []

    def __call__(self, argv, capture_output=True, text=True, timeout=None):
        self.calls.append([str(part) for part in argv])
        if argv[1] == "inspect":
            return subprocess.CompletedProcess(argv, 0, "running|0|2026-12-05T10:00:00Z\n", "")
        return subprocess.CompletedProcess(argv, 0, "ok\n", "")


def session() -> SandboxSession:
    return SandboxSession(
        backend="podman",
        isolation="container",
        container="teamwork-teamwork-l-0001",
        lane="L-0001",
        worktree="",
        state="",
        image="",
        network="none",
    )


def test_the_fixed_allowlist_is_exactly_the_frozen_tuple() -> None:
    assert EXEC_ENV_ALLOWLIST == (
        "CI",
        "LANG",
        "LC_ALL",
        "LC_CTYPE",
        "TZ",
        "NO_COLOR",
        "PYTHONHASHSEED",
        "PYTHONUNBUFFERED",
        "PYTHONDONTWRITEBYTECODE",
    )


def test_fixed_names_pass_and_values_are_literal() -> None:
    safe = validate_exec_env({"CI": "$HOME", "NO_COLOR": "1"})
    assert safe == {"CI": "$HOME", "NO_COLOR": "1"}


def test_project_names_need_the_project_allowlist() -> None:
    with pytest.raises(SandboxEnvDenied) as caught:
        validate_exec_env({"PYTEST_ADDOPTS": "-q"})
    assert caught.value.name == "PYTEST_ADDOPTS"
    assert validate_exec_env({"PYTEST_ADDOPTS": "-q"}, ["PYTEST_ADDOPTS"]) == {
        "PYTEST_ADDOPTS": "-q"
    }


@pytest.mark.parametrize("name", ["HOME", "AWS_SECRET_ACCESS_KEY"])
def test_denied_names_fail_even_when_allowlisted(name: str) -> None:
    with pytest.raises(SandboxEnvDenied):
        validate_exec_env({name: "x"}, [name])


def test_an_unknown_name_fails_without_the_project_allowlist() -> None:
    with pytest.raises(SandboxEnvDenied):
        validate_exec_env({"SOMETHING_UNKNOWN": "x"})


def test_denial_wins_over_the_project_union() -> None:
    with pytest.raises(SandboxEnvDenied) as caught:
        validate_exec_env({"AWS_SECRET_ACCESS_KEY": "x"}, ["AWS_SECRET_ACCESS_KEY"])
    assert "sensitive" in caught.value.reason
    with pytest.raises(SandboxEnvDenied) as caught:
        validate_exec_env({"TEAMWORK_EXEC_TOKEN": "x"}, ["TEAMWORK_EXEC_TOKEN"])
    assert caught.value.name == "TEAMWORK_EXEC_TOKEN"


def test_an_invalid_name_fails_before_anything_else() -> None:
    with pytest.raises(SandboxEnvDenied):
        validate_exec_env({"1BAD": "x"}, ["1BAD"])


def test_exec_denies_before_the_runtime_call() -> None:
    backend = PodmanBackend(runner=NoRuntime())
    with pytest.raises(SandboxEnvDenied):
        backend.exec(session(), ["true"], env={"HOME": "/root"})
    with pytest.raises(SandboxEnvDenied):
        backend.exec(session(), ["true"], env={"PROJECT_ONLY": "1"})


def test_direct_api_accepts_a_project_name_only_with_the_allowlist() -> None:
    runtime = RecordingRuntime()
    backend = PodmanBackend(runner=runtime)
    with pytest.raises(SandboxEnvDenied):
        backend.exec(session(), ["true"], env={"PROJECT_ONLY": "1"})
    assert runtime.calls == []

    result = backend.exec(
        session(),
        ["true"],
        env={"PROJECT_ONLY": "1"},
        allowlist=["PROJECT_ONLY"],
    )
    assert result.exit_code == 0
    assert result.cleanup == "none"
    argv = runtime.calls[-1]
    assert ["-e", "PROJECT_ONLY=1"] == argv[4:6]


def test_a_denied_name_still_fails_when_the_api_passes_it_as_allowed() -> None:
    runtime = RecordingRuntime()
    backend = PodmanBackend(runner=runtime)
    with pytest.raises(SandboxEnvDenied):
        backend.exec(
            session(),
            ["true"],
            env={"HOME": "/root"},
            allowlist=["HOME"],
        )
    assert runtime.calls == []
