"""Unit: charter reporting lines and the AGENTS table agree with config.ROLE_PARENT."""

from __future__ import annotations

import re
from pathlib import Path

from teamwork.config import ROLE_PARENT

ROOT = Path(__file__).resolve().parents[2]


def _charter_parent(text: str) -> str:
    section = text.split("## Reports to", 1)[1]
    line = next(line for line in section.splitlines() if line.strip())
    match = re.search(r"\*\*(.+?)\*\*", line)
    assert match, line
    return match.group(1).strip().rstrip(".").casefold()


def test_charter_reports_to_matches_role_parent() -> None:
    for path in sorted((ROOT / "roles").glob("*.md")):
        role = path.stem
        assert role in ROLE_PARENT, role
        parent = ROLE_PARENT[role]
        reported = _charter_parent(path.read_text(encoding="utf-8"))
        if parent is None:
            assert "user" in reported, f"{path.name}: {reported}"
        else:
            assert parent.replace("-", " ") in reported, f"{path.name}: {reported}"


def test_agents_table_reports_to_matches_role_parent() -> None:
    text = (ROOT / "AGENTS.md").read_text(encoding="utf-8")
    seen = set()
    for line in text.splitlines():
        if not line.startswith("|"):
            continue
        cells = [cell.strip() for cell in line.strip("|").split("|")]
        if len(cells) != 3 or cells[0] in ("Role", "---"):
            continue
        name = re.sub(r"\s*\*?\(.*?\)\*?", "", cells[0]).strip()
        key = name.casefold().replace(" ", "-")
        if key not in ROLE_PARENT:
            continue
        parent = ROLE_PARENT[key]
        reported = cells[2].casefold().replace("-", " ")
        expected = "user" if parent is None else parent.replace("-", " ")
        assert reported == expected, f"{cells[0]}: {cells[2]}"
        seen.add(key)
    assert seen == set(ROLE_PARENT), sorted(set(ROLE_PARENT) - seen)
