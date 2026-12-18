"""Unit tests for Wave 2A engine modularization and portable git-lfs audit behavior."""

from __future__ import annotations

import datetime
import os
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

from teamwork import analytics, audit_checks, contexttree, engine, features
from teamwork.config import DIR_DOCS, DIR_GLOBAL, DIR_ROLES, F_GLOBAL, F_TASKS, LFS_MAX_BYTES


def _init_git_repo(project: Path) -> Path:
    project.mkdir(parents=True, exist_ok=True)
    subprocess.run(
        ["git", "init", str(project)],
        check=True,
        capture_output=True,
        text=True,
    )
    team_root = project / ".pi" / "Teamwork" / "Teams" / "Default"
    team_root.mkdir(parents=True, exist_ok=True)
    return team_root


def test_extracted_modules_import_without_engine_cycle() -> None:
    """Importing any extracted module standalone must not pull teamwork.engine into sys.modules."""
    src_dir = Path(__file__).resolve().parents[2] / "src"
    env = dict(os.environ)
    env["PYTHONPATH"] = str(src_dir)
    for mod in (
        "teamwork.contexttree",
        "teamwork.features",
        "teamwork.analytics",
        "teamwork.audit_checks",
    ):
        proc = subprocess.run(
            [
                sys.executable,
                "-c",
                f"import sys, {mod}; assert 'teamwork.engine' not in sys.modules, list(sys.modules)",
            ],
            env=env,
            capture_output=True,
            text=True,
        )
        assert proc.returncode == 0, f"{mod}: {proc.stderr}"


def test_engine_reexports_all_extracted_symbols() -> None:
    """Every extracted public and underscore helper remains accessible on teamwork.engine."""
    for mod in (contexttree, features, analytics, audit_checks):
        for symbol in mod.__all__:
            assert hasattr(engine, symbol), f"engine missing re-export {symbol} from {mod.__name__}"
            if symbol in ("_feature_add", "_feature_set"):
                assert callable(getattr(engine, symbol))
            elif symbol.startswith("CONTEXT_"):
                assert getattr(engine, symbol) == getattr(mod, symbol)
            else:
                assert getattr(engine, symbol) is getattr(mod, symbol)
    assert engine.reporting_children("ceo") == features.reporting_children("ceo")


def test_audit_git_archival_lfs_large_files_installed_missing_rules(
    tmp_path: Path, monkeypatch, capsys
) -> None:
    """When git-lfs is installed and .gitattributes lacks LFS rules, the check still fails."""
    project = tmp_path / "proj"
    team_root = _init_git_repo(project)
    real_run = subprocess.run

    def fake_run(cmd, *args, **kwargs):
        if list(cmd[:3]) == ["git", "lfs", "version"]:
            return subprocess.CompletedProcess(cmd, 0, "git-lfs/3.5.1\n", "")
        return real_run(cmd, *args, **kwargs)

    monkeypatch.setattr(subprocess, "run", fake_run)
    hits = audit_checks._audit_git_archival_lfs_large_files(team_root, ["architect"], None)
    out = capsys.readouterr().out
    assert hits == 1
    assert "- .gitattributes has no Git LFS rules: run `teamwork.py repo`" in out


def test_audit_git_archival_lfs_large_files_absent_with_large_binary(
    tmp_path: Path, monkeypatch, capsys
) -> None:
    """When git-lfs is absent and a large non-ignored binary exists, the check fails."""
    project = tmp_path / "proj"
    team_root = _init_git_repo(project)
    assets = project / "assets"
    assets.mkdir(parents=True, exist_ok=True)
    payload = b"\x89PNG\r\n\x1a\n" + b"\x00\xff\xfe\xfd" * ((LFS_MAX_BYTES // 4) + 64)
    (assets / "blob.bin").write_bytes(payload)
    real_run = subprocess.run

    def fake_run(cmd, *args, **kwargs):
        if list(cmd[:3]) == ["git", "lfs", "version"]:
            return subprocess.CompletedProcess(cmd, 1, "", "git: 'lfs' is not a git command")
        return real_run(cmd, *args, **kwargs)

    monkeypatch.setattr(subprocess, "run", fake_run)
    hits = audit_checks._audit_git_archival_lfs_large_files(team_root, ["architect"], None)
    out = capsys.readouterr().out
    assert hits == 1
    assert (
        "- .gitattributes has no Git LFS rules and git-lfs is not installed: "
        "1 large binary file(s) present"
    ) in out


def test_audit_git_archival_lfs_large_files_absent_no_large_binaries(
    tmp_path: Path, monkeypatch, capsys
) -> None:
    """When git-lfs is absent and zero large binaries exist, report informational and pass."""
    project = tmp_path / "proj"
    team_root = _init_git_repo(project)
    (project / "README.md").write_text("# Sample\n", encoding="utf-8")
    real_run = subprocess.run

    def fake_run(cmd, *args, **kwargs):
        if list(cmd[:3]) == ["git", "lfs", "version"]:
            return subprocess.CompletedProcess(cmd, 1, "", "git: 'lfs' is not a git command")
        return real_run(cmd, *args, **kwargs)

    monkeypatch.setattr(subprocess, "run", fake_run)
    hits = engine._audit_git_archival_lfs_large_files(team_root, ["architect"], None)
    out = capsys.readouterr().out
    assert hits == 0
    assert "- informational: git-lfs is not installed; 0 large binary file(s) present" in out
    assert "- ok" in out


def test_contexttree_domain_helpers(tmp_path: Path) -> None:
    """Verify ctx:// tree construction, fence stripping, heading extraction, and scope guards."""
    project = tmp_path / "proj"
    team_root = project / ".pi" / "Teamwork" / "Teams" / "Default"
    (team_root / DIR_ROLES / "Developer").mkdir(parents=True, exist_ok=True)
    (team_root / DIR_GLOBAL).mkdir(parents=True, exist_ok=True)
    (team_root / DIR_GLOBAL / F_GLOBAL).write_text("# Global\n", encoding="utf-8")
    (team_root / DIR_ROLES / "Developer" / F_TASKS).write_text(
        "# Tasks - Developer\n\n## T-0001 - Modularize\n- status: todo\n- tags: arch\n",
        encoding="utf-8",
    )
    docs_dir = project / Path(*DIR_DOCS)
    docs_dir.mkdir(parents=True, exist_ok=True)
    (docs_dir / "Architecture.md").write_text("# Arch\n\n## 2. Layout\n\nText\n", encoding="utf-8")

    sample = "# Real Title\n```md\n# Fake Heading\n```\n## Sub\n"
    assert contexttree._context_headings(sample) == [(1, "Real Title"), (2, "Sub")]
    assert not contexttree._context_unsafe("ctx://project/docs")
    assert contexttree._context_unsafe("ctx://project/../secret")
    assert contexttree._context_in_scope("ctx://role/developer/tasks", "ctx://role/developer")

    root_node, nodes = contexttree.context_tree(team_root)
    assert root_node.uri == "ctx://"
    assert "ctx://project/docs/Team/Architecture.md" in nodes
    assert "ctx://role/developer/tasks/T-0001" in nodes


def test_features_domain_helpers(tmp_path: Path) -> None:
    """Verify feature attachment, execution rules, interface lookup, and reporting tree."""
    project = tmp_path / "proj"
    team_root = project / ".pi" / "Teamwork" / "Teams" / "Default"
    team_root.mkdir(parents=True, exist_ok=True)
    docs_dir = project / Path(*DIR_DOCS)
    docs_dir.mkdir(parents=True, exist_ok=True)
    (docs_dir / "Architecture.md").write_text(
        "# Architecture\n\n## 13. Feature teams\n", encoding="utf-8"
    )
    (docs_dir / "Decisions.md").write_text(
        "# Decisions\n\n## D-20261218-Architect-1 - Split\n", encoding="utf-8"
    )

    assert features.interface_resolves(team_root, "Architecture.md#13")
    assert features.interface_resolves(team_root, "D-20261218-Architect-1")
    assert not features.interface_resolves(team_root, "Architecture.md#999")

    features.write_instance_team(team_root, "developer-2", "team-leader-1")
    assert features.instance_under(team_root, "developer-2") == "Team-Leader-1"

    records = [{"id": "F-0001", "state": "active", "owner": "Team-Leader-1"}]
    assert features.feature_executable_by(team_root, "developer-2", {"feature": "F-0001"}, records)
    assert not features.feature_executable_by(
        team_root, "developer-3", {"feature": "F-0001"}, records
    )
    assert "cto" in features.reporting_children("ceo")
    tree = features.reporting_tree_lines(team_root)
    assert any("Reviewer" in line or "Independent" in line or "note:" in line for line in tree)


def test_analytics_domain_helpers(tmp_path: Path) -> None:
    """Verify analytics status clock, PR/task predicates, latency, and merge health via DI."""
    assert analytics._status_clock(42) == "42s"
    assert analytics._status_clock(181) == "3m01s"
    assert analytics._status_clock(900) == "15m"
    assert analytics._status_clock(3900) == "1h05m"

    assert not analytics.pr_owes_action({"status": "merged"})
    assert analytics.pr_owes_action({"status": "approved", "merge_commit": ""})
    assert not analytics.pr_owes_action({"status": "approved", "merge_commit": "abc1234"})
    assert analytics.pr_is_abandoned({"status": "open"}, {"status": "doing"}, True)
    assert not analytics.pr_is_abandoned({"status": "open"}, {"status": "done"}, True)

    t0 = datetime.datetime(2026, 12, 18, 10, 0, 0)
    t1 = t0 + datetime.timedelta(minutes=12)
    records = [
        {"action": "review.claim", "role": "developer", "target": "T-0001", "ts": t0.isoformat()},
        {"action": "review.pass", "role": "developer", "target": "T-0001", "ts": t1.isoformat()},
        {
            "action": "pr.merge",
            "role": "reviewer",
            "target": "PR-1",
            "ts": datetime.datetime.now().isoformat(),
        },
    ]
    latency = analytics.review_latency(tmp_path, ledger_read_fn=lambda _root: records)
    assert latency == {"count": 1, "p50": 12.0, "p90": 12.0, "max": 12.0}
    health = analytics.merge_health(tmp_path, ledger_read_fn=lambda _root: records)
    assert health["merges_24h"] == 1
    assert health["hours_since_last_merge"] is not None


def test_audit_checks_domain_helpers(tmp_path: Path, capsys) -> None:
    """Verify audit section header, evidence predicate, redlines path, and checkout checks."""
    project = tmp_path / "proj"
    team_root = _init_git_repo(project)
    (team_root / DIR_ROLES / "Developer").mkdir(parents=True, exist_ok=True)
    (team_root / DIR_ROLES / "Developer" / F_TASKS).write_text(
        "# Tasks - Developer\n\n## T-0001 - Open task\n- status: doing\n",
        encoding="utf-8",
    )

    assert audit_checks._audit_section(team_root, ["developer"], SimpleNamespace(stale_days=7)) == 0
    assert "Teamwork audit" in capsys.readouterr().out
    assert audit_checks._role_has_open_work(team_root, "developer")
    assert audit_checks._task_has_execution_evidence({"self_note": "pytest passed"})
    assert not audit_checks._task_has_execution_evidence({})
    assert audit_checks.redlines_path(team_root) == team_root / DIR_GLOBAL / "RedLines.md"
    assert isinstance(audit_checks._is_base_checkout(project), bool)
