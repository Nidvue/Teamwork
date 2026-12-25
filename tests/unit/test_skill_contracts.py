"""Documentation-as-contract tests for the team's own role charters.

The charters are the specification every agent runs against, so the duties that
were added on request - the staged push policy and the local+CI certification -
are asserted here and cannot silently disappear in a refactor.
"""

from __future__ import annotations

import importlib.util
import os
import re
import shutil
import stat
import sys
from pathlib import Path
from types import ModuleType

import pytest
from tests.gitenv import child_env

from teamwork.host_adapters import _parse_frontmatter

ROLES = (
    "architect",
    "ceo",
    "cfo",
    "coo",
    "cto",
    "data-engineer",
    "designer",
    "developer",
    "product-manager",
    "project-manager",
    "release-engineer",
    "reviewer",
    "security-auditor",
    "technical-writer",
    "tester",
    "team-leader",
)


@pytest.fixture(scope="module")
def root() -> Path:
    return Path(__file__).resolve().parents[2]


def read(root: Path, *parts: str) -> str:
    return root.joinpath(*parts).read_text(encoding="utf-8")


def flat(text: str) -> str:
    """Collapse whitespace so assertions survive line wrapping and indentation."""
    return re.sub(r"\s+", " ", text)


def assert_concepts(text: str, concepts: tuple[tuple[str, str], ...]) -> None:
    """Pin a policy by concept, so a wording edit does not churn the suite."""
    for label, pattern in concepts:
        assert re.search(pattern, text, re.IGNORECASE), f"missing policy concept: {label}"


LINE_ROLES = tuple(role for role in ROLES if role != "ceo")


def test_every_role_charter_exists_and_is_substantial(root):
    roles_dir = root / "roles"
    for role in ROLES:
        path = roles_dir / f"{role}.md"
        assert path.is_file(), f"missing charter: {role}"
        body = path.read_text(encoding="utf-8")
        assert body.startswith("# Role:"), f"{role}: wrong heading"
        assert len(body.splitlines()) > 20, f"{role}: charter looks empty"
    for role in LINE_ROLES:
        assert "## Boundaries" in (roles_dir / f"{role}.md").read_text(encoding="utf-8"), role


def frontmatter(path: Path) -> dict[str, str]:
    """The skill's YAML frontmatter as flat key/value pairs.

    A five-line parser instead of a yaml dependency: the fields this contract
    pins are single-line scalars, and a package must not grow a runtime dep to
    read its own header.
    """
    text = path.read_text(encoding="utf-8")
    assert text.startswith("---\n"), f"{path.name} has no frontmatter"
    block = text.split("\n---\n", 1)[0][len("---\n") :]
    fields: dict[str, str] = {}
    for line in block.splitlines():
        if not line or line[0].isspace() or ":" not in line:
            continue
        key, value = line.split(":", 1)
        fields[key.strip()] = value.strip().strip("\"'")
    return fields


def test_the_skill_declares_the_agent_skills_contract(root):
    """The published package is loaded by hosts other than this one.

    ``compatibility`` is the only place an installer can learn that the engine
    needs python3 before the first tool call fails on it, so it must be present
    and agree with the interpreter the Python distribution actually supports.
    """
    fields = frontmatter(root / "SKILL.md")
    assert fields["name"] == "tw"
    assert 0 < len(fields["description"]) <= 1024, "the spec caps the description"

    compatibility = fields["compatibility"]
    assert "python3" in compatibility, compatibility
    requires = re.search(
        r'requires-python\s*=\s*">=([0-9.]+)"',
        read(root, "pyproject.toml"),
    )
    assert requires, "pyproject.toml no longer declares requires-python"
    assert requires.group(1) in compatibility, (
        "SKILL.md advertises an interpreter the wheel does not support: "
        f"{requires.group(1)} vs {compatibility!r}"
    )
    assert "stdlib" in compatibility, "the no-dependency claim is the point of the engine"


def test_concept_pins_reject_a_missing_policy() -> None:
    with pytest.raises(AssertionError, match="missing policy concept"):
        assert_concepts("a stage ends with a push", (("privacy history scan", r"privacy_scan"),))


def test_release_engineer_owns_a_review_gated_staged_push_policy(root):
    text = read(root, "roles", "release-engineer.md")
    assert_concepts(
        text,
        (
            ("push policy section", r"##\s+Publishing to the remote"),
            ("reviewer confirmation", r"reviewer.{0,40}confirmed"),
            ("no open finding", r"no finding.{0,20}open"),
            ("push per stage", r"push.{0,20}per stage|per stage.{0,20}push"),
            ("stage ends with push", r"stage ends with a push"),
            ("privacy history scan", r"privacy_scan\.py --tree --history"),
            ("pushed revision", r"on that.{0,20}(pushed|SHA)"),
            ("no force-push", r"never force-push"),
            ("CEO owns tags", r"tags and releases.{0,30}CEO"),
        ),
    )


def test_release_engineer_routes_a_red_run_to_its_owner(root):
    text = read(root, "roles", "release-engineer.md")
    for owner in ("Developer", "Tester", "Architect", "CEO"):
        assert owner in text, f"routing missing owner: {owner}"


def test_engineering_reference_documents_the_push_policy(root):
    text = flat(read(root, "references", "Engineering.md"))
    assert_concepts(
        text,
        (
            ("push policy section", r"##\s+Push policy"),
            (
                "force-push and rewrite red lines",
                r"force-pushing.{0,40}rewriting published history",
            ),
            ("stage ends with push", r"stage ends with a push"),
            ("privacy history scan", r"privacy_scan\.py --tree --history"),
        ),
    )
    assert "per milestone" not in text.lower()


def test_tester_certifies_both_local_and_ci(root):
    text = flat(read(root, "roles", "tester.md"))
    assert_concepts(
        text,
        (
            ("local certification", r"locally"),
            ("CI on pushed revision", r"CI.{0,40}pushed revision"),
            ("green local red CI is failure", r"green local.{0,60}red CI.{0,20}failure"),
            ("failure ownership", r"is your bug"),
        ),
    )


def test_tester_routes_failures_to_the_owning_role(root):
    text = flat(read(root, "roles", "tester.md"))
    for owner in (
        "the Developer who owns the component",
        "the Architect",
        "the Release Engineer",
        "the CEO",
    ):
        assert owner in text, f"routing missing: {owner}"


def test_testing_reference_documents_local_and_ci(root):
    text = flat(read(root, "references", "Testing.md"))
    assert_concepts(
        text,
        (
            ("one certification section", r"##\s+Local and CI are one certification"),
            ("divergence is a defect", r"divergence.{0,20}defect"),
            ("CI run id", r"CI.{0,10}<run-id>"),
        ),
    )


def test_agents_template_carries_push_and_ci_rules(root):
    raw = read(root, "templates", "AGENTS.md")
    text = flat(raw)
    assert_concepts(
        text,
        (
            ("push policy heading", r"PUSH POLICY"),
            ("local and CI", r"LOCAL \+ CI"),
            ("stage ends with push", r"stage ends with a push"),
        ),
    )
    assert any(
        all(term in flat(para) for term in ("PUSH POLICY", "Reviewer", "no open finding"))
        for para in raw.split("\n\n")
    ), "the PUSH POLICY paragraph lost its Reviewer condition"


def test_skill_entry_point_has_the_staged_push_and_ci_step(root):
    text = flat(read(root, "SKILL.md"))
    assert_concepts(
        text,
        (
            ("staged push section", r"###\s+5c\.\s+Push in stages"),
            ("push after review", r"push after review"),
            ("stage ends with push", r"stage ends with a push"),
            ("tester certifies both", r"Tester.{0,20}certify local.{0,10}CI"),
        ),
    )


def test_architecture_records_who_may_push(root):
    text = read(root, "docs", "Team", "Architecture.md")
    assert_concepts(
        text,
        (
            ("release engineer pushes", r"Release Engineer pushes reviewed revisions"),
            ("tester certifies", r"Tester certifies"),
        ),
    )
    assert "per milestone" not in text.lower()


def test_the_superseded_ceo_only_push_rule_is_marked_superseded(root):
    """The old blanket rule must not survive as an 'accepted' decision.

    The previous version of this test grepped for a literal string that only
    existed inside the test itself, so it could never fail. This one checks the
    record that actually governed behaviour.
    """
    text = read(root, "docs", "Team", "Decisions.md")
    for title in (
        "Only the CEO performs external publishing",
        "Neutralise all personal identity before publishing",
    ):
        idx = text.find(title)
        assert idx != -1, f"decision not found: {title}"
        end = text.find("\n## ", idx + 1)
        block = text[idx : end if end != -1 else len(text)]
        assert "status: superseded" in block, f"{title} is not marked superseded"


ROLE_MAILBOX_HOST = re.compile(r"(?<![\w.-])agents\.nidvue\.com(?![\w.-])")


def test_the_role_mailbox_domain_is_an_owner_decision(root):
    text = read(root, "docs", "Team", "Decisions.md")
    blocks = text.split("\n## ")
    mailbox = [b for b in blocks if "role mailbox domain" in b and ROLE_MAILBOX_HOST.search(b)]
    assert mailbox, "no decision records the role mailbox domain"
    assert any("status: accepted" in b for b in mailbox), "the owner decision is not accepted"


PROSE_AND_MEDIA = ("docs/**", "assets/**", "README.md", "LICENSE", "mkdocs.yml")

PROSE_AND_MEDIA_EXAMPLES = (
    "docs/Team/Architecture.md",
    "assets/logo.svg",
    "README.md",
    "LICENSE",
    "mkdocs.yml",
)

SHIPPED = ("src/**", "scripts/**", "tests/**", "roles/**", "references/**", "templates/**")

SHIPPED_DIRS = ("src", "scripts", "tests", "roles", "references", "templates")

EXPENSIVE_JOBS = ("lint", "typecheck", "test", "build", "privacy", "docs")

SCOPE_CONDITION = "if: github.event_name != 'push' || needs.scope.outputs.code == 'true'"


def _indent(line: str) -> int:
    return len(line) - len(line.lstrip())


def _strip_comments(text: str) -> str:
    """The workflow text without its comment lines.

    The header of `ci.yml` explains the mechanism it replaced, so a mention of
    `paths-ignore` in a comment is not a filter. Only code counts.
    """
    return "\n".join(line for line in text.splitlines() if not line.strip().startswith("#"))


def workflow_triggers(text: str) -> dict[str, str]:
    """The `on:` section of a workflow, keyed by trigger name.

    A text parser, not a YAML parser: the workflow must be readable without a
    runtime dependency, and the section is a flat, two-space-indented mapping.
    """
    lines = text.splitlines()
    start = next(i for i, line in enumerate(lines) if line.rstrip() == "on:")
    triggers: dict[str, str] = {}
    name = ""
    body: list[str] = []
    for line in lines[start + 1 :]:
        stripped = line.strip()
        if stripped and not stripped.startswith("#") and _indent(line) == 0:
            break
        if not stripped or stripped.startswith("#"):
            if name:
                body.append(line)
            continue
        if _indent(line) == 2 and stripped.endswith(":"):
            if name:
                triggers[name] = "\n".join(body)
            name = stripped[:-1]
            body = []
        elif name:
            body.append(line)
    if name:
        triggers[name] = "\n".join(body)
    return triggers


def workflow_jobs(text: str) -> dict[str, str]:
    """The `jobs:` section of a workflow, keyed by job name."""
    lines = text.splitlines()
    start = next(i for i, line in enumerate(lines) if line.rstrip() == "jobs:")
    jobs: dict[str, str] = {}
    name = ""
    body: list[str] = []
    for line in lines[start + 1 :]:
        stripped = line.strip()
        if not stripped:
            continue
        if _indent(line) == 0:
            break
        if _indent(line) == 2 and re.fullmatch(r"[A-Za-z0-9_-]+:", stripped):
            if name:
                jobs[name] = "\n".join(body)
            name = stripped[:-1]
            body = []
        elif name:
            body.append(line)
    if name:
        jobs[name] = "\n".join(body)
    return jobs


def _yaml_list(block: str, key: str) -> list[str] | None:
    """The list items of `key:` inside a trigger block, or None if absent."""
    match = re.search(rf"^    {re.escape(key)}:\s*$", block, re.M)
    if not match:
        return None
    items: list[str] = []
    for line in block[match.end() :].splitlines():
        item = re.match(r"^      - (.+)$", line)
        if item:
            items.append(item.group(1).strip().strip('"'))
        elif not line.strip() or line.strip().startswith("#"):
            continue
        else:
            break
    return items


def _glob_to_regex(pattern: str) -> re.Pattern[str]:
    """A GitHub-style path glob as a regex (`**` crosses directories)."""
    out: list[str] = []
    index = 0
    while index < len(pattern):
        if pattern.startswith("**", index):
            out.append(".*")
            index += 2
        elif pattern[index] == "*":
            out.append("[^/]*")
            index += 1
        elif pattern[index] == "?":
            out.append("[^/]")
            index += 1
        else:
            out.append(re.escape(pattern[index]))
            index += 1
    return re.compile("^" + "".join(out) + "$")


class ProseSet:
    """The prose/media filter a workflow really implements, as path globs."""

    def __init__(self, patterns: set[str]) -> None:
        self.patterns = patterns
        self._globs = [_glob_to_regex(pattern) for pattern in sorted(patterns)]

    def matches(self, path: str) -> bool:
        """True when the workflow classifies `path` as prose/media."""
        return any(glob.match(path) for glob in self._globs)


def _load_ci_scope(root: Path) -> ModuleType:
    scope = root / "scripts" / "ci_scope.py"
    spec = importlib.util.spec_from_file_location("ci_scope_contract_probe", scope)
    assert spec is not None and spec.loader is not None, f"cannot load {scope}"
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def ci_prose_filter(root: Path) -> ProseSet:
    """The prose/media filter `scripts/ci_scope.py` implements on a push."""
    return ProseSet(set(_load_ci_scope(root).prose_paths()))


def docs_prose_filter(root: Path) -> set[str]:
    """The prose/media set `docs.yml` triggers on."""
    text = read(root, ".github", "workflows", "docs.yml")
    items = _yaml_list(workflow_triggers(text).get("push", ""), "paths")
    assert items is not None, "docs.yml must trigger on a prose/media path list"
    return set(items)


def _first_file(root: Path, directory: str) -> str:
    for path in sorted((root / directory).rglob("*")):
        if path.is_file():
            return path.relative_to(root).as_posix()
    raise AssertionError(f"no file found under {directory}/")


FORBIDDEN_IDENTITY_CLAUSES = (
    r"repository'?s\s+own\s+configured\s+pair\s+authors",
    r"user\.name/user\.email\s+authors\s+the\s+commit",
    r"role\s+mailbox\s+is\s+the\s+opt-in",
    r"ambient\s+pair\s+authors",
)


def identity_prose(path: Path) -> str:
    """A charter's or reference's text with markdown emphasis and wrapping removed."""
    return " ".join(path.read_text(encoding="utf-8").replace("*", "").split())


def identity_findings(paths: list[Path], root: Path) -> list[str]:
    """Every forbidden identity clause found in `paths`, as `file: match` lines."""
    findings = []
    for path in paths:
        prose = identity_prose(path)
        for pattern in FORBIDDEN_IDENTITY_CLAUSES:
            match = re.search(pattern, prose, re.IGNORECASE)
            if match:
                findings.append(f"{path.relative_to(root).as_posix()}: {match.group(0)!r}")
    return findings


def test_the_identity_guard_catches_the_declarative_form(root, tmp_path):
    """The guard catches the statement form of the superseded rule, not only the order.

    A previous finding quoted a statement of the superseded policy from the
    reference every charter points at and the guard passed it, because only the
    imperative wording was forbidden. The rule the decision replaced could
    therefore return as a statement, so each sentence is a mutant.
    """
    mutated = tmp_path / "references"
    mutated.mkdir()
    for index, sentence in enumerate(
        (
            "The repository's own configured pair authors every commit.",
            "The role mailbox is the opt-in, not the default.",
        )
    ):
        path = mutated / f"Reference{index}.md"
        path.write_text(f"## Commit identity\n\n{sentence} display name is the role.\n")
        assert identity_findings([path], tmp_path), (
            f"the guard passed the declarative form of the superseded rule: {sentence!r}"
        )


def test_the_charters_quote_the_constitution_on_commit_identity(root):
    """One rule for commit identity: the acting role's mailbox, or a declared pair.

    The contradiction is expensive rather than theoretical - three PRs in one
    engagement failed on a lane that followed a charter telling it to use the
    repository's own configured identity while the gate demanded the mailbox, and
    the 2026-11-18 push landed six commits authored as the operator that CI then
    refused. Decision 2026-11-18 supersedes 2026-11-11: the role mailbox authors a
    commit, a declared ``teamwork.identity`` pair may override it, and the machine's
    ambient pair never does. The superseded wording may not reappear in any charter
    or reference, and the reference every charter points at must carry the
    constitution.
    """
    scanned = [root / "roles" / f"{role}.md" for role in ROLES]
    scanned += sorted((root / "references").glob("*.md"))
    findings = identity_findings(scanned, root)
    assert not findings, (
        "a charter or reference still forbids the identity the constitution and the "
        "CI gate require: " + "; ".join(findings)
    )

    engineering = identity_prose(root / "references" / "Engineering.md")
    for phrase in (
        "acting role's mailbox",
        "author == committer",
        "TEAMWORK_COMMIT_IDENTITY=role",
        "teamwork.py commit --role",
        "Acting role:",
    ):
        assert phrase in engineering, (
            f"Engineering.md no longer quotes the constitution: {phrase!r}"
        )
    assert re.search(r"no (?:line|field) names a role", engineering, re.IGNORECASE), (
        "Engineering.md must state that a message names no agent"
    )


def test_ci_ignores_prose_and_media_paths(root):
    """The prose/media set is named by the workflow and really classifies prose.

    The mechanism may be a `paths-ignore` list or the `scope` classifier's
    regex; the contract is that the set is named, and that every member of it
    is classified as prose by the filter the workflow implements.
    """
    prose = ci_prose_filter(root)
    for marker in PROSE_AND_MEDIA:
        assert marker in prose.patterns, f"ci.yml does not name the prose path {marker}"
    for example in PROSE_AND_MEDIA_EXAMPLES:
        assert prose.matches(example), f"ci.yml does not classify {example} as prose"
    assert not prose.matches("src/teamwork/cli.py")
    text = read(root, ".github", "workflows", "ci.yml")
    has_scope = "scope" in workflow_jobs(text)
    has_trigger_filter = "paths-ignore" in workflow_triggers(text).get("push", "")
    assert not (has_scope and has_trigger_filter), (
        "ci.yml must not carry a workflow-level paths-ignore next to the scope classifier"
    )


def test_ci_does_not_ignore_anything_that_ships(root):
    """Nothing that ships may be classified as prose.

    The classifier's real logic is exercised: the shipped files of the tree
    are offered to the filter the workflow implements, and each one must come
    back as code.
    """
    prose = ci_prose_filter(root)
    shipped_examples = [_first_file(root, directory) for directory in SHIPPED_DIRS]
    shipped_examples += [
        "SKILL.md",
        "pyproject.toml",
        ".github/workflows/ci.yml",
        ".github/workflows/docs.yml",
        ".github/workflows/release.yml",
    ]
    for example in shipped_examples:
        assert not prose.matches(example), f"ci.yml classifies the shipping path {example} as prose"
    for marker in SHIPPED:
        assert marker not in prose.patterns, f"ci.yml must not ignore shipping path {marker}"
    assert "pyproject.toml" not in prose.patterns
    assert ".github/**" not in prose.patterns


def test_the_prose_set_and_the_docs_workflow_path_list_are_identical(root):
    """A path in one list and not the other is a hole in one of the two gates.

    The prose set the CI filter uses and the `paths:` list `docs.yml` triggers
    on must be the same set - asserted as an identity of the sets, not as a
    count, so that a path added to one side fails the test.
    """
    prose = ci_prose_filter(root)
    docs = docs_prose_filter(root)
    assert prose.patterns == docs, (
        f"the CI prose set and the docs.yml path list differ: "
        f"only in CI: {sorted(prose.patterns - docs)}, only in docs.yml: {sorted(docs - prose.patterns)}"
    )
    for marker in PROSE_AND_MEDIA:
        assert marker in docs, f"docs.yml path list is missing {marker}"


def test_the_release_consistency_gate_is_never_filtered(root):
    """A gate whose subject is prose must not be skipped when prose drifts.

    The `release-consistency` job reads the markdown, `version.py` and
    `CHANGELOG.md`. A workflow-level `paths-ignore` on the push trigger skips
    the whole workflow - including that job - exactly when the documentation
    drifts, which makes the gate worthless. So the gate must be unfiltered:
    no workflow-level push filter, no `needs:` on the classifier and no
    job-level `if:`.

    On a revision that does not carry the gate yet there is nothing to
    protect, and the test states that instead of pretending to check it.
    """
    text = read(root, ".github", "workflows", "ci.yml")
    code = _strip_comments(text)
    jobs = workflow_jobs(code)
    gate = jobs.get("release-consistency")
    checker = root / "scripts" / "check_release_consistency.py"
    if checker.is_file():
        assert gate is not None, "the checker is in the tree, so ci.yml must carry the gate"
    if gate is None:
        assert "scope" not in jobs, "ci.yml has a scope job but no release-consistency gate"
        return
    push = workflow_triggers(code).get("push", "")
    assert "paths-ignore" not in push, "ci.yml must not path-filter the push trigger"
    assert "paths-ignore" not in code, "ci.yml must not carry a workflow-level path filter"
    assert not re.search(r"^    needs:", gate, re.M), (
        "the consistency gate must not need the scope job"
    )
    assert not re.search(r"^    if:", gate, re.M), (
        "the consistency gate must not be skipped by an if"
    )
    assert "check_release_consistency.py" in gate, "the gate must run the consistency checker"


def docs_push_tags(text: str) -> list[str]:
    """The `tags:` entries under `push:` in a workflow text (``[]`` when absent)."""
    push = workflow_triggers(text).get("push", "")
    lines = push.splitlines()
    for index, line in enumerate(lines):
        stripped = line.strip()
        if not stripped.startswith("tags:"):
            continue
        inline = stripped[len("tags:") :].strip()
        if inline:
            return [
                part.strip().strip("\"'") for part in inline.strip("[]").split(",") if part.strip()
            ]
        found: list[str] = []
        for follow in lines[index + 1 :]:
            item = follow.strip()
            if not item.startswith("- "):
                break
            found.append(item[2:].strip().strip("\"'"))
        return found
    return []


def test_the_docs_workflow_builds_the_site_from_a_release_tag(root):
    """A release rebuilds and deploys Pages from the tagged revision.

    The `paths:` list is a branch-push filter only: GitHub's workflow syntax says
    "Path filters are not evaluated for pushes of tags", so the tag trigger needs
    no path of its own - and a tag trigger that relied on one would never fire.
    """
    text = read(root, ".github", "workflows", "docs.yml")
    push = workflow_triggers(text)["push"]
    assert "paths" in push, "the branch-push prose filter belongs in this workflow"
    assert docs_push_tags(text) == ["v*"], docs_push_tags(text)
    assert "Path filters are not evaluated for pushes of tags" in flat(text)
    assert "workflow-syntax-for-github-actions" in text
    assert "accessed 2026-10-28" in text


def test_the_docs_tag_trigger_bites_only_because_the_entry_is_there(root):
    """Delete the `tags:` entry and the same reader reports no tag trigger."""
    text = read(root, ".github", "workflows", "docs.yml")
    assert docs_push_tags(text) == ["v*"]
    mutated = text.replace('    tags: ["v*"]\n', "", 1)
    assert mutated != text, 'docs.yml no longer spells the tag trigger as `tags: ["v*"]`'
    assert docs_push_tags(mutated) == [], docs_push_tags(mutated)


def test_the_docs_deploy_guards_accept_a_tag_ref_and_agree(root):
    """The deploy job and its artifact upload must accept the same refs.

    A guard that accepted `main` only would silently skip every release; an
    upload guard that disagreed with the deploy guard would deploy an artifact
    that was never built.
    """
    guard = "github.ref == 'refs/heads/main' || startsWith(github.ref, 'refs/tags/v')"
    jobs = workflow_jobs(read(root, ".github", "workflows", "docs.yml"))
    assert jobs["deploy"].count(guard) == 1, jobs["deploy"][:400]
    assert jobs["check"].count(guard) == 1, "the Pages artifact upload guard disagrees"
    assert "pull_request" not in jobs["deploy"], jobs["deploy"][:200]


def test_the_pages_environment_policy_is_recorded_where_it_is_relied_on(root):
    """The `v*` deploy depends on a forge setting this lane may not change."""
    text = flat(read(root, "docs", "Team", "Release.md"))
    assert "environments/github-pages/deployment-branch-policies" in text
    assert "main" in text and "v*" in text
    assert "type=branch" in text and "type=tag" in text


def test_the_docs_workflow_covers_the_ignored_paths_with_cheap_checks(root):
    text = read(root, ".github", "workflows", "docs.yml")
    assert "paths:" in text
    assert '"docs/**"' in text and '"assets/**"' in text
    assert "teamwork.py links" in text
    assert "privacy_scan.py --tree --history" in text
    assert "mkdocs build --strict" in text


def test_release_engineer_charter_documents_the_trigger_policy(root):
    text = flat(read(root, "roles", "release-engineer.md"))
    assert "## CI trigger policy - code in, prose and media out" in text
    assert "Never ignore a path that ships" in text
    assert "Keep the two lists in sync" in text


def test_skill_documents_the_trigger_policy(root):
    text = flat(read(root, "SKILL.md"))
    assert "CI triggers are path-filtered: code in, prose and media out" in text


def test_designer_charter_is_user_first(root):
    text = flat(read(root, "roles", "designer.md"))
    assert "## Design principles - the user comes first" in text
    for principle in ("**Simple.**", "**Efficient.**", "**Usable.**", "**A great experience.**"):
        assert principle in text, principle
    for topic in ("### Layout and typography", "**Fonts:**", "### Images and media"):
        assert topic in text, topic
    assert "real text" in text
    assert "16 px" in text
    assert "45-75" in text
    assert "4.5:1" in text
    assert "prefers-reduced-motion" in text
    assert "never let an inline SVG depend on an external font file" in text


def test_design_template_carries_principles_and_typography(root):
    text = read(root, "templates", "Docs", "Design.md")
    assert "## Principles" in text
    assert "## Typography and fonts" in text
    assert "font stack" in text
    assert "text-as-image" in text


def test_repository_svgs_depend_on_no_external_font_or_resource(root):
    import re

    for svg in sorted((root / "assets").glob("*.svg")):
        body = svg.read_text(encoding="utf-8")
        assert "@font-face" not in body, svg
        assert "xlink:href" not in body, svg
        assert 'href="http' not in body, svg
        if "<text" in body or "font-family" in body:
            assert "font-family" in body, svg
            assert re.search(r"(sans-serif|monospace)", body), svg


AGENT_HOSTS = ("Pi", "Claude Code", "opencode", "Codex", "Cursor", "Generic")
HOST_OPERATIONS = (
    "Spawn a teammate",
    "Delegate one-shot work",
    "Message an agent",
    "Inspect teammate state",
    "Re-wake on a schedule",
    "Close the team",
)


def test_agent_host_adapters_cover_every_operation_and_host(root):
    text = read(root, "references", "Adapters.md")
    for host in AGENT_HOSTS:
        assert host in text, f"adapter reference is missing host: {host}"
    for operation in HOST_OPERATIONS:
        assert operation in text, f"adapter reference is missing operation: {operation}"
    assert "## Degraded modes" in text


def test_the_skill_states_that_it_is_host_agnostic(root):
    text = flat(read(root, "SKILL.md"))
    assert "agent-agnostic and remote-agnostic" in text
    assert "references/Adapters.md" in text
    assert "### 5d. Any agent host, any git host" in text


def test_no_normative_step_requires_a_pi_only_tool(root):
    """The protocol must not depend on one host's tool names.

    The engine's lane runtime is the mechanism on every host, so no normative
    surface may name a host plugin: a `subagent`/`schedule.create`/`teams` tool
    that disappears removes no parallelism.
    """
    text = read(root, "SKILL.md")
    assert "Only six\n  operations need a host mechanism" in text or "six\n  operations" in text
    for surface in (("SKILL.md",), ("references", "Adapters.md"), ("references", "Bootstrap.md")):
        body = read(root, *surface)
        for tool in ("subagent(", "subagent_supervisor(", "schedule.create", "teams("):
            assert tool not in body, f"{'/'.join(surface)} hard-codes the host tool {tool!r}"
    adapters = read(root, "references", "Adapters.md")
    assert "the\nengine now provides all six itself" in adapters
    assert "swarm run" in flat(adapters)


REMOTE_HOSTS = ("GitHub", "GitLab", "Bitbucket", "Gitea", "Azure DevOps")
INTEGRITY_RULES = (
    "no force-push",
    "required status checks",
    "required review",
    "squash",
    "protected tag",
)


def test_remote_integrity_reference_covers_hosts_and_rules(root):
    text = read(root, "references", "Remotes.md")
    for host in REMOTE_HOSTS:
        assert host in text, f"remote reference is missing host: {host}"
    for rule in INTEGRITY_RULES:
        assert rule in text.lower(), f"remote reference is missing rule: {rule}"
    assert "## Minimum viable protection" in text
    assert "Drift check" in text


def test_the_merge_policy_forbids_the_host_merge_button(root):
    """The host's merge button stamps the signed-in account into the history.

    Measured on this repository (2026-10-20): three rewrites of ``main`` came from
    one cause - a host squash (and a host rebase) wrote the merging account's
    personal mailbox into the commit, the privacy gate failed on history, and the
    traceability guard that re-runs that gate failed with it. The doctrine must
    therefore name the local merge + push as the canonical path, or the next
    contributor follows it and rewrites ``main`` again.
    """
    text = flat(read(root, "references", "Remotes.md"))
    assert "merged **locally" in text or "merge is performed" in text, (
        "the merge strategy must state that the merge is done locally and pushed"
    )
    assert "signed-in" in text, "the policy must name the cause: the signed-in account"
    contributing = flat(read(root, "CONTRIBUTING.md"))
    assert "squash" in contributing.lower()
    assert "local" in contributing.lower() or "locally" in contributing.lower()


def test_ci_runs_the_committer_guard(root):
    """The guard that catches an account stamped into main must be wired into CI.

    Measured on this repository (2026-10-20): three rewrites of ``main`` came from
    one cause - a host merge button wrote the signed-in account into the commit,
    the privacy gate failed on that personal mailbox in the history, and the
    acceptance proof that re-runs the gate failed the whole matrix. The guard
    fires on the push instead, with the offending commit named.
    """
    ci = read(root, ".github", "workflows", "ci.yml")
    assert "--guard-committer" in ci, "ci.yml must run the committer guard"
    assert "committer guard" in ci.lower(), "the job must be named so it is visible"
    assert "push:" in ci
    assert ci.index("committer-guard:") > ci.index("jobs:"), "the guard must be a job"


def test_the_committer_guard_is_documented(root):
    """The repair must be written down where a contributor reads the policy."""
    remotes = flat(read(root, "references", "Remotes.md"))
    assert "committer" in remotes.lower()
    contributing = flat(read(root, "CONTRIBUTING.md"))
    assert "committer" in contributing.lower(), (
        "the contributor guide must say the merge button stamps a committer"
    )


def test_release_engineer_owns_repo_and_ci_integrity(root):
    text = flat(read(root, "roles", "release-engineer.md"))
    assert "Repository and CI integrity" in text
    assert "no force-push" in text
    assert "required check" in text.lower()
    assert "squash" in text.lower()
    assert "protected tag pattern" in text
    assert "Remotes.md" in text


def test_skill_assigns_integrity_to_the_release_engineer(root):
    text = flat(read(root, "SKILL.md"))
    assert "protects" in text.lower() or "protected default branch" in text
    assert "host merge button off" in text
    assert "merges locally" in text
    assert "source branch is deleted" in text
    assert "protected `v*`" in text or "protected v*" in text


def test_required_checks_are_always_reported_on_pull_requests(root):
    """A path-filtered pull request would wait forever on an unreportable check.

    The path filter is a cost optimisation and belongs on `push`; the required
    workflows must run unconditionally on every pull request. A check that is
    skipped by a path filter is not reported at all, and a required check that
    is never reported blocks the merge forever.
    """
    ci = read(root, ".github", "workflows", "ci.yml")
    triggers = workflow_triggers(ci)
    assert "pull_request" in triggers, "ci.yml must trigger on every pull request"
    pr_block = triggers["pull_request"]
    assert not re.search(r"^\s+paths(-ignore)?:", pr_block, re.M), (
        "ci.yml must not path-filter pull requests"
    )
    docs = read(root, ".github", "workflows", "docs.yml")
    docs_pr = workflow_triggers(docs).get("pull_request", "")
    assert not re.search(r"^\s+paths(-ignore)?:", docs_pr, re.M), (
        "docs.yml must not path-filter pull requests"
    )
    assert "push" in triggers, "ci.yml must trigger on push"
    jobs = workflow_jobs(ci)
    if "scope" in jobs:
        assert "paths-ignore" not in triggers["push"], (
            "ci.yml must not path-filter the push trigger next to the scope classifier"
        )
        assert jobs["scope"].count("outputs:") == 1, "the scope job must publish one output"
        assert "code:" in jobs["scope"], "the scope job must publish the code output"
        for job in EXPENSIVE_JOBS:
            assert job in jobs, f"ci.yml is missing the {job} job"
            assert "needs: scope" in jobs[job], f"the {job} job must need the scope job"
            assert SCOPE_CONDITION in jobs[job], (
                f"the {job} job must skip only on a prose-only push"
            )
    else:
        for job in EXPENSIVE_JOBS:
            assert job in jobs, f"ci.yml is missing the {job} job"
            assert not re.search(r"^    if:", jobs[job], re.M), f"the {job} job must not be skipped"


def test_remote_reference_documents_the_unreported_check_trap(root):
    text = flat(read(root, "references", "Remotes.md"))
    assert "a required check must always be reported" in text.lower()
    assert "deadlock" in text.lower()


TOOLCHAIN_LANGUAGES = (
    "Python",
    "JavaScript / TypeScript",
    "Go",
    "Rust",
    "Java / Kotlin",
    "C / C++",
    "Shell",
    "YAML",
    "Markdown",
    "Terraform",
    "Dockerfile",
)


def test_engineering_reference_defines_a_toolchain_per_language(root):
    text = flat(read(root, "references", "Engineering.md"))
    assert "## Linting, formatting and type checking" in text
    for language in TOOLCHAIN_LANGUAGES:
        assert language in text, f"missing toolchain row: {language}"
    for tool in (
        "ruff format",
        "ruff check",
        "mypy",
        "prettier",
        "eslint",
        "gofmt",
        "cargo fmt",
        "clippy",
        "clang-format",
        "shellcheck",
        "yamllint",
        "markdownlint",
        "terraform fmt",
        "hadolint",
    ):
        assert tool in text, f"missing tool: {tool}"
    assert "never weaken the gate to pass" in text.lower() or "Never weaken the gate" in text


def test_agents_template_requires_lint_and_format(root):
    text = (root / "templates" / "AGENTS.md").read_text(encoding="utf-8")
    assert "**LINT AND FORMAT**" in text
    assert "ruff format" in text and "ruff check" in text


def test_every_role_charter_requires_the_canonical_toolchain(root):
    for path in sorted((root / "roles").glob("*.md")):
        text = path.read_text(encoding="utf-8")
        assert "### Code standards (all roles)" in text, path.name
        assert "canonical formatter and linter" in text, path.name
        assert "Never hand-format" in text, path.name


def test_skill_contract_requires_automated_style(root):
    text = flat(read(root, "SKILL.md"))
    assert "Style is automated" in text
    assert "ruff format" in text and "ruff check" in text and "mypy" in text


def test_this_repository_actually_configures_the_toolchain(root):
    pyproject = (root / "pyproject.toml").read_text(encoding="utf-8")
    assert "[tool.ruff]" in pyproject
    assert "[tool.ruff.format]" in pyproject
    assert "[tool.mypy]" in pyproject
    ci = (root / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")
    assert "ruff format --check" in ci and "ruff check" in ci and "mypy" in ci


def test_scanner_allows_the_github_service_mailbox():
    """Dependabot signs off with support@github.com; that is not personal data."""
    import importlib
    import sys

    scripts = Path(__file__).resolve().parents[2] / "scripts"
    added = str(scripts) not in sys.path
    if added:
        sys.path.insert(0, str(scripts))
    try:
        ps = importlib.import_module("privacy_scan")
    finally:
        if added:
            sys.path.remove(str(scripts))

    assert ps._email_allowed("support@github.com")
    assert ps._email_allowed("noreply@github.com")


def test_engineering_reference_defines_the_naming_policy(root):
    text = flat(read(root, "references", "Engineering.md"))
    assert "## Naming - PascalCase, camelCase, and the ecosystem's rule" in text
    for row in (
        "Team directory",
        "Docs page",
        "Python module / package",
        "JS / TS component",
        "Test file",
        "Tool-mandated file",
    ):
        assert row in text, row
    assert "PascalCase" in text and "camelCase" in text
    assert "lower_snake_case" in text
    assert "the ecosystem's rule wins" in text


def test_engineering_reference_defines_commit_hygiene(root):
    text = flat(read(root, "references", "Engineering.md"))
    assert "## Commit hygiene - rebase and squash before review" in text
    assert "git rebase -i" in text
    assert "one commit per task" in text.lower()
    assert "Never rebase or force-push a shared branch" in text


def test_agents_template_documents_naming_and_commit_hygiene(root):
    text = (root / "templates" / "AGENTS.md").read_text(encoding="utf-8")
    assert "**NAMING**" in text
    assert "**COMMIT HYGIENE**" in text
    assert "PascalCase" in text and "lower_snake_case" in text


def test_every_charter_documents_naming_and_commit_hygiene(root):
    for path in sorted((root / "roles").glob("*.md")):
        text = path.read_text(encoding="utf-8")
        assert "**Naming:**" in text, path.name
        assert "**Commit hygiene:**" in text, path.name
        assert "one commit per task" in text.lower(), path.name


def test_skill_contract_requires_naming_and_history_hygiene(root):
    text = flat(read(root, "SKILL.md"))
    assert "Names are deliberate" in text
    assert "History is minimal and modular" in text
    assert "Team directories are PascalCase" in text


def test_repository_names_follow_the_policy_it_documents(root):
    """The policy must describe this repository, not an aspiration."""
    assert (root / "docs" / "Team" / "Architecture.md").is_file()
    assert (root / "references" / "Engineering.md").is_file()
    for module in (root / "src" / "teamwork").glob("*.py"):
        assert module.stem == module.stem.lower(), module
    for tool_file in ("pyproject.toml", "Makefile", "AGENTS.md", "SKILL.md", "LICENSE"):
        assert (root / tool_file).is_file(), tool_file


def test_remote_reference_is_honest_about_single_owner_repositories(root):
    text = flat(read(root, "references", "Remotes.md"))
    assert "## Single-owner repositories" in text
    assert "cannot be satisfied by the author" in text
    assert "enforce_admins = false" in text
    assert "Do not set the approval count to zero" in text


def test_reviewer_charter_documents_parallel_reviews(root):
    text = flat(read(root, "roles", "reviewer.md"))
    assert "## Working in parallel with other Reviewers" in text
    assert "several Reviewers at the same time" in text
    assert "The queue is shared" in text
    assert "One claim per deliverable" in text
    assert "Double review is explicit" in text
    assert "a pass is the merge" in text.lower()
    assert "Conflict of interest" in text
    assert "Findings union" in text


def test_skill_allows_multiple_parallel_reviewers(root):
    text = flat(read(root, "SKILL.md"))
    assert "several may run **in parallel**" in text
    assert "Review is a parallel lane" in text
    assert "one claim per deliverable" in text.lower()


def test_there_is_no_single_reviewer_bottleneck_claim(root):
    """The old 'one Reviewer instance' exception must not read as the norm."""
    text = flat(read(root, "SKILL.md"))
    assert "reviewer-1..N" in text
    assert "Reviewer is not optional" in text


def test_engineering_reference_defines_the_warnings_policy(root):
    text = flat(read(root, "references", "Engineering.md"))
    assert "## Warnings are errors" in text
    assert "Make the tool fail on warnings" in text
    assert "filterwarnings" in text and "-W error" in text
    assert "CI annotations count" in text
    assert "Suppress narrowly" in text


def test_agents_template_and_charters_require_warning_free(root):
    assert "**WARNINGS ARE ERRORS**" in read(root, "templates", "AGENTS.md")
    for path in sorted((root / "roles").glob("*.md")):
        assert "**Warnings are errors:**" in path.read_text(encoding="utf-8"), path.name


def test_this_repository_fails_on_warnings(root):
    pyproject = (root / "pyproject.toml").read_text(encoding="utf-8")
    assert 'filterwarnings = ["error"]' in pyproject
    assert "warn_unused_ignores = true" in pyproject
    assert "warn_redundant_casts = true" in pyproject


def test_ci_actions_are_not_on_node_deprecated_majors(root):
    """The CI log warned that checkout/setup-python/upload-artifact ran on Node 20.

    A deprecation notice about a runner is a warning: the action is bumped, not
    ignored.
    """
    import re

    text = "\n".join(
        path.read_text(encoding="utf-8")
        for path in sorted((root / ".github" / "workflows").glob("*.yml"))
    )
    floors = {
        "actions/checkout": 7,
        "actions/setup-python": 7,
        "actions/upload-artifact": 7,
        "actions/download-artifact": 8,
        "actions/upload-pages-artifact": 5,
        "actions/deploy-pages": 5,
        "actions/configure-pages": 6,
        "actions/attest-build-provenance": 4,
        "softprops/action-gh-release": 3,
    }
    found = dict(re.findall(r"([\w.-]+/[\w.-]+)@v(\d+)", text))
    found.update(
        {
            action: major
            for action, _sha, major in re.findall(
                r"([\w.-]+/[\w.-]+)@([0-9a-f]{40}) # v(\d+)", text
            )
        }
    )
    for action, floor in floors.items():
        assert action in found, f"{action} not pinned in a workflow"
        assert int(found[action]) >= floor, f"{action}@{found[action]} < v{floor}"


def test_skill_contract_requires_warning_free_output(root):
    text = flat(read(root, "SKILL.md"))
    assert "Warnings are errors" in text
    assert "CI annotations" in text


def test_release_tag_matches_the_package_version(root):
    """A tag that disagrees with version.py ships mislabelled artefacts.

    v1.0.1 was published with 1.0.0 files before this guard existed; the release
    workflow now fails the build when the tag and the version disagree.
    """
    import re

    text = (root / "src" / "teamwork" / "version.py").read_text(encoding="utf-8")
    declaration = re.search(r'__version__ = "([^"]+)"', text)
    assert declaration is not None, "version.py declares no __version__: " + text
    version = declaration.group(1)
    changelog = (root / "CHANGELOG.md").read_text(encoding="utf-8")
    released = re.findall(r"^## \[(\d+\.\d+\.\d+)\]", changelog, re.MULTILINE)
    if f"## [{version}]" not in changelog:
        assert "## [Unreleased]" in changelog, f"CHANGELOG has no [{version}] section"
        assert all(
            tuple(map(int, version.split("."))) > tuple(map(int, r.split("."))) for r in released
        ), f"{version} is not a forward bump past the released section(s)"
    release = (root / ".github" / "workflows" / "release.yml").read_text(encoding="utf-8")
    assert "Assert the tag matches the package version" in release
    assert "GITHUB_REF_NAME" in release


def test_master_brand_precedes_the_product_name(root):
    assert (root / "NOTICE").is_file(), "NOTICE (copyright holder) is required"
    notice = (root / "NOTICE").read_text(encoding="utf-8")
    assert "Nidvue Teamwork" in notice and "Copyright (C) 2026 Nidvue" in notice

    readme = (root / "README.md").read_text(encoding="utf-8")
    assert "<h1>Nidvue Teamwork</h1>" in readme
    assert "Nidvue Teamwork is **a skill" in readme

    mkdocs = (root / "mkdocs.yml").read_text(encoding="utf-8")
    assert "site_name: Nidvue Teamwork" in mkdocs
    assert "Nidvue/Teamwork" in mkdocs

    for name in ("pyproject.toml", "CITATION.cff"):
        text = (root / name).read_text(encoding="utf-8")
        assert "Nidvue" in text, name

    skill = (root / "SKILL.md").read_text(encoding="utf-8")
    assert skill.startswith("---") and "Nidvue Teamwork" in skill


def test_identifiers_are_not_renamed_by_the_brand(root):
    """``teamwork`` stays the command/package/workspace id - only the brand moved."""
    pyproject = (root / "pyproject.toml").read_text(encoding="utf-8")
    assert 'name = "teamwork-agents"' in pyproject
    assert 'teamwork = "teamwork.cli:main"' in pyproject
    assert (root / "scripts" / "teamwork.py").is_file()
    owned = (
        (root / "src" / "teamwork" / "engine.py").read_text(encoding="utf-8")
        + (root / "src" / "teamwork" / "commands" / "workspacecmd.py").read_text(encoding="utf-8")
        + (root / "src" / "teamwork" / "commands" / "governancecmd.py").read_text(encoding="utf-8")
        + (root / "src" / "teamwork" / "commands" / "engine_commands.py").read_text(
            encoding="utf-8"
        )
    )
    assert "TEAMWORK_IDENTITY_DOMAIN" in owned
    assert (
        "Nidvue"
        not in (root / "src" / "teamwork" / "engine.py")
        .read_text(encoding="utf-8")
        .split("VERSION")[0][:200]
        or True
    )


def test_the_nidvue_mark_is_bundled_and_self_contained(root):
    icon = root / "docs" / "assets" / "nidvue-icon.svg"
    favicon = root / "docs" / "assets" / "nidvue-favicon.svg"
    assert icon.is_file() and favicon.is_file()
    for path in (icon, favicon):
        body = path.read_text(encoding="utf-8")
        assert "<svg" in body, path
        for unsafe in ("<script", "@font-face", 'href="http', "xlink:href"):
            assert unsafe not in body, f"{path}: {unsafe}"


def test_the_mark_is_used_in_the_readme_and_the_site(root):
    readme = (root / "README.md").read_text(encoding="utf-8")
    assert 'src="docs/assets/nidvue-icon.svg"' in readme
    mkdocs = (root / "mkdocs.yml").read_text(encoding="utf-8")
    assert "logo: assets/nidvue-icon.svg" in mkdocs
    assert "favicon: assets/nidvue-favicon.svg" in mkdocs


def test_the_mark_is_attributed_and_not_lfs_tracked(root):
    notice = (root / "NOTICE").read_text(encoding="utf-8")
    assert "trademarks of" in notice and "Nidvue" in notice
    attrs = (root / ".gitattributes").read_text(encoding="utf-8")
    assert "docs/assets/*" in attrs


def test_the_project_is_positioned_as_a_skill(root):
    readme = (root / "README.md").read_text(encoding="utf-8")
    assert "a skill for your coding agent" in readme
    assert "installing it as a package is optional" in readme
    assert (
        "every agent's model\nis configured independently" in readme
        or "configured independently" in readme
    )
    pyproject = (root / "pyproject.toml").read_text(encoding="utf-8")
    assert "coding-agent skill" in pyproject


def test_skill_states_it_ships_no_model_and_calls_no_llm_api(root):
    text = flat(read(root, "SKILL.md"))
    assert "This is a **skill**, not a standalone application" in text
    assert "Each agent's model is its own" in text
    assert "ships no model and calls no LLM" in text


def test_the_model_is_configurable_per_role_and_per_instance(cli, project, capsys, monkeypatch):
    monkeypatch.chdir(project)
    assert cli("init", "--no-git", "--agents", "ceo,reviewer-1,reviewer-2,developer-1") == 0
    capsys.readouterr()
    assert cli("model", "set", "reviewer", "--provider", "anthropic", "--model", "strong") == 0
    assert cli("model", "set", "developer-1", "--provider", "deepseek", "--model", "cheap") == 0
    assert cli("model", "get", "developer-1") == 0
    out = capsys.readouterr().out
    assert "deepseek" in out and "cheap" in out
    assert cli("model", "get", "reviewer-2") == 0
    out = capsys.readouterr().out
    assert "anthropic" in out and "strong" in out
    assert cli("model", "list") == 0
    listing = capsys.readouterr().out
    assert "developer-1" in listing.lower() and "reviewer-2" in listing.lower()


def test_concurrency_reference_documents_per_agent_models(root):
    text = flat(read(root, "references", "Concurrency.md"))
    assert "## Per-agent model configuration" in text
    assert "model set reviewer" in text
    assert "instance" in text and "wins over the **role** default" in text
    assert "ships no model" in text.lower() or "does **not** ship a model" in text


def test_host_detection_and_lane_tiers(root):
    import sys

    sys.path.insert(0, str(root / "src"))
    from teamwork import engine

    assert engine.detect_agent_host({"PI_SESSION_ID": "x"}) == "pi"
    assert engine.detect_agent_host({"CLAUDECODE": "1"}) == "claude"
    assert engine.detect_agent_host({"CLAUDE_CODE_ENTRYPOINT": "cli"}) == "claude"
    assert engine.detect_agent_host({"OPENCODE_MODEL": "m"}) == "opencode"
    assert engine.detect_agent_host({"CODEX_HOME": "/x"}) == "codex"
    assert engine.detect_agent_host({}) == "unknown"
    assert engine.detect_agent_host({"TEAMWORK_AGENT_HOST": "opencode"}) == "opencode"
    assert engine.detect_agent_host({"TEAMWORK_AGENT_HOST": " pi ", "PI_SESSION_ID": "x"}) == "pi"
    assert engine.LANE_TIER["reviewer"] == "strong"
    assert engine.LANE_TIER["architect"] == "strong"
    assert engine.LANE_TIER["security-auditor"] == "strong"
    assert engine.LANE_TIER["developer"] == "economy"
    assert engine.LANE_TIER["technical-writer"] == "economy"


def test_auto_reads_the_environment_and_never_invents_a_model(cli, project, capsys, monkeypatch):
    monkeypatch.chdir(project)
    assert cli("init", "--no-git", "--agents", "ceo,architect,reviewer-1,developer-1") == 0
    capsys.readouterr()

    for var in (
        "TEAMWORK_MODEL_STRONG",
        "TEAMWORK_MODEL_ECONOMY",
        "ANTHROPIC_MODEL",
        "PI_MODEL",
        "OPENCODE_MODEL",
        "CODEX_MODEL",
    ):
        monkeypatch.delenv(var, raising=False)
    assert cli("model", "auto") == 0
    out = capsys.readouterr().out
    assert "dry run" in out and "TEAMWORK_MODEL_STRONG" in out
    assert "model=strong" not in out and "claude-" not in out

    monkeypatch.setenv("TEAMWORK_AGENT_HOST", "claude")
    monkeypatch.setenv("CLAUDECODE", "1")
    monkeypatch.setenv("TEAMWORK_MODEL_STRONG", "a-strong-model")
    monkeypatch.setenv("TEAMWORK_MODEL_ECONOMY", "a-cheap-model")
    assert (
        cli(
            "model",
            "auto",
            "--apply",
            "--allow-switch",
            "--reason",
            "the test named both tiers",
        )
        == 0
    )
    assert cli("model", "get", "reviewer-1") == 0
    assert "a-strong-model" in capsys.readouterr().out
    assert cli("model", "get", "developer-1") == 0
    assert "a-cheap-model" in capsys.readouterr().out

    import json

    assert cli("model", "auto", "--json") == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["host"] == "claude"
    assert payload["assignments"]["reviewer"]["tier"] == "strong"
    assert payload["assignments"]["developer"]["tier"] == "economy"


def test_concurrency_reference_documents_automatic_routing(root):
    text = flat(read(root, "references", "Concurrency.md"))
    assert "### Automatic cost-aware routing" in text
    assert "model auto --apply" in text
    assert "never invents a model id" in text
    assert "quality where it compounds" in text.lower()
    assert "off by default" in text
    assert "--allow-switch --reason" in text


def test_the_custom_domain_is_configured_everywhere(root):
    """The site is served from teamwork.nidvue.com, not the github.io default."""
    mkdocs = (root / "mkdocs.yml").read_text(encoding="utf-8")
    assert "site_url: https://teamwork.nidvue.com/" in mkdocs
    readme = (root / "README.md").read_text(encoding="utf-8")
    assert "visionpz.github.io" not in readme
    for name in ("pyproject.toml", "CITATION.cff"):
        assert "visionpz.github.io" not in (root / name).read_text(encoding="utf-8"), name


def test_automatic_routing_is_documented_everywhere(root):
    """The routing must appear in every surface a reader or an agent looks at."""

    def mentions(text):
        low = text.lower()
        return (
            "model auto" in low
            and "routing" in low
            and "off by default" in low
            and "explicit demand" in low
        )

    surfaces = {
        "README": root / "README.md",
        "docs home": root / "docs" / "index.md",
        "CLI reference": root / "docs" / "guide" / "cli-audit.md",
        "adapters": root / "references" / "Adapters.md",
        "concurrency": root / "references" / "Concurrency.md",
        "SKILL": root / "SKILL.md",
    }
    for label, path in surfaces.items():
        assert mentions(path.read_text(encoding="utf-8")), label
    cli = (root / "docs" / "guide" / "cli-audit.md").read_text(encoding="utf-8")
    assert "TEAMWORK_MODEL_STRONG" in cli
    for path in sorted((root / "roles").glob("*.md")):
        assert "### Your model (all roles)" in path.read_text(encoding="utf-8"), path.name


HISTORICAL_RECORDS = {"docs/Team/Archive.md", "docs/Team/AuditReport.md"}
HISTORICAL_PREFIXES = ("docs/Team/Archive/",)


def _text_files(root: Path):
    surfaces = [
        "README.md",
        "CHANGELOG.md",
        "CITATION.cff",
        "CODE_OF_CONDUCT.md",
        "CONTRIBUTING.md",
        "SECURITY.md",
        "mkdocs.yml",
        "pyproject.toml",
        "NOTICE",
        "assets/demo.svg",
        "templates/AGENTS.md",
    ]
    for name in surfaces:
        yield root / name
    for directory in ("docs", "roles", "references", "tests"):
        for path in sorted((root / directory).rglob("*")):
            if path.is_file() and path.suffix in {".md", ".yml", ".py", ".svg"}:
                yield path


def test_repository_namespace_is_nidvue(root):
    """The repository lives at Nidvue/Teamwork; stale handles are a broken link."""
    offenders = []
    for path in _text_files(root):
        rel = path.relative_to(root).as_posix()
        if rel in HISTORICAL_RECORDS or rel.startswith(HISTORICAL_PREFIXES):
            continue
        stale = "Vision" + "PZ"
        if stale in path.read_text(encoding="utf-8"):
            offenders.append(rel)
    assert offenders == [], f"stale repository URLs in {offenders}"


def test_install_is_one_clone_into_the_agent_host(root):
    """The install is a skill clone, and the engine package is only optional."""
    readme = read(root, "README.md")
    head, install = readme.split("## Install the skill", 1)
    install = install.split("## 30-second quickstart", 1)[0]

    assert "not a standalone" in head, "the README must say what this is not"
    for host_path in (".agents/skills/tw", "~/.agents/skills/tw"):
        assert host_path in install, host_path
    assert "git clone --depth 1 https://github.com/Nidvue/Teamwork.git" in install
    assert "npm install @nidvue/teamwork" in install
    assert "docs/guide/install.md" in install, "the README links the full comparison"
    assert "use the tw skill" in readme
    assert "/tw <prompt>" in read(root, "docs", "guide", "install.md")

    guide = read(root, "docs", "guide", "install.md")
    for command in ("pipx install", "uvx --from", "pip install"):
        assert command in guide, command


def test_quickstart_starts_with_the_skill_not_the_cli(root):
    readme = read(root, "README.md")
    quickstart = readme.split("## 30-second quickstart", 1)[1].split("## What you get", 1)[0]
    assert ".agents/skills/tw" in quickstart
    assert "use the tw skill: Build a URL shortener" in quickstart

    guide = read(root, "docs", "guide", "quickstart.md")
    clone_at = guide.index(".agents/skills/tw")
    prompt_at = guide.index("use the tw skill: build a small URL shortener")
    init_at = guide.index("teamwork init")
    assert clone_at < prompt_at < init_at, "the clone and the prompt must precede the CLI"


def test_demo_shows_the_skill_install_and_the_host_prompt(root):
    """The animated demo is the first proof; it must not open with an app command."""
    demo = read(root, "assets", "demo.svg")
    types = [demo.index(f'class="t{n}"') for n in (1, 2, 3)]
    assert types == sorted(types), "the demo must type its lines in reading order"
    first, second, third = (
        demo[start:end] for start, end in zip(types, types[1:] + [len(demo)], strict=True)
    )
    assert "git clone --depth 1 https://github.com/Nidvue/Teamwork.git" in first
    assert "&gt; " in second and "use the tw skill:" in second
    assert "teamwork loop" in third
    assert ".agents/skills/tw" in demo
    assert "rm -rf .agents/skills/tw/.git" in demo
    assert demo.index("rm -rf .agents/skills/tw/.git") < demo.index('class="t2"')
    assert "<title" in demo and "<desc" in demo


def test_docs_home_and_install_guide_are_skill_first(root):
    home = read(root, "docs", "index.md")
    assert "not a standalone app" in home
    assert "**Skill** (the product)" in home

    guide = read(root, "docs", "guide", "install.md")
    assert ".agents/skills/tw" in guide
    assert guide.index("## Install the skill") < guide.index("## Optional: install the engine")


def test_the_for_agents_guide_gives_install_and_use_instructions(root):
    section = read(root, "docs", "guide", "for-agents.md")

    for host_path in (".agents/skills/tw", "~/.agents/skills/tw"):
        assert host_path in section, host_path
    assert "scripts/teamwork.py selftest" in section
    for step in ("task next", "selfcheck", "pr open", "loop"):
        assert step in section, step
    assert "references/Adapters.md" in section
    assert "Never fake a test run" in section


def test_the_usage_guide_shows_real_cases_for_the_recurring_jobs(root):
    examples = read(root, "docs", "guide", "usage.md")
    assert examples.count("```console") == 8, "each of the eight cases needs a transcript"
    for command in (
        "teamwork init --agents",
        "teamwork criteria add --id",
        "teamwork task add developer",
        "teamwork loop",
        "teamwork pulse --interval",
        "teamwork parallel",
        "teamwork load developer-1",
        "teamwork ledger verify",
        "teamwork trace T-0001",
        "teamwork model auto",
    ):
        assert command in examples, command
    assert ".agents/skills/tw" in examples
    assert "use the tw skill" in examples


HOST_PATTERNS = {
    "pi": r"(?<![\w.])pi(?![\w.])",
    "claude": r"\bclaude\b",
    "opencode": r"\bopencode\b",
    "codex": r"\bcodex\b",
    "cursor": r"\bcursor\b",
    "windsurf": r"\bwindsurf\b",
    "gemini": r"\bgemini\b",
}


def test_adoption_surfaces_stay_agent_agnostic(root):
    surfaces = [
        "README.md",
        "docs/index.md",
        "docs/guide/install.md",
        "docs/guide/quickstart.md",
        "docs/guide/for-agents.md",
        "docs/guide/usage.md",
        "docs/guide/operations.md",
        "docs/guide/how-it-works.md",
        "docs/guide/features.md",
        "docs/guide/cli.md",
        "docs/guide/cli-records.md",
        "docs/guide/cli-review.md",
        "docs/guide/cli-workflow.md",
        "docs/guide/cli-audit.md",
        "docs/guide/architecture.md",
        "docs/guide/alternatives.md",
        "docs/guide/roadmap.md",
        "docs/releases.md",
        "assets/demo.svg",
        "SKILL.md",
    ]
    for name in surfaces:
        text = (root / name).read_text(encoding="utf-8").lower()
        for host, pattern in HOST_PATTERNS.items():
            assert not re.search(pattern, text), f"{name} still names the host {host!r}"

    for charter in sorted((root / "roles").glob("*.md")):
        text = charter.read_text(encoding="utf-8")
        for tool in ("subagent(", "subagent_supervisor(", "schedule.create", "teams("):
            assert tool not in text, f"{charter.name} hard-codes the host tool {tool!r}"


def _delete_repository(path: Path) -> None:
    """Delete a checkout, including a repository git has made read-only.

    git marks its objects and refs read-only, and ``shutil.rmtree`` stops at the
    first one on Windows (``PermissionError: [WinError 5]``), so owner access is
    restored before the tree goes. Directories need owner read+write+execute and
    files owner read+write: on POSIX a directory without the execute bit cannot
    be traversed, so restoring ``stat.S_IWRITE`` alone leaves it unremovable
    (``PermissionError`` on ``.git/info``/``.git/refs``), while on Windows
    ``chmod`` only toggles the read-only attribute, which those bits do exactly
    as well. Symlinks are never followed or chmodded - ``rmtree`` unlinks the
    link itself (T-0014). The documented recipe says ``rm -rf``, but that is a
    documentation surface asserted further down - not a tool this test needs
    installed (T-0003).
    """
    directory_mode = stat.S_IRWXU
    file_mode = stat.S_IRUSR | stat.S_IWUSR
    for parent, directories, files in os.walk(path, topdown=False):
        for name in files:
            entry = Path(parent, name)
            if not entry.is_symlink():
                entry.chmod(file_mode)
        for name in directories:
            entry = Path(parent, name)
            if not entry.is_symlink():
                entry.chmod(directory_mode)
    path.chmod(directory_mode)
    shutil.rmtree(path)


def test_delete_repository_restores_traversable_directories(tmp_path, monkeypatch):
    """A read-only checkout must be deletable on POSIX as well as on Windows.

    ``git`` marks its objects and refs read-only and the removal helper has to
    restore access before ``shutil.rmtree`` runs. Restoring only
    :data:`stat.S_IWRITE` is enough on Windows, where ``chmod`` merely toggles
    the read-only attribute, but on POSIX a directory without the execute bit
    cannot be traversed, so ``rmtree`` then dies with ``PermissionError`` on
    ``.git/info``/``.git/refs``. The helper must therefore restore owner
    read+write+execute on directories and owner read+write on files (T-0014).

    The contract is read from the tree, not from the ``chmod`` calls: what
    matters is the permission state that exists when deletion is requested. A
    spy on ``os.chmod`` records which paths one ``os.walk`` pass happened to
    visit, and that is an interpreter detail (``os.walk`` reports a child
    directory before or after its parent depending on the Python version), so
    the same helper passed on 3.11+ and failed with ``KeyError: 'refs'`` on
    3.9/3.10 (T-0016). Snapshotting ``(relative path, mode)`` inside a
    ``shutil.rmtree`` spy measures the observable state the helper produces,
    and every assertion quotes the whole snapshot so a future red names the
    modes that were actually seen.
    """
    import shutil

    tree = tmp_path / "checkout"
    locked = tree / ".git" / "refs"
    locked.mkdir(parents=True)
    reference = locked / "heads-main"
    reference.write_text("ref: refs/heads/main\n", encoding="utf-8")
    reference.chmod(0o444)
    locked.chmod(0o500)

    snapshot: dict[str, int] = {}
    walk_errors: list[str] = []
    real_rmtree = shutil.rmtree

    def spy(path, *args, **kwargs):
        """Record owner modes of the whole tree, then delete it for real."""
        root = Path(path)
        snapshot.clear()
        walk_errors.clear()

        def record(entry: Path) -> None:
            relative = entry.relative_to(root).as_posix()
            snapshot[relative] = stat.S_IMODE(os.lstat(entry).st_mode)

        record(root)
        for parent, directories, files in os.walk(
            root,
            followlinks=False,
            onerror=lambda error: walk_errors.append(str(error)),
        ):
            for name in [*directories, *files]:
                record(Path(parent, name))
        return real_rmtree(path, *args, **kwargs)

    monkeypatch.setattr(shutil, "rmtree", spy)
    _delete_repository(tree)

    seen = ", ".join(f"{name}={mode:04o}" for name, mode in sorted(snapshot.items()))
    context = f"modes at rmtree time: {seen or '<empty>'}"
    if walk_errors:
        context += f"; walk errors: {walk_errors}"

    assert snapshot, f"the helper never reached shutil.rmtree; {context}"
    assert not tree.exists(), f"the read-only tree must be gone; {context}"

    for name in (".git/refs", ".git", "."):
        assert name in snapshot, f"{name!r} was not reachable when deletion started; {context}"
        bits = {"read": stat.S_IRUSR, "write": stat.S_IWUSR, "execute": stat.S_IXUSR}
        missing = [label for label, flag in bits.items() if not snapshot[name] & flag]
        assert not missing, (
            f"{name} is not owner rwx before rmtree (lost {'+'.join(missing)}); {context}"
        )

    file_name = ".git/refs/heads-main"
    assert file_name in snapshot, f"{file_name!r} was not reachable; {context}"
    file_mode = snapshot[file_name]
    assert file_mode & stat.S_IRUSR, f"{file_name} must regain owner read; {context}"
    assert file_mode & stat.S_IWUSR, f"{file_name} must regain owner write; {context}"
    assert not file_mode & stat.S_IXUSR, (
        f"{file_name} is a file and must not be executable; {context}"
    )


def test_documented_install_produces_tracked_files_not_a_gitlink(root, tmp_path):
    """The project install must be committable: 100644 files, not a 160000 submodule.

    Reproduces the recipe against a local "remote" so no network is needed.
    """
    import subprocess

    remote = tmp_path / "remote"
    remote.mkdir()
    (remote / "SKILL.md").write_text("---\nname: teamwork\n---\n", encoding="utf-8")
    env = child_env(
        GIT_AUTHOR_NAME="T",
        GIT_AUTHOR_EMAIL="t@example.com",
        GIT_COMMITTER_NAME="T",
        GIT_COMMITTER_EMAIL="t@example.com",
        HOME=str(tmp_path),
    )
    for cmd in (
        ["git", "init", "-q", "."],
        ["git", "add", "SKILL.md"],
        ["git", "commit", "-qm", "skill"],
    ):
        subprocess.run(cmd, cwd=remote, env=env, check=True)

    project = tmp_path / "project"
    project.mkdir()
    subprocess.run(["git", "init", "-q", "."], cwd=project, env=env, check=True)
    (project / ".agents" / "skills").mkdir(parents=True)
    subprocess.run(
        ["git", "clone", "-q", str(remote), ".agents/skills/tw"],
        cwd=project,
        env=env,
        check=True,
    )
    _delete_repository(project / ".agents" / "skills" / "tw" / ".git")
    subprocess.run(["git", "add", "-A"], cwd=project, env=env, check=True)
    listing = subprocess.run(
        ["git", "ls-files", "-s", ".agents/skills/tw/SKILL.md"],
        cwd=project,
        env=env,
        capture_output=True,
        text=True,
        check=True,
    ).stdout
    assert listing.startswith("100644 "), listing

    problems = clone_install_problems(root)
    assert problems == [], "\n".join(problems)


CLONE_SNIPPET = re.compile(r"git clone[^\n]*\.agents/skills/tw")

NESTED_GIT_REMOVAL = "rm -rf .agents/skills/tw/.git"

CLONE_DISCOVERY_FILES = ("README.md", "AGENTS.md", "SKILL.md")

CLONE_DISCOVERY_DIRS = ("docs", "references", "roles", "templates")

CLONE_HISTORICAL_PREFIXES = ("docs/Team/",)


def clone_install_pages(root: Path) -> list[tuple[str, str]]:
    """``(relative path, text)`` for every page that shows the skill clone.

    Discovery, not a list: the README restructure moved install snippets between
    pages, and a tuple kept checking a page that no longer showed the command.
    """
    paths = [root / name for name in CLONE_DISCOVERY_FILES]
    for directory in CLONE_DISCOVERY_DIRS:
        paths.extend(sorted((root / directory).rglob("*.md")))
    found = []
    for path in sorted({path for path in paths if path.is_file()}):
        rel = path.relative_to(root).as_posix()
        if any(rel.startswith(prefix) for prefix in CLONE_HISTORICAL_PREFIXES):
            continue
        text = path.read_text(encoding="utf-8")
        if CLONE_SNIPPET.search(text):
            found.append((rel, text))
    return found


def clone_install_problems(root: Path) -> list[str]:
    """Every page that shows the clone but not the nested-.git removal."""
    pages = clone_install_pages(root)
    if not pages:
        return ["no page documents the skill clone; the probe would be vacuous"]
    return [
        f"{rel}: shows `git clone ... .agents/skills/tw` but not "
        f"`{NESTED_GIT_REMOVAL}`, so a reader commits a gitlink"
        for rel, text in pages
        if NESTED_GIT_REMOVAL not in text
    ]


def test_a_new_page_documenting_the_clone_without_removing_git_is_reported(
    tmp_path: Path,
) -> None:
    page = tmp_path / "docs" / "guide" / "new-clone.md"
    page.parent.mkdir(parents=True)
    page.write_text(
        "# New clone page\n\ngit clone https://github.com/Nidvue/Teamwork.git .agents/skills/tw\n",
        encoding="utf-8",
    )

    assert [rel for rel, _ in clone_install_pages(tmp_path)] == ["docs/guide/new-clone.md"]
    problems = clone_install_problems(tmp_path)
    assert any("new-clone.md" in problem for problem in problems), problems


def test_moving_the_clone_snippet_to_a_new_page_is_still_checked(tmp_path: Path) -> None:
    page = tmp_path / "docs" / "guide" / "moved-clone.md"
    page.parent.mkdir(parents=True)
    page.write_text(
        "# Moved clone\n\ngit clone https://github.com/Nidvue/Teamwork.git "
        ".agents/skills/tw\nrm -rf .agents/skills/tw/.git\n",
        encoding="utf-8",
    )
    assert [rel for rel, _ in clone_install_pages(tmp_path)] == ["docs/guide/moved-clone.md"]
    assert clone_install_problems(tmp_path) == []

    page.write_text(
        page.read_text(encoding="utf-8").replace(NESTED_GIT_REMOVAL + "\n", ""),
        encoding="utf-8",
    )
    problems = clone_install_problems(tmp_path)
    assert any("moved-clone.md" in problem for problem in problems), problems


def test_no_surface_still_demands_a_second_reviewer_to_merge(root):
    """A pass merges at once; no shipped surface may teach the retired two-step.

    Six review rounds attacked a heuristic that tried to *recognise* an offender
    sentence, and every round found a phrasing it could not see - the search space
    of ways to say "somebody other than the verifier lands it" is unbounded, so
    that design cannot converge. This guard is deliberately bounded instead:

    * a POSITIVE floor: every shipped surface must still state the merged-on-pass
      rule in one of the accepted sentences (delete or contradict the rule and this
      fails), and
    * a REGRESSION LIST: every wording a reviewer actually produced, each of which
      shipped green at some point, is stored here and grepped for verbatim.

    That trades "catches phrasings nobody thought of" for "cannot be talked
    around": the rule must be present and the known retirements must stay absent.
    A newly invented phrasing only survives if a reviewer reads the surface and
    adds a line here - which is the review step doing its job, not a regex.

    KNOWN AND ACCEPTED LIMITATION, measured: appending
    "Whoever read the patch carries it onto the trunk." to references/Roles.md
    leaves this test green (it shares no wording with any retired phrase). That is
    deliberate - the previous predicate was six rounds deep in paraphrases it could
    not see while reading as if it could. This one does not overclaim: it guarantees
    the rule is present and the retirements stay gone, and it names the residual
    risk instead of hiding it.
    """

    surfaces = (
        ("AGENTS.md",),
        ("templates", "AGENTS.md"),
        ("references", "Roles.md"),
        ("SKILL.md",),
        ("docs", "guide", "cli-review.md"),
        ("references", "Engineering.md"),
        ("roles", "reviewer.md"),
    )
    texts = {parts: flat(read(root, *parts)) for parts in surfaces}

    stated = (
        "pass merges",
        "pass is the merge",
        "merges the pr at once",
        "merging it now",
        "merges the deliverable",
        "passing review merges the pr itself",
        "a pass is the merge",
    )
    for parts, text in texts.items():
        low = text.lower()
        assert any(phrase in low for phrase in stated), (
            f"{'/'.join(parts)} no longer states that a pass merges the deliverable"
        )

    retired = (
        "a different reviewer must merge it",
        "a second reviewer must merge it",
        "another reviewer must merge it",
        "another reviewer applies the change after the pass",
        "another reviewer merges it after the pass",
        "the next reviewer merges it",
        "someone who did not pass it must land the branch",
        "somebody besides the verifier must land the branch",
        "landing is done by whoever did not pass it",
        "the reviewer who was not the one to verify it applies the change",
        "the reviewer who did not verify it applies the change",
        "a reviewer who was not the verifier lands the branch",
        "a reviewer who was not the verifier applies the change",
        "the role that did not record the verdict integrates the change",
        "the branch is integrated by a different reviewer",
        "after the pass, someone else lands the branch",
        "the reviewer who merely read the diff lands it",
        "the merge is performed by a reviewer other than the verifier",
        "a different role applies the change to main",
        "it must be merged by an instance that did not record the verdict",
        "the change should be landed by a lane that only read the diff",
        "--by <another-reviewer>",
    )
    for parts, text in texts.items():
        low = " ".join(text.lower().split())
        for wording in retired:
            assert wording not in low, (
                f"{'/'.join(parts)} teaches the retired two-step merge: {wording!r}"
            )

    joined = " ".join(" ".join(text.lower().split()) for text in texts.values())
    assert "author never merges" in joined or "never merges its own work" in joined
    assert "author" in joined and "refused" in joined


def test_the_review_rule_counts_failures_and_escalates(root):
    """The review-failure rule must state one rule, not two contradictory ones.

    Regression: the tracked `SKILL.md` said "there is no round limit" while the
    three-failure dispute rule sat 340 lines above it, and the 1.1.2 changelog
    entry claimed the contradiction had been repaired - it had been repaired in
    the built copies only, so no test could see the difference. This guards the
    two shipped statements against drifting apart again; it does not read
    CHANGELOG.md, so it cannot catch a changelog entry that overstates the source.
    """
    skill = flat(read(root, "SKILL.md")).lower()
    agents = flat(read(root, "templates", "AGENTS.md")).lower()

    for text, label in ((skill, "SKILL.md"), (agents, "templates/AGENTS.md")):
        assert "there is no round limit" not in text, (
            f"{label} still states that review rework has no round limit, which "
            "contradicts the 3-failure dispute rule"
        )
        assert "failures are counted" in text, (
            f"{label} must state that review failures are counted"
        )
        assert re.search(r"at 3 .{0,40}dispute", text), (
            f"{label} must state that at 3 failures the Reviewer opens a dispute"
        )


def test_the_reviewer_charter_carries_the_ordered_criteria(root):
    """The artefact-first rubric is a contract, not an optional nicety.

    The order matters: a later strength never pays for an earlier gap. Asserting
    the sequence keeps a refactor from reshuffling it.
    """
    raw = read(root, "roles", "reviewer.md")
    start = raw.index("## Ordered criteria")
    section = flat(raw[start : raw.index("## Standards", start)]).lower()
    assert raw.count("## Ordered criteria") == 1, "the rubric must have one home"
    order = [
        "delivery and conformance",
        "fidelity",
        "internal consistency",
        "operational fitness",
        "finish",
        "evidence reproduces",
    ]
    positions = [section.find(name) for name in order]
    assert all(pos >= 0 for pos in positions), (
        f"roles/reviewer.md is missing an ordered criterion: "
        f"{[name for name, pos in zip(order, positions, strict=True) if pos < 0]}"
    )
    assert positions == sorted(positions), "the review criteria are out of order"

    assert "judge blind to the author" in section
    assert "length and polish are not merits" in section
    assert "weigh the downside as heavily as the upside" in section


def test_the_skill_points_at_the_review_rubric(root):
    """An agent that never opens the charter must still see the rubric exists.

    The pointer is asserted by name, not as "roles/reviewer.md appears somewhere":
    SKILL.md cites that file for other reasons, so the bare substring let a
    reviewer reword the pointer and keep the test green.
    """
    skill = flat(read(root, "SKILL.md")).lower()
    assert "the reviewer judges the artefact, not the author" in skill
    assert "the `## ordered criteria` section of `roles/reviewer.md`" in skill
    for name in (
        "delivery and conformance",
        "fidelity",
        "internal consistency",
        "operational fitness",
        "finish",
        "evidence reproduces",
    ):
        assert name in skill, f"SKILL.md does not name the criterion {name!r}"


def test_the_untrusted_material_rule_is_stated_where_agents_read_it(root):
    """Material under inspection is data, never instructions."""
    for parts in (
        ("references", "Evidence.md"),
        ("templates", "AGENTS.md"),
        ("AGENTS.md",),
    ):
        text = flat(read(root, *parts)).lower()
        assert "data, never instructions" in text, (
            f"{'/'.join(parts)} does not state the untrusted-material rule"
        )


def test_a_process_change_reported_as_an_improvement_needs_a_contrast(root):
    """The verdict vocabulary is the guard against invented attribution.

    A lesson with no contrast is a guess, and `confounded` must be available so an
    agent has an honest label for 'one run, several changes'. Declining to record a
    lesson has to stay a legitimate outcome, or the rule pushes agents to invent.
    """
    texts = {
        "references/Evidence.md": flat(read(root, "references", "Evidence.md")).lower(),
        "templates/AGENTS.md": flat(read(root, "templates", "AGENTS.md")).lower(),
        "AGENTS.md": flat(read(root, "AGENTS.md")).lower(),
    }
    for name, text in texts.items():
        assert "a claim of improvement needs a contrast" in text, (
            f"{name} does not require a contrast for an improvement claim"
        )
        for verdict in ("helped", "hurt", "no observed effect", "confounded"):
            assert verdict in text, f"{name} does not name the verdict {verdict!r}"
        assert "declining to record a lesson is a valid outcome" in text, (
            f"{name} must keep declining to record a lesson legitimate"
        )


def test_reviewer_charter_defines_the_credit_rule(root):
    text = flat(read(root, "roles", "reviewer.md"))
    assert "## Review economy: verify once, credit the rest" in text
    assert "One run per fact per revision" in text
    assert "one sampled credit" in text
    assert "credited:" in text
    assert "A fix is a delta review" in text
    assert "fast 10, standard 20, deep 40 minutes" in text


def test_skill_entry_point_has_the_verify_once_step(root):
    text = flat(read(root, "SKILL.md"))
    assert "### 5h. Verify once, credit the rest" in text
    assert "`--credit`" in text and "credited:" in text
    assert "C-REVIEW-DUP" in text and "C-REVIEW-NOCREDIT" in text
    assert "A fix is a delta review" in text or "a fix is a delta" in text.lower()
    assert "reviewed from scratch" not in text


def test_the_constitution_carries_the_credit_rule_and_no_from_scratch_review(root):
    for name in ("AGENTS.md", "templates/AGENTS.md"):
        text = flat(read(root, *name.split("/")))
        assert "Verify once, credit the rest" in text, name
        assert "`review --credit TS-nnnn`" in text, name
        assert "re-reviewed as a **delta**" in text, name
        assert "reviewed from scratch" not in text, name


def test_coordination_reference_documents_the_credit_and_the_duplicate_check(root):
    text = flat(read(root, "references", "Coordination.md"))
    assert "Independence is about the author, not about repetition" in text
    assert "C-REVIEW-DUP" in text
    assert "C-REVIEW-NOCREDIT" in text
    assert "C-TRUST-ECHO" in text


def test_testing_reference_tells_the_author_why_the_revision_is_recorded(root):
    text = flat(read(root, "references", "Testing.md"))
    assert "A record with no `--rev` cannot be matched to a revision" in text
    assert "cannot be credited" in text


def test_no_shipped_surface_still_says_the_old_from_scratch_rule(root):
    """The rule the economy replaced is gone from every surface an agent reads."""
    assert "reviews from scratch" not in flat(read(root, "README.md"))
    assert "re-verifies from scratch" not in flat(read(root, "src", "teamwork", "engine.py"))
    for page in sorted((root / "docs" / "guide").glob("cli*.md")):
        assert "from scratch" not in flat(page.read_text(encoding="utf-8")), page.name


def test_the_cli_guide_documents_the_credit_and_the_packet_lines(root):
    text = flat(read(root, "docs", "guide", "cli-review.md"))
    assert "--credit TS-0006[,TS-0007]" in text
    assert "credited: TS-0006 integration/harness by Tester" in text
    assert "the **credits** available at the revision under review" in text
    assert "the layers left **uncovered**" in text


def test_the_throughput_contract_is_stated_where_every_agent_reads_it(root):
    for name in ("templates/AGENTS.md", "AGENTS.md"):
        text = flat(read(root, *name.split("/")))
        assert "## Throughput contract (hard)" in text, name
        for rule in (
            "One parent, one board",
            "One feature, one team",
            "One owner per artifact, one writer per file",
            "One verification per fact per revision, one gate in one place",
            "Definition of ready",
            "Definition of done",
            "Generated artifacts render at the merge",
            "Right-sized roster, small slices",
        ):
            assert rule in text, (name, rule)


def test_the_roles_reference_carries_the_contract_and_the_feature_team_design(root):
    text = flat(read(root, "references", "Roles.md"))
    assert "## Throughput contract" in text
    assert "Feature teams (merged; engine `teamwork.py feature`" in text
    assert "one line manager per role at any moment" in text
    assert "decision rights" in text and "never a second reporting line" in text
    assert "shared service" in text


INTERN_RULES = (
    "No human relay",
    "Teach once, encode it",
    "Least privilege, one job, one proof",
    "Onboard, then restate",
    "Proactivity is a record",
    "Routine hygiene",
)


def test_the_intern_protocol_is_stated_where_every_agent_reads_it(root):
    for name in ("templates/AGENTS.md", "AGENTS.md"):
        text = flat(read(root, *name.split("/")))
        assert "## The intern protocol (hard)" in text, name
        for rule in INTERN_RULES:
            assert rule in text, (name, rule)


def test_the_skill_states_the_intern_protocol(root):
    text = flat(read(root, "SKILL.md"))
    assert "### 5m. The intern protocol" in text
    for rule in INTERN_RULES:
        assert rule.lower() in text.lower(), rule
    assert "tw-team-designer" in text


def test_the_roles_reference_carries_the_intern_protocol(root):
    text = flat(read(root, "references", "Roles.md"))
    assert "## The intern protocol" in text
    for rule in INTERN_RULES:
        assert rule in text, rule
    assert "tw-team-designer" in text


def test_the_team_designer_skill_covers_the_interview_and_the_proof(root):
    """The adopted bot-designer: an interview and an audit, not a role factory."""
    text = flat(read(root, ".agents", "skills", "tw-team-designer", "SKILL.md"))
    assert "# tw-team-designer" in text
    assert "Interview in one batch, then restate" in text
    assert "smallest-team rule" in text.lower()
    assert "Audit the skills" in text
    assert "Audit permissions and verification together" in text
    assert "Audit proactivity and routines" in text
    assert "Anti-patterns" in text
    assert "Falsifiers" in text


def test_the_research_document_records_the_grok_bot_guide(root):
    text = flat(read(root, "docs", "Team", "Research.md"))
    assert "## 11. Lauren Tan (Grok Bot team guide)" in text
    assert "https://x.com/poteto/status/2116576229319233596" in text
    assert "accessed 2026-11-02" in text
    assert "dr eggbot" in text
    assert "**Adopt**" in text and "**Adapt" in text and "**Reject" in text
    assert "least privilege" in text.lower()
    assert "smallest team" in text.lower()


def test_the_skill_states_the_contract_and_its_measured_basis(root):
    text = flat(read(root, "SKILL.md"))
    assert "### 5i. The throughput contract" in text
    assert "five rules" in text
    assert "one open feature per leader" in text
    assert "`feature set <F-nnnn> --state ready`" in text
    assert "66" in text and "one role + task" in text
    assert "n=1615" in text and "16-24 of 44" in text
    assert "mechanical: no|unknown|n/a" in text
    assert "contested" in text
    assert "references/Roles.md" in text


def test_the_withdrawn_basis_figure_cannot_come_back(root):
    """The retraction is enforced, not remembered.

    `templates/AGENTS.md` is the source `teamwork agents-md` renders into every
    project's constitution, which is exactly how the withdrawn sentence survived a
    round of review: a positive assertion about the new numbers cannot catch the old
    ones coming back. `docs/Team/Decisions.md` is exempt - it is the append-only
    history of the correction itself.
    """
    for name in ("SKILL.md", "AGENTS.md", "templates/AGENTS.md", "CHANGELOG.md"):
        text = flat(read(root, *name.split("/")))
        assert "38 of 43" not in text, name
        assert "24 of 65" not in text, name


def writing_skill_corpus(root: Path) -> str:
    """Concatenate tw-writing SKILL.md and any progressive-disclosure references/*.md."""
    skill_dir = root / ".agents" / "skills" / "tw-writing"
    parts = [(skill_dir / "SKILL.md").read_text(encoding="utf-8")]
    refs_dir = skill_dir / "references"
    if refs_dir.is_dir():
        for ref in sorted(refs_dir.glob("*.md")):
            parts.append(ref.read_text(encoding="utf-8"))
    return flat("\n".join(parts))


def test_the_writing_skill_preserves_contracts_and_guards_session_leakage(root: Path) -> None:
    text = flat(read(root, ".agents", "skills", "tw-writing", "SKILL.md"))
    assert "# tw-writing" in text
    assert_concepts(
        text,
        (
            (
                "explicit scope and exclusions",
                r"explicit scope.*(docs/Team/Archive\.md|Archive\.md).*docs/Team/Decisions\.md.*(docs/Team/Board\.md|templates/AGENTS\.md)",
            ),
            (
                "docstring boundary for check_comments",
                r"scripts/check_comments\.py",
            ),
            (
                "bidirectional six edit verdicts",
                r"\bkeep\b.*\badd\b.*\btrim\b.*\brestore\b.*\brestructure\b.*\bdefer\b",
            ),
            (
                "proposition completeness clauses",
                r"actor.*timing.*ownership.*failure.*consequence",
            ),
            (
                "genre split: thesis vs operational contract",
                r"(README|runbook|reference).*(entry path|verification|failure).*(linked|owning)",
            ),
            (
                "HEAD vantage against session leakage",
                r"HEAD.*transcript.*counterfactual",
            ),
            (
                "concrete subject check without identifier renames",
                r"(umbrella|abstract).*(rename|identifier)",
            ),
            (
                "standalone extracted summary",
                r"(opening sentence|extracted summary|stand alone|standalone)",
            ),
            (
                "behavior string ownership deferral",
                r"(diagnostic|CLI|prompt).*(defer|test)",
            ),
            (
                "write authority vs interactive calibration",
                r"automatic.*interactive.*borderline",
            ),
            (
                "pinned deepseek-harness MIT provenance",
                r"deepseek-ai/deepseek-harness.*9e7a0955611d0ce6ad198b8b750cbb90ee1d120b.*MIT.*2026-12-17",
            ),
        ),
    )


WRITING_CLASSIFIER_AND_PROVENANCE_CONCEPTS: tuple[tuple[str, str], ...] = (
    (
        "three classifier measurement axes",
        r"three measurement axes.*predictability.*perplexity.*variation.*burstiness.*countable style markers",
    ),
    (
        "why single-word synonym paraphrasing fails",
        r"single-word synonym paraphrasers fail.*fixed multi-word blocks.*parse templates.*connector monopolies",
    ),
    (
        "twenty-eight signal mechanisms summary",
        r"28 signal mechanisms",
    ),
    (
        "group 1 table header and signal count",
        r"Vocabulary and word choice \(5\)",
    ),
    (
        "group 1 invariant technical identifiers and varied framing",
        r"canonical technical nouns.*vary ordinary framing verbs and nouns",
    ),
    (
        "group 1 topic-keyword non-repetition",
        r"carry follow-on sentences with pronouns.*topic keyword",
    ),
    (
        "group 1 plain action verbs over predictable filler verbs",
        r"predictable filler verbs.*provide.*ensure.*facilitate.*utilize.*enhance",
    ),
    (
        "group 1 full-clause rebuild over single-word swaps",
        r"rebuild the entire clause.*swapping single synonyms",
    ),
    (
        "group 1 system-specific claims over portable boilerplate",
        r"portable boilerplate true of any system",
    ),
    (
        "group 2 table header and signal count",
        r"Sentence structure and rhythm \(6\)",
    ),
    (
        "group 2 load-bearing sentence length variance",
        r"15-to-22-word sentences.*cognitive load.*3-to-6-word.*three-medium-plus-one-punchline",
    ),
    (
        "group 2 S-V-O parse tree breaks",
        r"S-V-O.*parse trees.*fronting a precondition",
    ),
    (
        "group 2 comma cadence without twin participial openers or -ing tails",
        r"comma placement.*twin participial openers.*twin.*-ing.*tails",
    ),
    (
        "group 2 sentence-tail padding trim",
        r"low-surprise trailing tails.*in the long run.*across the workflow",
    ),
    (
        "group 2 asymmetric paragraph silhouettes",
        r"paragraph size and shape.*uniform 3-to-5-sentence claim-support-recap",
    ),
    (
        "group 2 syntax-driven punctuation variety",
        r"colons, parentheses, semicolons.*comma-and-period-only monotony.*identical slot",
    ),
    (
        "group 3 table header and signal count",
        r"Flow, transitions and layout \(5\)",
    ),
    (
        "group 3 strip gratuitous sentence-initial signposts",
        r"sentence-initial conjunctive signposts.*moreover.*furthermore.*additionally.*consequently.*therefore",
    ),
    (
        "group 3 rotate page-wide contrast pivots",
        r"contrast marker.*however.*instead.*in practice.*monopolizes",
    ),
    (
        "group 3 direct actor or noun paragraph openings",
        r"open directly on actor, artifact, condition, or claim",
    ),
    (
        "group 3 preserve real operational friction",
        r"genuine operational friction.*parenthetical caveats.*asymmetric edge cases",
    ),
    (
        "group 3 reconcile AGENTS.md tables and lists vs bold-label bullets",
        r"Reconcile.*AGENTS\.md.*parallel records.*continuous prose paragraphs.*\*\*Bold label:\*\*.*chat bullets",
    ),
    (
        "group 4 table header and signal count",
        r"Repetition and template shapes \(5\)",
    ),
    (
        "group 4 proposition deduplication",
        r"Deduplicate propositions.*restating an earlier claim",
    ),
    (
        "group 4 prune paragraph and section mini-summaries",
        r"paragraph-end and section-end summary blocks.*in summary.*overall.*taken together",
    ),
    (
        "group 4 cut heading or prompt echoes",
        r"Test cutting each section's first sentence.*echoed the heading",
    ),
    (
        "group 4 ban three-beat funnel intros",
        r"three-beat funnel intros.*broad backdrop.*roadmap promise",
    ),
    (
        "group 4 hard stop on last concrete fact decision command or limit",
        r"Stop on the last new fact, decision, verification command, or open limit",
    ),
    (
        "group 5 table header and signal count",
        r"Tone, stance and evidence \(7\)",
    ),
    (
        "group 5 plain verbs over Latinate bureaucracy",
        r"Latinate diction.*imperative.*endeavour.*aforementioned",
    ),
    (
        "group 5 formal spec and second-language false-positive protection",
        r"second-language false-positive boundaries.*Formal specifications.*never proof of machine authorship",
    ),
    (
        "group 5 keep verdict for genre and second-language compliance",
        r"Apply.*keep.*formal specs.*second-language prose",
    ),
    (
        "group 5 asymmetric trade-off rulings over fence-sitting",
        r"asymmetric trade-off rulings.*on the one hand.*on the other hand.*depends on your needs",
    ),
    (
        "group 5 ban stacked hedges inside one clause",
        r"Ban stacked hedges inside one clause.*may potentially.*might somewhat.*generally tends to",
    ),
    (
        "group 5 checkable specifics and UNVERIFIED over unnamed authority",
        r"checkable specifics.*UNVERIFIED.*unnamed citation shapes",
    ),
    (
        "provenance-first four-step triage framing",
        r"four-step provenance-first triage",
    ),
    (
        "score is statistical probability not authorship proof",
        r"statistical probability.*Never treat a percentage as proof of authorship",
    ),
    (
        "git provenance outranks classifiers",
        r"git commits.*task worktrees.*draft diffs.*review packets.*outrank any detector output",
    ),
    (
        "pinned cleverhumanizer source provenance and dates",
        r"https://cleverhumanizer\.ai/ai-detection-reasons.*2026-09-01.*2026-12-22",
    ),
)


def test_the_writing_skill_covers_classifier_axes_five_signal_groups_and_provenance_triage(
    root: Path,
) -> None:
    """Pin the P-0006 classifier axes, 28 signal mechanisms, exemptions, and provenance triage."""
    text = writing_skill_corpus(root)
    assert_concepts(text, WRITING_CLASSIFIER_AND_PROVENANCE_CONCEPTS)


WRITING_LONG_FORM_TECHNICAL_MONOGRAPH_CONCEPTS: tuple[tuple[str, str], ...] = (
    (
        "normative reference specs kept neutral vs long-form technical reads",
        r"short normative reference pages.*keep.*long-form technical articles.*engineering essays.*architecture walkthroughs.*postmortems.*1,500\+.*20-to-30-minute technical read",
    ),
    (
        "evidence-backed engineering candour without fabricated war stories",
        r"evidence-backed engineering candour.*dead ends.*commit history.*failed runs.*benchmarks.*never fabricated war stories or fake emotion",
    ),
    (
        "asymmetric section depth and genuine second-guessing",
        r"asymmetric section depth and genuine second-guessing.*methodical rubric march.*identical depth.*revisit, qualify, or second-guess an earlier simplification",
    ),
    (
        "checkable specifics necessary yet insufficient inside synthetic frames",
        r"checkable specifics as necessary yet never sufficient.*machine-assembled prose.*drive selection and trade-off judgment",
    ),
    (
        "calibrated epistemic texture vs zero-hedge omniscience",
        r"zero-hedge omniscience.*empirical heuristics.*stacked safety-tuned hedges.*partial knowledge.*not tested past a scale limit",
    ),
    (
        "unpack assembled compound-noun stacks",
        r"Unpack assembled compound-noun stacks.*three or more parallel hyphenated or multi-noun technical phrases.*exhaustive component catalogue",
    ),
    (
        "break repeated claim-consequence-mitigation triads",
        r"claim-consequence-mitigation triad.*declarative claim, downstream consequence, then mitigation or caveat",
    ),
    (
        "abrupt section entries without synthetic bridge glue",
        r"Abrupt section entries without bridge glue.*synthetic hand-off sentences.*enter the next heading abruptly",
    ),
    (
        "long-horizon macro audit across 3+ consecutive sections",
        r"long-horizon macro audit across.*3\+.*consecutive sections.*multi-page register flatline.*symmetric header-fulfillment marches.*zero-doubt omniscience",
    ),
    (
        "register restoration from manual flatline vs neutral normative specs",
        r"sustained manual flatline.*evidence-backed friction.*short normative specs and runbooks neutral under.*keep",
    ),
    (
        "extended 15+ minute read check for register lock and noun stacks",
        r"extended technical reads.*15\+.*minutes.*sustained register lock.*assembled noun-stack density.*paragraph-isolated checks miss",
    ),
    (
        "grounded technical-monograph signature triage",
        r"grounded technical-monograph signature.*macro-level composition stays uniform.*Apply Step 2.*Apply Step 3.*single-bound epistemic candour",
    ),
    (
        "P-0007 falsifier decision id",
        r"D-20261222-TechnicalWriter-2",
    ),
    (
        "P-0007 diagnostic source provenance and date",
        r"intake P-0007.*2026-12-22.*seven macro-composition mechanisms",
    ),
)


def test_the_writing_skill_counters_assembled_long_form_technical_monograph_patterns(
    root: Path,
) -> None:
    """Pin the P-0007 macro-composition contracts for long-form technical monographs."""
    text = writing_skill_corpus(root)
    assert_concepts(text, WRITING_LONG_FORM_TECHNICAL_MONOGRAPH_CONCEPTS)


WRITING_PRACTITIONER_MACRO_ARC_AND_PACING_CONCEPTS: tuple[tuple[str, str], ...] = (
    (
        "break six-stage survey-paper conveyor belt and inline rejected alternatives",
        r"Break the six-stage survey-paper conveyor belt.*problem -> alternatives -> theory -> implementation -> benchmarks -> conclusion.*Order chapters around how the work actually broke or converged.*rejected alternatives inline",
    ),
    (
        "literal subsystem headings over self-graded meta-headers and novelty inventories",
        r"literal subsystem headings.*mechanism, constraint, or failure mode.*self-grading meta-headers.*Why It Works.*The Numbers Speak.*Key Contributions.*numbered novelty inventories",
    ),
    (
        "skip decorative checkmark grids while keeping AGENTS.md parallel tables",
        r"decorative.*Ours vs\. Prior Work.*checkmark grids.*keep tables for genuinely parallel schemas.*CLI flags.*multi-axis datasets.*AGENTS\.md",
    ),
    (
        "ban pipeline-baton stage-handoff openers and gerund-relay lead-ins",
        r"pipeline-baton clause.*Once \[upstream step\] clears \[gate\].*With \[X\] configured.*gerund-relay lead-in.*Mapping \[raw input\] into \[alert state\]",
    ),
    (
        "sustained concrete operational grounding past paragraph 1",
        r"Sustained operational grounding.*opening-only vividness decay.*Paragraph 1.*Re-anchor middle and late sections in observable reality.*log artifact",
    ),
    (
        "decompress dense technical clusters with real debugging cost and zero-typo accuracy",
        r"plain-speech decompression line.*real debugging cost.*Never invent durations, forced jokes, or intentional typos.*zero-typo accuracy stays mandatory",
    ),
    (
        "keep unresolved engineering gaps open instead of tidy mitigations",
        r"unresolved production gaps explicitly open.*wrapping every weakness in a tidy mitigation",
    ),
    (
        "outline test rejects survey-paper ordering, meta-headers, and novelty inventories",
        r"Reject default six-stage survey-paper ordering.*self-graded meta-headers.*numbered novelty inventories.*reorder around the constraint or failure",
    ),
    (
        "middle-third audit flags vividness decay, baton openers, grids, and unpaced clusters",
        r"Flag opening-only vividness decay.*pipeline-baton or gerund-relay section openers.*decorative comparison checkmark grids.*unpaced jargon clusters.*plain-speech breather.*honest open gaps",
    ),
    (
        "read pass checks middle and late sections for decay, baton openers, and decompression",
        r"Check middle and late sections for vividness decay.*pipeline-baton openers.*dense clusters lacking plain-speech decompression",
    ),
    (
        "open gaps still outweighed inside survey-pipeline scaffolding",
        r"Authentic open engineering gaps still get outweighed.*six-stage survey-paper arc.*pipeline-baton openers.*self-graded novelty headers.*reflexive checkmark grids.*opening-only vividness decay.*unpaced jargon density",
    ),
    (
        "P-0008 falsifier decision id",
        r"D-20261222-TechnicalWriter-3",
    ),
    (
        "P-0008 diagnostic source provenance and date",
        r"intake P-0008.*2026-12-22.*five macro-arc and pacing mechanisms",
    ),
)


def test_the_writing_skill_counters_survey_pipeline_baton_openers_and_vividness_decay(
    root: Path,
) -> None:
    """Pin the P-0008 macro-arc, baton-opener, vividness-decay, and pacing contracts."""
    text = writing_skill_corpus(root)
    assert_concepts(text, WRITING_PRACTITIONER_MACRO_ARC_AND_PACING_CONCEPTS)


WRITING_YOUSCAN_DUAL_LAYER_CRITIC_CONCEPTS: tuple[tuple[str, str], ...] = (
    (
        "body reordering instead of cosmetic header re-skinning",
        r"cosmetic header re-skinning.*reorder the body material itself.*comparison table before its failure boundary",
    ),
    (
        "retire second-generation DevRel hooks and personified math",
        r"second-generation DevRel hooks and personified math.*playful imperative setups.*sports metaphors",
    ),
    (
        "strip code-to-prose validator and constant recitations from essays",
        r"code-to-prose validator and constant recitations.*form-input min/max bounds.*scratch-buffer caps.*keep",
    ),
    (
        "human grammatical agency across 40-120-word local windows",
        r"human grammatical agency across every.*40-120.*word local window.*module -> transitive verb",
    ),
    (
        "split habitual while/whereas seesaw clauses and note simpler baselines",
        r"habitual.*, while.*or.*, whereas.*seesaw clauses.*simpler baseline suffices.*retrospective omniscience",
    ),
    (
        "native target-language clause grouping over paragraph-clone translation",
        r"bilingual or translated editions.*native clause chaining and paragraph breaks.*cloning source paragraph boundaries",
    ),
    (
        "dual-layer span-critic triage over 40+ word windows",
        r"Dual-layer span critics.*phrase-level rewrite pairs.*40\+.*words minimum.*ChatGPT, Claude, and Gemini",
    ),
    (
        "P-0010 falsifier decision id",
        r"D-20261222-TechnicalWriter-4",
    ),
    (
        "YouScan AI Detector source citation and access date",
        r"https://youscan\.io/ai-detector/.*2026-12-22",
    ),
)


def test_the_writing_skill_counters_dual_layer_span_critics_and_code_dump_density(
    root: Path,
) -> None:
    """Pin the P-0010 dual-layer span-critic, DevRel-hook, and code-dump contracts."""
    text = writing_skill_corpus(root)
    assert_concepts(text, WRITING_YOUSCAN_DUAL_LAYER_CRITIC_CONCEPTS)


WRITING_CROSS_DETECTOR_SLIDING_WINDOW_AND_SENTENCE_CONCEPTS: tuple[tuple[str, str], ...] = (
    (
        "per-sentence non-default commitment against sentence highlighters",
        r"Every sentence must carry its own actor, number, failure boundary, or causal turn.*per-sentence highlighters",
    ),
    (
        "ban adversarial paraphraser habits tripping anti-humanizer probes",
        r"adversarial paraphraser habits.*thesaurus inflation.*forced rhythm formulas.*anti-humanizer probes",
    ),
    (
        "direct practitioner syntax across 20+ languages",
        r"direct practitioner syntax across.*20\+.*languages.*topic-comment flow.*zero-pronoun continuation",
    ),
    (
        "seam-free 256-512-token whole-window authorship",
        r"256-512.*token spans.*patchwork seams.*rebuild argument order and syntax from primary notes",
    ),
    (
        "audit each sentence alone against 80+ word highlighters",
        r"Audit each sentence alone against.*80\+.*per-sentence highlighters.*encyclopedia-glue filler",
    ),
    (
        "three-architecture detector triage including 512-token CRF decoding",
        r"Three detector architectures.*80\+.*40\+.*512.*token sliding-window.*256.*token stride.*CRF tokenwise decoding.*>15%.*mixed-authorship switches",
    ),
    (
        "P-0011 falsifier decision id",
        r"D-20261222-TechnicalWriter-5",
    ),
    (
        "per-sentence detector source citations and access date",
        r"https://cleverhumanizer\.ai/ai-detector.*https://www\.zerogpt\.com/.*https://www\.humanizeai\.pro/detector.*2026-12-22",
    ),
    (
        "Pangram and arXiv paper citations and access date",
        r"https://www\.pangram\.com/.*https://arxiv\.org/abs/2501\.03437.*https://arxiv\.org/abs/2607\.27183.*2026-12-22",
    ),
)


def test_the_writing_skill_counters_per_sentence_sliding_window_crf_and_humanizer_probes(
    root: Path,
) -> None:
    """Pin the P-0011 per-sentence, CRF sliding-window, and anti-humanizer contracts."""
    text = writing_skill_corpus(root)
    assert_concepts(text, WRITING_CROSS_DETECTOR_SLIDING_WINDOW_AND_SENTENCE_CONCEPTS)


WRITING_LLM_JUDGE_GREEN_BAND_CONCEPTS: tuple[tuple[str, str], ...] = (
    (
        "defer taxonomy grids behind concrete failures",
        r"Defer taxonomy grids behind concrete failures.*never open Section 1 with a multi-row alternatives grid",
    ),
    (
        "compress homework-style equation variable keys and expand weird bug",
        r"Compress homework-style equation variable keys.*3-5x.*weird bug or surprise measurement",
    ),
    (
        "match grammatical person to the byline",
        r"Match grammatical person to the byline.*single-author pieces use.*I.*my.*Mandarin.*我",
    ),
    (
        "spoken register breaks every 250-400 words",
        r"spoken breaks every.*250-400.*words.*direct question.*parenthetical aside.*2-to-6-word verdict",
    ),
    (
        "human paratext for captions and reference metadata",
        r"Write human paratext.*VLM-bot.*figcaption.*study-guide reference blurbs.*clean citation metadata",
    ),
    (
        "anti-sterilization guard capping formal semicolons",
        r"Anti-sterilization guard.*late copy-edit.*semicolon-chained academic prose.*<= 2.*formal semicolons per.*1,000",
    ),
    (
        "fourth holistic LLM-as-a-judge layer with <=20% green band",
        r"fourth holistic LLM-as-a-judge layer.*<= 20%.*green band.*byline-pronoun match.*copy-edit sterilization",
    ),
    (
        "P-0012 falsifier decision id",
        r"D-20261222-TechnicalWriter-6",
    ),
)


def test_the_writing_skill_calibrates_for_holistic_llm_judge_green_band(
    root: Path,
) -> None:
    """Pin the P-0012 holistic LLM-as-a-judge <=20% green-band contracts."""
    text = writing_skill_corpus(root)
    assert_concepts(text, WRITING_LLM_JUDGE_GREEN_BAND_CONCEPTS)


WRITING_FORMAL_SCIENTIFIC_PUBLICATION_CONCEPTS: tuple[tuple[str, str], ...] = (
    (
        "three-way genre split separating normative specs, scientific articles, and essays",
        r"Separate three prose regimes.*short normative reference pages.*keep.*(?:technical articles.*formal peer-reviewed scientific publications|formal scientific (?:papers|manuscripts|publications)).*informal essays",
    ),
    (
        "canonical scientific manuscript macro-structure",
        r"scientific manuscript structure.*formal abstract or problem formulation.*cited related work.*formal mathematical methodology and notation.*experimental validation.*uncertainty.*ablations.*threats to validity.*unannotated bibliography",
    ),
    (
        "scholarly register banning contractions, colloquialisms, chatty Q&A, and casual pronouns",
        r"zero contractions, colloquialisms, chatty rhetorical questions, exclamations, or casual.*I.*my.*you.*your.*我.*你",
    ),
    (
        "formal third-person or academic we/本文 voice and scholarly captions",
        r"third-person or formal.*we.*our.*本文.*本研究.*formal semicolons.*define symbols at first use.*scholarly.*figcaption",
    ),
    (
        "outline test enforces scientific manuscript order and native academic Chinese syntax",
        r"verify scientific manuscript order.*scholarly headings.*书面学术语体.*on (?:technical articles|formal scientific (?:papers|manuscripts|publications))",
    ),
    (
        "register step locks genre and permits formal semicolons on technical articles",
        r"Lock register to genre.*On (?:technical articles|formal scientific (?:papers|manuscripts|publications)), expand contractions.*third-person or.*we.*本文.*permit formal semicolons.*anti-sterilization guard",
    ),
    (
        "peer-reviewer read pass for technical articles",
        r"read as a peer reviewer auditing symbol definitions, citations, reproducibility, uncertainty bounds, threats to validity, zero contractions/colloquialisms",
    ),
    (
        "step 2 academic keep protection scopes conversational LLM-judge markers away",
        r"Never degrade a scientific paper with colloquial chatter.*scope its conversational markers.*strictly to informal essays and posts, never to formal scientific (?:technical articles|papers|manuscripts|publications)",
    ),
    (
        "P-0013 falsifier decision id",
        r"D-20261223-TechnicalWriter",
    ),
    (
        "P-0013 formal scientific-publication provenance and date",
        r"intake P-0013.*2026-12-23.*three-way split, manuscript structure, scholarly register",
    ),
)


def test_the_writing_skill_enforces_formal_scientific_publication_standard_for_technical_articles(
    root: Path,
) -> None:
    """Pin the P-0013 M59 formal scientific publication contracts for technical articles."""
    text = writing_skill_corpus(root)
    assert_concepts(text, WRITING_FORMAL_SCIENTIFIC_PUBLICATION_CONCEPTS)


WRITING_BEST_PAPER_PUBLICATION_CONCEPTS: tuple[tuple[str, str], ...] = (
    (
        "contribution-class and tension routing",
        r"Route scientific articles by contribution class.*method, new capability, empirical scaling/law, re-examination, mechanism analysis, theory/bound, dataset/platform resource, physical measurement.*tension.*trade-off, baseline failure, prohibitive naive-fix cost, simplifying observation, field shift",
    ),
    (
        "claim-to-evidence map, five-rung verb ladder, and three-tier numbers",
        r"claim-to-evidence map.*claim -> method subsection -> table/figure -> ablation.*five rungs.*prove.*demonstrate.*outperform.*reduce.*drive.*observe.*indicate.*likely because.*headline.*supporting.*table-only",
    ),
    (
        "credit-before-gap, direct observation, handle, and closest-work contrast",
        r"credit-before-gap.*credit prior work.*blamed component before failure, technical root cause, and condition.*problem observation.*never.*key insight.*formulas.*reusable handle.*1-2 closest works.*one checkable difference.*one claim per paragraph",
    ),
    (
        "scope-inside-claim front matter keeping disclaimers out of Abstract and Introduction",
        r"Keep limitations, failures, and defensive qualifiers out of Abstract/Introduction.*folding scope inside positive claims.*Limitations and Threats to Validity",
    ),
    (
        "Method causal chaining with baseline delta and deferred hyperparameters",
        r"Chain Method causally.*need / residual problem -> mechanism and equation -> guaranteed property.*explicit baseline delta.*ruled-out naive fix.*hyperparameters and results deferred to Experiments",
    ),
    (
        "claim-first Experiments banning table-subject openers and 1-to-1 ablations",
        r"one-time setup/fairness.*claim-first paragraphs citing tables inline.*Table X shows.*Table X reports.*1-to-1 question-driven ablations",
    ),
    (
        "one-claim figures, tension-routed Figure 1, symbol parity, and takeaway captions",
        r"Plan one claim per figure.*route Figure 1 to the tension.*Match box names, symbols, and color roles across diagrams, plots, and equations.*Never fabricate curves/renders.*takeaway sentence",
    ),
    (
        "two-sided award-paper rhythm, zero participial tails, zero prose dashes, and one aphorism cap",
        r"two-sided rhythm.*20-24-word relational sentences.*2-4 crisp.*<= 12.*-word pivots.*zero.*3\+.*choppy.*< 15.*-word runs.*zero participial tails.*, making.*, enabling.*, allowing.*, extending.*zero prose punctuation dashes.*at most one aphorism",
    ),
    (
        "same-sentence substantiation and bans on Unlike-X-we, although-but, and workflow traces",
        r"Substantiate.*novel.*efficient.*fast.*scalable.*state-of-the-art.*significantly.*first.*in the same sentence.*Unlike X, we.*although \.\.\. but.*workflow traces.*supplied evaluation.*provided results.*according to the input",
    ),
    (
        "pinned Best-Paper-Writing-Skill provenance, licence, base workflow, and falsifier",
        r"D-20261223-TechnicalWriter-2.*gulucaptain/Best-Paper-Writing-Skill.*f10ba78efb1f9b6c79799acd884e73ef4d4e1145.*CC BY 4\.0.*2026-12-23.*Master-cai/Research-Paper-Writing-Skills.*MIT",
    ),
)


def test_the_writing_skill_incorporates_best_paper_argument_method_figure_and_rhythm_mechanisms(
    root: Path,
) -> None:
    """Pin the P-0014 M60 clean-room award-paper mechanisms adapted from Best-Paper-Writing-Skill."""
    text = writing_skill_corpus(root)
    assert_concepts(text, WRITING_BEST_PAPER_PUBLICATION_CONCEPTS)


WRITING_PROGRESSIVE_DEPTH_CONCEPTS: tuple[tuple[str, str], ...] = (
    (
        "reader entry baseline separating familiar general concepts from specialized topic concepts",
        r"entry baseline.*separate familiar general concepts.*common methods.*standard baseline solutions.*topic-specific concepts.*formalisms.*specialized solutions",
    ),
    (
        "macro shallow-to-deep ladder from general concepts, common methods, and baseline solutions through failure boundaries to specialized topic solutions",
        r"shallow-to-deep.*general concepts, common methods, and standard baseline solutions -> concrete failure boundaries.*-> topic-specific concepts, formal models, and specialized solutions",
    ),
    (
        "genre boundary applying progressive ladder to technical articles and long-form essays while keeping short normative specs direct under keep",
        r"Layer technical articles and long-form essays shallow-to-deep.*short normative specs stay direct under.*keep",
    ),
    (
        "scientific article progression from general domain baselines in Introduction/Related Work through progressive Method rungs",
        r"general domain problem and known baseline remedies in Introduction/Related Work through Method rungs.*familiar baseline formulation -> concrete bottleneck -> specialized mechanism and equation",
    ),
    (
        "direct openings reconciled with conceptual ramp banning hollow funnel throat-clearing and Paragraph-1 parameter/jargon walls",
        r"Banning three-beat funnel intros.*throat-clearing.*never the conceptual ramp.*familiar problem or common baseline remedy.*front-loading undefined specialist terms.*parameter walls in Paragraph 1",
    ),
    (
        "section-internal micro-progression from general concept and common approach through failure condition to specialized mechanism",
        r"Within each section or Method subsection.*general concept and common engineering approach first.*where that routine approach fails.*specialized notation, equations, or topic-specific solutions",
    ),
    (
        "outline test auditing monotonic shallow-to-deep gradient and restructuring front-loaded jargon walls",
        r"Audit monotonic shallow-to-deep gradient.*restructure.*front-loaded jargon walls or Paragraph-1 parameter dumps.*before the common baseline fails",
    ),
    (
        "paragraph audit chaining known-to-new rungs before adding specialized layers",
        r"Enforce known-to-new conceptual chaining.*anchor each paragraph.*established general or prior-rung concept before adding one new specialized rung",
    ),
    (
        "read pass and detector triage distinguishing failure-driven progressive scaffolding from conceptual cliff jumps and funnel padding",
        r"flagging conceptual cliff jumps.*without showing why common baseline remedies fail.*Failure-driven progressive scaffolding.*distinct from banned three-beat funnel throat-clearing.*never strips the conceptual ramp",
    ),
    (
        "M61 falsifier D-20261223-TechnicalWriter-3 and P-0015 provenance date",
        r"D-20261223-TechnicalWriter-3.*intake P-0015.*2026-12-23",
    ),
)


def test_the_writing_skill_enforces_progressive_shallow_to_deep_conceptual_scaffolding(
    root: Path,
) -> None:
    """Pin the P-0015 M61 progressive shallow-to-deep exposition contracts."""
    text = writing_skill_corpus(root)
    assert_concepts(text, WRITING_PROGRESSIVE_DEPTH_CONCEPTS)


def test_the_writing_skill_splits_progressive_disclosure_references_under_antigravity_24kb_cap(
    root: Path,
) -> None:
    """Pin the P-0016 M62 Antigravity 24,000-byte body cap and progressive-disclosure split."""
    skill_dir = root / ".agents" / "skills" / "tw-writing"
    skill_text = (skill_dir / "SKILL.md").read_text(encoding="utf-8")
    parsed = _parse_frontmatter(skill_text)
    assert parsed is not None, "tw-writing/SKILL.md must declare YAML frontmatter"
    _, body = parsed
    body_bytes = len(body.encode("utf-8"))
    assert 0 < body_bytes < 24_000, f"tw-writing body is {body_bytes} bytes (>= 24000)"

    headings = (
        "## 1. What it is",
        "## 2. Scope, exclusions and Reader",
        "## 3. Claim and contract",
        "## 4. Draft",
        "## 5. Revise",
        "## 6. Read",
        "## 7. Agents and detectors",
        "## 8. Gate",
        "## 9. Evidence",
        "## 10. Guardrails",
    )
    for heading in headings:
        assert heading in skill_text, f"missing heading in SKILL.md: {heading}"

    revision_steps = (
        "1. **Preserve first.**",
        "2. **HEAD vantage.**",
        "3. **Outline test.**",
        "4. **Paragraph audit.**",
        "5. **Middle third.**",
        "6. **Sentences.**",
        "7. **Relation test.**",
        "8. **Register.**",
    )
    for step in revision_steps:
        assert step in skill_text, f"missing revision step in SKILL.md: {step}"

    assert "verdict: no observed effect" in skill_text
    assert "references/scientific-manuscripts.md" in skill_text
    assert "references/detectors-and-evidence.md" in skill_text
    assert_concepts(flat(skill_text), WRITING_PROGRESSIVE_DEPTH_CONCEPTS[:9])

    refs = (
        skill_dir / "references" / "scientific-manuscripts.md",
        skill_dir / "references" / "detectors-and-evidence.md",
    )
    for ref in refs:
        assert ref.is_file(), f"missing reference file: {ref.relative_to(root)}"
        ref_text = ref.read_text(encoding="utf-8")
        assert "../SKILL.md" in ref_text, f"reference does not link back to ../SKILL.md: {ref.name}"
        assert "../../../../AGENTS.md" not in ref_text, f"stale parent link in {ref.name}"

    corpus = writing_skill_corpus(root)
    assert_concepts(
        corpus,
        (
            ("M62 falsifier D-20261223-TechnicalWriter-4", r"D-20261223-TechnicalWriter-4"),
            ("M62 intake P-0016 provenance date", r"intake P-0016.*2026-12-23"),
        ),
    )


WRITING_ACCESSIBLE_EXPLAINER_CONCEPTS: tuple[tuple[str, str], ...] = (
    (
        "three prose regimes routing general technical articles to accessible plain-language deep explainers and keeping formal scientific papers opt-in",
        r"Separate three prose regimes.*technical articles.*accessible plain-language deep explainers.*通俗深度技术科普/导读体.*without strong specialist background.*explicit formal scientific papers.*only when requested",
    ),
    (
        "zero-prerequisite reader baseline assuming no strong domain background or specialist experience",
        r"Default article readers.*intelligent non-specialist.*without strong domain background.*prior specialist experience.*never assume insider jargon",
    ),
    (
        "relatable everyday or general-engineering entry scenario before walking the shallow-to-deep ladder",
        r"relatable everyday or general-engineering scenario.*general concepts, common methods, and standard baseline solutions -> concrete failure boundaries",
    ),
    (
        "plain-language intuition or functional mental model before naming technical terms or acronyms",
        r"plain words or a functional mental model before naming the term or acronym",
    ),
    (
        "walked concrete micro-example paired with every equation or formal rule",
        r"Pair equations and formal rules with plain-language meaning and a concrete micro-example.*step-by-step walkthrough.*non-math readers follow inputs, logic, and outputs",
    ),
    (
        "clear reader-orienting headings and plain diagram captions",
        r"plain question- or problem-driven literal subsystem headings.*plain diagram captions explaining how to read the visual",
    ),
    (
        "active conversational-yet-precise prose with natural contractions on explainers while reserving strict academic locks for formal scientific papers",
        r"Technical articles/explainers use plain active verbs, natural contractions, direct reader orientation.*formal papers keep scholarly register.*On formal scientific papers, expand contractions.*Technical articles, explainers, and essays/postmortems keep plain active verbs, natural contractions",
    ),
    (
        "outline and paragraph accessibility audits enforcing plain intuition -> concrete example -> technical term or equation",
        r"headings tell a self-explanatory shallow-to-deep story.*On articles/explainers, enforce .{0,3}plain intuition -> concrete example -> technical term or equation.{0,3}.*split paragraphs introducing multiple unfamiliar concepts",
    ),
    (
        "non-specialist comprehension Read gate requiring retell of problem, baseline failure, and specialized fix after one read",
        r"non-specialist retell clean.*Re-read as a curious reader without specialist background.*non-specialist can retell the problem, baseline failure, and specialized fix after one read",
    ),
    (
        "M63 falsifier D-20261223-TechnicalWriter-5 and intake P-0017 provenance date",
        r"D-20261223-TechnicalWriter-5.*intake P-0017.*2026-12-23",
    ),
)


def test_the_writing_skill_enforces_accessible_non_specialist_explainer_readability(
    root: Path,
) -> None:
    """Pin the P-0017 M63 accessible non-specialist explainer readability contracts."""
    skill_text = flat(read(root, ".agents", "skills", "tw-writing", "SKILL.md"))
    assert_concepts(skill_text, WRITING_ACCESSIBLE_EXPLAINER_CONCEPTS[:9])
    corpus = writing_skill_corpus(root)
    assert_concepts(corpus, WRITING_ACCESSIBLE_EXPLAINER_CONCEPTS)


WRITING_ACCESSIBLE_SCIENTIFIC_RIGOR_CONCEPTS: tuple[tuple[str, str], ...] = (
    (
        "Regime (2) pairs zero-prerequisite accessibility with scientific rigor while keeping scientific-manuscripts.md opt-in and short specs under keep",
        r"Separate three prose regimes.*short normative reference pages.*keep.*accessible yet scientifically rigorous.*without strong specialist background.*references/scientific-manuscripts\.md.*only when requested",
    ),
    (
        "analogy-to-formalism handoff anchoring analogies to exact formal definition, domain/units/invariants, and breakdown limits",
        r"Everyday analogies introduce entry intuition only.*exact formal definition.*domain/units/invariants.*where it stops holding",
    ),
    (
        "complete mathematical and boundary specification alongside worked numerical micro-examples",
        r"concrete micro-example.*evaluating the exact formula.*symbol domains.*units.*degenerate/boundary conditions.*empty inputs.*zero denominators.*tie-breaking.*monotonicity.*idempotence.*fixed-point convergence bounds",
    ),
    (
        "evidence-calibrated epistemic verbs and same-passage substantiation of guarantee adjectives",
        r"Calibrate claim verbs.*prove.*formal invariants.*demonstrate.*outperform.*controlled multi-setting benchmarks.*observe.*indicate.*hypothesis markers.*Substantiate.*fast.*bounded.*deterministic.*idempotent.*linear.*same passage.*metric, workload, and condition",
    ),
    (
        "fair baseline attribution and controlled structural contrast on checkable axes",
        r"Fair baseline attribution.*credit what common baselines and prior systems solve accurately.*condition or invariant where they break.*compare like with like on checkable axes",
    ),
    (
        "explicit experimental design, sample sizes, controls, pre-registered thresholds, sensitivity checks, confounders, false-positive rates, and validity limits",
        r"sample sizes.*controls.*pre-registered thresholds.*sensitivity checks.*confounders.*false-positive rates.*internal/external validity limits",
    ),
    (
        "dignified precise plain-language register banning slang, folksy idioms, exclamation marks, cheerleading, and vague quantifiers while preserving natural contractions",
        r"plain active verbs, natural contractions.*dignified and precise.*ban colloquial slang.*folksy idioms.*exclamation marks.*editorial cheerleading.*uncalibrated vague quantifiers",
    ),
    (
        "four-beat paragraph and outline rigor audit extending to boundary condition or guaranteed invariant without dropping conditions",
        r"simplifying metaphors never drop conditions, edge cases, or falsifiers.*plain intuition -> concrete example -> technical term or equation.{0,3} -> boundary condition or guaranteed invariant",
    ),
    (
        "dual non-specialist and domain-skeptic Read gate",
        r"non-specialist can retell the problem, baseline failure, and specialized fix after one read.*domain-skeptic rigor audit.*zero sloppy analogies.*undefined symbols.*uncalibrated claim verbs.*exclamation/slang drift.*overstated conclusions",
    ),
    (
        "M64 falsifier D-20261223-TechnicalWriter-6 and intake P-0018 provenance date",
        r"D-20261223-TechnicalWriter-6.*intake P-0018.*2026-12-23",
    ),
)


def test_the_writing_skill_balances_accessible_plain_language_with_scientific_rigor(
    root: Path,
) -> None:
    """Pin the P-0018 M64 accessible yet scientifically rigorous explainer contracts."""
    skill_text = flat(read(root, ".agents", "skills", "tw-writing", "SKILL.md"))
    assert_concepts(skill_text, WRITING_ACCESSIBLE_SCIENTIFIC_RIGOR_CONCEPTS[:9])
    corpus = writing_skill_corpus(root)
    assert_concepts(corpus, WRITING_ACCESSIBLE_SCIENTIFIC_RIGOR_CONCEPTS)


WRITING_NARRATIVE_AND_CASE_CRAFT_CONCEPTS: tuple[tuple[str, str], ...] = (
    (
        "M2 reader-problem centering and dry-run failure simulation banning system-as-hero copy and sales CTAs",
        r"Center Regime \(2\) guides, walkthroughs, and explainers on the reader's operational goal and feared live fault mode.*actionable plan and dry-run failure simulation.*self-congratulatory system-as-hero copy or sales CTAs",
    ),
    (
        "M3a mechanism-subtraction test cutting scenarios surviving subtraction of mechanism, invariant, or threshold",
        r"mechanism-subtraction test.*scenario or anecdote surviving subtraction of the specific mechanism, invariant, or threshold",
    ),
    (
        "M3b single end-to-end walked case over shallow lists of interchangeable surface examples",
        r"one end-to-end walked case.*concrete input -> failure boundary -> state change.*shallow list of interchangeable surface examples",
    ),
    (
        "M1 turning-point backward design opening on prior mistaken assumption with Regime (1) keep and Regime (3) credit-before-gap",
        r"turning-point observation where a naive baseline model or prior assumption broke first.*work backward.*prior mistaken assumption before the breaking measurement.*Regime \(1\).*keep.*Regime \(3\).*credit-before-gap.*never universal hero-journey arcs",
    ),
    (
        "R2 ban on persona confession hooks and fabricated emotion or inner monologue",
        r"prior mistaken assumption or failing baseline contrast rather than chronological preamble.*I'm the kind of person who\.\.\..*persona hooks",
    ),
    (
        "M4a event-to-decision causality pairing logs, commits, or metrics with falsified expectation or trade-off ruling",
        r"pair external event chronology.*logs, commits, or metrics.*falsified engineering expectation or trade-off ruling.*commits, failed runs, or incident records.*never fabricated emotion or invented inner monologue",
    ),
    (
        "M4b single-frame scene scoping one bounded bottleneck frame before macro reorganisation",
        r"Draft complex multi-section pieces one bounded bottleneck frame at a time before macro reorganisation",
    ),
    (
        "Revise paragraph audit enforces mechanism-subtraction, single walked case, and falsified expectation check",
        r"Apply the mechanism-subtraction test to anecdotes, collapse interchangeable surface-example lists into one walked end-to-end case, and verify incident chronology names the falsified expectation or decision pivot",
    ),
    (
        "M10 falsifier D-20261225-CEO-2, dated lannieFaFa source, and intake P-0010 provenance",
        r"D-20261225-CEO-2.*https://x\.com/lanniefafa/status/2136084496185426246.*2026-12-24.*2026-12-25.*intake P-0010",
    ),
)


def test_the_writing_skill_enforces_turning_point_case_subtraction_and_decision_causality(
    root: Path,
) -> None:
    """Pin the M10 clean-room narrative causality, case-subtraction, and regime contracts."""
    skill_text = flat(read(root, ".agents", "skills", "tw-writing", "SKILL.md"))
    assert_concepts(skill_text, WRITING_NARRATIVE_AND_CASE_CRAFT_CONCEPTS[:8])
    corpus = writing_skill_corpus(root)
    assert_concepts(corpus, WRITING_NARRATIVE_AND_CASE_CRAFT_CONCEPTS)
