"""Unit tests for M6 Wave 1A engine modularization and Domain 3 correctness fixes."""

from __future__ import annotations

import ast
import json
import os
import shlex
import sqlite3
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from teamwork import (
    analytics,
    audit_checks,
    backends,
    board,
    capacity,
    contexttree,
    database,
    decisions_shard,
    engine,
    graph,
    hunt,
    io,
    preflight,
    records,
    records_shard,
    roster,
    searchindex,
    sparse,
    store,
    wiki,
)
from teamwork.commands import (
    integrationcmd,
    merge,
    qualitycmd,
    review,
    schedulingcmd,
    task,
)


def _init_team(cli, project: Path, agents: str = "ceo,developer-1,developer-2,reviewer-1") -> Path:
    assert cli("--project", project, "init", "--agents", agents, "--no-git") == 0
    return (
        project / engine.TEAM_ROOT_DIR / engine.TEAMS_SUBDIR / engine.team_slug(project)
    ).resolve()


def test_extracted_m6_modules_import_without_engine_cycle() -> None:
    """Standalone import of roster, capacity, and preflight never loads teamwork.engine."""
    src_dir = Path(__file__).resolve().parents[2] / "src"
    env = dict(os.environ, PYTHONPATH=str(src_dir), PYTHONDONTWRITEBYTECODE="1")
    for mod in ("teamwork.roster", "teamwork.capacity", "teamwork.preflight"):
        proc = subprocess.run(
            [
                sys.executable,
                "-c",
                f"import sys, {mod}; assert 'teamwork.engine' not in sys.modules, list(sys.modules)",
            ],
            env=env,
            capture_output=True,
            text=True,
            check=False,
        )
        assert proc.returncode == 0, f"{mod}: {proc.stderr}"


def test_engine_and_review_reexport_all_m6_symbols() -> None:
    """Every extracted symbol stays re-exported on teamwork.engine and review constants match."""
    for mod in (roster, capacity, preflight):
        for symbol in mod.__all__:
            assert hasattr(engine, symbol), f"engine missing {symbol} from {mod.__name__}"
            assert getattr(engine, symbol) is getattr(mod, symbol)
    review_constants = (
        "PreflightCheck",
        "PreflightResult",
        "PREFLIGHT_OK",
        "PREFLIGHT_FAIL",
        "PREFLIGHT_WARN",
        "PREFLIGHT_UNVERIFIED",
        "PREFLIGHT_ORDER",
        "PREFLIGHT_DIGEST_CHECKS",
        "PREFLIGHT_SETTINGS_KEY",
        "PREFLIGHT_GATE_TIMEOUT",
        "PREFLIGHT_BOARD_PATH",
        "BOARD_ANCHORS",
        "SLICE_BUDGETS",
        "_RE_EVIDENCE_REV",
        "_RE_PREFLIGHT_DIGEST",
        "_RE_SUPERSEDED_REV",
    )
    for name in review_constants:
        assert getattr(review, name) is getattr(preflight, name)


def test_split_command_modules_have_no_module_scope_engine_imports() -> None:
    """Split command modules import engine lazily and do not leak _resign_entries onto engine."""
    for mod in (integrationcmd, schedulingcmd, qualitycmd):
        tree = ast.parse(Path(mod.__file__).read_text(encoding="utf-8"))
        for node in tree.body:
            if isinstance(node, ast.ImportFrom):
                assert "engine" not in (node.module or ""), f"{mod.__name__} imports engine eagerly"
    assert not hasattr(engine, "_resign_entries")


def test_h01_numeric_shard_sorting_and_cmd_archive(cli, project: Path, capsys) -> None:
    """Archive shards sort numerically (2 before 10) and cmd_archive reads shard entries."""
    _init_team(cli, project)
    archive_dir = project / "docs" / "Team" / "Archive"
    archive_dir.mkdir(parents=True, exist_ok=True)
    (archive_dir / "2026-12-2.md").write_text(
        "# Archive\n\n## T-0002 (developer) - Early\n- status: done\n",
        encoding="utf-8",
        newline="\n",
    )
    (archive_dir / "2026-12-10.md").write_text(
        "# Archive\n\n## T-0010 (developer) - Late\n- status: done\n",
        encoding="utf-8",
        newline="\n",
    )
    (project / "docs" / "Team" / "Archive.md").write_text(
        "# Archive\n", encoding="utf-8", newline="\n"
    )
    assert [p.name for p in records_shard.shard_paths(project / "docs" / "Team")] == [
        "2026-12-2.md",
        "2026-12-10.md",
    ]
    name, _text = task._task_archive_target(archive_dir, "2026-12", "## T-0011 - Next\n")
    assert name == "2026-12-10.md"
    assert merge.archive_segment_for_task(project, "T-0010") == "docs/Team/Archive/2026-12-10.md"
    capsys.readouterr()
    assert cli("--project", project, "archive", "--task", "T-0010") == 0
    assert "T-0010 (developer) - Late" in capsys.readouterr().out


def test_h02_five_digit_ids_parse_and_sort_numerically(tmp_path: Path) -> None:
    """K-/L-/F-/T- regexes accept 5-digit suffixes and sort 10000 after 9999."""
    kpath = tmp_path / "Knowledge.md"
    kpath.write_text(
        "# Knowledge\n\n"
        "## K-10000 - Ten\n- statement: ten\n\n"
        "## K-9999 - Nine\n- statement: nine\n",
        encoding="utf-8",
        newline="\n",
    )
    parsed_k = records.parse_knowledge(kpath)
    assert [item["id"] for item in parsed_k] == ["K-10000", "K-9999"]
    assert records.next_knowledge_id(parsed_k) == "K-10001"
    assert [
        item["id"] for item in sorted(parsed_k, key=lambda x: records.id_sort_key(x["id"]))
    ] == [
        "K-9999",
        "K-10000",
    ]
    assert records.LESSON_RE.match("## L-10000 - lesson")
    assert records.FEATURE_RE.match("## F-10000 · feature")
    assert board.TASK_RE.match("## T-10000 task title")
    assert wiki.HEADING_RE.match("# W-10000 - wiki page")
    assert wiki.RECORD_ID_RE.match("K-10000")


def test_h03_caller_auth_guards_when_actor_present(cli, project: Path, monkeypatch) -> None:
    """Non-CEO/CTO callers cannot mutate global memory, resign ledger, or change model config."""
    _init_team(cli, project)
    monkeypatch.setenv("TEAMWORK_AGENT", "Developer-1")
    assert cli("--project", project, "global", "fact", "--by", "Developer-1") == 2
    assert cli("--project", project, "model", "set", "Developer-1", "--model", "x") == 2
    monkeypatch.setenv("TEAMWORK_LEDGER_KEY", "test-secret-key")
    monkeypatch.setenv("TEAMWORK_LEDGER_KEY_ENV", "TEAMWORK_LEDGER_KEY")
    assert cli("--project", project, "ledger", "resign", "--by", "Developer-1") == 2


def test_h04_sparse_containment_and_block_clipping(tmp_path: Path) -> None:
    """sparse.read_pack refuses path traversal and clips a single oversized merged block."""
    project = tmp_path / "proj"
    project.mkdir()
    outside = tmp_path / "secret.md"
    outside.write_text("top secret\n", encoding="utf-8", newline="\n")
    with pytest.raises(ValueError, match="escapes project root"):
        sparse.read_pack(project, "../secret.md", sparse.Hint(query=("secret",)))

    big = project / "big.md"
    lines = [f"line {idx}: needle " + ("x" * 80) for idx in range(1, 120)]
    big.write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")
    pack = sparse.read_pack(project, "big.md", sparse.Hint(query=("needle",), budget=400))
    assert pack.returned_bytes <= 400
    assert pack.omitted > 0
    assert "truncated to fit --budget" in pack.body


def test_h05_audit_unsigned_commits_uses_work_repo(tmp_path: Path, monkeypatch) -> None:
    """Unsigned commit audit inspects work_repo(root) over DEFAULT_BASE..HEAD."""
    team_root = tmp_path / "team"
    team_root.mkdir()
    seen: list[tuple[Path, tuple[str, ...]]] = []

    def fake_run_git(repo: Path, *argv: str, **_kwargs):
        seen.append((repo, argv))
        return subprocess.CompletedProcess(["git", *argv], 0, "N\n", "")

    monkeypatch.setattr(audit_checks, "run_git", fake_run_git)
    hits = audit_checks._audit_unsigned_commits_on_the_reviewed_range(
        team_root,
        ["developer"],
        None,
        sign_args_fn=lambda repo, _root=None: ["-S"],
        rev_commit_exists_fn=lambda _repo, _ref: True,
    )
    assert hits == 1
    assert seen and seen[0][1][:2] == ("log", "--format=%G?")


def test_h06_set_task_status_returns_none_when_task_vanishes(tmp_path: Path, monkeypatch) -> None:
    """set_task_status returns None instead of indexing None when a task disappears pre-lock."""
    monkeypatch.setattr(
        engine,
        "_find_task_anywhere",
        lambda _root, _handle: ({"id": "T-0001"}, tmp_path / "TaskQueue.md", "developer", 0),
    )
    monkeypatch.setattr(engine, "parse_tasks", lambda _path: [])
    assert engine.set_task_status(tmp_path, "T-0001", "paused") is None


def test_h07_board_parse_queues_ignores_fences_and_escapes_cells(tmp_path: Path) -> None:
    """board.parse_queues ignores fenced lines and board.render escapes pipes and guards anchors."""
    qdir = tmp_path / "Roles" / "Developer"
    qdir.mkdir(parents=True)
    (qdir / "TaskQueue.md").write_text(
        "# Tasks\n\n## T-0001 Real title\n- status: todo\n- priority: P1\n\n"
        "```md\n- status: done\n```\n",
        encoding="utf-8",
        newline="\n",
    )
    parsed = board.parse_queues(tmp_path)
    assert parsed[("developer", "T-0001")]["status"] == "todo"
    assert board._escape_cell("a | b") == "a \\| b"
    with pytest.raises(ValueError, match="FLIGHT_ANCHOR|anchor"):
        board.render(
            parsed,
            f"{board.TABLE_HEAD}\n|---|---|---|---|---|---|\n\n{board.TABLE_ANCHOR}\n\n"
            f"{board.FLIGHT_HEAD}\n|---|---|---|---|---|\n",
        )


def test_h08_backends_fencing_rowcount_and_sqlite_epoch(tmp_path: Path, monkeypatch) -> None:
    """PostgresStore raises on rowcount==0, Redis keys are hash-tagged, SQLite accepts epoch."""
    db_file = tmp_path / "store.db"
    sql_store = store.SQLiteStore(db_file)
    sql_store.put_record("task", "T-1", {"title": "ok"}, epoch=3)
    assert sql_store.get_record("task", "T-1") == {"title": "ok"}

    class FakeCur:
        def __init__(self, rows=None, rowcount=0):
            self._rows = rows or []
            self.rowcount = rowcount

        def fetchone(self):
            return self._rows[0] if self._rows else None

    class FakeConn:
        closed = False

        def execute(self, sql, params=None):
            if "INSERT INTO teamwork_records" in sql:
                return FakeCur(rowcount=0)
            if "SELECT epoch" in sql:
                return FakeCur(rows=[(1,)])
            return FakeCur(rows=[(1,)], rowcount=1)

        def commit(self):
            pass

        def rollback(self):
            pass

        def close(self):
            pass

    pg_mod = SimpleNamespace(connect=lambda *_a, **_k: FakeConn())
    monkeypatch.setitem(sys.modules, "psycopg", pg_mod)
    monkeypatch.setenv("TEAMWORK_POSTGRES_DSN", "postgresql://example")
    pg = backends.PostgresStore()
    with pytest.raises(ValueError, match="stale fencing epoch"):
        pg.put_record("task", "T-1", {"title": "stale"}, epoch=2)
    assert backends.RedisLockBackend._key("task:1") == "teamwork:lock:{task:1}"
    assert backends.RedisLockBackend._fence_key("task:1") == "teamwork:fence:{task:1}"
    assert backends.RedisLockBackend._active_fence_key("task:1") == "teamwork:fence-active:{task:1}"


def test_h09_local_at_review_and_started_deps(tmp_path: Path) -> None:
    """Local @started/@review suffixes satisfy executable() and skip satisfied graph edges."""
    lookup = {"t-0001": "doing", "t-0002": "review"}
    assert records.executable({"status": "todo", "deps": "T-0001@started"}, lookup, {}, tmp_path)
    assert not records.executable({"status": "todo", "deps": "T-0001@review"}, lookup, {}, tmp_path)
    assert records.executable({"status": "todo", "deps": "T-0002@review"}, lookup, {}, tmp_path)
    qdir = tmp_path / "Roles" / "Developer"
    qdir.mkdir(parents=True)
    (qdir / "TaskQueue.md").write_text(
        "# Tasks\n\n"
        "## T-0001 First\n- status: doing\n- priority: P1\n\n"
        "## T-0002 Second\n- status: todo\n- priority: P1\n- deps: T-0001@started\n",
        encoding="utf-8",
        newline="\n",
    )
    nodes = graph.open_nodes(tmp_path)
    assert graph.edges(tmp_path, nodes) == []


def test_h10_sync_task_after_repair_uses_author_key(cli, project: Path) -> None:
    """_sync_task_after_repair resolves the owning role from pr['author']."""
    root = _init_team(cli, project)
    assert cli("--project", project, "task", "add", "developer", "Repair me") == 0
    merge._sync_task_after_repair(
        root,
        {"author": "Developer-1", "task": "T-0001"},
        "abc1234",
        "Reviewer-1",
        "landed",
    )
    tasks = records.parse_tasks(engine.task_file(root, "developer"))
    assert tasks[0]["status"] == "done"
    assert tasks[0]["merge_commit"] == "abc1234"


def test_h11_pulse_skips_preclaimed_task_and_logs_claim(cli, project: Path, capsys) -> None:
    """cmd_pulse does not steal a task pre-claimed by another instance and logs task.claim."""
    root = _init_team(cli, project)
    assert cli("--project", project, "task", "add", "developer", "Owned work") == 0
    path = engine.task_file(root, "developer")
    tasks = records.parse_tasks(path)
    tasks[0]["claimed_by"] = "Developer-2"
    records.write_tasks(path, tasks, "developer")
    capsys.readouterr()
    assert cli("--project", project, "pulse", "--commit", "--no-spawn") == 0
    tasks = records.parse_tasks(path)
    assert tasks[0]["claimed_by"] == "Developer-2"
    actions = [r["action"] for r in engine.ledger_read(root)]
    assert "task.claim" in actions


def test_m02_analytics_iso_epoch_handles_z_suffix() -> None:
    """_iso_epoch normalizes trailing Z timestamps cleanly."""
    z_epoch = analytics._iso_epoch("2026-12-20T12:00:00Z")
    off_epoch = analytics._iso_epoch("2026-12-20T12:00:00+00:00")
    assert z_epoch is not None and z_epoch == off_epoch
    assert analytics._iso_epoch("not-a-timestamp") is None


def test_m06_searchindex_auto_rebuilds_and_scores_body_hits(cli, project: Path, capsys) -> None:
    """searchindex scores doc body hits and auto-rebuilds when a source file changes."""
    root = _init_team(cli, project)
    doc = project / "docs" / "Team" / "Notes.md"
    doc.parent.mkdir(parents=True, exist_ok=True)
    doc.write_text("# Notes\n\nSummary.\n\n## Detail\n\nalphaomega token.\n", encoding="utf-8")
    searchindex.rebuild(root)
    hits = searchindex.query(root, "alphaomega")
    assert any(hit["uri"] == "ctx://project/docs/Team/Notes.md" for hit in hits)
    doc.write_text("# Notes\n\nSummary.\n\n## Detail\n\nzuluomega token.\n", encoding="utf-8")
    os.utime(doc, (doc.stat().st_atime + 5, doc.stat().st_mtime + 5))
    fresh_hits = searchindex.query(root, "zuluomega")
    assert any(hit["uri"] == "ctx://project/docs/Team/Notes.md" for hit in fresh_hits)


def test_m07_wiki_greedy_fact_re_and_slug_disambiguation(tmp_path: Path) -> None:
    """wiki parses statements containing '->' and disambiguates colliding slugs."""
    root = tmp_path / "team"
    (root / "Roles" / "Developer").mkdir(parents=True)
    first = wiki.write_page(
        root,
        "A/B Test",
        ["K-0001", "K-0002"],
        [("pytest -> 1 passed", "K-0001")],
        "2026-12-20",
    )
    second = wiki.write_page(
        root,
        "A B Test",
        ["K-0003", "K-0004"],
        [("other fact", "K-0003")],
        "2026-12-20",
    )
    assert first["slug"] != second["slug"]
    page = wiki.parse_page(wiki.page_path(root, first["slug"]))
    assert page is not None
    assert page["facts"][0]["statement"] == "pytest -> 1 passed"
    assert page["facts"][0]["pointer"] == "K-0001"


def test_m08_decisions_shard_tracks_fences_and_undated_ids() -> None:
    """decisions_shard ignores headings inside fences and preserves D-0001 entries."""
    sample = (
        "# Decisions\n\n"
        "## D-0001 - Undated\n- status: accepted\n\n"
        "```md\n## D-20261220-Fake - Inside fence\n```\n\n"
        "## D-20261220-Dev-1 - Real\n- status: accepted\n"
    )
    _pre, entries = decisions_shard.parse_decisions(sample)
    assert [e.decision_id for e in entries] == ["D-0001", "D-20261220-Dev-1"]
    assert entries[0].month == "undated"
    assert entries[1].month == "2026-12"


def test_m09_hunt_read_only_does_not_create_state_file(cli, project: Path) -> None:
    """Read-only `hunt <topic>` does not write Runtime/Hunt/<topic>.json."""
    root = _init_team(cli, project)
    assert cli("--project", project, "hunt", "readonly topic") == 0
    assert not hunt.state_path(root, "readonly topic").exists()


def test_m10_dispute_bare_role_self_refusal(cli, project: Path) -> None:
    """Opening a dispute against your own bare role name is refused."""
    _init_team(cli, project)
    code = cli(
        "--project",
        project,
        "dispute",
        "open",
        "--by",
        "Developer-1",
        "--against",
        "developer",
        "--topic",
        "Self",
        "--evidence",
        "cmd -> ok",
    )
    assert code != 0


def test_m11_skill_body_json_encodes_description() -> None:
    """skill_body safely quotes colons and embedded quotes in YAML frontmatter."""
    body = engine.skill_body("tw-demo", "developer", 'use when: "alpha"', "1. step", "Developer-1")
    line = next(ln for ln in body.splitlines() if ln.startswith("description: "))
    assert json.loads(line.split("description: ", 1)[1]) == 'use when: "alpha"'


def test_m12_lock_cleans_up_on_write_failure_and_backup_atomic(tmp_path: Path, monkeypatch) -> None:
    """io.lock unlinks empty lock on write failure; database.backup replaces via temp file."""
    lock_path = tmp_path / "broken.lock"

    def fail_write(_fd: int, _data: bytes) -> int:
        raise OSError("disk full")

    monkeypatch.setattr(os, "write", fail_write)
    with pytest.raises(OSError, match="disk full"):
        with io.lock(lock_path):
            pass
    assert not lock_path.exists()

    monkeypatch.undo()
    db_file = tmp_path / "live.db"
    sql_store = store.SQLiteStore(db_file)
    sql_store.put_record("item", "1", {"v": 1})
    backup_dest = tmp_path / "backup.db"
    res = database.backup(db_file, backup_dest)
    assert res["ok"] is True
    conn = sqlite3.connect(str(backup_dest))
    assert conn.execute("SELECT COUNT(*) FROM records").fetchone()[0] == 1
    conn.close()


def test_contexttree_l1_retains_headers_and_clips_verbose_fields() -> None:
    """_context_task_fields retains L1 field headers for search and clips verbose evidence at 160 chars."""
    long_ev = "pytest " + ("x" * 220)
    lines = contexttree._context_task_fields(
        {"title": "Trim", "status": "todo", "tags": "", "evidence": long_ev, "review_fails": 0}
    )
    rendered = "\n".join(lines)
    assert "- tags:" in rendered
    assert "- worktree:" in rendered
    assert "- review_fails: 0" in rendered
    ev_line = next(ln for ln in lines if ln.startswith("- evidence: "))
    assert len(ev_line) <= len("- evidence: ") + 160
    assert ev_line.endswith("...")


def test_board_parse_queues_preserves_middle_dot_without_injecting_on_plain_dicts(
    tmp_path: Path,
) -> None:
    """board.parse_queues keeps raw heading separators while board.render leaves plain dicts bare."""
    qdir = tmp_path / "Roles" / "Developer"
    qdir.mkdir(parents=True)
    (qdir / "TaskQueue.md").write_text(
        "# Tasks\n\n## T-0001 · First task\n- status: doing\n- priority: P1\n\n"
        "```md\n## T-0001 · Fenced title\n```\n",
        encoding="utf-8",
        newline="\n",
    )
    parsed = board.parse_queues(tmp_path)
    assert parsed[("developer", "T-0001")]["title"] == "· First task"
    tasks = {
        **parsed,
        ("tester", "T-0002"): {"status": "doing", "title": "plain", "priority": "P2"},
    }
    skeleton = "\n".join(
        [
            "# BOARD",
            "",
            board.TABLE_HEAD,
            "|---|---|---|---|---|---|",
            "",
            board.TABLE_ANCHOR,
            "",
            board.FLIGHT_HEAD,
            "|---|---|---|---|---|",
            "",
            board.FLIGHT_ANCHOR,
            "",
        ]
    )
    rendered = board.render(tasks, skeleton)
    assert "| developer | T-0001 · First task | P1 | doing | - |" in rendered
    assert "| tester | T-0002 plain | P2 | doing | - |" in rendered


def test_hunt_split_round_command_windows_quotes_and_backslashes(monkeypatch) -> None:
    """On Windows, hunt._split_round_command strips outer quotes while keeping backslashes."""
    monkeypatch.setattr(hunt.os, "name", "nt")
    posix_joined = shlex.join([r"C:\Python313\python.exe", r"C:\Temp\round.py"])
    assert hunt._split_round_command(posix_joined) == [
        r"C:\Python313\python.exe",
        r"C:\Temp\round.py",
    ]
    win_quoted = r'"C:\Program Files\Python\python.exe" C:\Temp\round.py'
    assert hunt._split_round_command(win_quoted) == [
        r"C:\Program Files\Python\python.exe",
        r"C:\Temp\round.py",
    ]
