"""Regression tests for M5 Wave 2B harness fixes, budget ceilings, and doc sync."""

from __future__ import annotations

from pathlib import Path

from teamwork import config, engine, harness

REPO_ROOT = Path(__file__).resolve().parents[2]
ROLE_BUDGET_HEADROOM = 20_000
MAX_ALWAYS_ON_M5 = config.DEFAULT_ALWAYS_ON_BUDGET_KB * 1024 - ROLE_BUDGET_HEADROOM


def _write(path: Path, text: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def _skill_doc(name: str, body: str) -> str:
    return f'---\nname: {name}\ndescription: "M5 lint probe skill"\n---\n# {name}\n\n{body}\n'


def _adopter_repo(root: Path, skill_name: str, skill_body: str) -> Path:
    _write(
        root / "AGENTS.md",
        f"<!-- BEGIN teamwork -->\n{skill_name}\n<!-- END teamwork -->\n",
    )
    _write(root / "SKILL.md", "# Skill\n")
    _write(
        root / ".agents" / "skills" / skill_name / "SKILL.md", _skill_doc(skill_name, skill_body)
    )
    return root


def test_harness_falls_back_to_bundled_skill_and_charters(tmp_path: Path, monkeypatch) -> None:
    bundle = tmp_path / "bundle"
    bundled_skill = _write(bundle / "SKILL.md", "S" * 123)
    bundled_role = _write(bundle / "roles" / "developer.md", "R" * 45)
    monkeypatch.setattr(config, "SKILL_DIR", bundle)
    monkeypatch.setattr(config, "ROLES_DIR", bundle / "roles")

    adopter = tmp_path / "adopter"
    _write(
        adopter / "AGENTS.md",
        "<!-- BEGIN teamwork -->\nrules\n<!-- END teamwork -->\n",
    )
    team_root = tmp_path / "team"
    harness.role_dir(team_root, "developer").mkdir(parents=True, exist_ok=True)
    _write(team_root / config.DIR_ROLES / "Developer" / config.F_SHORT, "")

    assert harness.charter_path(adopter, team_root, "developer") == bundled_role
    expected_base = (
        harness.managed_block_size(adopter / "AGENTS.md")
        + bundled_skill.stat().st_size
        + bundled_role.stat().st_size
    )
    assert harness.instance_always_on(adopter, team_root, "developer") == expected_base

    c1 = next(row for row in harness.collect(adopter, team_root) if row.component == "C1")
    assert c1.size == bundled_skill.stat().st_size

    repo_skill = _write(adopter / "SKILL.md", "X" * 17)
    repo_role = _write(adopter / "roles" / "developer.md", "Y" * 29)
    assert harness.charter_path(adopter, team_root, "developer") == repo_role
    assert harness.instance_always_on(adopter, team_root, "developer") == (
        harness.managed_block_size(adopter / "AGENTS.md")
        + repo_skill.stat().st_size
        + repo_role.stat().st_size
    )

    team_role = _write(
        harness.role_dir(team_root, "developer") / config.F_ROLE,
        "Z" * 11,
    )
    assert harness.charter_path(adopter, team_root, "developer") == team_role


def test_spec_scripts_counts_nested_commands_and_parsers(tmp_path: Path) -> None:
    assert harness.SPEC_SCRIPTS == "scripts/*.py + src/teamwork/**/*.py"
    repo = tmp_path / "repo"
    team_root = tmp_path / "team"
    team_root.mkdir()
    script_file = _write(repo / "scripts" / "teamwork.py", "a" * 10)
    top_file = _write(repo / "src" / "teamwork" / "engine.py", "b" * 20)
    cmd_file = _write(repo / "src" / "teamwork" / "commands" / "audit.py", "c" * 30)
    parser_file = _write(repo / "src" / "teamwork" / "parsers" / "model.py", "d" * 40)

    c7 = next(row for row in harness.collect(repo, team_root) if row.component == "C7")
    expected = sum(p.stat().st_size for p in (script_file, top_file, cmd_file, parser_file))
    assert c7.path == "scripts/*.py + src/teamwork/**/*.py"
    assert c7.size == expected


def test_lint_validates_bare_teamwork_commands_only_in_code(tmp_path: Path) -> None:
    prose_repo = _adopter_repo(
        tmp_path / "prose",
        "tw-prose-only",
        (
            "In plain prose teamwork nosuchcmd is ignored.\n"
            "Valid inline command: `teamwork ledger verify`.\n"
            "Non-CLI tokens: `myteamwork nosuchcmd`, `teamwork-agents install`, "
            "`teamwork.config.json`.\n"
        ),
    )
    findings, _stats = harness.lint(prose_repo, tmp_path / "no-team-a")
    assert findings == []

    inline_repo = _adopter_repo(
        tmp_path / "inline",
        "tw-bad-inline",
        "Run `teamwork nosuchinline` or `teamwork.py nosuchpy`.",
    )
    findings, _stats = harness.lint(inline_repo, tmp_path / "no-team-b")
    sub_details = [f.detail for f in findings if f.rule == harness.RULE_SUBCOMMAND]
    assert sub_details == [
        "`teamwork nosuchinline` is not a CLI subcommand",
        "`teamwork.py nosuchpy` is not a CLI subcommand",
    ]

    fence_repo = _adopter_repo(
        tmp_path / "fence",
        "tw-bad-fence",
        "```sh\nteamwork nosuchfence\n```\n~~~sh\nteamwork nosuchtilde\n~~~\n",
    )
    findings, _stats = harness.lint(fence_repo, tmp_path / "no-team-c")
    sub_details = [f.detail for f in findings if f.rule == harness.RULE_SUBCOMMAND]
    assert sub_details == [
        "`teamwork nosuchfence` is not a CLI subcommand",
        "`teamwork nosuchtilde` is not a CLI subcommand",
    ]


def test_always_on_budget_ceilings_and_headroom(cli, tmp_path: Path) -> None:
    assert (REPO_ROOT / "SKILL.md").stat().st_size <= 38_000
    assert (REPO_ROOT / "roles" / "reviewer.md").stat().st_size <= 14_500
    assert (REPO_ROOT / "roles" / "ceo.md").stat().st_size <= 13_500
    assert (REPO_ROOT / "roles" / "designer.md").stat().st_size <= 12_500
    assert MAX_ALWAYS_ON_M5 == 86_496

    agents_block = harness.managed_block_size(REPO_ROOT / "AGENTS.md")
    skill_bytes = (REPO_ROOT / "SKILL.md").stat().st_size
    charters = sorted((REPO_ROOT / "roles").glob("*.md"))
    assert len(charters) == 16
    for charter in charters:
        total = agents_block + skill_bytes + charter.stat().st_size
        assert total <= MAX_ALWAYS_ON_M5, (charter.stem, total, MAX_ALWAYS_ON_M5)

    project = tmp_path / "FullRoster"
    assert cli("--project", project, "init", "--roster", "full", "--no-git") == 0
    roots = [p for p in sorted(project.glob(".pi/*/*/*")) if (p / "Settings.json").is_file()]
    assert len(roots) == 1
    rows, cap, _src = harness.budget_rows(REPO_ROOT, roots[0], None)
    assert cap == 106_496
    assert len(rows) == 17
    for row in rows:
        assert row.always_on <= MAX_ALWAYS_ON_M5, tuple(row)
        assert not row.over, tuple(row)


def test_skill_uses_ttl_hours_and_doc_sync_fixes() -> None:
    skill = (REPO_ROOT / "SKILL.md").read_text(encoding="utf-8")
    assert "--ttl-hours 1" in skill
    assert "--ttl 60" not in skill

    roles_ref = (REPO_ROOT / "references" / "Roles.md").read_text(encoding="utf-8")
    assert "--ttl-hours 1" in roles_ref
    assert "--ttl 60" not in roles_ref
    assert "../SKILL.md" in roles_ref

    mkdocs_text = (REPO_ROOT / "mkdocs.yml").read_text(encoding="utf-8")
    assert "omitted_files: warn" in mkdocs_text

    security_text = (REPO_ROOT / "SECURITY.md").read_text(encoding="utf-8")
    assert "eight anchored literals" not in security_text

    release_text = (REPO_ROOT / "docs" / "Team" / "Release.md").read_text(encoding="utf-8")
    assert "--layer release --area" not in release_text
    assert "make release-check` does not run mypy" not in release_text
    assert "15 Windows `py3.13` shards" in release_text

    assert engine.build_parser() is not None
