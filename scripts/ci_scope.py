"""Classify a CI change set as code, prose-only, or undetermined.

The `scope` job of `.github/workflows/ci.yml` runs this module, and
:func:`prose_paths` is the single source that `.github/workflows/docs.yml`
triggers on - that workflow's `paths:` list is a literal copy, because a GitHub
path filter cannot call a script, and it is pinned to this tuple by
tests/unit/test_ci_scope.py. A push is the only cost-optimised event: a pull
request and a manual run report `code=true`, a tag push reports neither, and a
change set that cannot be established reports `code=true` so an unknown change
set never skips the matrix.

Every change set is measured with `git diff --no-renames`, so a rename is a
delete plus an add and a shipping path can never hide behind a move into prose.
The CLI prints `code=` and `prose=` on stdout and appends them to the file named
by `--output` (GitHub's `$GITHUB_OUTPUT`); with no flags it reads `EVENT_NAME`,
`REF_NAME`, `BEFORE_SHA`, `HEAD_SHA`, `DEFAULT_BRANCH` and `GITHUB_OUTPUT` from
the environment, which is what the `scope` step exports. `--file` classifies an
explicit path list instead of asking git, so the same answers can be checked
without a repository.
"""

from __future__ import annotations

import argparse
import os
import subprocess
import sys
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path


def git_timeout() -> float:
    """The git budget used by the scope job, which runs without the package installed."""
    raw = os.environ.get("TEAMWORK_GIT_TIMEOUT", "").strip()
    try:
        limit = float(raw)
    except ValueError:
        return 120.0
    return limit if limit > 0 and limit != float("inf") else 120.0


PROSE_PATHS = (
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
PROSE_DIRECTORIES = tuple(path[: -len("**")] for path in PROSE_PATHS if path.endswith("/**"))
PROSE_FILES = tuple(path for path in PROSE_PATHS if not path.endswith("/**"))
DEFAULT_BRANCH = "main"
FULL_SUITE_TRIGGERS = (
    "src/teamwork/engine.py",
    "src/teamwork/config.py",
    "src/teamwork/records.py",
    "src/teamwork/lanes.py",
    "src/teamwork/cli.py",
    "src/teamwork/io.py",
    "src/teamwork/layout.py",
    "src/teamwork/policy.py",
    "src/teamwork/grades.py",
    "src/teamwork/sandbox.py",
    "src/teamwork/__init__.py",
    "pyproject.toml",
    "tests/conftest.py",
    ".github/workflows/ci.yml",
)


@dataclass(frozen=True)
class Scope:
    """One classification: the two gate answers, the files seen and the reason."""

    code: bool
    prose: bool
    files: tuple[str, ...] | None = None
    reason: str = ""
    undetermined: bool = False


def prose_paths() -> tuple[str, ...]:
    """The prose/media set, as the globs `docs.yml` must trigger on."""
    return PROSE_PATHS


def is_prose(path: str) -> bool:
    """True when `path` belongs to the prose/media set."""
    return path.startswith(PROSE_DIRECTORIES) or path in PROSE_FILES


def classify_files(files: Sequence[str]) -> Scope:
    """Classify one measured change set, path by path."""
    paths = tuple(path for path in files if path)
    if not paths:
        return Scope(code=False, prose=False, files=paths, reason="empty change set")
    if all(is_prose(path) for path in paths):
        return Scope(code=False, prose=True, files=paths, reason="prose-only change set")
    return Scope(code=True, prose=False, files=paths, reason="shipping change set")


def _git(repo: Path, *args: str) -> str | None:
    result = subprocess.run(
        ["git", "-C", str(repo), *args],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
        timeout=git_timeout(),
    )
    if result.returncode != 0:
        return None
    return result.stdout.strip()


def _resolves(repo: Path, revision: str) -> bool:
    if not revision:
        return False
    return _git(repo, "rev-parse", "--verify", "-q", f"{revision}^{{commit}}") is not None


def _diff_paths(repo: Path, before: str, head: str) -> tuple[str, ...] | None:
    output = _git(repo, "diff", "--no-renames", "--name-only", before, head)
    if output is None:
        return None
    return tuple(line for line in output.splitlines() if line)


def _root_paths(repo: Path, head: str) -> tuple[str, ...] | None:
    output = _git(
        repo, "diff-tree", "--root", "--no-renames", "--no-commit-id", "--name-only", "-r", head
    )
    if output is None:
        return None
    return tuple(line for line in output.splitlines() if line)


def _change_set(
    repo: Path, before: str, head: str, default_branch: str
) -> tuple[tuple[str, ...] | None, str]:
    if _resolves(repo, before):
        paths = _diff_paths(repo, before, head)
        if paths is not None:
            return paths, "before..head"

    base = ""
    candidates = (f"origin/{default_branch}" if default_branch else "", "origin/HEAD")
    for candidate in candidates:
        if not candidate or not _resolves(repo, candidate):
            continue
        merge_base = _git(repo, "merge-base", head, candidate)
        if merge_base:
            base = merge_base
            break

    if base and base != head:
        paths = _diff_paths(repo, base, head)
        if paths:
            return paths, "merge-base..head"
        return None, "empty change set from the merge base"

    if not _resolves(repo, f"{head}^"):
        paths = _root_paths(repo, head)
        if paths:
            return paths, "root commit"
        return None, "empty root commit"

    return None, "pre-push state unavailable"


def classify(
    *,
    event: str = "push",
    ref: str = "",
    before: str = "",
    head: str = "",
    default_branch: str = DEFAULT_BRANCH,
    files: Sequence[str] | None = None,
    repo: Path = Path("."),
) -> Scope:
    """Classify one CI event, from an explicit file list or from git."""
    if event != "push":
        return Scope(code=True, prose=False, reason=f"{event} runs every job")
    if ref.startswith("refs/tags/"):
        return Scope(code=False, prose=False, reason="tag push runs the tag-sensitive jobs only")
    if files is not None:
        return classify_files(files)

    resolved_head = head or (_git(repo, "rev-parse", "HEAD") or "")
    if not resolved_head:
        return Scope(code=True, prose=False, reason="no head revision", undetermined=True)

    paths, reason = _change_set(repo, before, resolved_head, default_branch)
    if paths is None:
        return Scope(code=True, prose=False, reason=reason, undetermined=True)

    scope = classify_files(paths)
    return Scope(
        code=scope.code,
        prose=scope.prose,
        files=scope.files,
        reason=f"{reason}: {scope.reason}",
    )


def local_change_set(repo: Path, base: str = DEFAULT_BRANCH) -> tuple[str, ...] | None:
    """The change set of this checkout against ``base``, uncommitted work included.

    ``git diff <merge-base>`` compares the fork point to the *working tree*, so one
    call covers the branch's commits and anything already tracked and edited. It
    does **not** list a path git has never seen, so a new source file that has not
    been staged yet would read as no change at all and a scope-aware gate would
    skip the suite exactly when the first file of a new module appears. The
    untracked set is therefore unioned in from ``git ls-files --others``, which
    honours ``.gitignore`` so scratch and build output still do not count.

    A checkout that cannot name a base reports ``None``, and the caller treats an
    unknown change set as code so a gate is never skipped by a broken measurement.
    """
    base_ref = base
    if not _resolves(repo, base_ref):
        for candidate in (f"origin/{base}", "origin/HEAD"):
            if _resolves(repo, candidate):
                base_ref = candidate
                break
        else:
            return None
    merge_base = _git(repo, "merge-base", "HEAD", base_ref)
    if not merge_base:
        return None
    output = _git(repo, "diff", "--no-renames", "--name-only", merge_base)
    if output is None:
        return None
    untracked = _git(repo, "ls-files", "--others", "--exclude-standard")
    if untracked is None:
        return None
    paths = [line for line in output.splitlines() if line]
    paths += [line for line in untracked.splitlines() if line]
    return tuple(dict.fromkeys(paths))


def classify_local(repo: Path = Path("."), base: str = DEFAULT_BRANCH) -> Scope:
    """Classify this checkout's own change set, for a local gate rather than CI."""
    paths = local_change_set(repo, base)
    if paths is None:
        return Scope(
            code=True,
            prose=False,
            reason="no base to diff against: the change set is unknown, so run the gate",
            undetermined=True,
        )
    scope = classify_files(paths)
    return Scope(code=scope.code, prose=scope.prose, files=scope.files, reason=scope.reason)


def _boolean(value: bool) -> str:
    return "true" if value else "false"


def _matching_tests(stem: str, repo: Path) -> list[str]:
    tests_dir = repo / "tests"
    if not tests_dir.is_dir():
        return []
    key = stem.lower()
    matched: list[str] = []
    for path in sorted(tests_dir.rglob("test_*.py")):
        if key in path.stem.lower():
            matched.append(path.relative_to(repo).as_posix())
    return matched


def select_tests(files: Sequence[str] | None, repo: Path = Path(".")) -> tuple[str, ...]:
    """Map changed paths to impacted pytest targets, falling back fail-closed to ('tests',)."""
    if files is None:
        return ("tests",)
    paths = [path.strip() for path in files if path and path.strip()]
    if not paths:
        return ()
    if all(is_prose(path) for path in paths):
        return ()
    selected: list[str] = []
    for path in paths:
        if is_prose(path):
            continue
        if path in FULL_SUITE_TRIGGERS:
            return ("tests",)
        if (
            path.startswith("tests/")
            and path.endswith(".py")
            and Path(path).name.startswith("test_")
        ):
            if (repo / path).is_file():
                selected.append(path)
                continue
            return ("tests",)
        if (path.startswith("src/teamwork/") or path.startswith("scripts/")) and path.endswith(
            ".py"
        ):
            stem = Path(path).stem
            if stem == "__init__" or stem == "__main__":
                return ("tests",)
            hits = _matching_tests(stem, repo)
            if not hits:
                return ("tests",)
            selected.extend(hits)
            continue
        return ("tests",)
    return tuple(dict.fromkeys(selected))


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Classify a CI change set and print code=/prose= for the job guards."
    )
    parser.add_argument("--event", default=os.environ.get("EVENT_NAME", "push"))
    parser.add_argument("--ref", default=os.environ.get("REF_NAME", ""))
    parser.add_argument("--before", default=os.environ.get("BEFORE_SHA", ""))
    parser.add_argument("--head", default=os.environ.get("HEAD_SHA", ""))
    parser.add_argument(
        "--default-branch", default=os.environ.get("DEFAULT_BRANCH", DEFAULT_BRANCH)
    )
    parser.add_argument(
        "--file",
        dest="files",
        action="append",
        metavar="PATH",
        help="classify this explicit path (repeatable); git is not consulted",
    )
    parser.add_argument(
        "--output",
        default=os.environ.get("GITHUB_OUTPUT", ""),
        metavar="PATH",
        help="append code= and prose= to this step output file",
    )
    parser.add_argument("--repo", default=".", metavar="PATH")
    parser.add_argument(
        "--local",
        action="store_true",
        help="classify this checkout against its base, uncommitted work included",
    )
    parser.add_argument(
        "--tests",
        action="store_true",
        help="print impacted pytest targets for the change set instead of code=/prose=",
    )
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    repo = Path(args.repo)
    scope = (
        classify_local(repo, args.default_branch)
        if args.local
        else classify(
            event=args.event,
            ref=args.ref,
            before=args.before,
            head=args.head,
            default_branch=args.default_branch,
            files=args.files,
            repo=repo,
        )
    )
    if args.tests:
        targets = select_tests(scope.files, repo)
        if targets:
            sys.stdout.write("\n".join(targets) + "\n")
        return 0
    if scope.files:
        print(f"scope: changed -> {' '.join(scope.files)}")
    print(f"scope: {scope.reason}")
    lines = f"code={_boolean(scope.code)}\nprose={_boolean(scope.prose)}\n"
    sys.stdout.write(lines)
    if args.output:
        with Path(args.output).open("a", encoding="utf-8", newline="\n") as sink:
            sink.write(lines)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
