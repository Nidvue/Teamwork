"""Workspace hygiene: no unnecessary comments, no temp or stale debris.

Every agent must keep the tree clean and organised (see the NO COMMENTS and CLEAN
WORKING TREE rules in ``templates/AGENTS.md`` and the Working clean section of
every role charter). These checks make the rule enforceable instead of aspirational.
"""

from __future__ import annotations

import ast
import io
import re
import subprocess
import tokenize
from pathlib import Path

import pytest

TEMP_PATTERNS = (
    "*.orig",
    "*.rej",
    "*.bak",
    "*.tmp",
    "*.temp",
    "*~",
    "*.log",
    "*.swp",
    ".DS_Store",
    "Thumbs.db",
    "*.pyc",
    "*.pyo",
)

STRAY_NAMES = re.compile(
    r"^(?:untitled|draft|tmp|temp|scratch|wip|copy|old|new|backup)\b.*\.\w+$", re.IGNORECASE
)

DIRECTIVE = re.compile(
    r"^(?:type:\s*ignore|noqa|pragma:|nosec|pyright:|ruff:|mypy:|"
    r"isort:|fmt:\s*(?:on|off)|fmt:|noqa\b)"
)

ROOT_ALLOWLIST = {
    ".agents",
    ".dockerignore",
    ".editorconfig",
    ".env.example",
    ".git",
    ".github",
    ".gitattributes",
    ".gitignore",
    ".mailmap",
    ".mypy_cache",
    ".pi",
    ".pytest_cache",
    ".ruff_cache",
    ".tw",
    ".venv",
    "AGENTS.md",
    "CHANGELOG.md",
    "CITATION.cff",
    "CODE_OF_CONDUCT.md",
    "CONTRIBUTING.md",
    "Dockerfile",
    "Dockerfile.agent",
    "LICENSE",
    "Makefile",
    "README.md",
    "SECURITY.md",
    "SKILL.md",
    "assets",
    "build",
    "dist",
    "docker-compose.yml",
    "docs",
    "extensions",
    "mkdocs.yml",
    "plugins",
    "pyproject.toml",
    "references",
    "release-exceptions.json",
    "release-redactions.json",
    "roles",
    "scripts",
    "site",
    "skills",
    "src",
    "teamwork.config.json",
    "templates",
    "NOTICE",
    "tests",
    "reports",
    "coverage",
}

ROOT_ALLOWLIST_REASONS = {
    ".env.example": (
        "M47 committed placeholder-only environment template from P-0016 / D-20261130-CEO-3"
    ),
    "teamwork.config.json": (
        "Architecture.md section 19.3 / D-20261102-Architect-ADR: config externalisation"
    ),
    ".dockerignore": ("M50/B4 non-root container build context from P-0018 / D-20261130-CEO-3"),
    "Dockerfile": ("M50/B4 non-root container image build from P-0018 / D-20261130-CEO-3"),
    "Dockerfile.agent": (
        "agent-container image for the Phase 4 agent plane; the one-time provider "
        "login is a team-local volume, never baked in (D-20261206-CEO-3)"
    ),
    "docker-compose.yml": (
        "M50/B4 non-root container loopback deployment from P-0018 / D-20261130-CEO-3"
    ),
}

CONTAINER_ROOT_ENTRIES = (".dockerignore", "Dockerfile", "docker-compose.yml")


def test_container_root_entries_are_justified() -> None:
    """M50/B4's non-root container artifacts are allowlisted with a pinned origin."""
    for name in CONTAINER_ROOT_ENTRIES:
        assert name in ROOT_ALLOWLIST, name
        reason = ROOT_ALLOWLIST_REASONS[name]
        assert "M50/B4" in reason and "non-root container" in reason, (name, reason)
        assert "P-0018" in reason and "D-20261130-CEO-3" in reason, (name, reason)


def test_repo_config_root_entry_names_its_frozen_interface() -> None:
    assert set(ROOT_ALLOWLIST_REASONS) <= ROOT_ALLOWLIST
    reason = ROOT_ALLOWLIST_REASONS["teamwork.config.json"]
    assert "19.3" in reason and "D-20261102-Architect-ADR" in reason


def test_env_example_root_entry_names_its_m47_origin() -> None:
    assert set(ROOT_ALLOWLIST_REASONS) <= ROOT_ALLOWLIST
    reason = ROOT_ALLOWLIST_REASONS[".env.example"]
    assert "M47" in reason and "P-0016" in reason and "D-20261130-CEO-3" in reason


@pytest.fixture(scope="module")
def root() -> Path:
    return Path(__file__).resolve().parents[2]


def tracked(root: Path) -> list[str]:
    result = subprocess.run(["git", "ls-files"], cwd=root, capture_output=True, text=True)
    assert result.returncode == 0, result.stderr
    return [line for line in result.stdout.splitlines() if line]


def attributes(root: Path, name: str, paths: list[str]) -> dict[str, str]:
    result = subprocess.run(
        ["git", "check-attr", name, "--", *paths],
        cwd=root,
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0, result.stderr
    values = {}
    for line in result.stdout.splitlines():
        path, _, value = line.split(": ", 2)
        values[path] = value
    return values


def test_no_temp_or_stale_files_are_tracked(root):
    offenders = []
    for rel in tracked(root):
        name = Path(rel).name
        if any(Path(rel).match(pattern) for pattern in TEMP_PATTERNS):
            offenders.append(rel)
        elif STRAY_NAMES.match(name):
            offenders.append(rel)
    assert offenders == [], f"temp/stale files are tracked: {offenders}"


def unexpected_root_entries(root: Path) -> list[str]:
    unexpected = []
    for entry in sorted(root.iterdir()):
        name = entry.name
        if name in ROOT_ALLOWLIST or name.endswith(".egg-info"):
            continue
        ignored = (
            subprocess.run(
                ["git", "check-ignore", "-q", name], cwd=root, capture_output=True
            ).returncode
            == 0
        )
        if not ignored:
            unexpected.append(name)
    return unexpected


def test_repository_root_contains_only_expected_entries(root):
    """Committed debris is the defect; gitignored build/CI output is expected.

    The CI test job writes ``reports/`` for the junit and coverage artefacts, so
    an entry that ``git check-ignore`` matches is not a hygiene failure.
    """
    unexpected = unexpected_root_entries(root)
    assert unexpected == [], f"unexpected entries in the repository root: {unexpected}"


def test_a_genuine_stray_root_file_is_still_rejected(tmp_path: Path) -> None:
    """Allowlisting the container artifacts does not open the root to debris."""
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True)
    stray = "stray-root-artifact.txt"
    (tmp_path / stray).write_text("debris\n", encoding="utf-8")
    assert unexpected_root_entries(tmp_path) == [stray]


def test_no_editor_or_os_noise_on_disk(root):
    """Not just tracked: nothing obvious may be lying around untracked either."""
    skip = {
        ".git",
        ".pi",
        ".tw",
        ".venv",
        "site",
        "dist",
        "build",
        "__pycache__",
        ".mypy_cache",
        ".pytest_cache",
        ".ruff_cache",
    }
    offenders = []
    for path in root.rglob("*"):
        if any(part in skip for part in path.parts):
            continue
        if path.is_file() and (
            path.name.endswith(".orig")
            or path.name.endswith(".rej")
            or path.name.endswith("~")
            or path.name == ".DS_Store"
        ):
            offenders.append(str(path.relative_to(root)))
    assert offenders == [], f"editor/OS noise present: {offenders}"


def test_assets_review_as_text_only_where_they_are_text(root):
    """An SVG change must review as a diff; a PNG change must stay binary (T-0008).

    ``docs/assets/*`` carried ``-diff``, so a banner or icon edit reviewed as
    "Binary files differ" and a Reviewer had to reach for ``git diff --text``. An
    SVG is text and must render; a PNG is genuinely binary, and forcing it through
    a text diff would be a lie about the file.
    """
    assets = [rel for rel in tracked(root) if rel.startswith("docs/assets/")]
    svgs = [rel for rel in assets if rel.endswith(".svg")]
    rasters = [rel for rel in assets if rel.endswith(".png")]
    assert svgs, "expected at least one tracked SVG under docs/assets"
    assert rasters, "expected at least one tracked PNG under docs/assets"

    values = attributes(root, "diff", svgs + rasters)
    text_reviewed = {rel: values[rel] for rel in svgs if values[rel] != "set"}
    assert text_reviewed == {}, f"SVG assets must diff as text: {text_reviewed}"
    binary_reviewed = {rel: values[rel] for rel in rasters if values[rel] != "unset"}
    assert binary_reviewed == {}, f"PNG assets must stay binary: {binary_reviewed}"


def _commented_out_code(path: Path) -> list[tuple[int, str]]:
    """Comment lines whose body is a real Python statement (not a directive)."""
    found: list[tuple[int, str]] = []
    try:
        tokens = tokenize.generate_tokens(io.StringIO(path.read_text(encoding="utf-8")).readline)
    except (tokenize.TokenError, IndentationError):
        return found
    code_nodes = (
        ast.Assign,
        ast.AugAssign,
        ast.AnnAssign,
        ast.If,
        ast.For,
        ast.While,
        ast.Try,
        ast.With,
        ast.Return,
        ast.Import,
        ast.ImportFrom,
        ast.FunctionDef,
        ast.ClassDef,
        ast.Delete,
        ast.Raise,
    )
    for token in tokens:
        if token.type != tokenize.COMMENT:
            continue
        body = token.string.lstrip("#").strip()
        if len(body) < 8 or DIRECTIVE.match(body):
            continue
        try:
            tree = ast.parse(body)
        except SyntaxError:
            continue
        if not tree.body:
            continue
        node = tree.body[0]
        if isinstance(node, code_nodes):
            found.append((token.start[0], body[:80]))
        elif isinstance(node, ast.Expr) and isinstance(node.value, ast.Call):
            found.append((token.start[0], body[:80]))
    return found


def test_no_commented_out_code_in_shipped_python(root):
    offenders = {}
    for base in (root / "src" / "teamwork", root / "scripts"):
        for path in sorted(base.rglob("*.py")):
            hits = _commented_out_code(path)
            if hits:
                offenders[str(path.relative_to(root))] = hits
    assert offenders == {}, f"commented-out code: {offenders}"


def test_no_unowned_todo_markers(root):
    """An actionable marker must name a tracked task, or it does not exist.

    Only *comments that begin with* the marker count: a marker inside a string is
    data, and a comment that merely mentions markers is describing a rule, not
    filing work.
    """
    marker = re.compile(r"^\s*(TODO|FIXME|XXX|HACK)\b")
    owned = re.compile(r"^\s*(TODO|FIXME|XXX|HACK)\(T-\d+\)")
    offenders = []
    for base in (root / "src", root / "scripts", root / "tests"):
        for path in sorted(base.rglob("*.py")):
            try:
                tokens = tokenize.generate_tokens(
                    io.StringIO(path.read_text(encoding="utf-8")).readline
                )
            except (tokenize.TokenError, IndentationError):
                continue
            for token in tokens:
                if token.type != tokenize.COMMENT:
                    continue
                body = token.string.lstrip("#")
                if marker.match(body) and not owned.match(body):
                    offenders.append(f"{path.relative_to(root)}:{token.start[0]}")
    assert offenders == [], f"unowned TODO/FIXME markers: {offenders}"


def test_every_role_charter_documents_working_clean(root):
    for path in sorted((root / "roles").glob("*.md")):
        text = path.read_text(encoding="utf-8")
        assert "### Working clean (all roles)" in text, path.name
        assert "No comments:" in text, path.name
        assert "Working tree:" in text, path.name


def test_the_all_roles_blocks_have_one_home(root):
    """Three blocks are identical for every role, so they are written once.

    Copying them into fifteen charters cost 47 kB of always-on budget and drifted:
    the reviewer charter already carried a 1.5 kB variant. The charter keeps the
    rule and the pointer; `references/AllRoles.md` keeps the full text.
    """
    canonical = (root / "references" / "AllRoles.md").read_text(encoding="utf-8")
    for heading in (
        "Working clean (all roles)",
        "Code standards (all roles)",
        "Your model (all roles)",
    ):
        assert heading in canonical, heading
    for phrase in ("canonical formatter and linter", "Never hand-format", "Working tree:"):
        assert phrase in canonical, phrase
    for path in sorted((root / "roles").glob("*.md")):
        text = path.read_text(encoding="utf-8")
        assert "references/AllRoles.md" in text, path.name
        assert text.count("scratch copies, superseded drafts") == 0, (
            f"{path.name} re-duplicates the all-roles block instead of pointing at it"
        )
        assert text.count("You run through the host's own LLM API") == 0, (
            f"{path.name} re-duplicates the model block instead of pointing at it"
        )


def test_agents_template_documents_comments_and_clean_tree(root):
    text = (root / "templates" / "AGENTS.md").read_text(encoding="utf-8")
    assert "**NO COMMENTS**" in text
    assert "**CLEAN WORKING TREE**" in text


def test_engineering_reference_documents_the_comments_policy(root):
    text = (root / "references" / "Engineering.md").read_text(encoding="utf-8")
    assert "### No comments - the code is the comment" in text
    assert "### Working tree - clean, structured, current" in text


def test_skill_documents_the_housekeeping_rule(root):
    text = (root / "SKILL.md").read_text(encoding="utf-8")
    assert "Everyone keeps the tree clean" in text


def test_generated_manifests_contain_no_machine_path(root):
    """The committed audit manifest must not leak the operator's home directory.

    CI's privacy job caught ``"project": "/home/<user>/..."`` inside
    docs/Team/AuditManifest.json after the first export.
    """
    manifest = root / "docs" / "Team" / "AuditManifest.json"
    if not manifest.exists():
        pytest.skip("no exported manifest yet")
    text = manifest.read_text(encoding="utf-8")
    for machine_path in ("/home/", "/Users/", "C:\\\\Users", "/tmp/"):
        assert machine_path not in text, machine_path
