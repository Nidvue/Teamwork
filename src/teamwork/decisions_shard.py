"""Lossless monthly sharding and ID resolution for large Decisions.md files."""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

from .records import write_record

DECISION_HEADING_RE = re.compile(r"^##\s+(D-(\d{4})(\d{2})\d{2}-[^\s]+)(.*)$")


@dataclass(frozen=True)
class DecisionEntry:
    """Single parsed decision section from Decisions.md."""

    decision_id: str
    month: str
    title: str
    body: str


def parse_decisions(text: str) -> tuple[str, list[DecisionEntry]]:
    """Split ``Decisions.md`` into ``(preamble, entries)`` without losing any entry text."""
    lines = text.splitlines(keepends=True)
    preamble_lines: list[str] = []
    entries: list[DecisionEntry] = []
    current_id = ""
    current_month = ""
    current_title = ""
    current_lines: list[str] = []

    def _flush() -> None:
        if current_id:
            entries.append(
                DecisionEntry(
                    decision_id=current_id,
                    month=current_month,
                    title=current_title,
                    body="".join(current_lines).rstrip() + "\n",
                )
            )

    for line in lines:
        match = DECISION_HEADING_RE.match(line.rstrip("\r\n"))
        if match:
            _flush()
            current_id = match.group(1)
            current_month = f"{match.group(2)}-{match.group(3)}"
            current_title = match.group(4).strip(" -")
            current_lines = [line]
        elif current_id:
            current_lines.append(line)
        else:
            preamble_lines.append(line)
    _flush()
    return "".join(preamble_lines).rstrip(), entries


def _escape_table_cell(value: str) -> str:
    cleaned = " ".join(str(value or "").splitlines()).strip()
    return re.sub(r"(?<!\\)\|", r"\\|", cleaned)


def write_decision_shards(
    entries: list[DecisionEntry],
    shard_dir: Path,
    index_path: Path,
    preamble: str = "# Decisions Index",
) -> dict[str, Path]:
    """Write monthly shard files under ``shard_dir`` and a compact index at ``index_path``."""
    shard_dir.mkdir(parents=True, exist_ok=True)
    by_month: dict[str, list[DecisionEntry]] = {}
    for entry in entries:
        by_month.setdefault(entry.month, []).append(entry)

    written: dict[str, Path] = {}
    index_rows: list[str] = [
        preamble.rstrip() if preamble.strip() else "# Decisions Index",
        "",
        "| id | month | shard | title |",
        "|---|---|---|---|",
    ]
    for month in sorted(by_month):
        shard_file = shard_dir / f"{month}.md"
        shard_body = [f"# Decisions ({month})", ""]
        for entry in by_month[month]:
            shard_body.append(entry.body.rstrip())
            shard_body.append("")
            rel = shard_file.name
            index_rows.append(
                f"| {_escape_table_cell(entry.decision_id)} | {_escape_table_cell(month)} "
                f"| {_escape_table_cell(rel)} | {_escape_table_cell(entry.title)} |"
            )
        write_record(shard_file, "\n".join(shard_body).rstrip() + "\n")
        written[month] = shard_file

    write_record(index_path, "\n".join(index_rows).rstrip() + "\n")
    return written


def resolve_decision(decision_id: str, shard_dir: Path) -> DecisionEntry | None:
    """Resolve a decision by exact ID from monthly shards under ``shard_dir``."""
    match = re.match(r"^D-(\d{4})(\d{2})\d{2}-", decision_id.strip())
    if not match:
        return None
    shard_file = shard_dir / f"{match.group(1)}-{match.group(2)}.md"
    if not shard_file.is_file():
        return None
    _, entries = parse_decisions(shard_file.read_text(encoding="utf-8"))
    for entry in entries:
        if entry.decision_id == decision_id.strip():
            return entry
    return None
