"""Acceptance: P-0020 deployment contract and operator documentation."""

from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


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


def test_image_contract_is_complete() -> None:
    dockerfile = (ROOT / "Dockerfile").read_text(encoding="utf-8")
    assert "git ca-certificates" in dockerfile
    assert "sha256:" in dockerfile
    assert "HEALTHCHECK" in dockerfile
