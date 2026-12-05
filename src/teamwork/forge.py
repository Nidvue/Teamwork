"""Unified GitHub and GitLab ForgeAdapter implementations with remote auto-detection."""

from __future__ import annotations

import json
import subprocess
from collections.abc import Sequence
from pathlib import Path
from typing import Any


def _run(argv: Sequence[str], cwd: Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        list(argv),
        cwd=str(cwd),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
        timeout=30,
    )


class GitHubForgeAdapter:
    """ForgeAdapter backed by the `gh` CLI."""

    def name(self) -> str:
        return "github"

    def default_branch(self, repo: Path) -> str:
        res = _run(["gh", "repo", "view", "--json", "defaultBranchRef"], repo)
        if res.returncode != 0:
            return "main"
        data = json.loads(res.stdout or "{}")
        return str((data.get("defaultBranchRef") or {}).get("name") or "main")

    def check_status(self, repo: Path, rev: str) -> dict[str, str]:
        res = _run(["gh", "api", f"repos/{{owner}}/{{repo}}/commits/{rev}/check-runs"], repo)
        if res.returncode != 0:
            return {}
        data = json.loads(res.stdout or "{}")
        out: dict[str, str] = {}
        for run in data.get("check_runs") or []:
            out[str(run.get("name") or "")] = str(
                run.get("conclusion") or run.get("status") or "unknown"
            )
        return out

    def list_open_prs(self, repo: Path) -> list[dict[str, Any]]:
        res = _run(
            ["gh", "pr", "list", "--state", "open", "--json", "number,title,headRefName"], repo
        )
        if res.returncode != 0:
            return []
        loaded = json.loads(res.stdout or "[]")
        return list(loaded) if isinstance(loaded, list) else []


class GitLabForgeAdapter:
    """ForgeAdapter backed by the `glab` CLI."""

    def name(self) -> str:
        return "gitlab"

    def default_branch(self, repo: Path) -> str:
        res = _run(["glab", "repo", "view", "--output", "json"], repo)
        if res.returncode != 0:
            return "main"
        data = json.loads(res.stdout or "{}")
        return str(data.get("default_branch") or "main")

    def check_status(self, repo: Path, rev: str) -> dict[str, str]:
        res = _run(["glab", "ci", "status", "--output", "json"], repo)
        if res.returncode != 0:
            return {}
        data = json.loads(res.stdout or "{}")
        return {"pipeline": str(data.get("status") or "unknown")}

    def list_open_prs(self, repo: Path) -> list[dict[str, Any]]:
        res = _run(["glab", "mr", "list", "--output", "json"], repo)
        if res.returncode != 0:
            return []
        loaded = json.loads(res.stdout or "[]")
        return list(loaded) if isinstance(loaded, list) else []


def detect_forge_from_url(remote_url: str) -> GitHubForgeAdapter | GitLabForgeAdapter:
    """Select the matching ForgeAdapter from a git remote URL."""
    low = (remote_url or "").strip().lower()
    if "gitlab" in low:
        return GitLabForgeAdapter()
    return GitHubForgeAdapter()


def detect_forge(repo: Path) -> GitHubForgeAdapter | GitLabForgeAdapter:
    """Detect the repository's forge from `git remote get-url origin`."""
    res = _run(["git", "remote", "get-url", "origin"], repo)
    return detect_forge_from_url(res.stdout if res.returncode == 0 else "")
