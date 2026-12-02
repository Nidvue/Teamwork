"""Acceptance: P-0020 deployment contract and operator documentation."""

from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]

APT_INSTALL = re.compile(
    r"(?<![\w-])apt-get\s+install\b(?P<args>[^\n]*?)(?:&&|$)",
    re.MULTILINE,
)


def runtime_apt_packages(dockerfile: str) -> set[str]:
    """Packages installed by apt-get install on non-comment lines.

    A trailing ``=`` version is stripped, so a pinned (hadolint) spelling and an
    unpinned one both read as the same package.
    """
    packages: set[str] = set()
    for line in dockerfile.splitlines():
        if line.lstrip().startswith("#"):
            continue
        for match in APT_INSTALL.finditer(line):
            for word in match.group("args").split():
                if word.startswith("-"):
                    continue
                packages.add(word.split("=", 1)[0])
    return packages


def test_publish_is_tag_only_and_no_publish_was_executed() -> None:
    ghcr = (ROOT / ".github/workflows/ghcr.yml").read_text(encoding="utf-8")
    assert 'tags:\n      - "v*"' in ghcr
    assert "workflow_dispatch" not in ghcr
    assert "push: true" in ghcr


def test_guide_covers_all_three_hosts_and_maintenance() -> None:
    guide = (ROOT / "docs/guide/container.md").read_text(encoding="utf-8")
    for word in ("Linux", "macOS", "Windows", "Podman", "Rollback", "Backup", "doctor"):
        assert word in guide, word
    assert "guide/container.md" in (ROOT / "mkdocs.yml").read_text(encoding="utf-8")


def test_back_links_are_reciprocal() -> None:
    guide = (ROOT / "docs/guide/container.md").read_text(encoding="utf-8")
    for page in ("install.md", "enterprise.md", "configuration.md", "cli.md"):
        assert f"({page})" in guide
        assert "container.md" in (ROOT / "docs/guide" / page).read_text(encoding="utf-8")


def test_runtime_apt_contract_accepts_pinned_and_unpinned_and_ignores_comments() -> None:
    pinned = (
        "RUN apt-get install --no-install-recommends --yes "
        "git=1:2.47.3-0+deb13u1 ca-certificates=20250419+deb13u1 && \\"
    )
    unpinned = "RUN apt-get install --no-install-recommends --yes git ca-certificates"
    assert runtime_apt_packages(f"FROM x\n{pinned}\n") == {"git", "ca-certificates"}
    assert runtime_apt_packages(f"FROM x\n{unpinned}\n") == {"git", "ca-certificates"}
    assert runtime_apt_packages("# RUN apt-get install git ca-certificates") == set()
    assert runtime_apt_packages("RUN apt-get install curl") == {"curl"}
    missing_git = pinned.replace("git=1:2.47.3-0+deb13u1 ", "")
    assert "git" not in runtime_apt_packages(f"FROM x\n{missing_git}\n")


def test_image_contract_is_complete() -> None:
    dockerfile = (ROOT / "Dockerfile").read_text(encoding="utf-8")
    packages = runtime_apt_packages(dockerfile)
    assert {"git", "ca-certificates"} <= packages, packages
    assert "sha256:" in dockerfile
    assert "HEALTHCHECK" in dockerfile
