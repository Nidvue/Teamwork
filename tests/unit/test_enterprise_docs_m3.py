from __future__ import annotations

import re
from collections.abc import Callable
from pathlib import Path

from teamwork import config, harness

REPO_ROOT = Path(__file__).resolve().parents[2]


def _read(rel: str) -> str:
    return (REPO_ROOT / rel).read_text(encoding="utf-8")


def test_kubernetes_guide_nav_headers_and_content() -> None:
    k8s_path = REPO_ROOT / "docs" / "guide" / "kubernetes.md"
    assert k8s_path.is_file()
    text = k8s_path.read_text(encoding="utf-8")
    h1_lines = [line for line in text.splitlines() if line.startswith("# ")]
    assert len(h1_lines) == 1
    assert "Owner: Release Engineer" in text
    head_before_h2 = text.split("\n## ", 1)[0]
    assert "Related:" in head_before_h2
    for target in (
        "../index.md",
        "enterprise.md",
        "container.md",
        "configuration.md",
        "cli.md",
        "architecture.md",
    ):
        assert f"({target})" in head_before_h2
    for back_rel in (
        "docs/index.md",
        "docs/guide/enterprise.md",
        "docs/guide/container.md",
        "docs/guide/configuration.md",
        "docs/guide/cli.md",
        "docs/guide/architecture.md",
    ):
        back_text = _read(back_rel)
        assert "kubernetes.md)" in back_text

    mkdocs_text = _read("mkdocs.yml")
    assert "guide/kubernetes.md" in mkdocs_text
    assert "(docs/guide/kubernetes.md)" in _read("README.md")
    assert (REPO_ROOT / "README.md").stat().st_size <= 10240

    for required in (
        "teamwork deploy k8s",
        "teamwork deploy helm",
        "10001",
        "readOnlyRootFilesystem",
        "RuntimeDefault",
        "cap_drop: ALL",
        "/healthz",
        "/readyz",
        "READYZ_CACHE_SECONDS",
        '{"error":"stopping"}',
        "PodDisruptionBudget",
        "NetworkPolicy",
        "TEAMWORK_CONTROLPLANE_TOKEN",
        "TEAMWORK_TRUSTED_PROXIES",
        "PostgresStore",
        "TEAMWORK_POSTGRES_DSN",
        "RedisLockBackend",
        "TEAMWORK_REDIS_URL",
        "SQLiteStore",
        "StorageBackend",
        "LockBackend",
        "fencing",
        "teamwork-agents[postgres,redis]",
        "teamwork-agents[enterprise]",
        "<!-- release-consistency: channel-unavailable -->",
        "teamwork capability issue",
        "teamwork capability verify",
        "ROLE_SCOPES",
        "TEAMWORK_CAPABILITY_SECRET",
        "TEAMWORK_ENFORCE_CAPABILITIES",
        "TEAMWORK_LEDGER_KEY_ENV",
        "require_signed_ledger",
        "teamwork ledger resign --old-key-env",
        "teamwork mcp serve",
        "Content-Length",
        "NDJSON",
        "notifications/initialized",
        "teamwork sarif import",
        "costguard",
        "teamwork slo evaluate",
    ):
        assert required in text, f"missing {required!r} in kubernetes.md"


def test_container_guide_fixes() -> None:
    text = _read("docs/guide/container.md")
    assert "0.0.0.0:8765" in text
    assert "127.0.0.1:8765:8765" in text
    assert "${TEAMWORK_IMAGE:-teamwork-agents:local}" in text
    assert "/healthz" in text
    assert "Dockerfile.agent" in text
    assert "USER tw" in text
    assert "--no-fund --no-audit" in text
    assert "(kubernetes.md)" in text


def test_enterprise_guide_fixes() -> None:
    text = _read("docs/guide/enterprise.md")
    assert "no daemon" not in text
    for required in (
        "teamwork daemon",
        "teamwork serve",
        "teamwork deploy",
        "teamwork_requests_total",
        "teamwork_in_flight",
        "teamwork_webhooks_total",
        "teamwork_open_tasks",
        "teamwork_review_queue_unclaimed",
        "teamwork_reviewer_lanes",
        "teamwork_ledger_records_total",
        'severity == "high"',
        "does not emit `slo.remediate.<action>` events on `EventBus`",
        "413",
        "429",
        "503",
        '{"error":"stopping"}',
        "202",
        '"duplicate":true',
        "TEAMWORK_CONTROLPLANE_TOKEN",
        "TEAMWORK_TRUSTED_PROXIES",
        "--skip-git-check",
        "(kubernetes.md)",
    ):
        assert required in text, f"missing {required!r} in enterprise.md"


def test_configuration_and_env_example_fixes() -> None:
    cfg = _read("docs/guide/configuration.md")
    env = _read(".env.example")
    assert "TEAMWORK_CAPABILITY_KEY" not in env
    assert "TEAMWORK_CAPABILITY_SECRET" in env
    assert "TEAMWORK_CAPABILITY_SECRET" in cfg
    for var in (
        "TEAMWORK_LEDGER_KEY_ENV",
        "TEAMWORK_POSTGRES_DSN",
        "TEAMWORK_REDIS_URL",
        "TEAMWORK_CONTROLPLANE_TOKEN",
        "TEAMWORK_TRUSTED_PROXIES",
        "TEAMWORK_ENFORCE_CAPABILITIES",
        "TEAMWORK_SLO_REVIEW_P90_MINUTES",
        "TEAMWORK_SLO_MERGE_STALL_HOURS",
        "TEAMWORK_SLO_REWORK_RATE",
    ):
        assert var in cfg, f"missing {var} in configuration.md"
        assert var in env, f"missing {var} in .env.example"
    for mode in ("`local`", "`container`", "`agent-container`", "`readonly`", "`bwrap`"):
        assert mode in cfg
    assert "one of `local`, `container`, `agent-container`, `readonly`, `bwrap`" in cfg
    normalized_cfg = re.sub(r"\s+", " ", cfg)
    assert normalized_cfg.count("An unsupported policy value is a policy failure") == 1
    assert "teamwork config check" in cfg
    assert "teamwork doctor" in cfg
    assert "(kubernetes.md)" in cfg
    assert "A default `init` never stars" not in cfg
    assert "autostar.py" in cfg


def test_cli_workflow_and_quickstart_fixes() -> None:
    cli = _read("docs/guide/cli.md")
    assert "teamwork db backup --path PATH --dest PATH" in cli
    assert "teamwork db --path PATH backup --dest PATH" in cli
    assert "teamwork db --path PATH restore --src PATH [--force]" in cli
    assert "teamwork db restore --path PATH --src PATH [--force]" in cli
    assert "teamwork deploy k8s" in cli
    assert "teamwork deploy helm" in cli
    assert "autostar.py" in cli
    assert "all 16 roles" in cli
    assert "team-leader" in cli
    assert "Content-Length" in cli
    assert "NDJSON" in cli

    wf = _read("docs/guide/cli-workflow.md")
    assert "is a no-op when `scripts/teamwork.py` is absent" not in wf
    assert "fails closed (`exit 1`) when `scripts/teamwork.py` is absent" in wf

    qs = _read("docs/guide/quickstart.md")
    assert "team-leader" in qs
    assert "Team Leader" in qs
    assert "16 roles" in qs


def test_architecture_ci_features_and_contributing_fixes() -> None:
    arch = _read("docs/guide/architecture.md")
    assert "bundle.py" not in arch
    for mod in (
        "controlplane.py",
        "backends.py",
        "policy.py",
        "capabilities.py",
        "ledgersign.py",
        "mcp.py",
        "daemon.py",
        "deploy.py",
        "sandbox.py",
        "slo.py",
        "otlp.py",
        "federation.py",
        "sarif.py",
        "forge.py",
    ):
        assert mod in arch, f"missing {mod} in architecture.md"

    ci = _read("docs/guide/ci.md")
    assert "continue-on-error" not in ci
    assert "not a gate" not in ci
    assert "19 cells" in ci
    assert "15 Windows `3.13` shards" in ci
    assert "`docs-contract`" in ci
    assert "`container`" in ci
    assert "`R1`..`R10`" in ci

    feat = _read("docs/guide/features.md")
    assert "non-blocking report" not in feat
    assert "mypy src/teamwork" in feat

    contrib = _read("CONTRIBUTING.md")
    assert "deliberately not in it" not in contrib
    assert "blocking gate in CI" in contrib


def test_releases_security_and_index_fixes() -> None:
    rel = _read("docs/releases.md")
    assert "No container image" not in rel
    assert "ghcr.io/nidvue/teamwork" in rel

    sec = _read("SECURITY.md")
    assert "| 1.8.x | Yes |" in sec
    assert "| < 1.8 | No |" in sec
    assert "1.4.x" not in sec

    idx = _read("docs/index.md")
    assert "schema 5" in idx
    assert "schema 2" not in idx
    assert "(guide/enterprise.md)" in idx
    assert "(guide/configuration.md)" in idx
    assert "(guide/kubernetes.md)" in idx


def test_skill_references_and_always_on_budget(cli: Callable[..., int], tmp_path: Path) -> None:
    skill = _read("SKILL.md")
    assert "graph audit" not in skill
    assert "graph baseline" not in skill
    assert "graph --check" in skill
    assert "fifteen roles" not in skill
    assert "sixteen roles" in skill
    assert (REPO_ROOT / "SKILL.md").stat().st_size <= 48343

    assert config.DEFAULT_ALWAYS_ON_BUDGET_KB * 1024 == 106496
    project = tmp_path / "TeamProj"
    assert cli("--project", project, "init", "--roster", "slim", "--no-git") == 0
    roots = [p for p in sorted(project.glob(".pi/*/*/*")) if (p / "Settings.json").is_file()]
    assert len(roots) == 1
    over = harness.over_budget_rows(REPO_ROOT, roots[0])
    assert not over, f"rows over AlwaysOnBudgetKb: {[tuple(row) for row in over]}"

    coord = _read("references/Coordination.md")
    assert "graph audit" not in coord
    assert "graph baseline" not in coord
    assert "graph --check" in coord

    roles = _read("references/Roles.md")
    testing = _read("references/Testing.md")
    assert "`feature` Team Leader" in roles
    assert "| `feature` | Team Leader |" in testing
    assert "system · feature · ui" in testing

    eng = _read("references/Engineering.md")
    assert "never in a\n  multi-line commit body" not in eng
    assert "one-line message" not in eng
    assert re.search(r"No line names a role", eng)

    boot = _read("references/Bootstrap.md")
    assert "tw-ceo-audit-close" in boot
    assert "`ceo-audit-close`" not in boot
