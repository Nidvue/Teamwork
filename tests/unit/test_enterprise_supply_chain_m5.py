"""Unit: M5 Wave 2A script hardening, packaging, container, and workflow contracts."""

from __future__ import annotations

import importlib.util
import io
import json
import os
import subprocess
import sys
import urllib.error
import urllib.request
from http.client import HTTPMessage
from pathlib import Path
from types import ModuleType

import pytest
from workflow_yaml import parse_workflow

REPO_ROOT = Path(__file__).resolve().parents[2]
requires_symlinks = pytest.mark.skipif(
    os.name == "nt",
    reason="Windows symlink creation requires Developer Mode or elevated privileges",
)


def _load_script(name: str, filename: str) -> ModuleType:
    spec = importlib.util.spec_from_file_location(name, REPO_ROOT / "scripts" / filename)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


def _high_entropy_sample() -> str:
    parts = ("Ab9x", "K2mP", "q7Rz", "W4nL", "v8Yc", "T3jF", "d6Hs", "N5gQ", "p1Mb", "Z0wE")
    return "".join(parts)


def test_privacy_scan_detects_high_entropy_tokens_in_url_query_and_fragment() -> None:
    ps = _load_script("m5_privacy_scan", "privacy_scan.py")
    token = _high_entropy_sample()

    query_line = f"https://hooks.example.test/callback?token={token}"
    fragment_line = f"https://hooks.example.test/callback#access={token}"
    path_line = f"https://hooks.example.test/items/{token}"

    assert ps._looks_like_secret(token, query_line, query_line.index(token)) is True
    assert ps._looks_like_secret(token, fragment_line, fragment_line.index(token)) is True
    assert ps._looks_like_secret(token, path_line, path_line.index(token)) is False


@requires_symlinks
def test_privacy_scan_tree_skips_symlinks_without_reading_targets(tmp_path: Path) -> None:
    ps = _load_script("m5_privacy_scan", "privacy_scan.py")
    repo = tmp_path / "repo"
    repo.mkdir()
    subprocess.run(["git", "init", "-q", "-b", "main"], cwd=repo, check=True)
    outside = tmp_path / "outside.txt"
    key_name = "".join(("TO", "KEN"))
    outside.write_text(f"{key_name}={_high_entropy_sample()}\n", encoding="utf-8")
    link = repo / "linked.txt"
    try:
        link.symlink_to(outside)
    except OSError:
        pytest.skip("symlinks unavailable on this host")
    broken = repo / "broken.txt"
    broken.symlink_to(tmp_path / "missing.txt")
    (repo / "normal.txt").write_text("hello\n", encoding="utf-8")
    subprocess.run(["git", "add", "."], cwd=repo, check=True)

    watermark = {"version": "v", "files": {"linked.txt": {"path": "linked.txt"}}}
    findings = ps.scan_tree(repo, [], watermark=watermark)

    assert findings == []
    assert "linked.txt" not in watermark["files"]


def test_release_consistency_github_host_and_redirect_handler() -> None:
    crc = _load_script("m5_crc", "check_release_consistency.py")

    assert crc._is_github_host("https://api.github.com/repos/Nidvue/Teamwork/releases") is True
    assert crc._is_github_host("http://api.github.com/repos/Nidvue/Teamwork/releases") is False
    assert crc._is_github_host("https://github.com/Nidvue/Teamwork") is False
    assert crc._is_github_host("https://evil.github.com/repos/Nidvue/Teamwork") is False
    assert crc._is_github_host("https://api.github.com.evil.test/x") is False

    handler = crc._SafeRedirectHandler()
    auth_val = " ".join(("Bearer", "fake", "token"))
    cookie_val = "=".join(("sid", "fake"))
    req = urllib.request.Request(
        "https://api.github.com/repos/Nidvue/Teamwork/releases",
        headers={"Authorization": auth_val, "Cookie": cookie_val},
    )
    req.add_unredirected_header("Authorization", auth_val)
    msg = HTTPMessage()

    with pytest.raises(urllib.error.URLError, match="non-https"):
        handler.redirect_request(
            req, io.BytesIO(b""), 302, "Found", msg, "http://api.github.com/next"
        )
    with pytest.raises(urllib.error.URLError, match="non-https"):
        handler.redirect_request(req, io.BytesIO(b""), 302, "Found", msg, "file:///etc/passwd")

    cross = handler.redirect_request(
        req, io.BytesIO(b""), 302, "Found", msg, "https://objects.example.test/archive"
    )
    assert cross is not None
    assert not any(k.lower() in ("authorization", "cookie") for k in cross.headers)
    assert not any(k.lower() in ("authorization", "cookie") for k in cross.unredirected_hdrs)

    same = handler.redirect_request(
        req, io.BytesIO(b""), 302, "Found", msg, "https://api.github.com:443/next"
    )
    assert same is not None
    assert same.get_header("Authorization") == auth_val


def test_release_consistency_validates_npm_tarball_urls(tmp_path: Path) -> None:
    crc = _load_script("m5_crc", "check_release_consistency.py")

    assert crc._is_valid_npm_tarball_url("https://registry.npmjs.org/@nidvue/teamwork/-/x.tgz")
    assert crc._is_valid_npm_tarball_url("https://cdn.npmjs.org/@nidvue/teamwork/-/x.tgz")
    assert not crc._is_valid_npm_tarball_url("http://registry.npmjs.org/@nidvue/teamwork/-/x.tgz")
    assert not crc._is_valid_npm_tarball_url("https://evil.example.test/x.tgz")
    assert not crc._is_valid_npm_tarball_url("https://not-npmjs.org/x.tgz")

    repo = tmp_path / "repo"
    repo.mkdir()
    subprocess.run(["git", "init", "-q", "-b", "main"], cwd=repo, check=True)
    subprocess.run(
        [
            "git",
            "-c",
            "user.name=T",
            "-c",
            "user.email=t@example.com",
            "commit",
            "-q",
            "--allow-empty",
            "-m",
            "init",
        ],
        cwd=repo,
        check=True,
    )
    called: list[str] = []

    def fetch(_url: str) -> dict:
        return {
            "versions": {"1.0.0": {"dist": {"tarball": "https://evil.example.test/teamwork.tgz"}}}
        }

    def fetch_bytes(url: str) -> bytes:
        called.append(url)
        return b""

    result = crc.rule_r3_npm_payloads(repo, fetch=fetch, fetch_bytes=fetch_bytes)
    assert result.status == "DRIFT"
    assert called == []
    assert any("rejected" in finding for finding in result.findings)


def test_ci_history_encodes_tag_validates_repo_and_escapes_markdown_table(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    cih = _load_script("m5_ci_history", "ci_history.py")

    seen: list[str] = []

    def fake_gh_json(path: str, **_kwargs):
        seen.append(path)
        return {"content": ""}

    monkeypatch.setattr(cih, "_gh_json", fake_gh_json)
    cih._gh_version("Nidvue/Teamwork", "v1.0.0+rc/1?x=2")
    assert seen == [
        "repos/Nidvue/Teamwork/contents/src/teamwork/version.py?ref=v1.0.0%2Brc%2F1%3Fx%3D2"
    ]

    for bad in ("", "noslash", "a/b/c", "../repo", "owner/..", "owner/repo?x=1"):
        assert cih.main(["--repo", bad]) == 2

    lines = cih._table(["col|1"], [["a|b\nc\r\nd"]])
    assert lines[0] == "| col\\|1 |"
    assert lines[2] == "| a\\|b<br>c<br>d |"


def test_build_pi_package_stamps_plugin_version(tmp_path: Path) -> None:
    pkg_script = _load_script("m5_build_pi_package", "build_pi_package.py")
    out = tmp_path / "dist"
    assert pkg_script.main(["--out", str(out)]) == 0
    ver = pkg_script.version()
    plugin_manifest = out / "@nidvue" / "teamwork" / "plugins" / "tw-status" / "package.json"
    assert json.loads(plugin_manifest.read_text(encoding="utf-8"))["version"] == ver


def test_ablation_uses_mkdtemp_with_cleanup() -> None:
    ablation = _load_script("m5_ablation", "ablation.py")
    assert not hasattr(ablation, "WORKTREES")
    temp_dir = ablation._worktrees_dir()
    try:
        assert temp_dir.is_dir()
        assert temp_dir.name.startswith("teamwork-ablation-")
    finally:
        ablation._cleanup_worktrees()
    assert not temp_dir.exists()


def test_ci_scope_triggers_full_suite_for_security_modules() -> None:
    scope = _load_script("m5_ci_scope", "ci_scope.py")
    for rel in ("src/teamwork/policy.py", "src/teamwork/grades.py", "src/teamwork/sandbox.py"):
        assert rel in scope.FULL_SUITE_TRIGGERS
        assert scope.select_tests([rel], REPO_ROOT) == ("tests",)


def test_containers_and_compose_hardening_contract() -> None:
    dockerfile = (REPO_ROOT / "Dockerfile").read_text(encoding="utf-8")
    assert "COPY . ." not in dockerfile
    assert "USER tw" in dockerfile
    assert "COPY src ./src" in dockerfile

    ignore = set((REPO_ROOT / ".dockerignore").read_text(encoding="utf-8").splitlines())
    for required in (
        ".git/",
        ".tw/",
        ".pi/",
        ".env",
        ".env.*",
        "Scratch/",
        "*.pfx",
        "auth.json",
        "tests/",
        "docs/",
    ):
        assert required in ignore

    compose = (REPO_ROOT / "docker-compose.yml").read_text(encoding="utf-8")
    assert "/healthz" in compose
    assert "/srv/teamwork/project" in compose
    assert "--project" in compose
    assert "TEAMWORK_ROOT=/srv/teamwork/.tw/Teams/Teamwork" in compose


def test_workflows_supply_chain_and_trivy_oci_contract() -> None:
    import tomllib

    pyproject = tomllib.loads((REPO_ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    extras = pyproject["project"]["optional-dependencies"]
    assert extras["postgres"] == ["psycopg[binary]>=3,<4"]
    assert extras["redis"] == ["redis>=5,<7"]

    ci = parse_workflow((REPO_ROOT / ".github/workflows/ci.yml").read_text(encoding="utf-8"))
    mac_row = next(
        row
        for row in ci["jobs"]["test"]["strategy"]["matrix"]["include"]
        if row.get("os") == "macos-latest"
    )
    assert "tests/integration/test_p19_controlplane.py" in str(mac_row.get("paths") or "")

    container_steps = ci["jobs"]["container"]["steps"]
    container_runs = "\n".join(str(step.get("run") or "") for step in container_steps)
    assert "Dockerfile.agent" in container_runs
    assert "opencode --version" in container_runs
    assert "teamwork --version" in container_runs
    assert "/var/run/docker.sock" not in container_runs
    assert "docker save -o" in container_runs
    assert "--input /scan/" in container_runs

    typecheck_runs = "\n".join(str(s.get("run") or "") for s in ci["jobs"]["typecheck"]["steps"])
    assert "mypy src/teamwork scripts" in typecheck_runs

    ci_docs_setup = next(
        s for s in ci["jobs"]["docs"]["steps"] if "setup-python" in str(s.get("uses") or "")
    )
    assert "pyproject.toml" in str(ci_docs_setup["with"]["cache-dependency-path"])
    assert "docs/requirements.txt" in str(ci_docs_setup["with"]["cache-dependency-path"])

    ghcr = parse_workflow((REPO_ROOT / ".github/workflows/ghcr.yml").read_text(encoding="utf-8"))
    publish = ghcr["jobs"]["publish"]
    perms = publish["permissions"]
    assert "attestations" not in perms
    assert "id-token" not in perms
    publish_runs = "\n".join(str(step.get("run") or "") for step in publish["steps"])
    assert "^v[0-9]+\\.[0-9]+\\.[0-9]+$" in publish_runs
    assert "src/teamwork/version.py" in publish_runs
    assert "sort -V | tail -n 1" in publish_runs
    assert (
        "scripts/privacy_scan.py --tree --history --allow .github/privacy-allow.txt" in publish_runs
    )

    docs = parse_workflow((REPO_ROOT / ".github/workflows/docs.yml").read_text(encoding="utf-8"))
    assert "workflow_dispatch" in docs["on"]
    docs_setup = next(
        s for s in docs["jobs"]["check"]["steps"] if "setup-python" in str(s.get("uses") or "")
    )
    assert "pyproject.toml" in str(docs_setup["with"]["cache-dependency-path"])
    assert "docs/requirements.txt" in str(docs_setup["with"]["cache-dependency-path"])
