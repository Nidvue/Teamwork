"""Unit: the root managed block and the shipped template cannot drift."""

from __future__ import annotations

from pathlib import Path

from teamwork import resources

ROOT = Path(__file__).resolve().parents[2]
BEGIN = "<!-- BEGIN teamwork -->"
END = "<!-- END teamwork -->"


def test_root_managed_block_matches_template() -> None:
    template = (ROOT / "templates" / "AGENTS.md").read_text(encoding="utf-8").strip()
    template = template.replace("<script>", resources.portable_invocation())
    text = (ROOT / "AGENTS.md").read_text(encoding="utf-8")
    block = text.split(BEGIN, 1)[1].split(END, 1)[0].strip()
    assert block == template
