"""Unit: P-0021 deeper task archival keeps evidence auditable and sections unique."""

from __future__ import annotations

from pathlib import Path

from teamwork import engine  # noqa: F401
from teamwork.commands import task as taskcmd


def test_archived_fields_include_the_long_evidence_fields() -> None:
    for field in ("evidence", "repro", "mandate_basis", "review_artifacts", "self_artifacts"):
        assert field in taskcmd.ARCHIVED_TASK_FIELDS


def test_replace_archived_section_is_idempotent(tmp_path: Path) -> None:
    base = tmp_path / "role"
    (base / "TaskArchive").mkdir(parents=True)
    shard = base / "TaskArchive" / "2026-11-1.md"
    shard.write_text(
        "# Archive\n\n## T-0001 · first\n\n- status: done\n\n## T-0002 · second\n\n- status: done\n",
        encoding="utf-8",
    )
    section = "## T-0001 · first\n\n- status: done\n- evidence: cmd @rev -> ok\n"
    assert taskcmd._replace_archived_section(base, "TaskArchive/2026-11-1.md#t-0001", section)
    text = shard.read_text(encoding="utf-8")
    assert text.count("## T-0001") == 1
    assert "cmd @rev -> ok" in text
    assert taskcmd._replace_archived_section(base, "TaskArchive/2026-11-1.md#t-0001", section)
    assert shard.read_text(encoding="utf-8").count("## T-0001") == 1


def test_replace_archived_section_refuses_a_bad_pointer(tmp_path: Path) -> None:
    assert not taskcmd._replace_archived_section(
        tmp_path, "../escape.md#t-1", "## T-1\n\n- status: done\n"
    )


def test_archived_repro_is_read_from_the_shard(tmp_path: Path, monkeypatch) -> None:
    root = tmp_path / "repo"
    (root / ".pi/Teamwork/Teams/T/Roles/Developer/TaskArchive").mkdir(parents=True)
    shard = root / ".pi/Teamwork/Teams/T/Roles/Developer/TaskArchive" / "2026-11-1.md"
    shard.write_text(
        "## T-0007 · bug\n\n- status: done\n- repro: pre @a -> 1 failed | post @b -> 3 passed\n",
        encoding="utf-8",
    )
    monkeypatch.setattr(
        taskcmd, "role_dir", lambda r, role: r / ".pi/Teamwork/Teams/T/Roles" / role.title()
    )
    task = {"id": "T-0007", "archived": "TaskArchive/2026-11-1.md#t-0007"}
    assert taskcmd._archived_repro(root, "developer", task) is True
    task["archived"] = "TaskArchive/../escape.md#t-0007"
    assert taskcmd._archived_repro(root, "developer", task) is False
