"""Config-driven ForgeAdapter selection (Architecture 24.1)."""

from __future__ import annotations

import subprocess
from pathlib import Path
from typing import TYPE_CHECKING

from teamwork import forge

if TYPE_CHECKING:  # pragma: no cover
    from teamwork.protocols import ForgeAdapter

FORGE_CHOICES: tuple[str, ...] = ("github", "gitlab", "auto")

EXTENDED_FORGE_CHOICES: tuple[str, ...] = (
    "github",
    "gitlab",
    "gitea",
    "bitbucket",
    "azure",
    "auto",
)

_REMOTE_TIMEOUT_SECONDS = 5.0


def _origin_remote_url(repo: Path) -> str:
    try:
        res = subprocess.run(
            ["git", "remote", "get-url", "origin"],
            cwd=str(repo),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            check=False,
            timeout=_REMOTE_TIMEOUT_SECONDS,
        )
    except (OSError, subprocess.SubprocessError):
        return ""
    if res.returncode != 0:
        return ""
    return (res.stdout or "").strip()


def _has_origin_remote(repo: Path) -> bool:
    return bool(_origin_remote_url(repo))


def _origin_remote_host(repo: Path) -> str:
    return forge._extract_remote_host(_origin_remote_url(repo))


def select_forge(
    repo: Path, override: str | None = None, detect=forge.detect_forge
) -> ForgeAdapter | None:
    """Select a forge adapter; default detection preserves the origin host on overrides."""
    if override == "github":
        host = _origin_remote_host(repo) if detect is forge.detect_forge else ""
        return forge.GitHubForgeAdapter(host=host)
    if override == "gitlab":
        host = _origin_remote_host(repo) if detect is forge.detect_forge else ""
        return forge.GitLabForgeAdapter(host=host)
    if override is None or override == "auto":
        if not _has_origin_remote(repo):
            return None
        return detect(repo)
    raise ValueError(f"unknown forge {override!r}; expected one of {FORGE_CHOICES}")


def select_forge_extended(
    repo: Path, override: str | None = None, detect=forge.detect_forge
) -> ForgeAdapter | None:
    if override in (None, "github", "gitlab", "auto"):
        return select_forge(repo, override, detect)
    host = _origin_remote_host(repo) if detect is forge.detect_forge else ""
    if override == "gitea":
        return forge.GiteaForgeAdapter(host=host)
    if override == "bitbucket":
        return forge.BitbucketForgeAdapter(host=host)
    if override == "azure":
        return forge.AzureDevOpsForgeAdapter(host=host)
    raise ValueError(f"unknown forge {override!r}; expected one of {EXTENDED_FORGE_CHOICES}")


def forge_name(adapter: ForgeAdapter) -> str:
    name = getattr(adapter, "name", None)
    if callable(name):
        return str(name())
    return type(adapter).__name__
