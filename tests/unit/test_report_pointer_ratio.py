"""Unit: the T-0008 classification counts match its tables and summary."""

from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
REPORT = ROOT / "docs" / "Team" / "reports" / "agent-text-classification-2026-12-05.md"


def test_classification_counts_are_consistent() -> None:
    text = REPORT.read_text(encoding="utf-8")
    match = re.search(
        r"\*\*Total\*\*\s*\|\s*\*\*(\d+)\*\*\s*\|\s*\*\*(\d+)\*\*\s*\|\s*\*\*(\d+)\*\*\s*\|\s*\*\*(\d+)\*\*",
        text,
    )
    assert match, "missing the summary Total row"
    restates, mechanical, irreducible, total = (int(value) for value in match.groups())
    assert (restates, mechanical, irreducible, total) == (27, 55, 29, 111)
    rows = [line for line in text.splitlines() if line.startswith("|") and "restates-code" in line]
    assert len(rows) == restates, len(rows)
