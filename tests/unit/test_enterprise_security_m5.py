"""Unit: M5 Wave 1C security hardening across bundles, policy, grades, capabilities, sandbox, hooks, forge, and TS extensions."""

from __future__ import annotations

import io
import json
import math
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from teamwork import (
    capabilities,
    contribute,
    contribute_consent,
    contribute_export,
    engine,
    forge,
    forgeconfig,
    grades,
    hooks,
    policy,
    sandbox,
)

ROOT = Path(__file__).resolve().parents[2]
BUS_TS = ROOT / "extensions" / "teamwork-bus.ts"
STATUS_EXT_TS = ROOT / "extensions" / "tw-status.ts"
STATUS_PLUGIN_TS = ROOT / "plugins" / "tw-status" / "index.ts"
STATUS_PLUGIN_PKG = ROOT / "plugins" / "tw-status" / "package.json"

CLEAN_DRAFT = {
    "invariant": "A missing check lets a defect pass silently.",
    "trigger": "a guard is absent",
    "check": "the guard is asserted",
    "preconditions": ["a python runtime"],
    "boundary": {
        "empty": "an empty input returns no rows",
        "duplicate": "a repeated call returns the same rows",
        "concurrent": "two writers keep one owner",
        "failure": "a failed call writes nothing",
    },
    "price": "one assertion and no latency",
    "security": "the boundary fails closed",
    "falsifier": "the guard passes a planted defect",
    "observed_in": {"deployments": 3, "domains": ["web"], "stacks": ["python"]},
    "replaces": "none",
    "synthetic_repro": "a synthetic defect is refused",
    "consent": {
        "deployment": "key-abc123",
        "granted_at": "2026-12-03",
        "policy_version": 1,
    },
}


def _node() -> str:
    binary = shutil.which("node")
    if not binary:
        pytest.skip("node is not installed")
    probe = subprocess.run(
        [binary, "--experimental-strip-types", "--no-warnings", "-e", "0"],
        capture_output=True,
        text=True,
    )
    if probe.returncode != 0:
        pytest.skip(f"node cannot strip types: {probe.stderr.strip()[:120]}")
    return binary


def _run_node(script: str, env: dict[str, str] | None = None) -> dict:
    merged = dict(os.environ)
    if env:
        merged.update(env)
    done = subprocess.run(
        [_node(), "--experimental-strip-types", "--no-warnings", "-e", script],
        capture_output=True,
        text=True,
        cwd=ROOT,
        env=merged,
        timeout=30,
    )
    assert done.returncode == 0, done.stderr
    return json.loads(done.stdout)


def test_contribute_consent_principal_actor_and_export_env(
    cli, project: Path, monkeypatch: pytest.MonkeyPatch, capsys
) -> None:
    assert cli("--project", project, "init", "--agents", "ceo,developer-1", "--no-git") == 0
    root = project / engine.TEAM_ROOT_DIR / engine.TEAMS_SUBDIR / engine.team_slug(project)
    pub = project / "dummy.pub"
    sig = project / "dummy.sig"
    payload = project / "dummy.patch"
    pub.write_text("ssh-ed25519 AAAA test\n", encoding="utf-8")
    sig.write_text("sig\n", encoding="utf-8")
    payload.write_bytes(b"data\r\n")
    assert contribute_consent.verify_file(pub, payload, sig, "bad principal") is False
    assert contribute_consent.verify_file(pub, payload, sig, "-flag") is False
    assert contribute_consent.verify_file(pub, payload, sig, "a\nb") is False
    assert payload.read_bytes() == b"data\r\n"

    draft = project / "draft.json"
    vocab = project / "vocab.txt"
    corpus = project / "corpus.txt"
    (root / "Knowledge.md").write_text("# Knowledge\n\nlocal facts\n", encoding="utf-8")
    draft.write_text(json.dumps(CLEAN_DRAFT), encoding="utf-8")
    vocab.write_text("zzz-absent-token\n", encoding="utf-8")
    corpus.write_text("zzz-absent-token\n", encoding="utf-8")
    assert (
        cli(
            "--project",
            project,
            "contribute",
            "propose",
            "--draft",
            draft,
            "--vocab",
            vocab,
            "--upstream-corpus",
            corpus,
        )
        == 0
    )
    mechanism = contribute.validate(CLEAN_DRAFT)["mechanism_id"]
    if shutil.which("ssh-keygen") is not None:
        assert cli("--project", project, "contribute", "keygen") == 0
        assert contribute_consent.approve(root, mechanism, "bad\nactor", "valid reason") == 1
        assert "invalid actor" in capsys.readouterr().err
        assert contribute_consent.revoke(root, mechanism, "withdrawn", by="../evil") == 1
        assert "invalid actor" in capsys.readouterr().err
        assert (
            cli(
                "--project",
                project,
                "contribute",
                "approve",
                mechanism,
                "--by",
                "Owner",
                "--reason",
                "approved",
            )
            == 0
        )
        assert (
            cli(
                "--project",
                project,
                "contribute",
                "revoke",
                mechanism,
                "--by",
                "Owner",
                "--reason",
                "retracted",
            )
            == 0
        )
        revoked = json.loads(contribute_consent.revocation_path(root, mechanism).read_text())
        assert revoked["revoked_by"] == "Owner"

    monkeypatch.setenv("TEAMWORK_LEDGER_KEY", "secret-val")
    monkeypatch.setenv("GEMINI_API_KEY", "gemini-val")
    monkeypatch.setenv("SAFE_CONTRIB_VAR", "keep")
    env = contribute_export.child_env()
    assert "TEAMWORK_LEDGER_KEY" not in env
    assert "GEMINI_API_KEY" not in env
    assert env["SAFE_CONTRIB_VAR"] == "keep"


def test_contribute_cli_accepts_project_flag_after_leaf_verb(cli, project: Path) -> None:
    assert cli("--project", project, "init", "--agents", "ceo,developer-1", "--no-git") == 0
    assert cli("contribute", "audit", "--project", project) == 0


def test_policy_hardening_paths_types_lock_globstar_and_budget(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    pol = policy.load_policy()
    for path in (
        "policy.toml",
        "Policy.toml",
        "src/teamwork/policy.py",
        "src/teamwork/ledgersign.py",
        "src/teamwork/capabilities.py",
        "src/teamwork/sandbox.py",
        "src/teamwork/hooks.py",
        "scripts/privacy_scan.py",
    ):
        assert policy.is_protected_path(pol, path) is True, path

    assert policy._matches_any("docs/a.md", ("docs/**/a.md",)) is True
    assert policy._matches_any("docs/sub/deep/a.md", ("docs/**/a.md",)) is True
    assert policy._matches_any("docsx/a.md", ("docs/**/a.md",)) is False

    org = tmp_path / "org.toml"
    org.write_text(
        '[review_profiles]\nfast = ["docs/**"]\n[security]\nlock_baseline = true\n',
        encoding="utf-8",
    )
    repo = tmp_path / "repo.toml"
    repo.write_text(
        '[review_profiles]\nfast = ["src/**"]\n',
        encoding="utf-8",
    )
    locked = policy.load_policy(org, repo)
    assert locked.fast_paths == ("docs/**",)

    bad_list = tmp_path / "bad_list.toml"
    bad_list.write_text('protected_paths = "SECURITY.md"\n', encoding="utf-8")
    with pytest.raises(ValueError, match="list of strings"):
        policy.load_policy(repo_policy=bad_list)

    bad_section = tmp_path / "bad_section.toml"
    bad_section.write_text('budget = "unlimited"\n', encoding="utf-8")
    with pytest.raises(ValueError, match="TOML table"):
        policy.load_policy(repo_policy=bad_section)

    bad_bool = tmp_path / "bad_bool.toml"
    bad_bool.write_text('[budget]\nhard_stop = "no"\n', encoding="utf-8")
    with pytest.raises(ValueError, match="boolean"):
        policy.load_policy(repo_policy=bad_bool)

    for raw in ("nan", "inf", "-inf", "-1.0"):
        bad_usd = tmp_path / f"bad_usd_{raw}.toml"
        bad_usd.write_text(f"[budget]\nmax_usd_per_milestone = {raw}\n", encoding="utf-8")
        with pytest.raises(ValueError):
            policy.load_policy(repo_policy=bad_usd)

    for value in (math.nan, math.inf, -math.inf, -0.01):
        with pytest.raises(ValueError):
            policy.evaluate_budget(pol, tokens=10, usd=value)
    with pytest.raises(ValueError):
        policy.evaluate_budget(pol, tokens=-1, usd=1.0)

    missing = tmp_path / "does_not_exist.toml"
    monkeypatch.setenv("TEAMWORK_POLICY_ORG", str(missing))
    with pytest.raises(FileNotFoundError):
        policy.load_for(tmp_path)
    monkeypatch.delenv("TEAMWORK_POLICY_ORG", raising=False)
    monkeypatch.setenv("TEAMWORK_POLICY_REPO", str(missing))
    with pytest.raises(FileNotFoundError):
        policy.load_for(tmp_path)


def test_grades_and_capabilities_hardening() -> None:
    ok, why = grades.evidence_supports_pass("pytest -> 3 failed 0 warnings (exit 1)")
    assert ok is False
    assert "failing result" in why

    for path in (
        "policy.toml",
        "Policy.toml",
        "src/teamwork/policy.py",
        "src/teamwork/ledgersign.py",
        "src/teamwork/capabilities.py",
        "src/teamwork/sandbox.py",
        "src/teamwork/hooks.py",
        "scripts/privacy_scan.py",
    ):
        assert grades.undo_class([(path, 1, 0)])[0] == "closed", path

    assert grades.undo_class([(r"docs\Team\Architecture.md", 1, 0)])[0] == "evidence"

    assert capabilities.MAX_TTL_SECONDS == 86400
    assert (
        capabilities.issue_token("sec", ["code:write"], "dev-1", ttl_seconds=86401, now=100) == ""
    )
    assert (
        capabilities.issue_token("sec", ["code:write"], "dev-1", ttl_seconds=math.inf, now=100)  # type: ignore[arg-type]
        == ""
    )
    assert (
        capabilities.issue_token("sec", ["code:write"], "dev-1", ttl_seconds=math.nan, now=100)  # type: ignore[arg-type]
        == ""
    )
    tok = capabilities.issue_token(
        "sec", ["code:write"], "dev-1", ttl_seconds=60, now=100, team="alpha"
    )
    assert tok
    assert capabilities.verify_token("sec", tok, "code:write", now=120, team="alpha")["ok"] is True
    wrong = capabilities.verify_token("sec", tok, "code:write", now=120, team="beta")
    assert wrong["ok"] is False and wrong["reason"] == "team_mismatch"
    unbound = capabilities.verify_token("sec", tok, "code:write", now=120)
    assert unbound["ok"] is False and unbound["reason"] == "team_mismatch"


def test_sandbox_env_bwrap_apple_pipe_and_cli_hardening(
    cli, project: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys
) -> None:
    for var in (
        "TEAMWORK_LEDGER_SIGN_KEY",
        "TEAMWORK_CAPABILITY_SECRET",
        "GEMINI_API_KEY",
        "MISTRAL_API_KEY",
        "COHERE_API_KEY",
        "XAI_API_KEY",
        "GROQ_API_KEY",
        "HF_TOKEN",
        "CLOUDFLARE_API_KEY",
        "STRIPE_KEY",
        "SENTRY_DSN",
        "SLACK_WEBHOOK",
        "CUSTOM_AUTH",
        "APP_SIGNING_KEY",
        "TLS_CERT",
        "HTTP_BEARER",
    ):
        assert var not in sandbox.scrub_env({var: "sensitive", "OK_VAR": "1"}), var

    bwrap_launcher = sandbox.launcher_for_mode("bwrap")
    assert isinstance(bwrap_launcher, sandbox.SandboxLauncher)
    assert bwrap_launcher.die_with_parent is True

    wt = tmp_path / "wt"
    st = tmp_path / "st"
    wt.mkdir()
    st.mkdir()
    plan = sandbox.build_bwrap_argv(
        wt,
        st,
        ["true"],
        {"PATH": "/opt/container/bin:/host/only/bin:/usr/bin"},
        ro_binds=[("/host/only", "/opt/container")],
    )
    assert "/opt/container/bin" in plan.env["PATH"]
    assert "/host/only/bin" not in plan.env["PATH"]

    with pytest.raises(ValueError, match="invalid mount path"):
        sandbox.build_container_argv(
            "apple-container", wt, st, "img", ["true"], {}, ro_binds=[("/tmp/a:b", "/ro")]
        )
    with pytest.raises(ValueError, match="invalid mount path"):
        sandbox.build_container_argv(
            "apple-container", wt, st, "img", ["true"], {}, rw_binds=[("/tmp/ok", "/rw:bad")]
        )

    launcher = sandbox.SandboxLauncher(sandbox_mode="local", state=st)
    launcher.start(
        "bigout",
        [
            sys.executable,
            "-c",
            "import sys; sys.stdout.write('x' * 200000); sys.stderr.write('e' * 100000)",
        ],
        wt,
        {},
        timeout_seconds=10.0,
    )
    proc = launcher._procs["bigout"]
    assert proc.wait(timeout=10) == 0
    assert launcher.stop("bigout") is True
    assert (st / "bigout.log").stat().st_size == 300000

    monkeypatch.setattr(sandbox, "run_bootstrap", lambda _plan: {"ok": True, "results": []})
    assert engine.main(["sandbox", "bootstrap", "--backend", "podman", "--yes", "--json"]) == 0
    out = capsys.readouterr().out
    assert len(out.strip().splitlines()) == 1
    combined = json.loads(out)
    assert combined["backend"] == "podman" and combined["ok"] is True

    assert cli("--project", project, "init", "--agents", "ceo,developer-1", "--no-git") == 0
    assert cli("sandbox", "probe", "--project", project, "--json") in (0, 2)


def test_hooks_fail_closed_on_missing_scanner_and_stdin_error(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(engine, "_privacy_scan", lambda: None)
    with pytest.raises(RuntimeError, match="privacy_scan.py is missing"):
        hooks.staged_privacy_findings(tmp_path)

    class BrokenStdin(io.StringIO):
        def isatty(self) -> bool:
            return False

        def __iter__(self):
            raise OSError("boom")

    monkeypatch.setattr(sys, "stdin", BrokenStdin())
    with pytest.raises(RuntimeError, match="cannot read pre-push refspecs"):
        hooks.pushed_refspecs()


def test_forge_and_forgeconfig_hardening(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    assert forge._extract_remote_host("https://-evil.example.com/o/r.git") == ""
    assert forge._extract_remote_host("https://ghes.corp.local:8443/o/r.git") == (
        "ghes.corp.local:8443"
    )
    assert forge._extract_remote_host("ssh://git@ghes.example.org:2222/o/r.git") == (
        "ghes.example.org"
    )
    assert isinstance(
        forge.detect_forge_from_url("https://gitlab.visualstudio.com/proj/_git/repo"),
        forge.AzureDevOpsForgeAdapter,
    )
    assert isinstance(
        forge.detect_forge_from_url("https://bitbucket.codeberg.org/org/repo.git"),
        forge.GiteaForgeAdapter,
    )

    def _fake_remote(argv, **kwargs):
        return subprocess.CompletedProcess(argv, 0, "https://git.corp.local:8443/o/r.git\n", "")

    monkeypatch.setattr(forgeconfig.subprocess, "run", _fake_remote)
    gl_override = forgeconfig.select_forge(tmp_path, "gitlab")
    assert isinstance(gl_override, forge.GitLabForgeAdapter)
    assert gl_override.host == "git.corp.local:8443"
    gitea_override = forgeconfig.select_forge_extended(tmp_path, "gitea")
    assert isinstance(gitea_override, forge.GiteaForgeAdapter)
    assert gitea_override.host == "git.corp.local:8443"

    gl_calls: list[list[str]] = []

    def _fake_gl(argv, cwd, **kwargs):
        gl_calls.append(list(argv))
        p1 = json.dumps([{"name": "build", "status": "success"}])
        p2 = json.dumps([{"name": "test", "status": "failed"}])
        return subprocess.CompletedProcess(argv, 0, p1 + "\n" + p2, "")

    monkeypatch.setattr(forge, "_run", _fake_gl)
    assert forge.GitLabForgeAdapter().check_status(tmp_path, "abc") == {
        "build": "success",
        "test": "failed",
    }
    assert "--paginate" in gl_calls[0]

    tea_calls: list[list[str]] = []

    def _fake_tea(argv, cwd, **kwargs):
        tea_calls.append(list(argv))
        if argv[:2] == ["git", "remote"]:
            return subprocess.CompletedProcess(
                argv, 0, "https://gitea.corp.local/acme/service.git\n", ""
            )
        return subprocess.CompletedProcess(
            argv,
            0,
            json.dumps(
                [
                    {"full_name": "acme/other", "default_branch": "wrong"},
                    {"full_name": "acme/service", "default_branch": "trunk"},
                ]
            ),
            "",
        )

    monkeypatch.setattr(forge, "_run", _fake_tea)
    assert forge.GiteaForgeAdapter("gitea.corp.local").default_branch(tmp_path) == "trunk"
    assert tea_calls[1] == ["tea", "repos", "acme/service", "--output", "json"]


def test_typescript_bus_claims_and_status_plugin_guards(tmp_path: Path) -> None:
    pkg = json.loads(STATUS_PLUGIN_PKG.read_text(encoding="utf-8"))
    assert pkg["version"] == "1.8.4"
    assert pkg["engines"] == {"node": ">=20"}

    project = tmp_path / "proj"
    team = project / ".pi" / "Teamwork" / "Teams" / "Alpha"
    bus = project / ".pi" / "Teamwork" / "Bus"
    claims_dir = bus / "claims"
    src_dir = project / "src"
    claims_dir.mkdir(parents=True)
    src_dir.mkdir(parents=True)
    (src_dir / "a.py").write_text("x = 1\n", encoding="utf-8")
    (project / "src2").mkdir()
    (project / "src2" / "a.py").write_text("y = 2\n", encoding="utf-8")
    future_ts = 4_000_000_000
    (claims_dir / "C-0001.json").write_text(
        json.dumps(
            {
                "id": "C-0001",
                "kind": "path",
                "value": "src",
                "by": "Developer-1",
                "expires_ts": future_ts,
            }
        ),
        encoding="utf-8",
    )
    (claims_dir / "C-0002.json").write_text(
        json.dumps(
            {
                "id": "C-0002",
                "kind": "path",
                "value": "bad-expiry.py",
                "by": "Other",
                "expires": "not-a-timestamp",
            }
        ),
        encoding="utf-8",
    )
    sess_dir = bus / "session-s1"
    sess_dir.mkdir(parents=True)
    (sess_dir / "M-0001.json").write_text(
        json.dumps({"id": "M-0001", "state": "pending"}), encoding="utf-8"
    )
    bus_script = f"""
import assert from "node:assert/strict";
const mod = await import({json.dumps(BUS_TS.as_uri())});
const root = mod.projectRoot({json.dumps(str(project))}, {{ TEAMWORK_ROOT: {json.dumps(str(team))} }});
assert.equal(root, {json.dumps(str(project.resolve()))});
assert.equal(mod.busRoot(root, {{}}), {json.dumps(str((project / ".pi" / "Teamwork" / "Bus").resolve()))});
assert.equal(mod.live({{ expires: "not-a-timestamp" }}, 1000, true), false);
assert.equal(mod.live({{ expires_ts: Number.NaN }}, 1000, true), false);
assert.equal(mod.live({{}}, 1000, true), false);
const hitChild = mod.holder({json.dumps(str(bus))}, {json.dumps(str(src_dir / "a.py"))}, "", 1000, {{ TEAMWORK_AGENT: "Other" }}, root);
assert.equal(hitChild?.id, "C-0001");
const missSibling = mod.holder({json.dumps(str(bus))}, {json.dumps(str(project / "src2" / "a.py"))}, "", 1000, {{ TEAMWORK_AGENT: "Other" }}, root);
assert.equal(missSibling, null);
const skipSelf = mod.holder({json.dumps(str(bus))}, {json.dumps(str(src_dir / "a.py"))}, "", 1000, {{ TEAMWORK_AGENT: "developer-1" }}, root);
assert.equal(skipSelf, null);
const skipBadExpiry = mod.holder({json.dumps(str(bus))}, {json.dumps(str(project / "bad-expiry.py"))}, "", 1000, {{ TEAMWORK_AGENT: "Someone" }}, root);
assert.equal(skipBadExpiry, null);
mod.take({json.dumps(str(bus))}, [{{ key: "session:s1", id: "../escape" }}, {{ key: "session:s1", id: "M-0001" }}], "s1");
console.log(JSON.stringify({{ ok: true }}));
"""
    assert _run_node(bus_script)["ok"] is True
    assert json.loads((sess_dir / "M-0001.json").read_text())["state"] == "taken"

    plugin_script = f"""
const mod = await import({json.dumps(STATUS_PLUGIN_TS.as_uri())});
let calls = 0;
let pendingCb = null;
let updates = [];
let scheduledFn = null;
const def = mod.defineStatusPlugin(
  () => ({{ element: () => null, update: (lines) => updates.push(lines) }}),
  {{
    engine: {{ python: "python3", engine: "scripts/teamwork.py", project: "/p" }},
    env: {{ TEAMWORK_AGENT_HOST: "opencode" }},
    exec: (_f, _a, opts, cb) => {{
      calls += 1;
      if (!opts.windowsHide) throw new Error("missing windowsHide");
      pendingCb = cb;
      return {{}};
    }},
    schedule: (fn) => {{ scheduledFn = fn; return "t"; }},
    cancel: () => {{}},
  }},
);
const cleanup = def.setup({{ ui: {{ slot: () => () => {{}} }} }});
scheduledFn();
const callsWhileInFlight = calls;
cleanup();
const updatesAtCleanup = updates.length;
pendingCb(null, JSON.stringify({{ schema: 5, instances: [], lanes: [], counts: {{}} }}), "");
await new Promise((r) => setImmediate(r));
console.log(JSON.stringify({{ callsWhileInFlight, updatesAfterCleanup: updates.length - updatesAtCleanup }}));
"""
    plugin_res = _run_node(plugin_script)
    assert plugin_res == {"callsWhileInFlight": 1, "updatesAfterCleanup": 0}

    ext_source = STATUS_EXT_TS.read_text(encoding="utf-8")
    assert "windowsHide: true" in ext_source
    assert 'process.platform === "win32" ? "python" : "python3"' in ext_source
    assert "let inFlight = false;" in ext_source
    assert "let disposed = false;" in ext_source
    plugin_source = STATUS_PLUGIN_TS.read_text(encoding="utf-8")
    assert "project: teamDir(process.cwd())" in plugin_source
