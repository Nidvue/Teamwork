"""The archive merge-revision rewrite is atomic, never a truncate-in-place (T-0065).

`write_lf` opened the live archive and wrote the whole file; a full disk or a
killed writer left the accepted-results history truncated. The one-line field
rewrite now uses the same temp+rename as every other record write, so a failed
write leaves the previous archive byte-identical.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from teamwork import engine


def _project(tmp_path: Path) -> tuple[Path, Path]:
    project = tmp_path / "project"
    root = project / ".pi" / "Teamwork" / "Teams" / "T"
    root.mkdir(parents=True)
    archive = project / "docs" / "Team" / "Archive.md"
    archive.parent.mkdir(parents=True)
    return project, root


def test_a_pending_entry_is_repointed_atomically(tmp_path: Path) -> None:
    project, root = _project(tmp_path)
    archive = project / "docs" / "Team" / "Archive.md"
    archive.write_text("# ARCHIVE\n\n- branch / merge: sample-branch / pending\n", encoding="utf-8")
    calls: list = []
    original = engine.atomic_write

    def recording(path: Path, text: str) -> None:
        calls.append((path, text))
        original(path, text)

    engine.atomic_write = recording
    try:
        message = engine.archive_set_merge_sha(root, "sample-branch", "abc1234", repo=project)
    finally:
        engine.atomic_write = original

    assert "abc1234" in archive.read_text(encoding="utf-8")
    assert calls and calls[0][0] == archive
    assert "already records" not in message


def test_a_failed_rewrite_leaves_the_archive_byte_identical(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    project, root = _project(tmp_path)
    archive = project / "docs" / "Team" / "Archive.md"
    before = "# ARCHIVE\n\n- branch / merge: sample-branch / pending\n"
    archive.write_text(before, encoding="utf-8")

    def disk_full(path: Path, text: str) -> None:
        raise OSError("No space left on device")

    monkeypatch.setattr(engine, "atomic_write", disk_full)
    with pytest.raises(OSError):
        engine.archive_set_merge_sha(root, "sample-branch", "deadbee", repo=project)

    assert archive.read_text(encoding="utf-8") == before
