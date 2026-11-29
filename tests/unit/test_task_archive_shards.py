"""Closed task evidence rolls into shard files; every id stays resolvable.

The index `TaskArchive.md` is a keyed directory of (id, month, segment), not the
evidence itself. A roll at 200 entries or 512 KiB must not break `trace`, the
audit or the archive segment readers.
"""

from __future__ import annotations

from pathlib import Path

from teamwork import config, engine, records


def team_root(project: Path) -> Path:
    return (
        project / config.TEAM_ROOT_DIR / config.TEAMS_SUBDIR / engine.team_slug(project)
    ).resolve()


def seed_closed_tasks(root: Path, count: int) -> list[str]:
    path = engine.task_file(root, "ceo")
    tasks = records.parse_tasks(path)
    for number in range(count):
        task = records.new_task(f"Closed task {number}", evidence="pytest -> 1 passed")
        task["status"] = "done"
        task["self_note"] = "closed evidence " * 12
        tasks.append(task)
    records.write_tasks(path, tasks, "ceo")
    return [t["id"] for t in engine.parse_tasks(path)[-count:]]


def _headings(path: Path) -> int:
    return sum(
        1 for line in path.read_text(encoding="utf-8").splitlines() if line.startswith("## ")
    )


def test_entry_boundary_rolls_the_next_segment(tmp_path: Path) -> None:
    folder = tmp_path / engine.TASK_ARCHIVE_DIR
    folder.mkdir()
    (folder / "2026-11-1.md").write_text(
        "\n\n".join(f"## T-{i:04d} · x\n\n- status: done" for i in range(200)) + "\n",
        encoding="utf-8",
    )
    name, text = engine._task_archive_target(folder, "2026-11", "## T-9000 · x\n\n- status: done\n")
    assert name == "2026-11-2.md"
    assert text == ""


def test_size_boundary_rolls_the_next_segment(tmp_path: Path) -> None:
    folder = tmp_path / engine.TASK_ARCHIVE_DIR
    folder.mkdir()
    (folder / "2026-11-1.md").write_text(
        "x" * (engine.TASK_ARCHIVE_MAX_BYTES - 10), encoding="utf-8"
    )
    name, text = engine._task_archive_target(folder, "2026-11", "## T-9000 · x\n\n- status: done\n")
    assert name == "2026-11-2.md"
    assert text == ""


def test_first_task_uses_the_first_segment(tmp_path: Path) -> None:
    folder = tmp_path / engine.TASK_ARCHIVE_DIR
    folder.mkdir()
    name, text = engine._task_archive_target(folder, "2026-11", "## T-0001 · x\n\n- status: done\n")
    assert name == "2026-11-1.md"
    assert text == ""


def test_roll_keeps_every_id_resolvable(cli, project: Path, capsys) -> None:
    assert cli("--project", project, "init", "--no-git") == 0
    root = team_root(project)
    ids = seed_closed_tasks(root, 201)
    queue = engine.task_file(root, "ceo")
    month = engine.parse_tasks(queue)[-1]["created"][:7]

    assert cli("--project", project, "task", "archive", "ceo") == 0
    assert "archived 201 closed task(s)" in capsys.readouterr().out

    folder = engine.role_dir(root, "ceo") / engine.TASK_ARCHIVE_DIR
    assert {p.name for p in folder.glob("*.md")} == {f"{month}-1.md", f"{month}-2.md"}
    assert _headings(folder / f"{month}-1.md") == 200
    assert _headings(folder / f"{month}-2.md") == 1

    by_id = {t["id"]: t for t in engine.parse_tasks(queue)}
    for task_id in ids:
        task = by_id[task_id]
        assert task["archived"].startswith(f"{engine.TASK_ARCHIVE_DIR}/{month}-")
        assert engine._archived_evidence(root, "ceo", task) is True

    index = (engine.role_dir(root, "ceo") / config.F_TASK_ARCHIVE).read_text(encoding="utf-8")
    assert "| id | month | segment |" in index
    for task_id in (ids[0], ids[199], ids[200]):
        assert f"| {task_id} | {month} |" in index
    assert f"]({engine.TASK_ARCHIVE_DIR}/{month}-1.md)" in index
    assert f"]({engine.TASK_ARCHIVE_DIR}/{month}-2.md)" in index


def test_a_second_archive_call_does_not_duplicate_index_rows(cli, project: Path, capsys) -> None:
    assert cli("--project", project, "init", "--no-git") == 0
    root = team_root(project)
    seed_closed_tasks(root, 2)
    assert cli("--project", project, "task", "archive", "ceo") == 0
    capsys.readouterr()
    index = engine.role_dir(root, "ceo") / config.F_TASK_ARCHIVE
    rows = [
        line for line in index.read_text(encoding="utf-8").splitlines() if line.startswith("| T-")
    ]

    assert cli("--project", project, "task", "archive", "ceo") == 0
    assert "nothing to archive" in capsys.readouterr().out
    assert [
        line for line in index.read_text(encoding="utf-8").splitlines() if line.startswith("| T-")
    ] == rows


def test_strip_quoted_evidence_recognises_archive_segments() -> None:
    text = (
        "## T-0001\n\n- self-check: [pass] see https://example.invalid/quoted\n\n"
        "real https://example.invalid/authored\n"
    )
    segment = "docs/Team/Archive/2026-11-1.md"
    assert engine.is_archive_record_path(segment)
    assert engine.strip_quoted_evidence(segment, text) == engine.strip_quoted_evidence(
        "docs/Team/Archive.md", text
    )
    stripped = engine.strip_quoted_evidence(segment, text)
    assert "https://example.invalid/quoted" not in stripped
    assert "https://example.invalid/authored" in stripped
    assert not engine.is_archive_record_path("docs/Team/Architecture.md")
    assert not engine.is_archive_record_path("docs/Team/Archive/notes.md")


def test_merge_record_paths_resolves_the_segment(tmp_path: Path) -> None:
    folder = tmp_path.joinpath(*config.DIR_DOCS, "Archive")
    folder.mkdir(parents=True)
    (folder / "2026-11-1.md").write_text("## T-0001 - first\n\nentry\n", encoding="utf-8")

    assert engine.merge_record_paths(tmp_path, "T-0001") == [
        "docs/Team/Archive.md",
        "docs/Team/Archive/2026-11-1.md",
    ]
    assert engine.merge_record_paths(tmp_path, "T-9999") == ["docs/Team/Archive.md"]
