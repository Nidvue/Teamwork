"""Unit: the CI typecheck job is a blocking gate, not an advisory report.

The workflow used to carry `continue-on-error: true` on `typecheck` and name it
`typecheck (mypy, non-blocking)`, so a mypy failure could never fail a push. The
three assertions below pin the gate's contract directly against the real file;
mutant tests feed the same assertion function a fixture that still contains the
bad key and name, so none of the checks can pass vacuously.

The workflow is parsed by `workflow_yaml.parse_workflow`, a standard-library
reader for the YAML subset these files use. PyYAML is not in the `dev` extra
that CI installs, so `import yaml` would fail collection in the `test` job.

Owner: release-engineer. Task: T-0001.
"""

from __future__ import annotations

from pathlib import Path

from workflow_yaml import parse_workflow

REPO_ROOT = Path(__file__).resolve().parents[2]
CI_WORKFLOW = REPO_ROOT / ".github" / "workflows" / "ci.yml"

MYPY_RUN = "mypy src/teamwork"

MUTANT_WITH_BAD_GATE = """\
jobs:
  typecheck:
    name: typecheck (mypy, non-blocking)
    runs-on: ubuntu-latest
    continue-on-error: true
    steps:
      - name: mypy
        run: mypy src/teamwork
"""

MUTANT_MISSING_MYPY_STEP = """\
jobs:
  typecheck:
    name: typecheck (mypy)
    runs-on: ubuntu-latest
    steps:
      - name: checkout
        uses: actions/checkout@3d3c42e5aac5ba805825da76410c181273ba90b1
"""


def gate_violations(text: str) -> list[str]:
    """Every reason the parsed `typecheck` job is not a blocking mypy gate."""
    typecheck = parse_workflow(text)["jobs"]["typecheck"]
    violations: list[str] = []
    if "continue-on-error" in typecheck:
        violations.append("continue-on-error")
    if "non-blocking" in typecheck.get("name", ""):
        violations.append("non-blocking name")
    steps = typecheck.get("steps") or []
    if not any(isinstance(step, dict) and MYPY_RUN in (step.get("run") or "") for step in steps):
        violations.append("missing mypy run step")
    return violations


def test_typecheck_job_has_no_continue_on_error() -> None:
    violations = gate_violations(CI_WORKFLOW.read_text(encoding="utf-8"))
    assert "continue-on-error" not in violations


def test_typecheck_name_has_no_non_blocking() -> None:
    violations = gate_violations(CI_WORKFLOW.read_text(encoding="utf-8"))
    assert "non-blocking name" not in violations


def test_typecheck_runs_mypy_on_src_teamwork() -> None:
    violations = gate_violations(CI_WORKFLOW.read_text(encoding="utf-8"))
    assert "missing mypy run step" not in violations


def test_real_workflow_gate_is_fully_clean() -> None:
    assert gate_violations(CI_WORKFLOW.read_text(encoding="utf-8")) == []


def test_assertion_fails_on_a_non_blocking_mutant() -> None:
    violations = gate_violations(MUTANT_WITH_BAD_GATE)
    assert violations == ["continue-on-error", "non-blocking name"]


def test_assertion_fails_when_mypy_step_is_absent() -> None:
    assert gate_violations(MUTANT_MISSING_MYPY_STEP) == ["missing mypy run step"]
