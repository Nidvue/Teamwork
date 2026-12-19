import base64
import importlib.util
import json
import socket
import subprocess
import sys
import threading
import time
import urllib.parse
from pathlib import Path

import pytest

_SLEEP = time.sleep

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "scripts" / "ci_history.py"
FIXTURE = ROOT / "tests" / "fixtures" / "ci_history"

SPEC = importlib.util.spec_from_file_location("ci_history", SCRIPT)
ci = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(ci)

EXPECTED_CLASSES = {
    1001: "identity-bot",
    1002: "identity-committer",
    1003: "config",
    1004: "platform",
    1005: "dependency-cve",
    1006: "docs-contract",
    1007: "privacy",
    1008: "infra-runner",
    1009: "config",
    1010: "flaky-test",
    1011: None,
    1012: "code-defect",
    1013: "code-defect",
    1014: "unknown",
    1015: "unknown",
    1016: "flaky-test",
}


def run_tool(*extra):
    command = [
        sys.executable,
        str(SCRIPT),
        "--input",
        "dir",
        "--dir",
        str(FIXTURE),
        *extra,
    ]
    return subprocess.run(command, capture_output=True, text=True, check=False)


def document(*extra):
    result = run_tool(*extra)
    assert result.returncode == 0, result.stderr
    return json.loads(result.stdout)


def failures_by_run(doc):
    return {failure["run_id"]: failure for failure in doc["failures"]}


def test_taxonomy_and_precedence_are_frozen():
    assert ci.TAXONOMY == (
        "infra-runner",
        "config",
        "dependency-cve",
        "release-drift",
        "identity-bot",
        "identity-committer",
        "privacy",
        "docs-contract",
        "platform",
        "flaky-test",
        "code-defect",
        "unknown",
    )
    assert ci.PRECEDENCE == ci.TAXONOMY[:-1]
    assert ci.SCHEMA_VERSION == 2


def test_document_top_level_keys_match_schema():
    assert set(document()) == {
        "schema_version",
        "generated_at",
        "source",
        "window",
        "months",
        "workflows",
        "jobs",
        "classes",
        "episodes",
        "failures",
        "commits",
        "releases",
        "backlog",
    }


def test_two_runs_are_byte_identical():
    first = run_tool()
    second = run_tool()
    assert first.returncode == 0
    assert first.stdout == second.stdout


@pytest.mark.parametrize(("run_id", "expected"), sorted(EXPECTED_CLASSES.items()))
def test_each_class_is_classified(run_id, expected):
    if expected is None:
        assert run_id not in failures_by_run(document())
        return
    assert failures_by_run(document())[run_id]["class"] == expected


def test_two_rule_collision_keeps_precedence_order():
    failure = failures_by_run(document())[1002]
    assert failure["class"] == "identity-committer"
    assert failure["matched"] == ["identity-committer", "privacy"]
    assert failure["signature"] == "S-IDENTITY-COMMITTER"
    assert failure["confidence"] == "proven"


def test_unavailable_log_is_one_unknown_record():
    doc = document()
    failure = failures_by_run(doc)[1014]
    assert failure["class"] == "unknown"
    assert failure["signature"] == "S-NONE"
    assert failure["evidence"].startswith("log unavailable")
    assert doc["window"]["incomplete_jobs"] == 1


def test_unmatched_log_is_unknown_not_dropped():
    failure = failures_by_run(document())[1015]
    assert failure["class"] == "unknown"
    assert "odd" in failure["evidence"]


def test_personal_email_is_redacted_before_serialisation():
    result = run_tool()
    assert "someone@example.com" not in result.stdout
    assert "joe@example.com" not in result.stdout
    doc = json.loads(result.stdout)
    assert "<redacted-email>" in failures_by_run(doc)[1007]["evidence"]


def test_failure_rates_cover_months_and_workflows():
    doc = document()
    assert doc["window"]["runs"] == 17
    month = {item["month"]: item for item in doc["months"]}["2026-11"]
    assert month["runs"] == 10
    assert month["failed"] == 10
    assert month["failure_rate"] == 1.0
    workflow = {item["workflow"]: item for item in doc["workflows"]}["CI"]
    assert workflow["runs"] == 16
    assert workflow["failed"] == 15


def test_classes_carry_recurrence_mttr_and_backlog():
    doc = document()
    classes = {item["class"]: item for item in doc["classes"]}
    assert classes["identity-bot"]["mttr_seconds"] is not None
    assert classes["identity-bot"]["episodes"] >= 1
    assert classes["code-defect"]["episodes"] == 1
    assert classes["code-defect"]["mttr_seconds"] is None
    assert classes["identity-bot"]["recurrence_weeks"] == 1
    backlog = {item["class"]: item for item in doc["backlog"]}
    assert backlog["code-defect"]["open"] == 2
    assert backlog["code-defect"]["owner"] == "developer"


def test_commits_count_fix_kinds_and_identities():
    doc = document()["commits"]
    assert doc["total"] == 40
    assert doc["fix_commits"] > 0
    assert {item["kind"] for item in doc["by_kind"]} <= {"fix", "test", "revert"}
    domains = {item["domain"] for item in doc["identities"]}
    assert any(domain == "users.noreply.github.com" for domain in domains)


def test_release_outcomes_follow_release_state():
    releases = {item["tag"]: item for item in document()["releases"]}
    assert releases["v1.0.0"]["release_ok"] is True
    assert releases["v1.0.1"]["release_ok"] is False
    assert releases["v1.0.0"]["version"] == "1.0.0"
    assert releases["v1.0.1"]["ghcr"] is None


def test_markdown_has_all_nine_sections(tmp_path):
    output = tmp_path / "report.md"
    result = run_tool("--md", str(output))
    assert result.returncode == 0
    text = output.read_text()
    for number in range(1, 10):
        assert f"## {number}." in text
    assert "none in this window" not in text


def test_section_three_ranks_jobs_by_failures_and_appends_full_table():
    doc = document()
    doc["jobs"] = [
        {
            "workflow": "CI",
            "job": f"job-{index:02d}",
            "executions": 1,
            "failed": 0,
            "failure_rate": 0.0,
        }
        for index in range(24)
    ] + [
        {
            "workflow": "ZZ",
            "job": "zz-worst",
            "executions": 1,
            "failed": 3,
            "failure_rate": 1.0,
        }
    ]
    section = ci.render_markdown(doc).split("## 3.")[1].split("## 4.")[0]
    job_section = section.split("| workflow | job | executions | failed | failure rate |", 1)[1]
    rows = [
        line
        for line in job_section.splitlines()
        if line.startswith("| ") and not line.startswith("| workflow ")
    ]
    assert rows[0].startswith("| ZZ | zz-worst |")
    assert section.count("zz-worst") == 2


def test_section_five_renders_episode_stats_per_class(tmp_path):
    output = tmp_path / "report.md"
    result = run_tool("--now", "2026-12-10T00:00:00Z", "--md", str(output))
    assert result.returncode == 0
    text = output.read_text()
    assert "see mttr" not in text
    section = text.split("## 5.")[1].split("## 6.")[0]
    assert "| class | episodes | open / closed | median closed hours |" in section
    assert "| longest closed hours | open age hours | recurrences | failures covered |" in section
    identity_bot = [line for line in section.splitlines() if line.startswith("| identity-bot |")]
    assert identity_bot and identity_bot[0].split("|")[4].strip() != "n/a"
    code_defect = [line for line in section.splitlines() if line.startswith("| code-defect |")]
    assert code_defect and code_defect[0].split("|")[4].strip() == "n/a"
    assert code_defect[0].split("|")[3].strip().startswith("1 / ")


def test_episodes_reopen_only_after_a_same_workflow_success():
    def failure(run_id, created, workflow="CI", signature="S-X", evidence="line"):
        return {
            "run_id": run_id,
            "created_at": created,
            "workflow": workflow,
            "signature": signature,
            "evidence": evidence,
            "class": "code-defect",
        }

    def run(run_id, created, workflow="CI", conclusion="failure"):
        return {
            "run_id": run_id,
            "created_at": created,
            "workflow": workflow,
            "conclusion": conclusion,
            "sha": f"sha{run_id}",
        }

    runs = [
        run(1, "2026-01-01T00:00:00Z"),
        run(2, "2026-01-01T06:00:00Z", workflow="Docs"),
        run(3, "2026-01-02T00:00:00Z", conclusion="success"),
        run(4, "2026-01-03T00:00:00Z"),
        run(5, "2026-01-04T00:00:00Z", conclusion="success"),
    ]
    records = [failure(1, "2026-01-01T00:00:00Z"), failure(4, "2026-01-03T00:00:00Z")]
    episodes = ci._episodes_for_class("code-defect", records, runs)
    assert [item["status"] for item in episodes] == ["closed", "closed"]
    assert episodes[0]["closing_run_id"] == 3
    assert episodes[1]["episode_id"] == "code-defect#2"
    assert episodes[1]["reopened_from"] == "code-defect#1"
    assert episodes[1]["closing_run_id"] == 5
    assert episodes[1]["duration_hours"] == 24.0


def test_episodes_keep_an_open_episode_at_the_window_edge():
    records = [
        {
            "run_id": 1,
            "created_at": "2026-01-01T00:00:00Z",
            "workflow": "CI",
            "signature": "S-X",
            "evidence": "line",
            "class": "code-defect",
        }
    ]
    runs = [
        {
            "run_id": 1,
            "created_at": "2026-01-01T00:00:00Z",
            "workflow": "CI",
            "conclusion": "failure",
            "sha": "sha1",
        },
        {
            "run_id": 2,
            "created_at": "2026-01-02T00:00:00Z",
            "workflow": "CI",
            "conclusion": "cancelled",
            "sha": "sha2",
        },
    ]
    episodes = ci._episodes_for_class("code-defect", records, runs)
    assert len(episodes) == 1
    assert episodes[0]["status"] == "open"
    assert episodes[0]["closed_at"] is None
    assert episodes[0]["duration_hours"] is None


def test_episodes_carry_the_27_10_record_shape_and_order():
    doc = document("--now", "2026-12-10T00:00:00Z")
    keys = {
        "class",
        "episode_id",
        "status",
        "opened_at",
        "opening_run_id",
        "opening_sha",
        "closed_at",
        "closing_run_id",
        "closing_sha",
        "last_failure_at",
        "failure_count",
        "run_count",
        "duration_hours",
        "reopened_from",
        "signatures",
        "evidence",
    }
    episodes = doc["episodes"]
    assert episodes
    order = [(item["class"], item["opened_at"], item["opening_run_id"]) for item in episodes]
    assert order == sorted(order)
    per_class = {}
    for item in episodes:
        assert set(item) == keys
        per_class[item["class"]] = per_class.get(item["class"], 0) + 1
        assert item["episode_id"] == f"{item['class']}#{per_class[item['class']]}"
        assert item["signatures"] == sorted(set(item["signatures"]))
        assert len(item["evidence"]) <= 3
        if item["status"] == "open":
            assert item["closed_at"] is None
            assert item["closing_run_id"] is None
            assert item["duration_hours"] is None
        else:
            assert item["closed_at"] is not None
            assert isinstance(item["duration_hours"], float)


def test_fixture_carries_the_27_10_4_reopen_case():
    doc = document("--now", "2026-12-10T00:00:00Z")
    flaky = [item for item in doc["episodes"] if item["class"] == "flaky-test"]
    assert [item["episode_id"] for item in flaky] == ["flaky-test#1", "flaky-test#2"]
    assert flaky[0]["status"] == "closed"
    assert flaky[0]["closing_run_id"] == 1011
    assert flaky[1]["status"] == "open"
    assert flaky[1]["opening_run_id"] == 1016
    assert flaky[1]["reopened_from"] == "flaky-test#1"
    assert flaky[1]["closed_at"] is None


def test_fixture_lists_a_class_with_zero_episodes():
    doc = document("--now", "2026-12-10T00:00:00Z")
    classes = {item["class"]: item for item in doc["classes"]}
    assert classes["release-drift"]["failures"] == 0
    assert classes["release-drift"]["episodes"] == 0
    assert all(item["class"] != "release-drift" for item in doc["episodes"])
    failure = failures_by_run(doc)[1003]
    assert failure["class"] == "config"
    assert failure["matched"] == ["config", "release-drift"]
    section = ci.render_markdown(doc).split("## 5.")[1].split("## 6.")[0]
    assert "| release-drift |" not in section


def test_fixture_run_positive_for_two_classes_yields_one_episode_each():
    doc = document("--now", "2026-12-10T00:00:00Z")
    failures = {failure["class"] for failure in doc["failures"] if failure["run_id"] == 1017}
    assert failures == {"dependency-cve", "docs-contract"}
    opened = [item for item in doc["episodes"] if item["opening_run_id"] == 1017]
    assert sorted(item["class"] for item in opened) == ["dependency-cve", "docs-contract"]
    assert all(item["reopened_from"] for item in opened)
    assert all(item["status"] == "open" for item in opened)


def test_markdown_renders_empty_section_explicitly(tmp_path):
    output = tmp_path / "report.md"
    result = run_tool("--since", "2030-01-01", "--md", str(output))
    assert result.returncode == 0
    assert "none in this window" in output.read_text()


def test_window_filters_runs_inclusively():
    doc = document("--since", "2026-11-01", "--until", "2026-11-30")
    assert doc["window"]["since"] == "2026-11-01T00:00:00Z"
    assert doc["window"]["until"] == "2026-11-30T00:00:00Z"
    assert doc["window"]["runs"] == 10


def test_fail_on_unknown_exit_codes():
    assert run_tool("--fail-on-unknown").returncode == 1
    clean = run_tool("--fail-on-unknown", "--until", "2026-11-25")
    assert clean.returncode == 0


def test_generated_at_is_null_without_now():
    assert document()["generated_at"] is None
    assert document("--now", "2026-12-09T12:00:00Z")["generated_at"] == "2026-12-09T12:00:00Z"


def test_dir_mode_never_opens_a_socket(monkeypatch, capsys):
    def refuse(*args, **kwargs):
        raise AssertionError("socket opened")

    monkeypatch.setattr(socket, "socket", refuse)
    code = ci.main(["--input", "dir", "--dir", str(FIXTURE)])
    assert code == 0
    assert json.loads(capsys.readouterr().out)["window"]["runs"] == 17


def test_missing_fixture_is_an_ingest_error(tmp_path, capsys):
    code = ci.main(["--input", "dir", "--dir", str(tmp_path / "absent")])
    assert code == 2
    assert "ci_history:" in capsys.readouterr().err


def test_writes_json_and_markdown_files(tmp_path):
    output = tmp_path / "report.json"
    markdown = tmp_path / "report.md"
    result = run_tool("--json", str(output), "--md", str(markdown))
    assert result.returncode == 0
    assert result.stdout == ""
    assert json.loads(output.read_text())["schema_version"] == 2
    assert markdown.read_text().startswith("# CI reliability history")


FAKE_RUN = {
    "id": 2001,
    "name": "CI",
    "event": "push",
    "head_branch": "main",
    "head_sha": "a" * 40,
    "created_at": "2026-11-20T10:00:00Z",
    "conclusion": "failure",
    "run_attempt": 1,
    "actor": {"login": "developer"},
    "pull_requests": [],
}
FAKE_JOB = {
    "id": 3001,
    "name": "unit",
    "conclusion": "failure",
    "started_at": "2026-11-20T10:00:00Z",
    "completed_at": "2026-11-20T10:01:00Z",
    "runner_name": "ubuntu-latest",
    "labels": ["ubuntu-latest"],
    "steps": [{"name": "pytest", "conclusion": "failure"}],
}


class FakeGH:
    def __init__(self, jobs="ok", log="ok", runs="ok", hangs=()):
        self.jobs = jobs
        self.log = log
        self.runs = runs
        self.hangs = set(hangs)
        self.calls = {"runs": 0, "jobs": 0, "logs": 0}
        self.timeouts = []

    def _fail(self, command):
        return subprocess.CompletedProcess(command, 1, "", "gh: Server Error (HTTP 502)")

    def _hang(self, command, timeout):
        _SLEEP((timeout or 0) + 0.01)
        raise subprocess.TimeoutExpired(command, timeout)

    def _ok(self, command, payload):
        return subprocess.CompletedProcess(command, 0, json.dumps(payload), "")

    def __call__(
        self, command, capture_output=True, text=True, encoding=None, check=False, timeout=None
    ):
        self.timeouts.append(timeout)
        path = command[-1]
        if path.endswith("/logs"):
            self.calls["logs"] += 1
            if "logs" in self.hangs:
                self._hang(command, timeout)
            if self.log == "fail" or (self.log == "once" and self.calls["logs"] == 1):
                return self._fail(command)
            return subprocess.CompletedProcess(command, 0, "assert failed: boom", "")
        if "/jobs" in path:
            self.calls["jobs"] += 1
            if "jobs" in self.hangs:
                self._hang(command, timeout)
            if self.jobs == "fail" or (self.jobs == "once" and self.calls["jobs"] == 1):
                return self._fail(command)
            return self._ok(command, {"jobs": [FAKE_JOB]})
        if "/actions/runs" in path:
            self.calls["runs"] += 1
            if "runs" in self.hangs:
                self._hang(command, timeout)
            if self.runs == "fail":
                return self._fail(command)
            return self._ok(command, {"workflow_runs": [FAKE_RUN]})
        return subprocess.CompletedProcess(command, 0, "[]", "")


def install_gh(monkeypatch, fake):
    sleeps = []
    monkeypatch.setattr(ci.subprocess, "run", fake)
    monkeypatch.setattr(ci.time, "sleep", sleeps.append)
    return sleeps


def run_gh_audit(tmp_path, *extra):
    output = tmp_path / "report.json"
    code = ci.main(["--input", "gh", "--repo", "Nidvue/Teamwork", "--json", str(output), *extra])
    payload = json.loads(output.read_text()) if output.exists() else None
    return code, payload


def test_gh_502_on_jobs_retries_then_continues(tmp_path, monkeypatch):
    fake = FakeGH(jobs="once")
    sleeps = install_gh(monkeypatch, fake)
    code, doc = run_gh_audit(tmp_path)
    assert code == 0
    assert fake.calls["jobs"] == 2
    assert sleeps == [ci.RETRY_DELAYS[0]]
    assert doc["window"]["runs"] == 1
    assert doc["window"]["incomplete_jobs"] == 0
    assert len(doc["failures"]) == 1


def test_gh_log_502_degrades_to_one_incomplete_job(tmp_path, monkeypatch):
    fake = FakeGH(log="fail")
    sleeps = install_gh(monkeypatch, fake)
    code, doc = run_gh_audit(tmp_path)
    assert code == 0
    assert fake.calls["logs"] == 1 + len(ci.RETRY_DELAYS)
    assert sleeps == list(ci.RETRY_DELAYS)
    assert doc["window"]["incomplete_jobs"] == 1
    assert doc["failures"][0]["class"] == "unknown"
    assert doc["failures"][0]["evidence"].startswith("log unavailable")


def test_gh_jobs_502_keeps_the_run_as_unknown(tmp_path, monkeypatch):
    fake = FakeGH(jobs="fail")
    sleeps = install_gh(monkeypatch, fake)
    code, doc = run_gh_audit(tmp_path)
    assert code == 0
    assert fake.calls["jobs"] == 1 + len(ci.RETRY_DELAYS)
    assert sleeps == list(ci.RETRY_DELAYS)
    assert doc["window"]["runs"] == 1
    assert doc["window"]["incomplete_jobs"] == 1
    assert len(doc["failures"]) == 1
    assert doc["failures"][0]["job"] == "<jobs unavailable>"
    assert doc["failures"][0]["class"] == "unknown"


def test_gh_run_list_failure_exits_two_with_the_endpoint(tmp_path, monkeypatch, capsys):
    fake = FakeGH(runs="fail")
    sleeps = install_gh(monkeypatch, fake)
    code, doc = run_gh_audit(tmp_path)
    assert code == 2
    assert doc is None
    assert sleeps == list(ci.RETRY_DELAYS)
    assert "actions/runs" in capsys.readouterr().err


def test_every_gh_call_is_bounded_by_a_timeout(tmp_path, monkeypatch):
    fake = FakeGH()
    install_gh(monkeypatch, fake)
    code, _ = run_gh_audit(tmp_path)
    assert code == 0
    assert fake.timeouts
    assert set(fake.timeouts) == {ci.GH_TIMEOUT_SECONDS}


def test_gh_log_timeout_degrades_to_one_incomplete_job(tmp_path, monkeypatch):
    monkeypatch.setattr(ci, "GH_TIMEOUT_SECONDS", 0.01)
    fake = FakeGH(hangs={"logs"})
    sleeps = install_gh(monkeypatch, fake)
    code, doc = run_gh_audit(tmp_path)
    assert code == 0
    assert fake.calls["logs"] == 1 + len(ci.RETRY_DELAYS)
    assert sleeps == list(ci.RETRY_DELAYS)
    assert doc["window"]["incomplete_jobs"] == 1
    assert doc["failures"][0]["class"] == "unknown"
    assert doc["failures"][0]["evidence"].startswith("log unavailable")


def test_gh_run_list_timeout_exits_two_with_the_endpoint(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(ci, "GH_TIMEOUT_SECONDS", 0.01)
    fake = FakeGH(hangs={"runs"})
    sleeps = install_gh(monkeypatch, fake)
    code, doc = run_gh_audit(tmp_path)
    assert code == 2
    assert doc is None
    assert sleeps == list(ci.RETRY_DELAYS)
    assert "actions/runs" in capsys.readouterr().err


def _write_scan_fixture(base):
    (base / "jobs").mkdir(parents=True)
    (base / "logs" / "9001").mkdir(parents=True)
    runs = [
        {
            "run_id": 9001,
            "workflow": "scan",
            "event": "push",
            "branch": "main",
            "sha": "b" * 40,
            "created_at": "2026-11-21T10:00:00Z",
            "conclusion": "failure",
            "attempt": 1,
            "actor": "developer",
            "pr_number": None,
        }
    ]
    jobs = [
        {
            "run_id": 9001,
            "job_id": 9101,
            "name": "scan",
            "conclusion": "failure",
            "started_at": "2026-11-21T10:00:00Z",
            "completed_at": "2026-11-21T10:01:00Z",
            "runner": "ubuntu-latest",
            "labels": ["ubuntu-latest"],
            "steps": [{"name": "scan", "conclusion": "failure"}],
        }
    ]
    (base / "runs.json").write_text(json.dumps(runs), encoding="utf-8")
    (base / "jobs" / "9001.json").write_text(json.dumps(jobs), encoding="utf-8")
    (base / "logs" / "9001" / "9101.txt").write_text(
        "scan output\nCVE-2024-1234 found\nTotal: 2 (HIGH: 1, LOW: 1)\n", encoding="utf-8"
    )


def test_no_logs_classifies_a_fixture_from_metadata_not_the_log(tmp_path, capsys):
    base = tmp_path / "fixture"
    _write_scan_fixture(base)
    assert ci.main(["--input", "dir", "--dir", str(base)]) == 0
    full = json.loads(capsys.readouterr().out)
    assert full["failures"][0]["class"] == "dependency-cve"
    assert full["window"]["incomplete_jobs"] == 0
    assert ci.main(["--input", "dir", "--dir", str(base), "--no-logs"]) == 0
    blind = json.loads(capsys.readouterr().out)
    assert blind["failures"][0]["class"] == "unknown"
    assert blind["failures"][0]["signature"] == "S-NONE"
    assert blind["failures"][0]["evidence"].startswith("log unavailable")
    assert blind["window"]["incomplete_jobs"] == 1
    assert blind["window"]["failed_jobs"] == full["window"]["failed_jobs"]


def test_gh_no_logs_skips_every_log_fetch_and_records_incomplete(tmp_path, monkeypatch):
    fake = FakeGH()
    install_gh(monkeypatch, fake)
    code, doc = run_gh_audit(tmp_path, "--no-logs")
    assert code == 0
    assert fake.calls == {"runs": 1, "jobs": 1, "logs": 0}
    assert doc["window"]["incomplete_jobs"] == 1
    assert doc["failures"][0]["class"] == "unknown"
    assert doc["failures"][0]["signature"] == "S-NONE"
    assert doc["failures"][0]["evidence"].startswith("log unavailable")


def test_no_logs_changes_only_the_log_fetching(tmp_path, monkeypatch):
    with_logs = FakeGH()
    install_gh(monkeypatch, with_logs)
    _, full = run_gh_audit(tmp_path)
    without_logs = FakeGH()
    install_gh(monkeypatch, without_logs)
    code, blind = run_gh_audit(tmp_path, "--no-logs")
    assert code == 0
    assert with_logs.calls["logs"] == 1
    assert without_logs.calls["logs"] == 0
    assert with_logs.calls["runs"] == without_logs.calls["runs"]
    assert with_logs.calls["jobs"] == without_logs.calls["jobs"]
    assert [(f["run_id"], f["job_id"]) for f in full["failures"]] == [
        (f["run_id"], f["job_id"]) for f in blind["failures"]
    ]
    assert full["window"]["failed_jobs"] == blind["window"]["failed_jobs"]


def _make_run(run_id, created_at, *, workflow="CI", sha=None, conclusion="failure"):
    return {
        "id": run_id,
        "name": workflow,
        "event": "push",
        "head_branch": "main",
        "head_sha": sha or f"{run_id:040x}",
        "created_at": created_at,
        "conclusion": conclusion,
        "run_attempt": 1,
        "actor": {"login": "developer"},
        "pull_requests": [],
    }


def _make_job(job_id, name="unit", conclusion="failure"):
    return {
        "id": job_id,
        "name": name,
        "conclusion": conclusion,
        "started_at": "2026-11-20T10:00:00Z",
        "completed_at": "2026-11-20T10:01:00Z",
        "runner_name": "ubuntu-latest",
        "labels": ["ubuntu-latest"],
        "steps": [{"name": name, "conclusion": conclusion}],
    }


def _version_payload(version):
    encoded = base64.b64encode(f'__version__ = "{version}"\n'.encode()).decode("ascii")
    return {"content": encoded}


@pytest.mark.parametrize(
    ("since", "until", "expected_created", "expected_commits"),
    [
        (
            "2026-11-01",
            None,
            urllib.parse.quote(">=2026-11-01T00:00:00Z", safe=""),
            "per_page=100&since=2026-11-01T00:00:00Z",
        ),
        (
            None,
            "2026-11-30",
            urllib.parse.quote("<=2026-11-30T00:00:00Z", safe=""),
            "per_page=100&until=2026-11-30T00:00:00Z",
        ),
        (
            "2026-11-01",
            "2026-11-30",
            urllib.parse.quote("2026-11-01T00:00:00Z..2026-11-30T00:00:00Z", safe=""),
            "per_page=100&since=2026-11-01T00:00:00Z&until=2026-11-30T00:00:00Z",
        ),
    ],
)
def test_gh_runs_query_uses_created_while_commits_uses_since_until(
    monkeypatch, since, until, expected_created, expected_commits
):
    paths = []

    def fake_run(command, **_kwargs):
        path = command[-1]
        paths.append(path)
        if "/actions/runs?" in path:
            return subprocess.CompletedProcess(command, 0, json.dumps({"workflow_runs": []}), "")
        return subprocess.CompletedProcess(command, 0, "[]", "")

    install_gh(monkeypatch, fake_run)
    ci._load_gh("Nidvue/Teamwork", since, until, fetch_logs=True)
    run_paths = [p for p in paths if "/actions/runs?" in p]
    commit_paths = [p for p in paths if "/commits?" in p]
    assert run_paths == [
        f"repos/Nidvue/Teamwork/actions/runs?per_page=100&created={expected_created}"
    ]
    assert "since=" not in run_paths[0]
    assert "until=" not in run_paths[0]
    assert commit_paths == [f"repos/Nidvue/Teamwork/commits?{expected_commits}"]
    assert "created=" not in commit_paths[0]


def test_gh_filters_out_of_window_runs_before_fetching_jobs_or_logs(monkeypatch):
    raw_runs = [
        _make_run(101, "2026-10-31T23:59:59Z"),
        _make_run(102, "2026-11-01T00:00:00Z"),
        _make_run(103, "2026-11-30T00:00:00Z"),
        _make_run(104, "2026-11-30T00:00:01Z"),
    ]
    requested_jobs = []
    requested_logs = []
    lock = threading.Lock()

    def fake_run(command, **_kwargs):
        path = command[-1]
        if "/actions/runs?" in path:
            return subprocess.CompletedProcess(
                command, 0, json.dumps({"workflow_runs": raw_runs}), ""
            )
        if "/jobs?per_page=100" in path:
            run_id = int(path.split("/actions/runs/")[1].split("/jobs")[0])
            with lock:
                requested_jobs.append(run_id)
            return subprocess.CompletedProcess(
                command, 0, json.dumps({"jobs": [_make_job(run_id * 10)]}), ""
            )
        if path.endswith("/logs"):
            job_id = int(path.split("/actions/jobs/")[1].split("/logs")[0])
            with lock:
                requested_logs.append(job_id)
            return subprocess.CompletedProcess(command, 0, f"log {job_id}", "")
        return subprocess.CompletedProcess(command, 0, "[]", "")

    install_gh(monkeypatch, fake_run)
    runs, jobs_by_run, logs, _, _, _ = ci._load_gh(
        "Nidvue/Teamwork", "2026-11-01", "2026-11-30", fetch_logs=True
    )
    assert [run["run_id"] for run in runs] == [102, 103]
    assert sorted(requested_jobs) == [102, 103]
    assert sorted(requested_logs) == [1020, 1030]
    assert list(jobs_by_run) == [102, 103]
    assert list(logs) == [(102, 1020), (103, 1030)]


def test_gh_multi_run_fetches_jobs_logs_and_releases_in_deterministic_order(monkeypatch):
    sha_v1 = "1" * 40
    sha_v2 = "2" * 40
    raw_runs = [
        _make_run(4001, "2026-11-10T10:00:00Z"),
        _make_run(4002, "2026-11-11T10:00:00Z"),
        _make_run(4003, "2026-11-12T10:00:00Z", workflow="Publish GHCR", sha=sha_v2),
    ]
    jobs_barrier = threading.Barrier(3, timeout=5)
    logs_barrier = threading.Barrier(2, timeout=5)
    tags_barrier = threading.Barrier(2, timeout=5)
    lock = threading.Lock()
    paths = []

    def fake_run(command, **_kwargs):
        path = command[-1]
        with lock:
            paths.append(path)
        if "/actions/runs?" in path:
            return subprocess.CompletedProcess(
                command, 0, json.dumps({"workflow_runs": raw_runs}), ""
            )
        if "/jobs?per_page=100" in path:
            jobs_barrier.wait()
            run_id = int(path.split("/actions/runs/")[1].split("/jobs")[0])
            if run_id == 4001:
                jobs = [_make_job(5001), _make_job(5002)]
            elif run_id == 4002:
                return subprocess.CompletedProcess(command, 1, "", "gh: Not Found (HTTP 404)")
            else:
                jobs = [_make_job(5001), _make_job(5003, conclusion="success")]
            return subprocess.CompletedProcess(command, 0, json.dumps({"jobs": jobs}), "")
        if path.endswith("/logs"):
            logs_barrier.wait()
            job_id = int(path.split("/actions/jobs/")[1].split("/logs")[0])
            if job_id == 5002:
                return subprocess.CompletedProcess(command, 1, "", "gh: Not Found (HTTP 404)")
            return subprocess.CompletedProcess(command, 0, f"output for {job_id}", "")
        if "/commits?" in path:
            return subprocess.CompletedProcess(command, 0, "[[]]", "")
        if path.endswith("/tags?per_page=100"):
            tags = [
                {"name": "v1.0.0", "commit": {"sha": sha_v1}},
                {"name": "not-a-release", "commit": {"sha": "3" * 40}},
                {"name": "v2.0.0", "commit": {"sha": sha_v2}},
            ]
            return subprocess.CompletedProcess(command, 0, json.dumps([tags]), "")
        if path.endswith("/releases?per_page=100"):
            releases = [
                {
                    "tag_name": "v1.0.0",
                    "published_at": "2026-11-10T12:00:00Z",
                    "draft": False,
                    "prerelease": False,
                },
                {
                    "tag_name": "v2.0.0",
                    "published_at": "2026-11-12T12:00:00Z",
                    "draft": True,
                    "prerelease": True,
                },
            ]
            return subprocess.CompletedProcess(command, 0, json.dumps([releases]), "")
        if path.endswith(f"/commits/{sha_v1}"):
            tags_barrier.wait()
            return subprocess.CompletedProcess(
                command,
                0,
                json.dumps({"commit": {"committer": {"date": "2026-11-10T11:00:00Z"}}}),
                "",
            )
        if path.endswith(f"/commits/{sha_v2}"):
            tags_barrier.wait()
            return subprocess.CompletedProcess(
                command,
                0,
                json.dumps({"commit": {"committer": {"date": "2026-11-12T11:00:00Z"}}}),
                "",
            )
        if "version.py?ref=v1.0.0" in path:
            return subprocess.CompletedProcess(
                command, 0, json.dumps(_version_payload("1.0.0")), ""
            )
        if "version.py?ref=v2.0.0" in path:
            return subprocess.CompletedProcess(
                command, 0, json.dumps(_version_payload("2.0.0")), ""
            )
        raise AssertionError(f"unexpected gh path: {path}")

    repo = "Nidvue/Teamwork"
    install_gh(monkeypatch, fake_run)
    runs, jobs_by_run, logs, log_errors, _, refs_raw = ci._load_gh(
        repo, None, None, fetch_logs=True
    )
    assert [run["run_id"] for run in runs] == [4001, 4002, 4003]
    assert list(jobs_by_run) == [4001, 4002, 4003]
    assert jobs_by_run[4002][0]["job_id"] == 0
    assert jobs_by_run[4002][0]["name"] == "<jobs unavailable>"
    assert jobs_by_run[4002][0]["conclusion"] == "failure"
    assert list(logs) == [(4001, 5001), (4001, 5002), (4002, 0), (4003, 5001)]
    assert logs[(4001, 5001)] == "output for 5001"
    assert logs[(4003, 5001)] == "output for 5001"
    assert logs[(4001, 5002)] is None
    assert log_errors[(4001, 5002)].startswith("log unavailable:")
    assert logs[(4002, 0)] is None
    assert log_errors[(4002, 0)].startswith("log unavailable: jobs unavailable:")
    assert paths.count(f"repos/{repo}/actions/jobs/5001/logs") == 1
    assert paths.count(f"repos/{repo}/actions/jobs/5002/logs") == 1
    assert paths.count(f"repos/{repo}/releases?per_page=100") == 1
    assert not any("/releases/tags/" in p for p in paths)
    assert refs_raw == [
        {
            "tag": "v1.0.0",
            "tag_sha": sha_v1,
            "tag_date": "2026-11-10T11:00:00Z",
            "version": "1.0.0",
            "release": {
                "published_at": "2026-11-10T12:00:00Z",
                "draft": False,
                "prerelease": False,
                "target_sha": sha_v1,
            },
            "ghcr": None,
        },
        {
            "tag": "v2.0.0",
            "tag_sha": sha_v2,
            "tag_date": "2026-11-12T11:00:00Z",
            "version": "2.0.0",
            "release": {
                "published_at": "2026-11-12T12:00:00Z",
                "draft": True,
                "prerelease": True,
                "target_sha": sha_v2,
            },
            "ghcr": {
                "run_id": 4003,
                "conclusion": "failure",
                "image_names": [],
                "image_digest": None,
            },
        },
    ]


@pytest.mark.parametrize(
    ("returncode", "stdout", "stderr"),
    [
        (1, "", "gh: Not Found (HTTP 404)"),
        (0, "{not valid json", ""),
    ],
)
def test_gh_releases_failure_degrades_gracefully(monkeypatch, returncode, stdout, stderr):
    sha_v1 = "4" * 40
    sha_v2 = "5" * 40
    release_calls = []

    def fake_run(command, **_kwargs):
        path = command[-1]
        if "/actions/runs?" in path:
            return subprocess.CompletedProcess(command, 0, json.dumps({"workflow_runs": []}), "")
        if "/commits?" in path:
            return subprocess.CompletedProcess(command, 0, "[[]]", "")
        if path.endswith("/tags?per_page=100"):
            tags = [
                {"name": "v1.0.0", "commit": {"sha": sha_v1}},
                {"name": "v1.1.0", "commit": {"sha": sha_v2}},
            ]
            return subprocess.CompletedProcess(command, 0, json.dumps([tags]), "")
        if path.endswith("/releases?per_page=100"):
            release_calls.append(path)
            return subprocess.CompletedProcess(command, returncode, stdout, stderr)
        if f"/commits/{sha_v1}" in path:
            return subprocess.CompletedProcess(
                command,
                0,
                json.dumps({"commit": {"committer": {"date": "2026-11-01T00:00:00Z"}}}),
                "",
            )
        if f"/commits/{sha_v2}" in path:
            return subprocess.CompletedProcess(
                command,
                0,
                json.dumps({"commit": {"committer": {"date": "2026-11-02T00:00:00Z"}}}),
                "",
            )
        if "version.py?ref=v1.0.0" in path:
            return subprocess.CompletedProcess(
                command, 0, json.dumps(_version_payload("1.0.0")), ""
            )
        if "version.py?ref=v1.1.0" in path:
            return subprocess.CompletedProcess(
                command, 0, json.dumps(_version_payload("1.1.0")), ""
            )
        raise AssertionError(f"unexpected gh path: {path}")

    install_gh(monkeypatch, fake_run)
    _, _, _, _, _, refs_raw = ci._load_gh("Nidvue/Teamwork", None, None, fetch_logs=True)
    assert len(release_calls) == 1
    assert [ref["tag"] for ref in refs_raw] == ["v1.0.0", "v1.1.0"]
    assert [ref["release"] for ref in refs_raw] == [None, None]
    assert [ref["version"] for ref in refs_raw] == ["1.0.0", "1.1.0"]
