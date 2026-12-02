"""Unit: lossless monthly Decisions.md sharding, index generation, and ID resolution."""

from __future__ import annotations

from pathlib import Path

from teamwork.decisions_shard import parse_decisions, resolve_decision, write_decision_shards

SAMPLE = """# Decisions

Governance decisions log.

## D-20261015-CEO - Adopt WAL store
- kind: technical
- decision: Use SQLite WAL for high concurrency.

## D-20261128-CEO - Split Windows CI shards
- kind: technical
- decision: Partition unit shards under 450 tests.

## D-20261129-CEO-2 - Keep archive checks
- kind: technical
- decision: Retain per-entry git checks.
"""


def test_decisions_shard_round_trip_and_id_resolution(tmp_path: Path) -> None:
    preamble, entries = parse_decisions(SAMPLE)
    assert "Governance decisions log." in preamble
    assert [e.decision_id for e in entries] == [
        "D-20261015-CEO",
        "D-20261128-CEO",
        "D-20261129-CEO-2",
    ]

    shard_dir = tmp_path / "Decisions"
    index_path = tmp_path / "Decisions.md"
    written = write_decision_shards(entries, shard_dir, index_path, preamble=preamble)
    assert sorted(written) == ["2026-10", "2026-11"]

    index_text = index_path.read_text(encoding="utf-8")
    assert "| D-20261015-CEO | 2026-10 | 2026-10.md | Adopt WAL store |" in index_text
    assert "| D-20261129-CEO-2 | 2026-11 | 2026-11.md | Keep archive checks |" in index_text

    found = resolve_decision("D-20261128-CEO", shard_dir)
    assert found is not None
    assert "Partition unit shards under 450 tests." in found.body
    assert resolve_decision("D-20261199-MISSING", shard_dir) is None
