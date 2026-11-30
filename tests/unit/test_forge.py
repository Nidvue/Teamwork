"""Unit: GitHubForgeAdapter, GitLabForgeAdapter, and detect_forge conformance."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

from teamwork import forge
from teamwork.forge import GitHubForgeAdapter, GitLabForgeAdapter, detect_forge_from_url
from teamwork.protocols import ForgeAdapter


def test_forge_adapters_satisfy_protocol_and_url_detection() -> None:
    gh = detect_forge_from_url("git@github.com:Nidvue/Teamwork.git")
    gl = detect_forge_from_url("https://gitlab.example.com/org/proj.git")
    assert isinstance(gh, GitHubForgeAdapter)
    assert isinstance(gl, GitLabForgeAdapter)
    assert isinstance(gh, ForgeAdapter)
    assert isinstance(gl, ForgeAdapter)
    assert gh.name() == "github"
    assert gl.name() == "gitlab"


def test_github_adapter_parses_checks_and_prs(tmp_path: Path, monkeypatch: object) -> None:
    def _fake_run(argv: list[str], cwd: Path) -> subprocess.CompletedProcess[str]:
        if "check-runs" in " ".join(argv):
            payload = {"check_runs": [{"name": "lint", "conclusion": "success"}]}
            return subprocess.CompletedProcess(argv, 0, json.dumps(payload), "")
        if "pr" in argv:
            payload_list = [{"number": 12, "title": "M43", "headRefName": "dev/t-1"}]
            return subprocess.CompletedProcess(argv, 0, json.dumps(payload_list), "")
        return subprocess.CompletedProcess(argv, 0, '{"defaultBranchRef":{"name":"main"}}', "")

    monkeypatch.setattr(forge, "_run", _fake_run)  # type: ignore[attr-defined]
    adapter = GitHubForgeAdapter()
    assert adapter.default_branch(tmp_path) == "main"
    assert adapter.check_status(tmp_path, "abc1234") == {"lint": "success"}
    assert adapter.list_open_prs(tmp_path)[0]["number"] == 12
