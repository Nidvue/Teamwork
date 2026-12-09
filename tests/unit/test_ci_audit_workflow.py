"""The scheduled CI-audit workflow's contract, asserted instead of trusted.

`.github/workflows/ci-audit.yml` is the only scheduled observation of the CI
history, so its shape is a contract: a weekly cron plus a manual dispatch, the
two read-only scopes the run history needs, the audit tool invoked against the
live API, and a report that reaches the job summary and an artefact. The history
audit must fail only when it cannot read the history, never on a history finding,
so `--fail-on-unknown` stays absent; the pending-release step is the one check
that must fail, past the bump window, and it must annotate rather than mutate.

Each clause has a mutant twin: the mutant applies one targeted edit to the
workflow text, parses the result and asserts the contract reports a violation.
Mutants are built in memory, so no tracked file is ever written.
"""

from __future__ import annotations

import re
from pathlib import Path

from workflow_yaml import parse_workflow

REPO_ROOT = Path(__file__).resolve().parents[2]
AUDIT_PATH = ".github/workflows/ci-audit.yml"

TRIGGERS = ("schedule", "workflow_dispatch")
FORBIDDEN_TRIGGERS = ("push", "pull_request", "pull_request_target")
READ_SCOPES = {"actions": "read", "contents": "read"}
PINNED = re.compile(r"^[^@\s]+@[0-9a-f]{40}$")


def workflow_text(repo_root: Path = REPO_ROOT) -> str:
    return (repo_root / AUDIT_PATH).read_text(encoding="utf-8")


def workflow(document_text: str) -> dict:
    return parse_workflow(document_text)


def steps(document: dict) -> list[dict]:
    job = (document.get("jobs") or {}).get("audit")
    assert isinstance(job, dict), f"{AUDIT_PATH} has no `audit` job"
    return list(job.get("steps") or [])


def run_commands(document: dict) -> str:
    return "\n".join(str(step.get("run") or "") for step in steps(document) if step.get("run"))


def uses_actions(document: dict) -> list[str]:
    return [str(step.get("uses")) for step in steps(document) if step.get("uses")]


def contract_problems(document_text: str) -> list[str]:
    problems: list[str] = []
    document = workflow(document_text)

    triggers = document.get("on")
    if not isinstance(triggers, dict):
        problems.append("`on:` is not a mapping")
        triggers = {}
    for trigger in TRIGGERS:
        if trigger not in triggers:
            problems.append(f"the `{trigger}` trigger is missing")
    for trigger in FORBIDDEN_TRIGGERS:
        if trigger in triggers:
            problems.append(f"the `{trigger}` trigger must not run the audit")

    permissions = document.get("permissions")
    if not isinstance(permissions, dict):
        problems.append("`permissions:` is not a mapping")
        permissions = {}
    if permissions != READ_SCOPES:
        problems.append(f"permissions are {permissions!r}, contract is {READ_SCOPES!r}")

    command = run_commands(document)
    if "scripts/ci_history.py" not in command:
        problems.append("no step runs scripts/ci_history.py")
    if "--input gh" not in command:
        problems.append("the audit does not read the live API with `--input gh`")
    if "--json" not in command or "--md" not in command:
        problems.append("the audit does not write both the JSON and Markdown reports")
    if "--fail-on-unknown" in command:
        problems.append("the audit must not fail on a history finding")

    if "scripts/check_release_consistency.py" not in command:
        problems.append("no step runs the pending-release check")
    if "--offline" not in command:
        problems.append("the pending-release check is not offline")
    if "::error" not in command:
        problems.append("the pending-release failure is not annotated")
    for mutation in ("gh issue", "task add", "issues: write"):
        if mutation in document_text:
            problems.append(f"the audit must stay read-only: {mutation!r} found")

    if "github.token" not in document_text:
        problems.append("the audit does not pass the scoped job token to gh")
    if "${{ secrets." in document_text:
        problems.append("the workflow references a stored secret")

    actions = uses_actions(document)
    if not actions:
        problems.append("no step uses an action")
    for action in actions:
        if not PINNED.match(action):
            problems.append(f"{action!r} is not pinned to a commit sha")
    if not any(action.startswith("actions/upload-artifact@") for action in actions):
        problems.append("the report is not uploaded as an artefact")
    return problems


def test_the_workflow_meets_its_contract() -> None:
    assert contract_problems(workflow_text()) == []


def test_a_pull_request_trigger_is_a_violation() -> None:
    mutated = workflow_text().replace(
        "  workflow_dispatch:", "  workflow_dispatch:\n  pull_request:"
    )
    assert any("pull_request" in problem for problem in contract_problems(mutated))


def test_a_write_scope_is_a_violation() -> None:
    mutated = workflow_text().replace("  contents: read", "  contents: write")
    assert any("permissions" in problem for problem in contract_problems(mutated))


def test_a_fixture_input_is_a_violation() -> None:
    mutated = workflow_text().replace("--input gh", "--input dir")
    assert any("live API" in problem for problem in contract_problems(mutated))


def test_failing_on_unknown_is_a_violation() -> None:
    mutated = workflow_text().replace(
        "--json ci-audit.json", "--fail-on-unknown --json ci-audit.json"
    )
    assert any("history finding" in problem for problem in contract_problems(mutated))


def test_a_missing_pending_release_check_is_a_violation() -> None:
    mutated = workflow_text().replace(
        "scripts/check_release_consistency.py",
        "scripts/check_release_consistency_disabled.py",
    )
    assert any("pending-release check" in problem for problem in contract_problems(mutated))
