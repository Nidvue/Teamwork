"""Unit: config-driven forge selection against the frozen contract (Architecture 24.1)."""

from __future__ import annotations

import ast
import subprocess
from pathlib import Path

import pytest

from teamwork import forge, forgeconfig


def _unreachable_detect(repo: Path) -> object:
    raise AssertionError("detect must not be called")


def _fake_remote(
    monkeypatch: pytest.MonkeyPatch, *, present: bool, calls: list | None = None
) -> None:
    def fake_run(argv: list[str], **kwargs: object) -> subprocess.CompletedProcess[str]:
        assert argv == ["git", "remote", "get-url", "origin"]
        assert kwargs["capture_output"] is True
        assert kwargs["text"] is True
        assert kwargs["check"] is False
        if calls is not None:
            calls.append((argv, kwargs))
        if present:
            return subprocess.CompletedProcess(argv, 0, "git@github.com:acme/demo.git\n", "")
        return subprocess.CompletedProcess(argv, 128, "", "fatal: no such remote")

    monkeypatch.setattr(forgeconfig.subprocess, "run", fake_run)


def test_forge_choices_are_frozen() -> None:
    assert forgeconfig.FORGE_CHOICES == ("github", "gitlab", "auto")


@pytest.mark.parametrize(
    ("override", "adapter_type", "expected_name"),
    [
        ("github", forge.GitHubForgeAdapter, "github"),
        ("gitlab", forge.GitLabForgeAdapter, "gitlab"),
    ],
)
def test_explicit_override_constructs_adapter(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    override: str,
    adapter_type: type,
    expected_name: str,
) -> None:
    def fail_run(*args: object, **kwargs: object) -> None:
        raise AssertionError("explicit override must not query a remote")

    monkeypatch.setattr(forgeconfig.subprocess, "run", fail_run)
    adapter = forgeconfig.select_forge(tmp_path, override, _unreachable_detect)
    assert isinstance(adapter, adapter_type)
    assert forgeconfig.forge_name(adapter) == expected_name


@pytest.mark.parametrize("override", ["auto", None])
@pytest.mark.parametrize("expected", [forge.GitHubForgeAdapter(), forge.GitLabForgeAdapter()])
def test_auto_delegates_to_detect_when_origin_exists(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, override: str | None, expected: object
) -> None:
    _fake_remote(monkeypatch, present=True)
    seen: list[Path] = []

    def detect(repo: Path) -> object:
        seen.append(repo)
        return expected

    assert forgeconfig.select_forge(tmp_path, override, detect) is expected
    assert seen == [tmp_path]


@pytest.mark.parametrize("override", ["auto", None])
def test_auto_with_no_remote_returns_none(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, override: str | None
) -> None:
    _fake_remote(monkeypatch, present=False)
    assert forgeconfig.select_forge(tmp_path, override, _unreachable_detect) is None


def test_auto_with_a_plain_tmp_dir_returns_none(tmp_path: Path) -> None:
    assert forgeconfig.select_forge(tmp_path, "auto", _unreachable_detect) is None


def test_stub_detect_returning_none_propagates(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    _fake_remote(monkeypatch, present=True)

    def detect(repo: Path) -> None:
        return None

    assert forgeconfig.select_forge(tmp_path, None, detect) is None


@pytest.mark.parametrize("override", ["bitbucket", "", "GitHub", "AUTO"])
def test_unknown_override_raises_value_error(tmp_path: Path, override: str) -> None:
    with pytest.raises(ValueError, match="unknown forge"):
        forgeconfig.select_forge(tmp_path, override)


def test_git_remote_call_is_bounded(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    calls: list = []
    _fake_remote(monkeypatch, present=True, calls=calls)
    forgeconfig.select_forge(tmp_path, "auto", lambda repo: forge.GitHubForgeAdapter())
    argv, kwargs = calls[0]
    assert argv == ["git", "remote", "get-url", "origin"]
    assert kwargs["cwd"] == str(tmp_path)
    assert isinstance(kwargs["timeout"], (int, float))
    assert kwargs["timeout"] > 0


def test_git_failure_and_timeout_mean_no_remote(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    def timeout_run(argv: list[str], **kwargs: object) -> None:
        raise subprocess.TimeoutExpired(argv, kwargs["timeout"])

    monkeypatch.setattr(forgeconfig.subprocess, "run", timeout_run)
    assert forgeconfig.select_forge(tmp_path, "auto", _unreachable_detect) is None

    def missing_run(argv: list[str], **kwargs: object) -> None:
        raise FileNotFoundError("git")

    monkeypatch.setattr(forgeconfig.subprocess, "run", missing_run)
    assert forgeconfig.select_forge(tmp_path, "auto", _unreachable_detect) is None


def test_forge_name_uses_the_adapter_name() -> None:
    assert forgeconfig.forge_name(forge.GitHubForgeAdapter()) == "github"
    assert forgeconfig.forge_name(forge.GitLabForgeAdapter()) == "gitlab"


def test_forge_name_uses_a_duck_typed_name() -> None:
    class NamedAdapter:
        def name(self) -> str:
            return "codeberg"

    assert forgeconfig.forge_name(NamedAdapter()) == "codeberg"


def test_forge_name_falls_back_to_the_class_name() -> None:
    class BareAdapter:
        pass

    class OddAdapter:
        name = "github"

    assert forgeconfig.forge_name(BareAdapter()) == "BareAdapter"
    assert forgeconfig.forge_name(OddAdapter()) == "OddAdapter"


def test_forgeconfig_imports_no_engine() -> None:
    source = Path(forgeconfig.__file__).read_text(encoding="utf-8")
    targets: set[str] = set()
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Import):
            targets.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            base = node.module or ""
            targets.add(base)
            targets.update(f"{base}.{alias.name}" for alias in node.names)
    assert not [target for target in targets if "engine" in target.split(".")]
