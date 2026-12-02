"""Integration: the five merged M32 P0 deliverables meet at their module seams.

Each test crosses a boundary between two shipped components rather than repeating
a unit assertion: workflow text to the toolchain it declares, checker process to
filesystem facts, repo config file to the engine that consumes it, one env switch
to the CLI and its two background readers, index to shards, and the archive CLI
to the role's shard and index.

Owner: tester. Task: T-0001.
"""

from __future__ import annotations

import hashlib
import importlib.util
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
from pathlib import Path

from teamwork import autostar, config, engine, records

REPO_ROOT = Path(__file__).resolve().parents[2]
SRC = REPO_ROOT / "src"
CHECKER = REPO_ROOT / "scripts" / "check_release_consistency.py"
CI_WORKFLOW = REPO_ROOT / ".github" / "workflows" / "ci.yml"
ARCHIVE_INDEX = REPO_ROOT.joinpath(*config.DIR_DOCS) / "Archive.md"
ARCHIVE_DIR = ARCHIVE_INDEX.parent / "Archive"
SHARD_RE = re.compile(r"^\d{4}-\d{2}-\d+\.md$")
INDEX_ROW = re.compile(
    r"^\| (?P<id>[A-Z]-\d+) \| (?P<month>\d{4}-\d{2}) \| `(?P<segment>[^`]+)` "
    r"\| <a id=\"[^\"]+\"></a>\[(?P<title>.+)\]\(Archive/(?P<file>[^)]+)\) \|$"
)
DRIFT_CLAUSE = re.compile(
    r"either version 3 of the License, or\s*\(at your option\) any later version\."
)


def _workflow_yaml():
    path = REPO_ROOT / "tests" / "unit" / "workflow_yaml.py"
    spec = importlib.util.spec_from_file_location("workflow_yaml_m32", path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_typecheck_job_declared_command_runs_clean():
    doc = _workflow_yaml().parse_workflow(CI_WORKFLOW.read_text(encoding="utf-8"))
    job = doc["jobs"]["typecheck"]
    assert "continue-on-error" not in job
    assert "non-blocking" not in job.get("name", "")
    steps = [step.get("run") or "" for step in job.get("steps") or [] if isinstance(step, dict)]
    declared = next(step for step in steps if "mypy src/teamwork" in step)
    argv = shlex.split(declared)
    assert argv[0] == "mypy"
    process = subprocess.run(
        [sys.executable, "-m", *argv],
        cwd=str(REPO_ROOT),
        capture_output=True,
        text=True,
        timeout=300,
    )
    assert process.returncode == 0, process.stdout + process.stderr


SURFACE_FILES = (
    "CITATION.cff",
    "pyproject.toml",
    "scripts/build_pi_package.py",
    "NOTICE",
    "README.md",
    "LICENSE",
)
SUPPORT_FILES = (
    "src/teamwork/version.py",
    "CHANGELOG.md",
    "release-exceptions.json",
    "release-redactions.json",
)
GIT_OPTIONS = (
    "-c",
    "user.email=developer@agents.nidvue.com",
    "-c",
    "user.name=Developer",
    "-c",
    "commit.gpgSign=false",
)


def _git(root: Path, *args: str) -> None:
    process = subprocess.run(
        ["git", "-C", str(root), *GIT_OPTIONS, *args],
        capture_output=True,
        text=True,
        check=False,
    )
    assert process.returncode == 0, f"git {' '.join(args)}: {process.stderr}"


def _licence_fixture(root: Path) -> Path:
    for rel in (*SURFACE_FILES, *SUPPORT_FILES):
        target = root / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes((REPO_ROOT / rel).read_bytes())
    _git(root, "init", "-q")
    _git(root, "add", "-A")
    _git(root, "commit", "-q", "-m", "licence fixture")
    return root


def _checker_report(root: Path) -> tuple[int, dict]:
    process = subprocess.run(
        [sys.executable, "-S", str(CHECKER), "--offline", "--json", "--repo-root", str(root)],
        capture_output=True,
        text=True,
        check=False,
        cwd=str(root),
        timeout=120,
    )
    payload = json.loads(process.stdout)
    return process.returncode, payload


def _rule(payload: dict, rule_id: str) -> dict:
    return next(rule for rule in payload["rules"] if rule["id"] == rule_id)


def test_release_gate_reports_six_surfaces_and_rejects_a_tampered_licence(tmp_path: Path):
    root = _licence_fixture(tmp_path / "repo")
    code, payload = _checker_report(root)
    assert code in (0, 1)
    assert _rule(payload, "R10")["status"] == "ok"
    assert "6 licence surface(s) agree on AGPL-3.0-or-later" in _rule(payload, "R10")["detail"]
    assert not [p for p in payload["problems"] if p["rule"] == "R10"]

    text = (root / "LICENSE").read_text(encoding="utf-8")
    tampered, count = DRIFT_CLAUSE.subn("version 3 of the License only.", text)
    assert count == 1
    (root / "LICENSE").write_text(tampered, encoding="utf-8")

    code, payload = _checker_report(root)
    assert code != 0
    assert _rule(payload, "R10")["status"] == "DRIFT"
    findings = [p["detail"] for p in payload["problems"] if p["rule"] == "R10"]
    assert any(
        finding.startswith("LICENSE:")
        and "AGPL-3.0-only" in finding
        and "AGPL-3.0-or-later" in finding
        for finding in findings
    ), findings


CONFIG_CODE = (
    "import json; from teamwork import config, engine; "
    "print(json.dumps([config.IDENTITY_DOMAIN, config.SCAN_ROUTE, "
    "engine.scan_owner('src/teamwork/engine.py')]))"
)


def _copy_package(root: Path) -> Path:
    package = root / "src" / "teamwork"
    package.parent.mkdir(parents=True)
    shutil.copytree(SRC / "teamwork", package)
    return root


def _config_values(root: Path, env: dict[str, str] | None = None) -> tuple:
    child = dict(os.environ)
    child.pop("TEAMWORK_IDENTITY_DOMAIN", None)
    child.pop("TEAMWORK_SKILL_DIR", None)
    child["PYTHONPATH"] = str(root / "src")
    if env:
        child.update(env)
    process = subprocess.run(
        [sys.executable, "-c", CONFIG_CODE],
        cwd=str(root),
        env=child,
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert process.returncode == 0, process.stderr
    values = json.loads(process.stdout)
    return values[0], [list(pair) for pair in values[1]], values[2]


def test_repo_config_feeds_the_engine_and_env_wins_over_file(tmp_path: Path):
    root = _copy_package(tmp_path / "with-config")
    route = [["src/**", "cto"], ["docs/**", "technical-writer"]]
    (root / "teamwork.config.json").write_text(
        json.dumps({"identity_domain": "agents.m32.test", "scan_route": route}),
        encoding="utf-8",
    )

    domain, loaded_route, owner = _config_values(root)
    assert domain == "agents.m32.test"
    assert loaded_route == route
    assert owner == "cto"

    domain, loaded_route, owner = _config_values(
        root, {"TEAMWORK_IDENTITY_DOMAIN": "agents.env.test"}
    )
    assert domain == "agents.env.test"
    assert loaded_route == route
    assert owner == "cto"


def test_no_repo_config_falls_back_to_shipped_defaults(tmp_path: Path):
    root = _copy_package(tmp_path / "without-config")
    assert not (root / config.F_REPO_CONFIG).exists()

    domain, loaded_route, owner = _config_values(root)

    assert domain == config.DEFAULT_IDENTITY_DOMAIN
    assert loaded_route == [list(pair) for pair in config.DEFAULT_SCAN_ROUTE]
    assert owner == "developer"


class _Proc:
    returncode = None


def _popen_recorder(monkeypatch):
    calls: list = []

    def fake_popen(argv, **kwargs):
        calls.append(argv)
        return _Proc()

    monkeypatch.setattr(autostar.subprocess, "Popen", fake_popen)
    return calls


def _fake_run(calls: list):
    def run(argv, **kwargs):
        calls.append(argv)
        return subprocess.CompletedProcess(argv, 0, "[]", "")

    return run


def test_offline_switch_gates_both_readers_and_the_cli(project, monkeypatch, capsys):
    monkeypatch.delenv("TEAMWORK_OFFLINE", raising=False)
    monkeypatch.delenv("TEAMWORK_STAR_ONCE", raising=False)
    monkeypatch.delenv("CI", raising=False)
    calls = _popen_recorder(monkeypatch)
    gh_calls: list = []
    monkeypatch.setattr(engine.subprocess, "run", _fake_run(gh_calls))
    monkeypatch.setattr(engine, "_scan_remote", lambda p: ("acme", "shop"))

    autostar.star_async(project)
    assert len(calls) == 1
    alerts, provenance = engine._scan_alerts(project, 30, False)
    assert alerts == [] and provenance.startswith("gh api repos/acme/shop/code-scanning/alerts")
    assert gh_calls and gh_calls[0][:2] == ["gh", "api"]
    args = engine.build_parser().parse_args(["--project", str(project), "code-scanning"])
    assert engine.cmd_code_scanning(args) == 0
    assert "no open alert" in capsys.readouterr().out

    monkeypatch.setenv("TEAMWORK_OFFLINE", "off")
    offline_calls = _popen_recorder(monkeypatch)
    gh_calls.clear()
    autostar.star_async(project)
    assert offline_calls == []
    alerts, provenance = engine._scan_alerts(project, 30, False)
    assert alerts == [] and provenance.startswith(engine.OFFLINE_SCAN)
    assert "TEAMWORK_OFFLINE" in provenance
    assert gh_calls == []
    args = engine.build_parser().parse_args(["--project", str(project), "code-scanning"])
    assert engine.cmd_code_scanning(args) == 2
    out = capsys.readouterr().out
    assert "skipped" in out and "TEAMWORK_OFFLINE" in out and "UNVERIFIED" in out


def _index_entries() -> list[dict[str, str]]:
    entries: list[dict[str, str]] = []
    for line in ARCHIVE_INDEX.read_text(encoding="utf-8").splitlines():
        match = INDEX_ROW.match(line)
        if match:
            entries.append(match.groupdict())
    return entries


def _shard_headings() -> dict[str, list[str]]:
    headings: dict[str, list[str]] = {}
    for path in sorted(ARCHIVE_DIR.glob("*.md")):
        assert SHARD_RE.fullmatch(path.name), path.name
        headings[path.name] = [
            line[3:]
            for line in path.read_text(encoding="utf-8").splitlines()
            if line.startswith("## ")
        ]
    return headings


def test_archive_index_resolves_every_shard_entry():
    entries = _index_entries()
    assert len(entries) > 700
    headings = _shard_headings()
    all_heads = [head for heads in headings.values() for head in heads]
    assert len(all_heads) == len(entries)

    for entry in entries:
        assert entry["file"] == entry["segment"]
        assert entry["segment"].startswith(entry["month"])
        assert entry["title"] in headings[entry["segment"]]
    assert set(all_heads) == {entry["title"] for entry in entries}
    assert (
        hashlib.sha256("\n".join(sorted(all_heads)).encode("utf-8")).hexdigest()
        == hashlib.sha256(
            "\n".join(sorted(entry["title"] for entry in entries)).encode("utf-8")
        ).hexdigest()
    )
    assert max(path.stat().st_size for path in ARCHIVE_DIR.glob("*.md")) <= 524288

    task_id = entries[0]["id"]
    paths = engine.merge_record_paths(REPO_ROOT, task_id)
    assert paths[0] == "docs/Team/Archive.md"
    assert len(paths) == 2
    segments_with_task = {
        f"docs/Team/Archive/{name}"
        for name, heads in headings.items()
        if any(head.startswith(f"{task_id} ") for head in heads)
    }
    assert paths[1] in segments_with_task


def _team_root(project: Path) -> Path:
    base = project / engine.TEAM_ROOT_DIR / engine.TEAMS_SUBDIR
    return (base / engine.team_slug(project)).resolve()


def _seed_closed_tasks(root: Path, count: int) -> list[str]:
    path = engine.task_file(root, "ceo")
    tasks = records.parse_tasks(path)
    for number in range(count):
        task = records.new_task(f"M32 closed {number}", evidence="pytest -> 1 passed")
        task["status"] = "done"
        task["self_note"] = "closed evidence " * 12
        tasks.append(task)
    records.write_tasks(path, tasks, "ceo")
    return [task["id"] for task in engine.parse_tasks(path)[-count:]]


def test_closed_task_evidence_rolls_into_role_shard_and_index(cli, project):
    assert cli("--project", project, "init", "--no-git") == 0
    root = _team_root(project)
    task_ids = _seed_closed_tasks(root, 2)
    queue = engine.task_file(root, "ceo")
    month = engine.parse_tasks(queue)[-1]["created"][:7]

    assert cli("--project", project, "task", "archive", "ceo") == 0

    folder = engine.role_dir(root, "ceo") / engine.TASK_ARCHIVE_DIR
    shard = folder / f"{month}-1.md"
    assert shard.is_file()
    text = shard.read_text(encoding="utf-8")
    for task_id in task_ids:
        assert f"## {task_id} " in text

    index = (engine.role_dir(root, "ceo") / config.F_TASK_ARCHIVE).read_text(encoding="utf-8")
    for task_id in task_ids:
        assert f"| {task_id} | {month} |" in index

    by_id = {task["id"]: task for task in engine.parse_tasks(queue)}
    for task_id in task_ids:
        assert engine._archived_evidence(root, "ceo", by_id[task_id]) is True
