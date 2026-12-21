"""Regression tests for M7 Wave 1A engine modularization and Domain 2/3 fixes."""

from __future__ import annotations

import datetime
import hashlib
import json
import os
import stat
import subprocess
import sys
from pathlib import Path

import pytest

from teamwork import (
    analytics,
    archive_board,
    board,
    capacity,
    claimbase,
    claims,
    config,
    contexttree,
    database,
    decisions_shard,
    engine,
    evolution,
    features,
    gitutil,
    graph,
    ledger,
    memverify,
    preflight,
    records,
    roster,
    sparse,
    store,
    testing_gates,
    worktrees,
)
from teamwork.commands import merge as merge_cmd
from teamwork.commands import skill as skill_cmd


def _git(cwd: Path, *args: str) -> str:
    proc = subprocess.run(
        ["git", *args],
        cwd=cwd,
        text=True,
        capture_output=True,
        check=True,
    )
    return proc.stdout.strip()


def _init_team(cli, project: Path, *, with_git: bool = True, agents: str = "") -> Path:
    if with_git and not (project / ".git").exists():
        _git(project, "init", "-q", "-b", "main")
        (project / ".gitignore").write_text(".tw/\n.pi/\n", encoding="utf-8", newline="\n")
        (project / "README.md").write_text("base\n", encoding="utf-8", newline="\n")
        _git(project, "config", "user.name", "Tester")
        _git(project, "config", "user.email", "tester@example.com")
        _git(project, "add", ".")
        _git(project, "commit", "-qm", "base")
    argv = ["--project", project, "init"]
    if agents:
        argv += ["--agents", agents]
    if not with_git:
        argv.append("--no-git")
    assert cli(*argv) == 0
    return (
        project / engine.TEAM_ROOT_DIR / engine.TEAMS_SUBDIR / engine.team_slug(project)
    ).resolve()


def _commit_on_branch(
    project: Path, branch: str, filename: str, content: str, msg: str = ""
) -> str:
    _git(project, "checkout", "-q", "-B", branch, "main")
    (project / filename).parent.mkdir(parents=True, exist_ok=True)
    (project / filename).write_text(content, encoding="utf-8", newline="\n")
    _git(project, "add", filename)
    body = msg or (
        "feat(app): update file\n\n"
        "Role: developer\nProducers: developer\nGoal: test\n"
        f"Deliverable: {filename}\nWhy: unit test\nStatus: ok\nResult: pass @base -> ok"
    )
    _git(project, "commit", "-qm", body)
    return _git(project, "rev-parse", "HEAD")


@pytest.mark.parametrize(
    "module_name",
    ["teamwork.worktrees", "teamwork.testing_gates", "teamwork.archive_board"],
)
def test_extracted_modules_import_without_engine(module_name: str) -> None:
    src = str(Path(__file__).resolve().parents[2] / "src")
    env = dict(os.environ)
    env["PYTHONPATH"] = src
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    proc = subprocess.run(
        [
            sys.executable,
            "-c",
            f"import sys, {module_name}; assert 'teamwork.engine' not in sys.modules",
        ],
        env=env,
        text=True,
        capture_output=True,
        check=False,
    )
    assert proc.returncode == 0, proc.stderr


def test_engine_line_count_and_reexports() -> None:
    engine_path = Path(__file__).resolve().parents[2] / "src" / "teamwork" / "engine.py"
    line_count = len(engine_path.read_text(encoding="utf-8").splitlines())
    assert line_count < 4600, line_count
    for name in (
        *worktrees.__all__,
        *testing_gates.__all__,
        *archive_board.__all__,
        "refresh_unmodified_scaffolds",
    ):
        assert hasattr(engine, name), f"missing engine re-export: {name}"


def test_store_v2_epoch_fencing(tmp_path: Path) -> None:
    db = store.SQLiteStore(tmp_path / "team.db")
    assert db.schema_version() >= 2
    with db._connect() as conn:
        cols = {row[1] for row in conn.execute("PRAGMA table_info(records)").fetchall()}
    assert "epoch" in cols
    db.put_record("tasks", "T-0001", {"title": "v1"}, epoch=5)
    with pytest.raises(ValueError, match="stale fencing epoch"):
        db.put_record("tasks", "T-0001", {"title": "old"}, epoch=4)
    db.put_record("tasks", "T-0001", {"title": "v2"}, epoch=7)
    with db._connect() as conn:
        row = conn.execute(
            "SELECT epoch FROM records WHERE kind = ? AND record_id = ?",
            ("tasks", "T-0001"),
        ).fetchone()
    assert row[0] == 7


def test_preflight_gate_surface_cache_bypass_and_same_patch_filter(cli, project: Path) -> None:
    assert "src/teamwork/preflight.py" in preflight.GATE_SURFACES
    root = _init_team(cli, project, with_git=True)
    marker = project / "count.txt"
    script = project / "gate.py"
    script.write_text(
        "from pathlib import Path\n"
        f"p = Path({str(marker)!r})\n"
        "p.write_text(str((int(p.read_text()) if p.exists() else 0) + 1))\n",
        encoding="utf-8",
        newline="\n",
    )
    (root / config.F_SETTINGS).write_text(
        json.dumps({"PreflightCommand": f"{sys.executable} {script}"}),
        encoding="utf-8",
        newline="\n",
    )
    assert cli("--project", project, "task", "add", "developer", "cache gate") == 0
    sha = _commit_on_branch(project, "developer/T-0001", "README.md", "base\nchange\n")
    tasks = records.parse_tasks(engine.task_file(root, "developer"))
    tasks[0]["branch"] = "developer/T-0001"
    tasks[0]["base"] = "main"
    tasks[0]["claimed_by"] = "Developer-1"
    tasks[0]["evidence"] = f"pytest @{sha[:7]} -> 1 passed"
    records.write_tasks(engine.task_file(root, "developer"), tasks, "developer")

    (project / "README.md").write_text("dirty tracked edit\n", encoding="utf-8", newline="\n")
    dirty_first = preflight.run_preflight(root, "developer", tasks[0], run_gate=True)
    assert marker.read_text(encoding="utf-8") == "1"
    assert not preflight._preflight_cache_path(root, "developer", "T-0001").exists()
    assert not any("(cached)" in c.detail for c in dirty_first.checks)

    (project / "README.md").write_text("base\nchange\n", encoding="utf-8", newline="\n")
    preflight.run_preflight(root, "developer", tasks[0], run_gate=True)
    assert marker.read_text(encoding="utf-8") == "2"
    base_sha = _git(project, "rev-parse", "main")
    assert base_sha not in preflight._same_patch_revs(project, "main", [base_sha, base_sha], sha)


def test_records_paths_overlap_mask_and_assign_ids(monkeypatch) -> None:
    assert records.path_problems("F-0001", "")
    assert records.path_problems("F-0001", ".")
    assert records.path_problems("F-0001", "./")
    assert records.overlap(".", "src/a.py") is True
    assert records.overlap("src/a.py", ".") is True
    assert records.overlap("", "src/a.py") is False

    items = [{"id": "T-0009"}, {"id": ""}, {"id": "T-0003"}, {"id": ""}]
    records.assign_ids(items, "T-")
    assert [row["id"] for row in items] == ["T-0009", "T-0010", "T-0003", "T-0011"]

    from teamwork import privacy

    monkeypatch.setattr(records, "_MASK", None)
    with pytest.raises(RuntimeError, match="no record mask installed"):
        records.masked_text("hello")
    assert privacy is not None


def test_roster_busy_reasons_scaffolds_and_repoint(cli, project: Path, monkeypatch) -> None:
    root = _init_team(cli, project, with_git=False)
    monkeypatch.setattr(roster._resources, "self_invocation", lambda: "teamwork")
    for role in sorted(config.ROLE_PARENT):
        for staffed in ({"ceo"}, set(config.ROLE_PARENT)):
            brief = roster.start_here(f"{role}-1", role, root, engine.docs_dir(root), staffed)
            assert len(brief.encode("utf-8")) < 1600, (role, staffed, len(brief.encode("utf-8")))
            assert "<!-- starthere-sha256: " in brief

    charter_path = engine.role_dir(root, "developer") / config.F_ROLE
    raw_dev = (
        (config.ROLES_DIR / "developer.md")
        .read_text(encoding="utf-8")
        .replace("{references}", "references")
    )
    charter_path.write_text(raw_dev, encoding="utf-8", newline="\n")
    legacy_hash = hashlib.sha256((raw_dev.rstrip("\n") + "\n").encode("utf-8")).hexdigest()
    assert legacy_hash in roster.LEGACY_CHARTER_SHA256["developer"]

    dev_name = engine.instances_of(root, "developer")[0]
    brief_path = engine.agent_dir(root, dev_name) / config.F_START
    legacy_brief = roster._legacy_start_here(
        dev_name,
        "developer",
        root,
        engine.docs_dir(root),
        staffed=set(engine.list_roles(root)),
    )
    brief_path.write_text(legacy_brief, encoding="utf-8", newline="\n")
    updated = roster.refresh_unmodified_scaffolds(root)
    assert any(p.endswith("Role.md") for p in updated)
    assert any(p.endswith("StartHere.md") for p in updated)
    assert "<!-- starthere-sha256: " in brief_path.read_text(encoding="utf-8")

    edited = brief_path.read_text(encoding="utf-8") + "x"
    brief_path.write_text(edited, encoding="utf-8", newline="\n")
    assert not any(p.endswith("StartHere.md") for p in roster.refresh_unmodified_scaffolds(root))
    assert brief_path.read_text(encoding="utf-8") == edited

    src = engine.agent_dir(root, dev_name)
    dst = engine.retired_dir(root) / dev_name
    lanes_dir = root / config.DIR_RUNTIME / "Lanes"
    lanes_dir.mkdir(parents=True, exist_ok=True)
    win_old = str(src).replace("/", "\\") + "\\Runs\\L-0001.log"
    (lanes_dir / "L-0001.json").write_text(
        json.dumps({"id": "L-0001", "packet": win_old, "log": win_old}),
        encoding="utf-8",
        newline="\n",
    )
    assert roster._repoint_lane_records(root, src, dst) == 1
    rep = json.loads((lanes_dir / "L-0001.json").read_text(encoding="utf-8"))
    assert "Retired" in rep["log"]

    assert cli("--project", project, "task", "add", "developer", "review target") == 0
    tf = engine.task_file(root, "developer")
    tasks = records.parse_tasks(tf)
    tasks[0]["status"] = "review"
    tasks[0]["review_claim"] = "Reviewer-1"
    tasks[0]["review_claim_ts"] = datetime.datetime.now().isoformat(timespec="seconds")
    records.write_tasks(tf, tasks, "developer")
    reasons = roster._instance_busy_reasons(root, "reviewer", "Reviewer-1")
    assert any("T-0001" in r for r in reasons)


def test_board_escaping_and_titleless_flight_row(cli, project: Path) -> None:
    root = _init_team(cli, project, with_git=False)
    sample = (
        "# Board\n\n"
        f"{board.TABLE_HEAD}\n"
        "|---|---|---|---|---|---|\n"
        "| developer | T-0001 | a \\| b | done | #1 | abc1234 |\n\n"
        f"{board.IN_FLIGHT_HEAD}\n"
        f"{board.FLIGHT_HEAD}\n"
        "|---|---|---|---|---|\n"
        "| developer | T-0002 | P1 | doing | a \\| b |\n"
        "| developer | T-0003 my title | P2 | todo | ok |\n"
    )
    b_rows = board.board_rows(sample)
    assert b_rows[("developer", "T-0001")][0] == "done"
    flight = board.in_flight(sample)
    assert flight[("developer", "T-0002")] == "doing"
    assert flight[("developer", "T-0003")] == "todo"

    records.write_features(
        features.feature_record_path(root),
        [
            {
                "id": "F-0001",
                "statement": "a|b",
                "state": "active",
                "owner": "tl|1",
                "branch": "b|1",
                "paths": ["src/a|b"],
            }
        ],
    )
    feat_rows = board._feature_rows(root)
    assert any("tl\\|1" in r and "src/a\\|b" in r for r in feat_rows)


def test_archive_shards_and_decision_shards(cli, project: Path) -> None:
    root = _init_team(cli, project, with_git=True)
    archive_dir = engine.docs_dir(root) / "Archive"
    archive_dir.mkdir(parents=True, exist_ok=True)
    shard = archive_dir / "2026-12-1.md"
    shard.write_text(
        "# Archive 2026-12\n\n"
        "## T-0009: Sharded task\n\n"
        "- status: done\n"
        "- branch / merge: developer/T-0009 / pending\n",
        encoding="utf-8",
        newline="\n",
    )
    msg = archive_board.archive_set_merge_sha(root, "developer/T-0009", "abcdef1234567")
    assert "abcdef1234567" in msg
    assert "developer/T-0009 / abcdef1234567" in shard.read_text(encoding="utf-8")

    dec_dir = engine.docs_dir(root) / "Decisions"
    dec_dir.mkdir(parents=True, exist_ok=True)
    (dec_dir / "undated.md").write_text(
        "# Decisions\n\n## D-LEGACY-1 - Legacy rule\n\nBody.\n",
        encoding="utf-8",
        newline="\n",
    )
    found = decisions_shard.resolve_decision("D-LEGACY-1", dec_dir)
    assert found is not None and found.decision_id == "D-LEGACY-1"
    assert features.interface_resolves(root, "D-LEGACY-1") is True


def test_capacity_dream_cache_budget_and_review_packet_clipping(
    cli, project: Path, monkeypatch
) -> None:
    root = _init_team(cli, project, with_git=True)
    assert capacity.slot_file(root, "p", "developer-1").name == "Developer-1.slot"
    monkeypatch.setattr(engine, "DREAM_BUDGET_SECONDS", 1e-9)
    first = capacity.memory_dream_line(root)
    assert (root / config.DIR_RUNTIME / "DreamLineCache.json").is_file()
    second = capacity.memory_dream_line(root)
    assert first == second

    assert cli("--project", project, "task", "add", "developer", "clip packet") == 0
    sha = _commit_on_branch(project, "developer/T-0001", "README.md", "base\nupdated\n")
    tf = engine.task_file(root, "developer")
    tasks = records.parse_tasks(tf)
    tasks[0]["branch"] = "developer/T-0001"
    tasks[0]["base"] = "main"
    tasks[0]["claimed_by"] = "Developer-1"
    tasks[0]["review_fails"] = 1
    tasks[0]["self_note"] = " || ".join(f"round {i} " + ("x" * 200) for i in range(6))
    tasks[0]["self_test"] = f"pytest @{sha[:7]} -> 1 passed"
    records.write_tasks(tf, tasks, "developer")

    git_calls = 0
    real_run_git = gitutil.run_git

    def counting_git(*args, **kwargs):
        nonlocal git_calls
        git_calls += 1
        return real_run_git(*args, **kwargs)

    monkeypatch.setattr(engine, "run_git", counting_git)
    pkt = capacity.review_packet(root, "developer", tasks[0])
    assert "round 5" in pkt
    assert git_calls <= 4, git_calls


def test_memverify_batch_commit_check(cli, project: Path) -> None:
    root = _init_team(cli, project, with_git=True)
    head = _git(project, "rev-parse", "--short", "HEAD")
    found = memverify._batch_commit_check(project, [head, "deadbeef"])
    assert found[head] is True
    assert found["deadbeef"] is False
    assert root.is_dir()


def test_claims_conflict_coalesce_and_pascal(cli, project: Path) -> None:
    root = _init_team(cli, project, with_git=False)
    c1 = claims.add(root, by="developer-1", value="src/pkg/sub.py", kind="path", ttl=60)
    assert c1["by"] == "developer-1"
    c2 = claims.add(root, by="Developer-1", value="src/pkg", kind="path", ttl=60)
    assert c2["value"] == "src/pkg"
    assert len(claims.list_live(root)) == 1
    with pytest.raises(ValueError):
        claims.add(root, by="tester-1", value="src/pkg/other.py", kind="path", ttl=60)


def test_ledger_ensure_team_id_preserves_settings_on_oserror(tmp_path: Path, monkeypatch) -> None:
    root = tmp_path / "Team"
    root.mkdir()
    settings = root / config.F_SETTINGS
    settings.write_text('{"PulseMinutes": 10}\n', encoding="utf-8", newline="\n")
    original_read_text = Path.read_text

    def boom(self: Path, *args, **kwargs):
        if self == settings:
            raise OSError("transient")
        return original_read_text(self, *args, **kwargs)

    monkeypatch.setattr(Path, "read_text", boom)
    with pytest.raises(OSError, match="transient"):
        ledger._ensure_team_id(root)
    assert json.loads(original_read_text(settings, encoding="utf-8")) == {"PulseMinutes": 10}


def test_worktrees_busy_parent_and_resolved_paths(cli, project: Path) -> None:
    root = _init_team(cli, project, with_git=True)
    wt = root / config.DIR_RUNTIME / "Worktrees" / "Developer-1" / "T-0001"
    wt.mkdir(parents=True, exist_ok=True)
    slot = root / config.DIR_RUNTIME / config.DIR_SLOTS / "default" / "Developer-1.slot"
    slot.parent.mkdir(parents=True, exist_ok=True)
    slot.write_text("busy\n", encoding="utf-8", newline="\n")
    assert worktrees._worktree_is_busy(root, str(wt)) is True


def test_database_restore_preserves_mode_and_clears_sidecars(tmp_path: Path) -> None:
    src = tmp_path / "src.db"
    dst = tmp_path / "dst.db"
    s = store.SQLiteStore(src)
    s.put_record("tasks", "T-0001", {"title": "hello"})
    d = store.SQLiteStore(dst)
    d.put_record("tasks", "T-0002", {"title": "old"})
    os.chmod(dst, 0o600)
    backup_file = tmp_path / "backup.db"
    database.backup(src, backup_file)
    wal = dst.with_name(dst.name + "-wal")
    wal.write_bytes(b"stale")
    database.restore(dst, backup_file, force=True)
    assert not wal.exists()
    if os.name != "nt":
        assert stat.S_IMODE(dst.stat().st_mode) == 0o600


def test_sparse_budget_claimbase_health_context_gitutil_graph_evolution(
    cli, project: Path, capsys
) -> None:
    root = _init_team(cli, project, with_git=True)
    assert claimbase.check_base(root, project) is None
    (project / "big.txt").write_text(
        "\n".join(f"line {i} " + ("a" * 40) for i in range(40)),
        encoding="utf-8",
        newline="\n",
    )
    pack = sparse.read_pack(project, "big.txt", sparse.Hint(lines="1-40", budget=200))
    assert pack.returned_bytes <= 200
    assert pack.omitted > 0

    assert claimbase._identity_cache_key(project, project / "README.md") != ""
    node = contexttree.resolve_context_node(root, "ctx://")
    assert node is not None

    (project / ".gitattributes").write_text("*.bin filter=lfs\n", encoding="utf-8", newline="\n")
    assert gitutil.lfs_tracked(project, "sub\\data.bin") is True

    nodes = {"A": {"status": "todo"}, "B": {"status": "todo"}, "C": {"status": "todo"}}
    edges = [("A", "B"), ("B", "A"), ("B", "C")]
    lv = graph.levels(nodes, edges)
    assert set(lv) == {"A", "B", "C"}

    cells = evolution.split_cells("| a \\| b | c |")
    assert cells == ["a \\| b", "c"]

    assert records.id_sort_key("L-10") > records.id_sort_key("L-2")
    assert "id_sort_key" in Path(skill_cmd.__file__ or "").read_text(encoding="utf-8")

    shard_dir = engine.docs_dir(root) / "Archive"
    shard_dir.mkdir(parents=True, exist_ok=True)
    (shard_dir / "2026-12-1.md").write_text(
        "# Archive\n\n## T-00010 · dec\n\nbody\n",
        encoding="utf-8",
        newline="\n",
    )
    assert merge_cmd.archive_segment_for_task(project, "T-0001") == ""
    (shard_dir / "2026-12-2.md").write_text(
        "# Archive\n\n## T-0001 · real\n\nrealbody\n",
        encoding="utf-8",
        newline="\n",
    )
    assert merge_cmd.archive_segment_for_task(project, "T-0001") == "docs/Team/Archive/2026-12-2.md"

    row = analytics._lane_row(
        {
            "id": "L-1",
            "agent": "Developer-1",
            "role": "developer",
            "state": "running",
            "provider": "default",
        },
        now=100.0,
        config={"roles": {"developer": {"model": "m", "provider": "p"}}, "agents": {}},
    )
    assert (row["model"], row["provider"]) == ("m", "p")

    capsys.readouterr()
    assert (
        cli(
            "--project", project, "recall", "nothing", "--global", "--limit", "5", "--budget", "500"
        )
        == 0
    )
    assert cli("--project", project, "task", "list", "developer") == 0
