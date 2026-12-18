"""Unified ForgeAdapter implementations with hostname-based remote auto-detection."""

from __future__ import annotations

import json
import os
import re
import subprocess
from collections.abc import Sequence
from pathlib import Path
from typing import Any
from urllib.parse import quote, urlsplit

_SCP_REMOTE_RE = re.compile(r"^(?:[^@/\s]+@)?([^:/\s]+):.+$")


def _run(
    argv: Sequence[str],
    cwd: Path,
    *,
    env: dict[str, str] | None = None,
) -> subprocess.CompletedProcess[str]:
    merged_env = None
    if env:
        merged_env = dict(os.environ)
        merged_env.update(env)
    return subprocess.run(
        list(argv),
        cwd=str(cwd),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
        timeout=30,
        env=merged_env,
    )


def _run_adapter(
    argv: Sequence[str],
    cwd: Path,
    *,
    extra_env: dict[str, str] | None = None,
) -> subprocess.CompletedProcess[str] | None:
    try:
        if extra_env:
            return _run(argv, cwd, env=extra_env)
        return _run(argv, cwd)
    except (OSError, subprocess.TimeoutExpired):
        return None


def _decode_json_objects(raw: str) -> list[Any]:
    text = (raw or "").strip()
    if not text:
        return []
    try:
        single = json.loads(text)
    except json.JSONDecodeError:
        decoder = json.JSONDecoder()
        items: list[Any] = []
        idx = 0
        length = len(text)
        while idx < length:
            while idx < length and text[idx].isspace():
                idx += 1
            if idx >= length:
                break
            obj, end = decoder.raw_decode(text, idx)
            items.append(obj)
            idx = end
        return items
    return [single]


def _extract_remote_host(remote_url: str) -> str:
    raw = (remote_url or "").strip()
    if not raw:
        return ""
    if "://" in raw:
        parsed = urlsplit(raw)
        return (parsed.hostname or "").strip().lower()
    match = _SCP_REMOTE_RE.match(raw)
    if match:
        return match.group(1).strip().lower()
    return ""


class GitHubForgeAdapter:
    """ForgeAdapter backed by the `gh` CLI."""

    def __init__(self, host: str = "") -> None:
        self.host = host.strip().lower()

    def _host_env(self) -> dict[str, str] | None:
        if self.host and self.host != "github.com":
            return {"GH_HOST": self.host}
        return None

    def name(self) -> str:
        return "github"

    def default_branch(self, repo: Path) -> str:
        res = _run_adapter(
            ["gh", "repo", "view", "--json", "defaultBranchRef"],
            repo,
            extra_env=self._host_env(),
        )
        if res is None or res.returncode != 0:
            return "main"
        try:
            data = json.loads(res.stdout or "{}")
        except json.JSONDecodeError:
            return "main"
        if not isinstance(data, dict):
            return "main"
        return str((data.get("defaultBranchRef") or {}).get("name") or "main")

    def check_status(self, repo: Path, rev: str) -> dict[str, str]:
        encoded_rev = quote(rev, safe="")
        argv = ["gh", "api", "--paginate"]
        if self.host and self.host != "github.com":
            argv.extend(["--hostname", self.host])
        argv.append(f"repos/{{owner}}/{{repo}}/commits/{encoded_rev}/check-runs")
        res = _run_adapter(argv, repo, extra_env=self._host_env())
        if res is None or res.returncode != 0:
            return {}
        try:
            pages = _decode_json_objects(res.stdout or "")
        except json.JSONDecodeError:
            return {}
        out: dict[str, str] = {}
        for page in pages:
            runs = page.get("check_runs") if isinstance(page, dict) else page
            if not isinstance(runs, list):
                continue
            for run in runs:
                if not isinstance(run, dict):
                    continue
                out[str(run.get("name") or "")] = str(
                    run.get("conclusion") or run.get("status") or "unknown"
                )
        return out

    def list_open_prs(self, repo: Path) -> list[dict[str, Any]]:
        res = _run_adapter(
            [
                "gh",
                "pr",
                "list",
                "--state",
                "open",
                "--limit",
                "100",
                "--json",
                "number,title,headRefName",
            ],
            repo,
            extra_env=self._host_env(),
        )
        if res is None or res.returncode != 0:
            return []
        try:
            loaded = json.loads(res.stdout or "[]")
        except json.JSONDecodeError:
            return []
        return list(loaded) if isinstance(loaded, list) else []


class GitLabForgeAdapter:
    """ForgeAdapter backed by the `glab` CLI."""

    def __init__(self, host: str = "") -> None:
        self.host = host.strip().lower()

    def _host_env(self) -> dict[str, str] | None:
        if self.host and self.host != "gitlab.com":
            return {"GITLAB_HOST": self.host}
        return None

    def name(self) -> str:
        return "gitlab"

    def default_branch(self, repo: Path) -> str:
        res = _run_adapter(
            ["glab", "repo", "view", "--output", "json"],
            repo,
            extra_env=self._host_env(),
        )
        if res is None or res.returncode != 0:
            return "main"
        try:
            data = json.loads(res.stdout or "{}")
        except json.JSONDecodeError:
            return "main"
        return str(data.get("default_branch") or "main") if isinstance(data, dict) else "main"

    def check_status(self, repo: Path, rev: str) -> dict[str, str]:
        encoded_rev = quote(rev, safe="")
        res = _run_adapter(
            ["glab", "api", f"projects/:id/repository/commits/{encoded_rev}/statuses"],
            repo,
            extra_env=self._host_env(),
        )
        if res is None or res.returncode != 0:
            return {}
        try:
            data = json.loads(res.stdout or "[]")
        except json.JSONDecodeError:
            return {}
        if isinstance(data, list):
            out: dict[str, str] = {}
            for item in data:
                if isinstance(item, dict):
                    label = str(item.get("name") or item.get("context") or "status")
                    out[label] = str(item.get("status") or "unknown")
            return out
        if isinstance(data, dict):
            return {"pipeline": str(data.get("status") or "unknown")}
        return {}

    def list_open_prs(self, repo: Path) -> list[dict[str, Any]]:
        res = _run_adapter(
            ["glab", "mr", "list", "--output", "json"],
            repo,
            extra_env=self._host_env(),
        )
        if res is None or res.returncode != 0:
            return []
        try:
            loaded = json.loads(res.stdout or "[]")
        except json.JSONDecodeError:
            return []
        return list(loaded) if isinstance(loaded, list) else []


class GiteaForgeAdapter:
    """ForgeAdapter backed by the `tea` CLI."""

    def __init__(self, host: str = "") -> None:
        self.host = host.strip().lower()

    def name(self) -> str:
        return "gitea"

    def default_branch(self, repo: Path) -> str:
        res = _run_adapter(["tea", "repos", "--output", "json"], repo)
        if res is None or res.returncode != 0:
            return "main"
        try:
            data = json.loads(res.stdout or "{}")
        except json.JSONDecodeError:
            return "main"
        if isinstance(data, list) and data and isinstance(data[0], dict):
            return str(data[0].get("default_branch") or "main")
        if isinstance(data, dict):
            return str(data.get("default_branch") or "main")
        return "main"

    def check_status(self, repo: Path, rev: str) -> dict[str, str]:
        return {}

    def list_open_prs(self, repo: Path) -> list[dict[str, Any]]:
        res = _run_adapter(["tea", "pulls", "--state", "open", "--output", "json"], repo)
        if res is None or res.returncode != 0:
            return []
        try:
            loaded = json.loads(res.stdout or "[]")
        except json.JSONDecodeError:
            return []
        return list(loaded) if isinstance(loaded, list) else []


class BitbucketForgeAdapter:
    """ForgeAdapter for Bitbucket remotes."""

    def __init__(self, host: str = "") -> None:
        self.host = host.strip().lower()

    def name(self) -> str:
        return "bitbucket"

    def default_branch(self, repo: Path) -> str:
        return "main"

    def check_status(self, repo: Path, rev: str) -> dict[str, str]:
        return {}

    def list_open_prs(self, repo: Path) -> list[dict[str, Any]]:
        return []


class AzureDevOpsForgeAdapter:
    """ForgeAdapter backed by the Azure DevOps CLI."""

    def __init__(self, host: str = "") -> None:
        self.host = host.strip().lower()

    def name(self) -> str:
        return "azure"

    def default_branch(self, repo: Path) -> str:
        return "main"

    def check_status(self, repo: Path, rev: str) -> dict[str, str]:
        return {}

    def list_open_prs(self, repo: Path) -> list[dict[str, Any]]:
        res = _run_adapter(
            ["az", "repos", "pr", "list", "--status", "active", "--output", "json"], repo
        )
        if res is None or res.returncode != 0:
            return []
        try:
            loaded = json.loads(res.stdout or "[]")
        except json.JSONDecodeError:
            return []
        return list(loaded) if isinstance(loaded, list) else []


def detect_forge_from_url(
    remote_url: str,
) -> (
    GitHubForgeAdapter
    | GitLabForgeAdapter
    | GiteaForgeAdapter
    | BitbucketForgeAdapter
    | AzureDevOpsForgeAdapter
):
    """Select the matching ForgeAdapter from a git remote hostname."""
    host = _extract_remote_host(remote_url)
    if host == "github.com":
        return GitHubForgeAdapter()
    if host == "gitlab.com" or "gitlab" in host:
        return GitLabForgeAdapter(host="" if host == "gitlab.com" else host)
    if "gitea" in host or host == "codeberg.org" or host.endswith(".codeberg.org"):
        return GiteaForgeAdapter(host=host)
    if "bitbucket" in host:
        return BitbucketForgeAdapter(host=host)
    if host == "dev.azure.com" or host.endswith(".visualstudio.com"):
        return AzureDevOpsForgeAdapter(host=host)
    return GitHubForgeAdapter(host=host)


def detect_forge(
    repo: Path,
) -> (
    GitHubForgeAdapter
    | GitLabForgeAdapter
    | GiteaForgeAdapter
    | BitbucketForgeAdapter
    | AzureDevOpsForgeAdapter
):
    """Detect the repository's forge from `git remote get-url origin`."""
    res = _run_adapter(["git", "remote", "get-url", "origin"], repo)
    return detect_forge_from_url(res.stdout if res is not None and res.returncode == 0 else "")
