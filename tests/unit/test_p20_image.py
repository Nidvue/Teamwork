"""Unit: P-0020 full multi-arch image and controlled publication contract.

Owner: release-engineer. Docker is absent on the authoring host, so image
properties are asserted statically; the real build and scan run in CI.
"""

from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DIGEST = "sha256:7032841967d07aa3353905945dc186901c89b6b319c61425f4439f677a4a8a34"


def test_image_is_pinned_by_digest_and_feature_complete() -> None:
    dockerfile = (ROOT / "Dockerfile").read_text(encoding="utf-8")
    assert dockerfile.count(DIGEST) == 2
    assert (
        "apt-get install --no-install-recommends --yes "
        "git=1:2.47.3-0+deb13u1 ca-certificates=20250419+deb13u1"
    ) in dockerfile
    assert "pip==24.0 build==1.6.1" in dockerfile
    assert "USER tw" in dockerfile and "HEALTHCHECK" in dockerfile
    assert "python:3.11-slim@" in dockerfile


def test_ci_builds_two_architectures_and_scans() -> None:
    ci = (ROOT / ".github/workflows/ci.yml").read_text(encoding="utf-8")
    assert "--platform linux/amd64,linux/arm64" in ci
    assert "setup-qemu-action" in ci and "setup-buildx-action" in ci
    assert "trivy" in ci and "--severity HIGH,CRITICAL" in ci
    assert "docker compose up --detach --build" in ci


def test_scan_gate_ignores_only_findings_with_no_upstream_fix() -> None:
    ci = (ROOT / ".github/workflows/ci.yml").read_text(encoding="utf-8")
    assert "--exit-code 1 --severity HIGH,CRITICAL --ignore-unfixed" in ci
    assert "TEAMWORK_WEBHOOK_KEY: ci-smoke-key" in ci
    assert "Seed the smoke team ledger" in ci
    assert "teamwork_teamwork-pi" in ci
    assert "--user root --volume teamwork_teamwork-pi" in ci
    assert "chown -R tw:tw /srv/teamwork/.pi" in ci
    dockerfile = (ROOT / "Dockerfile").read_text(encoding="utf-8")
    assert "libzstd1=1.5.7+dfsg-1+deb13u1" in dockerfile
    assert "pip uninstall --yes setuptools wheel jaraco.context" in dockerfile
    assert 'CMD ["teamwork", "serve", "--host", "0.0.0.0"' in dockerfile


def test_openssl_security_updates_are_pinned() -> None:
    dockerfile = (ROOT / "Dockerfile").read_text(encoding="utf-8")
    for package in ("openssl", "libssl3t64", "openssl-provider-legacy"):
        assert f"{package}=3.5.10-1~deb13u1" in dockerfile


def test_publish_is_restricted_to_version_tags() -> None:
    ghcr = (ROOT / ".github/workflows/ghcr.yml").read_text(encoding="utf-8")
    assert 'tags:\n      - "v*"' in ghcr
    assert "workflow_dispatch" not in ghcr
    assert "if: false" not in ghcr
    assert "platforms: linux/amd64,linux/arm64" in ghcr
    assert "push: true" in ghcr


LOWERCASE_IMAGE_STEP = 'echo "IMAGE=ghcr.io/${GITHUB_REPOSITORY,,}" >> "$GITHUB_ENV"'


def simulate_image_name(workflow: str, repository: str) -> str:
    for line in workflow.splitlines():
        if "IMAGE=ghcr.io/" in line:
            expression = line.split("IMAGE=", 1)[1].split('"', 1)[0]
            return expression.replace("${GITHUB_REPOSITORY,,}", repository.lower()).replace(
                "${GITHUB_REPOSITORY}", repository
            )
    raise AssertionError("ghcr.yml exports no IMAGE")


def test_publish_lowercases_the_image_name() -> None:
    ghcr = (ROOT / ".github/workflows/ghcr.yml").read_text(encoding="utf-8")
    assert "ghcr.io/${{ github.repository }}" not in ghcr
    assert LOWERCASE_IMAGE_STEP in ghcr
    assert "steps.image.outputs.name" not in ghcr
    assert "tags: ${{ steps.tags.outputs.tags }}" in ghcr
    assert 'TAGS="${IMAGE}:${TAG}"' in ghcr
    assert 'TAGS="${TAGS}"$\'\\n\'"${IMAGE}:latest"' in ghcr
    assert "sort -V | tail -n 1" in ghcr
    assert "^v[0-9]+\\.[0-9]+\\.[0-9]+$" in ghcr


def test_simulate_nidvue_teamwork_lowercases_the_image_name() -> None:
    ghcr = (ROOT / ".github/workflows/ghcr.yml").read_text(encoding="utf-8")
    assert simulate_image_name(ghcr, "Nidvue/Teamwork") == "ghcr.io/nidvue/teamwork"


def test_mutant_raw_repository_keeps_case_and_is_rejected() -> None:
    ghcr = (ROOT / ".github/workflows/ghcr.yml").read_text(encoding="utf-8")
    mutant = ghcr.replace(
        LOWERCASE_IMAGE_STEP,
        'echo "IMAGE=ghcr.io/${GITHUB_REPOSITORY}" >> "$GITHUB_ENV"',
    )
    assert mutant != ghcr
    assert simulate_image_name(mutant, "Nidvue/Teamwork") == "ghcr.io/Nidvue/Teamwork"
    assert simulate_image_name(mutant, "Nidvue/Teamwork") != "ghcr.io/nidvue/teamwork"


def test_compose_contract_is_unchanged() -> None:
    compose = (ROOT / "docker-compose.yml").read_text(encoding="utf-8")
    for fragment in (
        "teamwork-pi:/srv/teamwork/.pi",
        "${TEAMWORK_PROJECT_REPO:-.}:/srv/teamwork/project:ro",
        "TEAMWORK_WEBHOOK_KEY",
        "127.0.0.1:8765:8765",
        "no-new-privileges:true",
    ):
        assert fragment in compose
