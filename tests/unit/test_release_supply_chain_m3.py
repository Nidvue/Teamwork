"""Unit: M3 packaging parity, container hardening, workflow SHAs, and supply-chain gates."""

from __future__ import annotations

import re
import subprocess
import sys
import tarfile
import tomllib
import zipfile
from pathlib import Path

from workflow_yaml import parse_workflow

from teamwork import backends

REPO_ROOT = Path(__file__).resolve().parents[2]

DOCKER_SHAS = {
    "docker/setup-qemu-action": "99012661954931238ded8c8b007157a8430204e1",
    "docker/setup-buildx-action": "f87e5991a6d7451dcb8d9637bfbc97413f497069",
    "docker/login-action": "8aa5831fb8d48d8f76594c7ddde61ae58019f550",
    "docker/build-push-action": "c3c9e263c25d99ce0380d002d59b67737d91b0dc",
}

SHA_PIN_RE = re.compile(r"^[\w.-]+/[\w.-]+@[0-9a-f]{40}(?:\s+#\s+v\d+(?:\.\d+\.\d+)?)?$")


def _pyproject() -> dict:
    return tomllib.loads((REPO_ROOT / "pyproject.toml").read_text(encoding="utf-8"))


def test_pyproject_extras_and_backend_hints_match_distribution_name() -> None:
    project = _pyproject()["project"]
    assert project["name"] == "teamwork-agents"
    extras = project["optional-dependencies"]
    assert extras["postgres"] == ["psycopg[binary]>=3,<4"]
    assert extras["redis"] == ["redis>=5,<9"]
    assert extras["enterprise"] == ["teamwork-agents[postgres,redis]"]
    assert "pip install teamwork-agents[postgres]" in backends._PG_EXTRA
    assert "pip install teamwork-agents[redis]" in backends._REDIS_EXTRA


def test_pyproject_wheel_and_sdist_parity_declares_full_bundle_without_node_modules() -> None:
    hatch = _pyproject()["tool"]["hatch"]["build"]["targets"]
    wheel = hatch["wheel"]
    sdist = hatch["sdist"]
    force_include = wheel["force-include"]
    sdist_include = set(sdist["include"])

    expected_wheel_entries = {
        "SKILL.md": "teamwork/data/SKILL.md",
        "AGENTS.md": "teamwork/data/AGENTS.md",
        "NOTICE": "teamwork/data/NOTICE",
        "roles": "teamwork/data/roles",
        "references": "teamwork/data/references",
        "templates": "teamwork/data/templates",
        "scripts": "teamwork/data/scripts",
        "extensions": "teamwork/data/extensions",
        "plugins/tw-status/index.ts": "teamwork/data/plugins/tw-status/index.ts",
        "plugins/tw-status/package.json": "teamwork/data/plugins/tw-status/package.json",
        "plugins/tw-status/tui.tsx": "teamwork/data/plugins/tw-status/tui.tsx",
        ".agents/skills": "teamwork/data/.agents/skills",
        "skills": "teamwork/data/skills",
    }
    for src, dst in expected_wheel_entries.items():
        assert force_include.get(src) == dst
        assert (REPO_ROOT / src).exists(), src

    assert "plugins/tw-status" not in force_include
    assert "**/node_modules" in wheel["exclude"]
    assert "/**/node_modules" in sdist["exclude"]

    for entry in (
        "/src",
        "/SKILL.md",
        "/AGENTS.md",
        "/NOTICE",
        "/roles",
        "/references",
        "/templates",
        "/scripts",
        "/extensions",
        "/plugins/tw-status",
        "/.agents/skills",
        "/skills",
    ):
        assert entry in sdist_include


def test_built_wheel_and_sdist_ship_consistent_skill_and_plugin_assets(tmp_path: Path) -> None:
    outdir = tmp_path / "dist"
    outdir.mkdir()
    built = subprocess.run(
        [sys.executable, "-m", "build", "--outdir", str(outdir)],
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
        timeout=240,
    )
    assert built.returncode == 0, built.stdout + built.stderr

    wheels = list(outdir.glob("*.whl"))
    sdists = list(outdir.glob("*.tar.gz"))
    assert len(wheels) == 1 and len(sdists) == 1

    with zipfile.ZipFile(wheels[0]) as archive:
        wheel_names = set(archive.namelist())
    with tarfile.open(sdists[0], "r:gz") as archive:
        tar_names = archive.getnames()
    root_prefix = next(name.split("/", 1)[0] for name in tar_names if "/" in name)
    sdist_names = {name[len(root_prefix) + 1 :] for name in tar_names if "/" in name}

    shared_members = (
        "SKILL.md",
        "AGENTS.md",
        "NOTICE",
        "roles/release-engineer.md",
        "references/Engineering.md",
        "templates/AGENTS.md",
        "scripts/teamwork.py",
        "extensions/teamwork-bus.ts",
        "extensions/tw-status.ts",
        "plugins/tw-status/index.ts",
        "plugins/tw-status/package.json",
        "plugins/tw-status/tui.tsx",
        ".agents/skills/tw-writing/SKILL.md",
        ".agents/skills/tw-team-designer/SKILL.md",
        "skills/tw-learn/SKILL.md",
    )
    for rel in shared_members:
        assert f"teamwork/data/{rel}" in wheel_names, f"missing from wheel: {rel}"
        assert rel in sdist_names, f"missing from sdist: {rel}"

    assert not any("node_modules" in name for name in wheel_names)
    assert not any("node_modules" in name for name in sdist_names)


def test_dockerignore_excludes_non_runtime_trees_and_keeps_wheel_inputs() -> None:
    patterns = (REPO_ROOT / ".dockerignore").read_text(encoding="utf-8").splitlines()
    for excluded in (
        "tests/",
        "docs/",
        ".github/",
        "coverage*",
        ".coverage*",
        "htmlcov/",
        "*.egg-info/",
        "build/",
        ".tox/",
        ".nox/",
        "**/node_modules/",
    ):
        assert excluded in patterns

    for kept in (
        ".agents",
        ".agents/skills/tw-writing/SKILL.md",
        "skills/tw-learn/SKILL.md",
        "extensions/tw-status.ts",
        "plugins/tw-status/package.json",
        "NOTICE",
        "AGENTS.md",
        "SKILL.md",
        "README.md",
        "LICENSE",
        "pyproject.toml",
    ):
        assert kept not in patterns
        assert f"{kept}/" not in patterns


def test_dockerfiles_and_compose_enforce_non_root_uid_and_healthcheck() -> None:
    dockerfile = (REPO_ROOT / "Dockerfile").read_text(encoding="utf-8")
    for required in (
        "PYTHONDONTWRITEBYTECODE=1",
        "PYTHONUNBUFFERED=1",
        "--gid 10001",
        "--uid 10001",
        "USER tw",
        "HEALTHCHECK",
        "http://127.0.0.1:8765/healthz",
        "teamwork health --skip-git-check",
    ):
        assert required in dockerfile

    agent_df = (REPO_ROOT / "Dockerfile.agent").read_text(encoding="utf-8")
    for required in (
        "NOTICE",
        "AGENTS.md",
        "extensions",
        "plugins",
        ".agents",
        "skills",
        "PYTHONDONTWRITEBYTECODE=1",
        "PYTHONUNBUFFERED=1",
        "--gid 10001",
        "--uid 10001",
        "/state/home",
        "/workspace",
        "chown -R tw:tw /state /workspace",
        "USER tw",
        "HEALTHCHECK",
        "teamwork version || exit 1",
    ):
        assert required in agent_df

    compose = (REPO_ROOT / "docker-compose.yml").read_text(encoding="utf-8")
    assert "image: ${TEAMWORK_IMAGE:-teamwork-agents:local}" in compose
    assert "/home/tw:rw,noexec,nosuid,size=64m" in compose


def test_ghcr_workflow_has_concurrency_full_checkout_smoke_gate_and_pinned_shas() -> None:
    text = (REPO_ROOT / ".github" / "workflows" / "ghcr.yml").read_text(encoding="utf-8")
    doc = parse_workflow(text)

    assert doc.get("concurrency") == {
        "group": "ghcr-${{ github.ref }}",
        "cancel-in-progress": "false",
    }

    jobs = doc["jobs"]
    assert "smoke" in jobs and "publish" in jobs
    publish_needs = jobs["publish"].get("needs")
    assert publish_needs == "smoke" or publish_needs == ["smoke"]

    smoke_steps = jobs["smoke"]["steps"]
    smoke_runs = "\n".join(str(step.get("run") or "") for step in smoke_steps)
    assert "hadolint" in smoke_runs
    assert "teamwork version" in smoke_runs
    assert any(
        str(step.get("uses") or "").startswith("docker/build-push-action@")
        and str((step.get("with") or {}).get("load")) == "true"
        for step in smoke_steps
    )

    for job_name, job in jobs.items():
        for step in job.get("steps") or []:
            uses = str(step.get("uses") or "")
            if not uses:
                continue
            assert SHA_PIN_RE.match(uses), f"{job_name}: unpinned action {uses!r}"
            action, rest = uses.split("@", 1)
            sha = rest.split()[0]
            if action in DOCKER_SHAS:
                assert sha == DOCKER_SHAS[action], f"{job_name}: {action} sha mismatch"
            if action == "actions/checkout":
                assert str((step.get("with") or {}).get("fetch-depth")) == "0", job_name


def test_ci_workflow_pins_docker_actions_and_container_is_code_only() -> None:
    import test_ci_contracts

    assert "container" in test_ci_contracts.CODE_ONLY_JOBS

    doc = parse_workflow(
        (REPO_ROOT / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")
    )
    for job_name, job in doc["jobs"].items():
        for step in job.get("steps") or []:
            uses = str(step.get("uses") or "")
            if not uses:
                continue
            assert SHA_PIN_RE.match(uses), f"{job_name}: unpinned action {uses!r}"
            action, rest = uses.split("@", 1)
            sha = rest.split()[0]
            if action in DOCKER_SHAS:
                assert sha == DOCKER_SHAS[action], f"{job_name}: {action} sha mismatch"


def test_dependabot_covers_pip_actions_docker_and_npm_without_uv() -> None:
    doc = parse_workflow((REPO_ROOT / ".github" / "dependabot.yml").read_text(encoding="utf-8"))
    pairs = {(item["package-ecosystem"], item["directory"]) for item in doc["updates"]}
    assert "uv" not in {eco for eco, _ in pairs}
    assert {
        ("pip", "/"),
        ("pip", "/docs"),
        ("github-actions", "/"),
        ("docker", "/"),
        ("npm", "/plugins/tw-status"),
    } <= pairs
    docker_entries = [item for item in doc["updates"] if item["package-ecosystem"] == "docker"]
    assert len(docker_entries) == 1
    assert docker_entries[0]["ignore"] == [
        {
            "dependency-name": "python",
            "update-types": [
                "version-update:semver-major",
                "version-update:semver-minor",
            ],
        },
        {
            "dependency-name": "node",
            "update-types": ["version-update:semver-major"],
        },
    ]


def test_ghcr_workflow_extracts_arm64_oci_layout_before_trivy_scan() -> None:
    text = (REPO_ROOT / ".github" / "workflows" / "ghcr.yml").read_text(encoding="utf-8")
    publish_steps = parse_workflow(text)["jobs"]["publish"]["steps"]

    assert any(
        str(step.get("uses") or "").startswith("docker/build-push-action@")
        and str((step.get("with") or {}).get("platforms") or "") == "linux/arm64"
        and str((step.get("with") or {}).get("outputs") or "")
        == "type=oci,dest=${{ runner.temp }}/teamwork-agents-arm64.tar"
        for step in publish_steps
    )

    publish_runs = "\n".join(str(step.get("run") or "") for step in publish_steps)
    extract_cmd = (
        'tar -xf "${RUNNER_TEMP}/teamwork-agents-arm64.tar" '
        '-C "${SCAN_DIR}/teamwork-agents-arm64-oci"'
    )
    scan_cmd = "--input /scan/teamwork-agents-arm64-oci"
    assert extract_cmd in publish_runs
    assert scan_cmd in publish_runs
    assert publish_runs.index(extract_cmd) < publish_runs.index(scan_cmd)
    assert "--input /scan/teamwork-agents-arm64.tar" not in publish_runs


def test_ghcr_attest_job_logs_in_before_pushing_to_registry() -> None:
    text = (REPO_ROOT / ".github" / "workflows" / "ghcr.yml").read_text(encoding="utf-8")
    attest_steps = parse_workflow(text)["jobs"]["attest"]["steps"]

    login_idx = next(
        (
            idx
            for idx, step in enumerate(attest_steps)
            if str(step.get("uses") or "").startswith("docker/login-action@")
            and (step.get("with") or {}).get("registry") == "ghcr.io"
            and bool(str((step.get("with") or {}).get("username") or "").strip())
            and bool(str((step.get("with") or {}).get("password") or "").strip())
        ),
        None,
    )
    attest_idx = next(
        (
            idx
            for idx, step in enumerate(attest_steps)
            if str(step.get("uses") or "").startswith("actions/attest-build-provenance@")
            and str((step.get("with") or {}).get("push-to-registry")).lower() == "true"
        ),
        None,
    )

    assert login_idx is not None
    assert attest_idx is not None
    assert login_idx < attest_idx
