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

_SCP_REMOTE_RE = re.compile(r"^(?:[^@/\s]+@)?([^:/\s]+):(.+)$")
_HOST_LABEL_RE = re.compile(r"^[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?$")
_SLUG_PART_RE = re.compile(r"^[A-Za-z0-9._-]+$")


def _valid_rfc1123_host(hostname: str) -> bool:
    if not hostname or len(hostname) > 253 or hostname.startswith("-"):
        return False
    labels = hostname.split(".")
    return all(_HOST_LABEL_RE.fullmatch(label) is not None for label in labels)


def _normalize_host(raw: str) -> str:
    candidate = (raw or "").strip().lower()
    if not candidate or any(ch.isspace() for ch in candidate):
        return ""
    if ":" in candidate:
        host_part, port_part = candidate.rsplit(":", 1)
        if not port_part.isdigit():
            return ""
        port = int(port_part)
        if port < 1 or port > 65535 or not _valid_rfc1123_host(host_part):
            return ""
        return f"{host_part}:{port}"
    return candidate if _valid_rfc1123_host(candidate) else ""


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
        hostname = (parsed.hostname or "").strip().lower()
        if not _valid_rfc1123_host(hostname):
            return ""
        try:
            port = parsed.port
        except ValueError:
            return ""
        if parsed.scheme.lower() == "https" and port is not None and port != 443:
            return f"{hostname}:{port}"
        return hostname
    match = _SCP_REMOTE_RE.match(raw)
    if match:
        hostname = match.group(1).strip().lower()
        return hostname if _valid_rfc1123_host(hostname) else ""
    return ""


def _extract_owner_repo(remote_url: str) -> str:
    raw = (remote_url or "").strip()
    if not raw:
        return ""
    path = ""
    if "://" in raw:
        path = urlsplit(raw).path
    else:
        match = _SCP_REMOTE_RE.match(raw)
        if match:
            path = match.group(2)
    cleaned = path.strip().strip("/")
    if cleaned.endswith(".git"):
        cleaned = cleaned[:-4]
    parts = [part for part in cleaned.split("/") if part]
    if len(parts) < 2:
        return ""
    owner, name = parts[-2], parts[-1]
    for part in (owner, name):
        if part in (".", "..") or part.startswith("-") or _SLUG_PART_RE.fullmatch(part) is None:
            return ""
    return f"{owner}/{name}"


def _origin_owner_repo(repo: Path) -> str:
    res = _run_adapter(["git", "remote", "get-url", "origin"], repo)
    if res is None or res.returncode != 0:
        return ""
    return _extract_owner_repo(res.stdout or "")


class _ForgeCapabilitiesMixin:
    """Expose per-method implementation status across concrete ForgeAdapter classes."""

    capabilities: dict[str, str] = {}

    @property
    def is_stub(self) -> bool:
        """True when any adapter method is unimplemented or returns a placeholder stub."""
        return any(state != "real" for state in self.capabilities.values())


class GitHubForgeAdapter(_ForgeCapabilitiesMixin):
    """ForgeAdapter backed by the `gh` CLI (all core methods implemented)."""

    capabilities: dict[str, str] = {
        "default_branch": "real",
        "check_status": "real",
        "list_open_prs": "real",
    }

    def __init__(self, host: str = "") -> None:
        self.host = _normalize_host(host)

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


class GitLabForgeAdapter(_ForgeCapabilitiesMixin):
    """ForgeAdapter backed by the `glab` CLI (all core methods implemented)."""

    capabilities: dict[str, str] = {
        "default_branch": "real",
        "check_status": "real",
        "list_open_prs": "real",
    }

    def __init__(self, host: str = "") -> None:
        self.host = _normalize_host(host)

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
            [
                "glab",
                "api",
                "--paginate",
                f"projects/:id/repository/commits/{encoded_rev}/statuses",
            ],
            repo,
            extra_env=self._host_env(),
        )
        if res is None or res.returncode != 0:
            return {}
        try:
            pages = _decode_json_objects(res.stdout or "")
        except json.JSONDecodeError:
            return {}
        out: dict[str, str] = {}
        for page in pages:
            if isinstance(page, list):
                for item in page:
                    if isinstance(item, dict):
                        label = str(item.get("name") or item.get("context") or "status")
                        out[label] = str(item.get("status") or "unknown")
            elif isinstance(page, dict):
                out["pipeline"] = str(page.get("status") or "unknown")
        return out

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


class GiteaForgeAdapter(_ForgeCapabilitiesMixin):
    """ForgeAdapter backed by the `tea` CLI (check_status is a stub returning {})."""

    capabilities: dict[str, str] = {
        "default_branch": "real",
        "check_status": "stub",
        "list_open_prs": "real",
    }

    def __init__(self, host: str = "") -> None:
        self.host = _normalize_host(host)

    def name(self) -> str:
        return "gitea"

    def default_branch(self, repo: Path) -> str:
        slug = _origin_owner_repo(repo)
        argv = (
            ["tea", "repos", slug, "--output", "json"]
            if slug
            else [
                "tea",
                "repos",
                "--output",
                "json",
            ]
        )
        res = _run_adapter(argv, repo)
        if res is None or res.returncode != 0:
            return "main"
        try:
            data = json.loads(res.stdout or "{}")
        except json.JSONDecodeError:
            return "main"
        if isinstance(data, dict):
            return str(data.get("default_branch") or "main")
        if isinstance(data, list):
            if slug:
                target = slug.lower()
                for item in data:
                    if not isinstance(item, dict):
                        continue
                    full_name = str(item.get("full_name") or "").lower()
                    if not full_name and item.get("owner") and item.get("name"):
                        full_name = f"{item['owner']}/{item['name']}".lower()
                    if full_name == target:
                        return str(item.get("default_branch") or "main")
                return "main"
            if data and isinstance(data[0], dict):
                return str(data[0].get("default_branch") or "main")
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


class BitbucketForgeAdapter(_ForgeCapabilitiesMixin):
    """Stub ForgeAdapter for Bitbucket remotes (no CLI backing yet)."""

    capabilities: dict[str, str] = {
        "default_branch": "stub",
        "check_status": "stub",
        "list_open_prs": "stub",
    }

    def __init__(self, host: str = "") -> None:
        self.host = _normalize_host(host)

    def name(self) -> str:
        return "bitbucket"

    def default_branch(self, repo: Path) -> str:
        return "main"

    def check_status(self, repo: Path, rev: str) -> dict[str, str]:
        return {}

    def list_open_prs(self, repo: Path) -> list[dict[str, Any]]:
        return []


class AzureDevOpsForgeAdapter(_ForgeCapabilitiesMixin):
    """ForgeAdapter backed by the Azure DevOps CLI (list_open_prs real; branch/checks stub)."""

    capabilities: dict[str, str] = {
        "default_branch": "stub",
        "check_status": "stub",
        "list_open_prs": "real",
    }

    def __init__(self, host: str = "") -> None:
        self.host = _normalize_host(host)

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
    match_host = host.rsplit(":", 1)[0] if ":" in host else host
    if match_host == "github.com" or match_host.endswith(".github.com"):
        return GitHubForgeAdapter(host="" if host == "github.com" else host)
    if match_host == "gitlab.com" or match_host.endswith(".gitlab.com"):
        return GitLabForgeAdapter(host="" if host == "gitlab.com" else host)
    if match_host == "bitbucket.org" or match_host.endswith(".bitbucket.org"):
        return BitbucketForgeAdapter(host=host)
    if match_host == "codeberg.org" or match_host.endswith(".codeberg.org"):
        return GiteaForgeAdapter(host=host)
    if match_host == "dev.azure.com" or match_host.endswith(".visualstudio.com"):
        return AzureDevOpsForgeAdapter(host=host)
    if "gitlab" in match_host:
        return GitLabForgeAdapter(host=host)
    if "gitea" in match_host:
        return GiteaForgeAdapter(host=host)
    if "bitbucket" in match_host:
        return BitbucketForgeAdapter(host=host)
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
