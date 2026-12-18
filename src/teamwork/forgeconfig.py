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


def _has_origin_remote(repo: Path) -> bool:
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
        return False
    return res.returncode == 0 and bool((res.stdout or "").strip())


def select_forge(
    repo: Path, override: str | None = None, detect=forge.detect_forge
) -> ForgeAdapter | None:
    if override == "github":
        return forge.GitHubForgeAdapter()
    if override == "gitlab":
        return forge.GitLabForgeAdapter()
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
    if override == "gitea":
        return forge.GiteaForgeAdapter()
    if override == "bitbucket":
        return forge.BitbucketForgeAdapter()
    if override == "azure":
        return forge.AzureDevOpsForgeAdapter()
    raise ValueError(f"unknown forge {override!r}; expected one of {EXTENDED_FORGE_CHOICES}")


def forge_name(adapter: ForgeAdapter) -> str:
    name = getattr(adapter, "name", None)
    if callable(name):
        return str(name())
    return type(adapter).__name__
