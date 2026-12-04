"""Unit: the CI scope classifier's prose set, gate answers and CLI surface.

`scripts/ci_scope.py` decides whether the five-lane test matrix runs, so every
branch of that decision is pinned here: prose-only, shipping, mixed, empty, an
undetermined change set, a tag push and a non-push event. The `docs.yml` trigger
list is pinned to the classifier's own :func:`prose_paths`, and the workflow is
pinned to running the module instead of carrying a second copy of the logic.

Owner: team-leader. Task: T-0001.
"""

from __future__ import annotations

import importlib.util
import re
import subprocess
import sys
from pathlib import Path
from types import ModuleType

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
SCRIPT = REPO_ROOT / "scripts" / "ci_scope.py"
CI_WORKFLOW = REPO_ROOT / ".github" / "workflows" / "ci.yml"
DOCS_WORKFLOW = REPO_ROOT / ".github" / "workflows" / "docs.yml"

EXPECTED_PROSE_PATHS = (
    "docs/**",
    "README.md",
    "CHANGELOG.md",
    "CONTRIBUTING.md",
    "SECURITY.md",
    "CODE_OF_CONDUCT.md",
    "CITATION.cff",
    "LICENSE",
    "AGENTS.md",
    "assets/**",
    "mkdocs.yml",
)


def _load(path: Path, name: str) -> ModuleType:
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec is not None and spec.loader is not None, f"cannot load {path}"
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


CI_SCOPE = _load(SCRIPT, "ci_scope_under_test")


def docs_trigger_paths() -> tuple[str, ...]:
    """The literal `paths:` entries under `push:` in docs.yml."""
    lines = DOCS_WORKFLOW.read_text(encoding="utf-8").splitlines()
    start = next((i for i, line in enumerate(lines) if line.strip() == "paths:"), None)
    assert start is not None, "docs.yml has no `paths:` trigger list"
    key_indent = len(lines[start]) - len(lines[start].lstrip())
    markers: list[str] = []
    for line in lines[start + 1 :]:
        stripped = line.strip()
        if not stripped:
            continue
        if len(line) - len(line.lstrip()) <= key_indent:
            break
        if not stripped.startswith("- "):
            break
        markers.append(stripped[2:].strip().strip('"').strip("'"))
    assert markers, "docs.yml has an empty `paths:` trigger list"
    return tuple(markers)


def cli(*args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, str(SCRIPT), *args],
        capture_output=True,
        text=True,
        check=False,
    )


def test_prose_paths_are_the_documented_set() -> None:
    assert CI_SCOPE.prose_paths() == EXPECTED_PROSE_PATHS


@pytest.mark.parametrize(
    "path",
    (
        "docs/guide/ci.md",
        "docs/index.md",
        "assets/logo.svg",
        "README.md",
        "CHANGELOG.md",
        "CONTRIBUTING.md",
        "SECURITY.md",
        "CODE_OF_CONDUCT.md",
        "CITATION.cff",
        "LICENSE",
        "AGENTS.md",
        "mkdocs.yml",
    ),
)
def test_is_prose_accepts_the_prose_set(path: str) -> None:
    assert CI_SCOPE.is_prose(path) is True


@pytest.mark.parametrize(
    "path",
    (
        "docs",
        "docs-notes/page.md",
        "assets2/logo.svg",
        "README.md.bak",
        "LICENSE.md",
        "NOTICE",
        "SKILL.md",
        "AGENTS.template.md",
        "src/teamwork/cli.py",
        "scripts/teamwork.py",
        ".github/workflows/ci.yml",
        "tests/unit/test_ci_scope.py",
        "Makefile",
        "pyproject.toml",
    ),
)
def test_is_prose_rejects_near_misses_and_shipping_paths(path: str) -> None:
    assert CI_SCOPE.is_prose(path) is False


def test_a_prose_only_change_set_is_not_code() -> None:
    scope = CI_SCOPE.classify_files(("docs/guide/ci.md", "README.md", "assets/logo.svg"))

    assert (scope.code, scope.prose) == (False, True)


def test_a_shipping_change_set_is_code() -> None:
    scope = CI_SCOPE.classify_files(("src/teamwork/cli.py", "docs/guide/ci.md"))

    assert (scope.code, scope.prose) == (True, False)


def test_a_mixed_change_set_is_code_even_when_prose_is_the_majority() -> None:
    scope = CI_SCOPE.classify_files(("docs/a.md", "README.md", "scripts/ci_scope.py"))

    assert (scope.code, scope.prose) == (True, False)


def test_an_empty_change_set_is_neither_code_nor_prose() -> None:
    scope = CI_SCOPE.classify_files(())

    assert (scope.code, scope.prose) == (False, False)


def test_an_undetermined_change_set_is_code() -> None:
    scope = CI_SCOPE.classify(repo=Path("/nonexistent/ci-scope-probe"))

    assert (scope.code, scope.prose) == (True, False)
    assert scope.undetermined is True


def test_a_non_push_event_runs_every_job() -> None:
    scope = CI_SCOPE.classify(event="pull_request", files=["docs/guide/ci.md"])

    assert (scope.code, scope.prose) == (True, False)


def test_a_tag_push_runs_only_the_tag_sensitive_jobs() -> None:
    scope = CI_SCOPE.classify(
        event="push",
        ref="refs/tags/v1.2.3",
        files=["docs/guide/ci.md"],
    )

    assert (scope.code, scope.prose) == (False, False)


def test_an_explicit_file_list_does_not_touch_git() -> None:
    scope = CI_SCOPE.classify(files=["src/teamwork/cli.py"], repo=Path("/nonexistent"))

    assert (scope.code, scope.prose) == (True, False)
    assert scope.files == ("src/teamwork/cli.py",)


def _git(cwd: Path, *args: str) -> None:
    subprocess.run(
        ["git", "-c", "user.name=T", "-c", "user.email=t@example.com", *args],
        cwd=str(cwd),
        check=True,
        capture_output=True,
        text=True,
    )


def _repo(tmp_path: Path) -> Path:
    """A repository whose `main` is one empty commit, so `--local` has a base."""
    repo = tmp_path / "repo"
    repo.mkdir()
    _git(repo, "init", "-q", "-b", "main")
    _git(repo, "commit", "-q", "--allow-empty", "-m", "base")
    return repo


def test_an_untracked_source_file_is_a_code_change(tmp_path: Path) -> None:
    """A path git has never seen still ships: `git diff <base>` alone omits it.

    Before this, a checkout whose only change was a brand-new source file reported
    an empty change set, so the scope-aware author gate took its skip branch and
    ran no unit tests exactly when the first file of a new module appeared.
    """
    repo = _repo(tmp_path)
    (repo / "src" / "pkg").mkdir(parents=True)
    (repo / "src" / "pkg" / "new_code.py").write_text("VALUE = 1\n", encoding="utf-8")

    scope = CI_SCOPE.classify_local(repo)

    assert scope.files == ("src/pkg/new_code.py",), scope.reason
    assert (scope.code, scope.prose) == (True, False), scope.reason


def test_an_untracked_scratch_file_is_ignored_and_still_skips(tmp_path: Path) -> None:
    """`--others --exclude-standard` honours .gitignore, so scratch is not a change."""
    repo = _repo(tmp_path)
    (repo / ".gitignore").write_text("Scratch/\n", encoding="utf-8")
    _git(repo, "add", ".gitignore")
    _git(repo, "commit", "-q", "-m", "ignore")
    (repo / "Scratch").mkdir()
    (repo / "Scratch" / "note.tmp").write_text("x\n", encoding="utf-8")

    scope = CI_SCOPE.classify_local(repo)

    assert "Scratch/note.tmp" not in (scope.files or ()), scope.reason
    assert (scope.code, scope.prose) == (False, False), scope.reason


def test_an_unknown_base_fails_closed_to_code(tmp_path: Path) -> None:
    """No base to diff against means the change set is unknown, so the gate runs."""
    repo = tmp_path / "empty"
    repo.mkdir()
    _git(repo, "init", "-q", "-b", "trunk")

    scope = CI_SCOPE.classify_local(repo, "main")

    assert scope.code is True and scope.undetermined is True, scope.reason


def test_docs_trigger_list_is_the_classifier_prose_set() -> None:
    assert docs_trigger_paths() == CI_SCOPE.prose_paths(), (
        "docs.yml's `paths:` list and scripts/ci_scope.py::PROSE_PATHS disagree; "
        "a path in one list and not the other is a hole in one of the two gates"
    )


def test_ci_runs_the_module_instead_of_carrying_a_second_copy() -> None:
    text = CI_WORKFLOW.read_text(encoding="utf-8")

    assert "python scripts/ci_scope.py" in text, "the scope step does not run the module"
    assert "PROSE=" not in text, "ci.yml still carries an inline prose regex"
    assert "UNDETERMINED=" not in text, "ci.yml still carries the inline classifier"


def test_the_cli_prints_code_and_prose_for_a_prose_path() -> None:
    result = cli("--file", "docs/guide/ci.md")

    assert result.returncode == 0, result.stderr
    assert "code=false" in result.stdout.splitlines()
    assert "prose=true" in result.stdout.splitlines()


def test_the_cli_prints_code_and_prose_for_a_shipping_path() -> None:
    result = cli("--file", "scripts/ci_scope.py")

    assert result.returncode == 0, result.stderr
    assert "code=true" in result.stdout.splitlines()
    assert "prose=false" in result.stdout.splitlines()


def test_the_cli_appends_the_two_answers_to_the_step_output(tmp_path: Path) -> None:
    sink = tmp_path / "github-output.txt"
    sink.write_text("", encoding="utf-8")

    result = cli("--file", "README.md", "--output", str(sink))

    assert result.returncode == 0, result.stderr
    assert sink.read_text(encoding="utf-8").splitlines() == ["code=false", "prose=true"]


def scope_step_flags() -> list[str]:
    """Every long flag the `scope` job's run line passes to the classifier."""
    lines = CI_WORKFLOW.read_text(encoding="utf-8").splitlines()
    command = [
        line for line in lines if line.strip().startswith("run:") and "scripts/ci_scope.py" in line
    ]
    assert command, "ci.yml no longer runs scripts/ci_scope.py in a run: line"
    return sorted({flag for line in command for flag in re.findall(r"--[a-z][a-z0-9-]+", line)})


def test_the_workflow_publishes_the_answers_to_the_step_output() -> None:
    assert "--output" in scope_step_flags(), (
        'the scope step must pass --output "${GITHUB_OUTPUT}", or the job publishes no outputs'
    )


def test_every_flag_the_workflow_passes_is_documented() -> None:
    flags = scope_step_flags()
    assert flags, "the scope step passes no flags - the scan is blind"
    help_text = cli("--help").stdout

    undocumented = [flag for flag in flags if flag not in help_text]
    assert undocumented == [], (
        f"ci.yml passes flags the classifier does not document: {undocumented}"
    )


def test_select_tests_maps_localized_module_to_matching_tests() -> None:
    targets = CI_SCOPE.select_tests(["src/teamwork/memorypack.py"], REPO_ROOT)
    assert targets
    assert targets != ("tests",)
    assert any("memorypack" in path for path in targets)


def test_select_tests_returns_empty_for_prose_only() -> None:
    assert CI_SCOPE.select_tests(["README.md", "docs/guide/ci.md"], REPO_ROOT) == ()


def test_select_tests_keeps_a_changed_integration_test() -> None:
    """The local gate must run the changed integration file, not only unit tests (T-0007)."""
    changed = "tests/integration/test_workspace_flow.py"
    assert CI_SCOPE.select_tests([changed], REPO_ROOT) == (changed,)


def test_select_tests_falls_back_fail_closed_on_core_or_unknown_files() -> None:
    assert CI_SCOPE.select_tests(["src/teamwork/engine.py"], REPO_ROOT) == ("tests",)
    assert CI_SCOPE.select_tests([".github/workflows/ci.yml"], REPO_ROOT) == ("tests",)
    assert CI_SCOPE.select_tests(["unknown_root_file.toml"], REPO_ROOT) == ("tests",)
    assert CI_SCOPE.select_tests(None, REPO_ROOT) == ("tests",)


def test_cli_tests_flag_prints_impacted_targets() -> None:
    result = cli("--tests", "--repo", str(REPO_ROOT), "--file", "scripts/ci_scope.py")
    assert result.returncode == 0, result.stderr
    lines = [line for line in result.stdout.splitlines() if line]
    assert "tests/unit/test_ci_scope.py" in lines
