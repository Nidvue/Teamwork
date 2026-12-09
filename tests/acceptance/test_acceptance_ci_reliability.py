from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
WORKFLOW = ROOT / ".github" / "workflows" / "ci-audit.yml"
REPORT = ROOT / "docs" / "Team" / "CIReliability.md"


def test_scheduled_workflow_contract() -> None:
    text = WORKFLOW.read_text(encoding="utf-8")
    lines = text.splitlines()
    joined = "\n".join(lines)

    assert re.search(r"- cron: \"0 6 \* \* 1\"", joined)
    assert "workflow_dispatch:" in joined
    assert re.search(r"^permissions:\s*$", joined, re.MULTILINE)
    assert "  actions: read" in joined
    assert "  contents: read" in joined
    assert "GH_TOKEN: ${{ github.token }}" in joined

    assert "--input gh" in joined
    assert '--repo "$GITHUB_REPOSITORY"' in joined
    assert "--json ci-audit.json" in joined
    assert "--md ci-audit.md" in joined

    flag_lines = [
        line.strip()
        for line in lines
        if line.strip().startswith("--") and "fail-on-unknown" in line
    ]
    assert flag_lines == []

    assert 'cat ci-audit.md >> "$GITHUB_STEP_SUMMARY"' in joined
    assert "name: ci-audit" in joined
    assert "ci-audit.json" in joined
    assert "actions/upload-artifact@" in joined
    assert "if: always()" in joined


def test_pending_release_window_is_bound_in_the_audit() -> None:
    text = WORKFLOW.read_text(encoding="utf-8")
    assert "scripts/check_release_consistency.py --offline --json" in text
    assert 'rule") == "R2"' in text
    assert 'exit "$status"' in text


def test_committed_report_has_the_frozen_sections_and_provenance() -> None:
    text = REPORT.read_text(encoding="utf-8")
    assert text.startswith("# CI reliability report")
    assert "Owner: Architect" in text
    for number in range(1, 10):
        assert f"## {number}." in text
    for link in ("Architecture", "Decisions", "Release"):
        assert link in text
    assert "scripts/ci_history.py" in text
    assert "tests/fixtures/ci_history" in text
    assert "accessed 2026-12-09" in text
    assert "UNVERIFIED" in text
