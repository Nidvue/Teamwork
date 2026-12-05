"""Unit: the three all-roles blocks have one home and every charter points to it."""

from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
HEADINGS = (
    "Working clean (all roles)",
    "Code standards (all roles)",
    "Your model (all roles)",
)


def test_allroles_blocks_and_pointers() -> None:
    allroles = (ROOT / "references" / "AllRoles.md").read_text(encoding="utf-8")
    for index, heading in enumerate(HEADINGS, 1):
        assert f"## {index}. {heading}" in allroles, heading
    for path in sorted((ROOT / "roles").glob("*.md")):
        text = path.read_text(encoding="utf-8")
        for heading in HEADINGS:
            assert f"### {heading}" in text, f"{path.name}: missing {heading}"
        assert "references/AllRoles.md" in text, f"{path.name}: missing the AllRoles pointer"
