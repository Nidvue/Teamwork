"""Lossless monthly sharding and ID resolution for large Decisions.md files."""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

from .records import write_record

DECISION_HEADING_RE = re.compile(r"^##\s+(D-[A-Za-z0-9-]+)\b(.*)$")
_DATED_DECISION_RE = re.compile(r"^D-(\d{4})(\d{2})\d{2}-")
_FENCE_LINE_RE = re.compile(r"^\s*(`{3,}|~{3,})")


@dataclass(frozen=True)
class DecisionEntry:
    """Single parsed decision section from Decisions.md."""

    decision_id: str
    month: str
    title: str
    body: str


def _decision_month(decision_id: str) -> str:
    match = _DATED_DECISION_RE.match(decision_id)
    if match:
        return f"{match.group(1)}-{match.group(2)}"
    return "undated"


def parse_decisions(text: str) -> tuple[str, list[DecisionEntry]]:
    """Split ``Decisions.md`` into ``(preamble, entries)`` without losing any entry text."""
    lines = text.splitlines(keepends=True)
    preamble_lines: list[str] = []
    entries: list[DecisionEntry] = []
    current_id = ""
    current_month = ""
    current_title = ""
    current_lines: list[str] = []
    fence_char = ""
    fence_len = 0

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
        stripped = line.rstrip("\r\n")
        fence = _FENCE_LINE_RE.match(stripped)
        if fence:
            marker = fence.group(1)
            if not fence_char:
                fence_char, fence_len = marker[0], len(marker)
            elif marker[0] == fence_char and len(marker) >= fence_len:
                fence_char, fence_len = "", 0
            if current_id:
                current_lines.append(line)
            else:
                preamble_lines.append(line)
            continue
        match = None if fence_char else DECISION_HEADING_RE.match(stripped)
        if match:
            _flush()
            current_id = match.group(1)
            current_month = _decision_month(current_id)
            current_title = match.group(2).strip(" -")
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
    target = decision_id.strip()
    if not target or not shard_dir.is_dir():
        return None
    match = _DATED_DECISION_RE.match(target)
    preferred = (
        shard_dir / f"{match.group(1)}-{match.group(2)}.md" if match else shard_dir / "undated.md"
    )
    candidates: list[Path] = []
    if preferred.is_file():
        candidates.append(preferred)
    for path in sorted(shard_dir.glob("*.md")):
        if path != preferred:
            candidates.append(path)
    for shard_file in candidates:
        _, entries = parse_decisions(shard_file.read_text(encoding="utf-8"))
        for entry in entries:
            if entry.decision_id == target:
                return entry
    return None
