"""Read archive records from the canonical file plus its date shards.

The sharded layout must be a pure split of the monolith: concatenating the
canonical file with the shards in sorted order returns the same entries, in the
same order, with no duplicate and no loss. A reader that follows this module
therefore needs no knowledge of how many shards exist.
"""

from __future__ import annotations

import re
from pathlib import Path

_SHARD_RE = re.compile(r"^\d{4}-\d{2}-\d+\.md$")
_ENTRY_PREFIX = "- "


def is_shard_name(name: str) -> bool:
    """True for the tool-managed ``<YYYY-MM>-<n>.md`` shard names."""
    return _SHARD_RE.fullmatch(name) is not None


def shard_sort_key(name: str) -> tuple[int, int, int]:
    """Return numeric ``(year, month, seq)`` ordering for a shard filename."""
    stem = name[:-3] if name.endswith(".md") else name
    parts = stem.split("-")
    if len(parts) == 3 and all(part.isdigit() for part in parts):
        return (int(parts[0]), int(parts[1]), int(parts[2]))
    return (0, 0, 0)


def shard_paths(root: Path) -> tuple[Path, ...]:
    """Return shard files in a stable numeric order, excluding the canonical file."""
    directory = root / "Archive"
    if not directory.is_dir():
        return ()
    return tuple(
        sorted(
            (path for path in directory.glob("*.md") if is_shard_name(path.name)),
            key=lambda path: shard_sort_key(path.name),
        )
    )


def record_paths(root: Path, canonical: str = "Archive.md") -> tuple[Path, ...]:
    """Return the canonical file first, then every shard in order."""
    main = root / canonical
    paths = (main,) if main.is_file() else ()
    return paths + shard_paths(root)


def read_entries(root: Path, canonical: str = "Archive.md") -> list[dict[str, str]]:
    """Return each bullet entry with the source and line it came from."""
    entries: list[dict[str, str]] = []
    for path in record_paths(root, canonical):
        for line_number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
            if line.startswith(_ENTRY_PREFIX):
                entries.append(
                    {
                        "source": path.name,
                        "line": str(line_number),
                        "text": line,
                    }
                )
    return entries


def read_entry_texts(root: Path, canonical: str = "Archive.md") -> list[str]:
    """Return only the entry texts, for byte-for-byte comparison with a monolith."""
    return [entry["text"] for entry in read_entries(root, canonical)]
