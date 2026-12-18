"""Unit: M3 security, policy, capability, sandbox, forge, git, grading, and concurrency hardening."""

from __future__ import annotations

import json
import os
import shlex
import signal
import stat
import subprocess
import sys
import threading
from pathlib import Path
from types import SimpleNamespace

import pytest

from teamwork import (
    capabilities,
    config,
    engine,
    forge,
    forgeconfig,
    gitutil,
    grades,
    lanerun,
    lanes,
    ledgersign,
    policy,
    records,
    sandbox,
)


def _git(repo: Path, *args: str) -> str:
    env = dict(os.environ)
    env.update(
        {
            "GIT_AUTHOR_NAME": "Test",
            "GIT_AUTHOR_EMAIL": "test@example.com",
            "GIT_COMMITTER_NAME": "Test",
            "GIT_COMMITTER_EMAIL": "test@example.com",
        }
    )
    res = subprocess.run(
        ["git", "-C", str(repo), *args],
        capture_output=True,
        text=True,
        env=env,
        check=False,
    )
    assert res.returncode == 0, res.stderr
    return res.stdout


def test_ledgersign_verify_chain_require_signed() -> None:
    secret = b"m3-ledger-secret"
    signed = ledgersign.sign_line('{"n":1}', secret)
    assert ledgersign.verify_chain(["legacy", {"payload": "legacy"}, signed], secret)["ok"] is True

    bad_str = ledgersign.verify_chain(["legacy", signed], secret, require_signed=True)
    assert bad_str == {"ok": False, "count": 2, "first_bad": 0}

    bad_dict = ledgersign.verify_chain(
        [signed, {"payload": "stripped"}], secret, require_signed=True
    )
    assert bad_dict == {"ok": False, "count": 2, "first_bad": 1}

    assert ledgersign.verify_chain([signed], secret, require_signed=True)["ok"] is True


def test_signed_ledger_permissions_completeness_and_resign_old_key(
    cli, project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("TEAMWORK_LEDGER_KEY_ENV", "M3_KEY_NEW")
    monkeypatch.setenv("M3_KEY_OLD", "old-key-material")
    monkeypatch.setenv("M3_KEY_NEW", "old-key-material")
    assert (
        cli("--project", project, "init", "--agents", "ceo,developer-1,reviewer-1", "--no-git") == 0
    )
    root = (
        project / engine.TEAM_ROOT_DIR / engine.TEAMS_SUBDIR / engine.team_slug(project)
    ).resolve()
    sig_path = engine.ledger_signatures_path(root)
    assert sig_path.is_file()
    if os.name != "nt":
        assert stat.S_IMODE(sig_path.stat().st_mode) == 0o600

    key = b"old-key-material"
    assert engine._verify_signed_ledger(root, key, require_all=True) == []

    monkeypatch.delenv("M3_KEY_NEW")
    engine.ledger_append(root, "task.add", "Developer-1", "T-0001", "unsigned line")
    monkeypatch.setenv("M3_KEY_NEW", "old-key-material")
    assert engine._verify_signed_ledger(root, key, require_all=False) == []
    mismatch = engine._verify_signed_ledger(root, key, require_all=True)
    assert mismatch and "count mismatch" in mismatch[0]

    (project / "policy.toml").write_text(
        "[security]\nrequire_signed_ledger = true\n", encoding="utf-8"
    )
    assert engine.ledger_verify(root, _locked=True)

    saved_sig = sig_path.read_bytes()
    sig_path.write_text("", encoding="utf-8")
    empty_problems = engine._verify_signed_ledger(root, key, require_all=True)
    assert empty_problems and "empty" in empty_problems[0]
    sig_path.write_bytes(saved_sig)

    (project / "policy.toml").unlink()
    monkeypatch.setenv("TEAMWORK_LEDGER_KEY_ENV", "M3_KEY_OLD")
    root2 = project / "clean_rot"
    assert (
        cli("--project", root2, "init", "--agents", "ceo,developer-1,reviewer-1", "--no-git") == 0
    )
    r2 = (root2 / engine.TEAM_ROOT_DIR / engine.TEAMS_SUBDIR / engine.team_slug(root2)).resolve()
    monkeypatch.setenv("M3_KEY_NEW", "new-key-material")
    monkeypatch.setenv("TEAMWORK_LEDGER_KEY_ENV", "M3_KEY_NEW")
    monkeypatch.setenv("M3_KEY_WRONG", "wrong-key")

    before = engine.ledger_signatures_path(r2).read_bytes()
    assert cli("--project", root2, "ledger", "resign", "--old-key-env", "M3_KEY_WRONG") != 0
    assert engine.ledger_signatures_path(r2).read_bytes() == before
    assert cli("--project", root2, "ledger", "resign", "--old-key-env", "M3_MISSING_VAR") != 0
    assert engine.ledger_signatures_path(r2).read_bytes() == before
    assert cli("--project", root2, "ledger", "resign", "--old-key-env", "M3_KEY_OLD") == 0
    engine.ledger_append(r2, "task.add", "Developer-1", "T-0001", "second line")
    assert engine._verify_signed_ledger(r2, b"new-key-material", require_all=True) == []
    r2_sig = engine.ledger_signatures_path(r2)
    r2_lines = r2_sig.read_text(encoding="utf-8").splitlines()
    assert len(r2_lines) >= 2
    r2_sig.write_text("\n".join(reversed(r2_lines)) + "\n", encoding="utf-8")
    order_problems = engine._verify_signed_ledger(r2, b"new-key-material", require_all=True)
    assert order_problems and "order mismatch" in order_problems[0]


def test_org_policy_applies_without_repo_toml_and_never_weakens(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    for var in ("TEAMWORK_LEDGER_KEY_ENV", "TEAMWORK_POLICY_REPO", "TEAMWORK_POLICY"):
        monkeypatch.delenv(var, raising=False)
    proj = tmp_path / "proj"
    proj.mkdir()
    assert policy.has_active_policy(proj) is False

    org = tmp_path / "org.toml"
    org.write_text(
        'protected_paths = [".github/workflows/**", "secrets/**"]\n'
        "[budget]\nmax_tokens_per_task = 100000\nmax_usd_per_milestone = 10.0\nhard_stop = true\n"
        '[security]\nrequire_signed_ledger = true\nsandbox_mode = "container"\n',
        encoding="utf-8",
    )
    monkeypatch.setenv("TEAMWORK_POLICY_ORG", str(org))
    assert policy.has_active_policy(proj) is True

    root = proj / engine.TEAM_ROOT_DIR / engine.TEAMS_SUBDIR / "Proj"
    root.mkdir(parents=True)
    (root / engine.F_SETTINGS).write_text('{"TeamId": "t"}\n', encoding="utf-8")
    engine.ledger_append(root, "task.add", "Developer-1", "T-0001", "seed")
    assert any("TEAMWORK_LEDGER_KEY_ENV" in p for p in engine.ledger_verify(root))

    monkeypatch.setattr(engine, "_undo_entries", lambda *a, **k: [("secrets/key.pem", 1, 0, False)])
    cls, why = engine._task_undo_class(root, proj, {"id": "T-0001", "branch": "feat/x"})
    assert cls == "closed" and "policy protected path" in why
    pf = engine._preflight_undo(root, proj, "main", "feat/x", {"id": "T-0001"})
    assert pf is not None and pf.status == engine.PREFLIGHT_FAIL

    monkeypatch.setattr(engine, "is_git_repo", lambda p: True)
    monkeypatch.setattr(engine, "branch_exists", lambda p, b: True)
    monkeypatch.setattr(
        engine,
        "run_git",
        lambda p, *a, **k: SimpleNamespace(returncode=0, stdout="docs/readme.md\n"),
    )
    prof, src = engine.review_profile_for(root, "developer", {"branch": "feat/x"})
    assert prof == "fast" and "organization policy" in src

    repo = tmp_path / "repo.toml"
    repo.write_text(
        'protected_paths = ["infra/**"]\n'
        "[budget]\nmax_tokens_per_task = 999999\nmax_usd_per_milestone = 50.0\nhard_stop = false\n"
        '[security]\nrequire_signed_ledger = false\nsandbox_mode = "local"\n',
        encoding="utf-8",
    )
    merged = policy.load_policy(org, repo)
    assert set(merged.protected_paths) >= {".github/workflows/**", "secrets/**", "infra/**"}
    assert merged.hard_stop is True
    assert merged.require_signed_ledger is True
    assert merged.sandbox_mode == "container"
    assert merged.max_usd_per_milestone == 50.0

    locked_org = tmp_path / "org_locked.toml"
    locked_org.write_text(
        "[budget]\nenforce_org_ceilings = true\nmax_tokens_per_task = 100000\n"
        "max_usd_per_milestone = 10.0\n",
        encoding="utf-8",
    )
    clamped = policy.load_policy(locked_org, repo)
    assert clamped.max_tokens_per_task == 100000
    assert clamped.max_usd_per_milestone == 10.0

    repo_bad_cap = tmp_path / "repo_zero.toml"
    repo_bad_cap.write_text(
        "[budget]\nmax_tokens_per_task = 0\nmax_usd_per_milestone = -5.0\n", encoding="utf-8"
    )
    clamped_zero = policy.load_policy(locked_org, repo_bad_cap)
    assert clamped_zero.max_tokens_per_task == 100000
    assert clamped_zero.max_usd_per_milestone == 10.0

    sec_locked = tmp_path / "org_sec_locked.toml"
    sec_locked.write_text(
        '[security]\nlock_baseline = true\nsandbox_mode = "agent-container"\n'
        "[budget]\nmax_tokens_per_task = 80000\nmax_usd_per_milestone = 12.0\n",
        encoding="utf-8",
    )
    repo_bwrap = tmp_path / "repo_bwrap.toml"
    repo_bwrap.write_text(
        '[security]\nsandbox_mode = "bwrap"\n[budget]\nmax_usd_per_milestone = 25.0\n',
        encoding="utf-8",
    )
    strong = policy.load_policy(sec_locked, repo_bwrap)
    assert strong.sandbox_mode == "agent-container"
    assert strong.max_usd_per_milestone == 12.0

    repo_invalid = tmp_path / "repo_invalid.toml"
    repo_invalid.write_text('[security]\nsandbox_mode = "bogus"\n', encoding="utf-8")
    with pytest.raises(ValueError, match="sandbox_mode"):
        policy.load_policy(sec_locked, repo_invalid)


def test_policy_path_normalization_blocks_dotdot_and_root_escape() -> None:
    pol = policy.load_policy()
    assert policy.is_protected_path(pol, "docs/../pyproject.toml") is True
    assert policy.is_protected_path(pol, "docs\\..\\pyproject.toml") is True
    assert policy.is_protected_path(pol, "../../etc/passwd") is True
    assert policy.is_protected_path(pol, "/etc/passwd") is True
    assert policy.review_profile_for_paths(pol, ["docs/../src/app.py"]) == "standard"
    assert policy.review_profile_for_paths(pol, ["../../etc/passwd"]) == "deep"


def test_capabilities_hardening_and_enforcement(
    cli, project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    assert set(capabilities.ALL_ROLE_SCOPES) == set(config.ROLE_PARENT)
    for role in config.ROLE_PARENT:
        assert capabilities.scopes_for_role(role)

    assert capabilities.issue_token("", ["code:write"], "dev-1") == ""
    assert capabilities.verify_token("", "a.b", "code:write")["reason"] == "invalid_secret"

    t1 = capabilities.issue_token("sec", ["code:write"], "dev-1")
    t2 = capabilities.issue_token("sec", ["code:write"], "dev-1")
    assert t1 and t2 and t1 != t2

    future_tok = capabilities.issue_token("sec", ["code:write"], "dev-1", now=2_000_000_000)
    verdict = capabilities.verify_token("sec", future_tok, "code:write", now=2_000_000_000 - 61)
    assert verdict["ok"] is False and verdict["reason"] == "future_iat"

    assert (
        cli("--project", project, "init", "--agents", "ceo,developer-1,reviewer-1", "--no-git") == 0
    )
    monkeypatch.setenv("TEAMWORK_ENFORCE_CAPABILITIES", "1")
    monkeypatch.setenv("TEAMWORK_CAPABILITY_SECRET", "enforce-secret")
    monkeypatch.delenv("TEAMWORK_CAPABILITY_TOKEN", raising=False)

    with pytest.raises(SystemExit):
        engine.bind_caller("Developer-1", "task author")

    dev_tok = capabilities.issue_token("enforce-secret", ["code:write"], "Developer-1")
    monkeypatch.setenv("TEAMWORK_CAPABILITY_TOKEN", dev_tok)
    assert engine.bind_caller("Developer-1", "task author") == "Developer-1"

    with pytest.raises(SystemExit):
        engine.bind_caller("Reviewer-1", "reviewer")

    monkeypatch.setenv(
        "TEAMWORK_CAPABILITY_TOKEN",
        capabilities.issue_token("enforce-secret", ["review:verdict"], "Developer-1"),
    )
    with pytest.raises(SystemExit):
        engine.bind_caller("Reviewer-1", "reviewer")


def test_sandbox_hardening_bootstrap_rootless_mounts_and_env(tmp_path: Path) -> None:
    bwrap_plan = sandbox.bootstrap_plan(
        "bwrap",
        system="Linux",
        which=lambda name: "/usr/bin/apt-get" if name == "apt-get" else None,
    )
    assert any("bubblewrap" in cmd for cmd in bwrap_plan.commands)
    assert not any("podman" in part for cmd in bwrap_plan.commands for part in cmd)

    def _fake_runner_rootless(is_rootless: bool):
        def _run(argv, **kwargs):
            if "Rootless" in " ".join(argv):
                return SimpleNamespace(
                    returncode=0, stdout="true\n" if is_rootless else "false\n", stderr=""
                )
            return SimpleNamespace(returncode=0, stdout="runtime 1.0", stderr="")

        return _run

    bwrap_probe_calls: list[list[str]] = []

    def _bwrap_runner(argv, **kwargs):
        bwrap_probe_calls.append(list(argv))
        return SimpleNamespace(returncode=0, stdout="true\n", stderr="")

    infos_true = sandbox.probe_backends(
        "Linux",
        "x86_64",
        which=lambda n: f"/usr/bin/{n}" if n in ("podman", "bwrap") else None,
        runner=_bwrap_runner,
    )
    pod_true = next(i for i in infos_true if i.name == "podman")
    assert pod_true.rootless is True
    assert any("--ro-bind" in call and call[-1] == "true" for call in bwrap_probe_calls)

    infos_false = sandbox.probe_backends(
        "Linux",
        "x86_64",
        which=lambda n: "/usr/bin/podman" if n == "podman" else None,
        runner=_fake_runner_rootless(False),
    )
    pod_false = next(i for i in infos_false if i.name == "podman")
    assert pod_false.rootless is False

    for bad_var in (
        "MY_SIGNING_KEY",
        "ENCRYPTION_KEY",
        "MASTER_KEY",
        "ACCESS_KEY",
        "WEBHOOK_KEY",
        "USER_PASSWD",
        "PGPASSFILE",
        "SESSION_COOKIE",
        "KUBECONFIG",
        "VAULT_TOKEN",
    ):
        assert bad_var not in sandbox.scrub_env({bad_var: "v", "OK_VAR": "1"})

    wt = tmp_path / "wt"
    st = tmp_path / "st"
    wt.mkdir()
    st.mkdir()
    with pytest.raises(sandbox.SandboxEnvDenied):
        sandbox.build_container_argv(
            "podman", wt, st, "img", ["true"], {}, extra_env={"KUBECONFIG": "/k"}
        )
    with pytest.raises(sandbox.SandboxEnvDenied):
        sandbox.build_bwrap_argv(wt, st, ["true"], {}, extra_env={"TEAMWORK_EXEC_TOKEN": "tok"})
    with pytest.raises(ValueError, match="invalid mount path"):
        sandbox.build_container_argv(
            "podman", wt, st, "img", ["true"], {}, ro_binds=[(str(tmp_path / "a,b"), "/ro")]
        )
    with pytest.raises(ValueError, match="invalid mount path"):
        sandbox.build_container_argv(
            "podman", wt, st, "img", ["true"], {}, rw_binds=[(str(wt), "/rw\ninject")]
        )


def test_agent_container_protects_git_hooks_config_and_agent_auth(tmp_path: Path) -> None:
    proj = tmp_path / "proj"
    (proj / ".git" / "hooks").mkdir(parents=True)
    (proj / ".git" / "config").write_text("[core]\n", encoding="utf-8")
    root = proj / ".pi" / "Teamwork" / "Teams" / "Proj"
    (root / "Runtime" / "AgentAuth").mkdir(parents=True)
    (root / "Runtime" / "AgentAuth" / "auth.json").write_text("{}", encoding="utf-8")
    wt = proj / ".pi" / "Runtime" / "Worktrees" / "Developer" / "T-0001"
    wt.mkdir(parents=True)
    st = root / "Runtime" / "Lanes" / "L-0001" / "state"
    st.mkdir(parents=True)

    adapter = lanes.sandbox_adapter(
        root, mode="agent-container", worktree=wt, state=st, backend="podman"
    )
    argv, _env = adapter.prepare_command(["true"], wt, {"TEAMWORK_ROOT": str(root)})
    joined = " ".join(argv)
    assert "target=/project/.git/hooks,readonly" in joined
    assert "target=/project/.git/config,readonly" in joined
    assert "target=/project/.pi/Teamwork/Teams/Proj/Runtime/AgentAuth,readonly" in joined


def test_preempt_urgent_stops_container_and_terminate_escalates(
    cli, project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from teamwork import messages

    assert (
        cli("--project", project, "init", "--agents", "ceo,developer-1,reviewer-1", "--no-git") == 0
    )
    assert cli("--project", project, "task", "add", "developer", "ship") == 0
    root = (
        project / engine.TEAM_ROOT_DIR / engine.TEAMS_SUBDIR / engine.team_slug(project)
    ).resolve()
    trap_script = (
        "import signal, sys, time; "
        "signal.signal(signal.SIGTERM, lambda *a: None); "
        "sys.stdout.write('ready\\n'); sys.stdout.flush(); "
        "time.sleep(30)"
    )
    proc = subprocess.Popen(
        [sys.executable, "-c", trap_script],
        stdout=subprocess.PIPE,
        text=True,
        start_new_session=(os.name != "nt"),
    )
    try:
        assert proc.stdout is not None
        assert proc.stdout.readline().strip() == "ready"
        lanes.write_run(
            root,
            {
                "id": "L-0001",
                "agent": "Developer-1",
                "role": "developer",
                "task": "T-0001",
                "pid": proc.pid,
                "state": lanes.RUNNING,
                "sandbox_backend": "podman",
                "sandbox_container": "tw-proj-l-0001",
                "sandbox_state": str(root / "Runtime" / "Lanes" / "L-0001" / "state"),
                "log": str(root / "Runtime" / "Lanes" / "L-0001.log"),
            },
        )
        monkeypatch.setenv("TEAMWORK_TERMINATE_GRACE", "0.1")
        stopped_containers: list[str] = []
        monkeypatch.setattr(
            lanes,
            "_stop_lane_sandbox",
            lambda r, run: stopped_containers.append(str(run.get("sandbox_container"))) or True,
        )
        messages.send(
            root,
            sender="Reviewer-1",
            recipient="Developer-1",
            subject="urgent stop",
            priority="urgent",
            task="T-0001",
        )
        freed = lanes.preempt_urgent(root, "ceo")
        assert freed == ["Developer-1"]
        assert stopped_containers == ["tw-proj-l-0001"]
        rc1 = proc.wait(timeout=3)
        if os.name != "nt":
            assert rc1 == -signal.SIGKILL
    finally:
        if proc.stdout is not None:
            proc.stdout.close()
        if proc.poll() is None:
            proc.kill()
            proc.wait(timeout=3)

    if os.name != "nt":
        proc2 = subprocess.Popen(
            [sys.executable, "-c", trap_script],
            stdout=subprocess.PIPE,
            text=True,
            start_new_session=True,
        )
        try:
            assert proc2.stdout is not None
            assert proc2.stdout.readline().strip() == "ready"
            monkeypatch.setattr(lanerun, "TERMINATE_GRACE", 0.1)
            rc = lanerun._stop(proc2)
            assert rc == -signal.SIGKILL
        finally:
            if proc2.stdout is not None:
                proc2.stdout.close()
            if proc2.poll() is None:
                proc2.kill()
                proc2.wait(timeout=3)


def test_atomic_concurrency_windows_shlex_and_dynamic_project_config(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys
) -> None:
    root = tmp_path / "team"
    (root / "Runtime" / "Locks").mkdir(parents=True)
    assert lanes.next_run_id(root, reserve=False) == "L-0001"
    assert lanes.next_run_id(root, reserve=False) == "L-0001"

    ids: list[str] = []
    guard = threading.Lock()
    barrier = threading.Barrier(6)

    def _grab() -> None:
        barrier.wait(timeout=5)
        rid = lanes.next_run_id(root, reserve=True)
        with guard:
            ids.append(rid)

    threads = [threading.Thread(target=_grab) for _ in range(6)]
    for th in threads:
        th.start()
    for th in threads:
        th.join(timeout=10)
    assert sorted(ids) == [f"L-{i:04d}" for i in range(1, 7)]

    packet = tmp_path / "p.md"
    log = tmp_path / "l.log"
    with monkeypatch.context() as mp:
        mp.setattr(engine.os, "name", "posix")
        mp.setattr(lanes.os, "name", "posix")
        assert engine._gate_argv("pytest -q") == ["pytest", "-q"]
        assert engine._gate_argv("pytest -k test#1") == ["pytest", "-k", "test#1"]
        assert engine._gate_argv('"a b/py" -c "print(1)"') == ["a b/py", "-c", "print(1)"]
        assert lanes._template_argv(
            "python {cwd}",
            prompt="hi",
            packet=packet,
            log=log,
            agent="a",
            model="m",
            provider="p",
            run_id="L-1",
            cwd=tmp_path,
        ) == ["python", str(tmp_path)]
        assert lanes._template_argv(
            "pytest -k test#1 {cwd}",
            prompt="hi",
            packet=packet,
            log=log,
            agent="a",
            model="m",
            provider="p",
            run_id="L-1",
            cwd=tmp_path,
        ) == ["pytest", "-k", "test#1", str(tmp_path)]
        with pytest.raises(ValueError):
            engine._gate_argv('make "check')

    with monkeypatch.context() as mp:
        mp.setattr(engine.os, "name", "nt")
        mp.setattr(lanes.os, "name", "nt")
        assert engine._gate_argv("pytest -k test#1") == ["pytest", "-k", "test#1"]
        assert engine._gate_argv(r"C:\Users\runneradmin\team#1\python.exe -m pytest") == [
            r"C:\Users\runneradmin\team#1\python.exe",
            "-m",
            "pytest",
        ]
        assert lanes._template_argv(
            "pytest -k test#1 {cwd}",
            prompt="hi",
            packet=packet,
            log=log,
            agent="a",
            model="m",
            provider="p",
            run_id="L-1",
            cwd=tmp_path,
        ) == ["pytest", "-k", "test#1", str(tmp_path)]
        assert lanes._template_argv(
            r"C:\Users\runneradmin\team#1\python.exe {cwd}",
            prompt="hi",
            packet=packet,
            log=log,
            agent="a",
            model="m",
            provider="p",
            run_id="L-1",
            cwd=tmp_path,
        ) == [r"C:\Users\runneradmin\team#1\python.exe", str(tmp_path)]
        assert lanes._template_argv(
            r"C:\Tools\python.exe {cwd}",
            prompt="hi",
            packet=packet,
            log=log,
            agent="a",
            model="m",
            provider="p",
            run_id="L-1",
            cwd=tmp_path,
        ) == [r"C:\Tools\python.exe", str(tmp_path)]
        assert engine._gate_argv(
            r'"C:\Program Files\Python\python.exe" -c "raise SystemExit(1)"'
        ) == [r"C:\Program Files\Python\python.exe", "-c", "raise SystemExit(1)"]
        win_script = r"C:\Users\runneradmin\O'Brien\fake.py"
        win_quoted = shlex.quote(win_script)
        assert engine._gate_argv(win_quoted) == [win_script]
        assert lanes._template_argv(
            f"{win_quoted} {{cwd}}",
            prompt="hi",
            packet=packet,
            log=log,
            agent="a",
            model="m",
            provider="p",
            run_id="L-1",
            cwd=tmp_path,
        ) == [win_script, str(tmp_path)]
        assert engine._gate_argv('"a b/py" -c "print(1)"') == ["a b/py", "-c", "print(1)"]
        assert lanes._template_argv(
            '"a b/py" {cwd}',
            prompt="hi",
            packet=packet,
            log=log,
            agent="a",
            model="m",
            provider="p",
            run_id="L-1",
            cwd=tmp_path,
        ) == ["a b/py", str(tmp_path)]
        with pytest.raises(ValueError):
            engine._gate_argv('make "check')
        with pytest.raises(ValueError):
            lanes._template_argv(
                'make "check',
                prompt="hi",
                packet=packet,
                log=log,
                agent="a",
                model="m",
                provider="p",
                run_id="L-1",
                cwd=tmp_path,
            )

    other = tmp_path / "other_project"
    other.mkdir()
    (other / config.F_REPO_CONFIG).write_text(
        json.dumps(
            {
                "identity_domain": "agents.other.test",
                "scan_route": [["src/**", "cto"]],
                "forge": "gitlab",
            }
        ),
        encoding="utf-8",
    )
    monkeypatch.delenv("TEAMWORK_IDENTITY_DOMAIN", raising=False)
    monkeypatch.delenv("TEAMWORK_FORGE", raising=False)
    assert engine.scan_owner("src/app.py", project=other) == "cto"
    assert forgeconfig.forge_name(engine._forge_for_repo(other)) == "gitlab"
    assert engine.main(["--project", str(other), "identity", "--role", "developer"]) == 0
    assert "developer@agents.other.test" in capsys.readouterr().out

    seen_cwd: list[object] = []

    def _fake_scan_run(argv, **kwargs):
        seen_cwd.append(kwargs.get("cwd"))
        return subprocess.CompletedProcess(argv, 0, "[]", "")

    monkeypatch.setattr(engine, "_scan_remote", lambda p: ("o", "r"))
    monkeypatch.setattr(engine, "_forge_is_non_github", lambda p: "")
    monkeypatch.setattr(engine.subprocess, "run", _fake_scan_run)
    alerts, _ = engine._scan_alerts(other, 10, False)
    assert alerts == [] and seen_cwd == [str(other)]


def test_forge_gitutil_grades_and_records_hardening(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    assert isinstance(
        forge.detect_forge_from_url("https://github.com/org/gitlab-mirror.git"),
        forge.GitHubForgeAdapter,
    )
    assert isinstance(
        forge.detect_forge_from_url("git@gitea.example.org:org/repo.git"), forge.GiteaForgeAdapter
    )
    assert isinstance(
        forge.detect_forge_from_url("git@bitbucket.org:org/repo.git"), forge.BitbucketForgeAdapter
    )
    assert isinstance(
        forge.detect_forge_from_url("https://dev.azure.com/org/proj/_git/repo"),
        forge.AzureDevOpsForgeAdapter,
    )
    assert forgeconfig.EXTENDED_FORGE_CHOICES == (
        "github",
        "gitlab",
        "gitea",
        "bitbucket",
        "azure",
        "auto",
    )
    assert forgeconfig.select_forge_extended(tmp_path, "gitea").name() == "gitea"

    gh_calls: list[list[str]] = []

    def _fake_gh(argv: list[str], cwd: Path, **kwargs) -> subprocess.CompletedProcess[str]:
        gh_calls.append(list(argv))
        p1 = json.dumps({"check_runs": [{"name": "a", "conclusion": "success"}]})
        p2 = json.dumps({"check_runs": [{"name": "b", "conclusion": "failure"}]})
        return subprocess.CompletedProcess(argv, 0, p1 + "\n" + p2, "")

    monkeypatch.setattr(forge, "_run", _fake_gh)
    statuses = forge.GitHubForgeAdapter(host="ghes.corp.local").check_status(tmp_path, "feat/a b#1")
    assert statuses == {"a": "success", "b": "failure"}
    assert "--hostname" in gh_calls[0] and "ghes.corp.local" in gh_calls[0]
    assert "--paginate" in gh_calls[0]
    assert "feat%2Fa%20b%231" in gh_calls[0][-1]

    gl_calls: list[list[str]] = []

    def _fake_gl(argv: list[str], cwd: Path, **kwargs) -> subprocess.CompletedProcess[str]:
        gl_calls.append(list(argv))
        return subprocess.CompletedProcess(
            argv, 0, json.dumps([{"name": "ci", "status": "success"}]), ""
        )

    monkeypatch.setattr(forge, "_run", _fake_gl)
    assert forge.GitLabForgeAdapter().check_status(tmp_path, "dead/beef") == {"ci": "success"}
    assert "projects/:id/repository/commits/dead%2Fbeef/statuses" in gl_calls[0]

    monkeypatch.setattr(
        forge, "_run", lambda *a, **k: (_ for _ in ()).throw(subprocess.TimeoutExpired(["gh"], 30))
    )
    assert forge.GitHubForgeAdapter().check_status(tmp_path, "abc") == {}
    assert forge.GitHubForgeAdapter().list_open_prs(tmp_path) == []

    repo = tmp_path / "repo"
    repo.mkdir()
    _git(repo, "init", "-q", "-b", "main")
    (repo / "f.txt").write_text("base\n", encoding="utf-8")
    _git(repo, "add", "f.txt")
    _git(repo, "commit", "-qm", "base")
    wt = tmp_path / "wt_merged"
    _git(repo, "worktree", "add", "-q", "-b", "feat/merged", str(wt))
    assert gitutil.branch_merged(repo, "feat/merged", "main") is True

    (repo / ".gitattributes").write_text(
        '# *.png filter=lfs\n*.txt comment="filter=lfs"\n*.bin filter=lfs diff=lfs merge=lfs -text\n',
        encoding="utf-8",
    )
    assert gitutil.lfs_tracked(repo, "a.png") is False
    assert gitutil.lfs_tracked(repo, "note.txt") is False
    assert gitutil.lfs_tracked(repo, "model.bin") is True

    big = repo / "big.raw"
    big.write_bytes(b"A" * 20000)
    _git(repo, "add", "big.raw")
    meta = gitutil.staged_blob_meta(repo, "big.raw")
    assert meta is not None and meta[0] == 20000 and len(meta[1]) == gitutil.BINARY_SNIFF_BYTES

    assert grades.undo_class([(".env.example", 3, 0)]) == ("revert", "one revert undoes it")
    assert grades.undo_class([(".env.sample", 3, 0)]) == ("revert", "one revert undoes it")
    assert grades.undo_class([(".env.template", 3, 0)]) == ("revert", "one revert undoes it")
    assert grades.undo_class([(".env", 3, 0)])[0] == "closed"
    assert grades.undo_class([("tests/unit/test_cert_helper.py", 3, 0)]) == (
        "revert",
        "one revert undoes it",
    )
    assert grades.undo_class([("tests/unit/test_credential_helper.py", 3, 0)]) == (
        "revert",
        "one revert undoes it",
    )
    assert grades.undo_class([("tests/unit/test_credential_helper.py", 0, 3, True)])[0] == "closed"

    tasks_md = tmp_path / "TaskQueue.md"
    tasks_md.write_text(
        "# TaskQueue\n\n## T-0001 real task\nstatus: todo\n\n"
        "Body with example:\n```markdown\n## T-9999 spoofed task\nstatus: done\n```\n"
        "~~~md\n## T-8888 tilde spoof\n~~~\n",
        encoding="utf-8",
    )
    parsed_tasks = records.parse_tasks(tasks_md)
    assert [t["id"] for t in parsed_tasks] == ["T-0001"]
    assert "## T-9999 spoofed task" in parsed_tasks[0]["body"]

    mem_md = tmp_path / "Lessons.md"
    mem_md.write_text(
        "# Memory\n\n## M-0001 real entry\nkey: k1\n\n```markdown\n## M-9999 spoofed entry\n```\n",
        encoding="utf-8",
    )
    parsed_mem = records.parse_memory(mem_md)
    assert [e["id"] for e in parsed_mem] == ["M-0001"]
    assert "## M-9999 spoofed entry" in parsed_mem[0]["body"]


def test_child_env_strips_controlplane_and_capability_tokens(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("TEAMWORK_CONTROLPLANE_TOKEN", "cp_secret_fixture")
    monkeypatch.setenv("TEAMWORK_CAPABILITY_TOKEN", "cap_token_fixture")

    env = lanes.child_env(tmp_path, "Developer-1", "L-0001")

    assert "TEAMWORK_CONTROLPLANE_TOKEN" not in env
    assert "TEAMWORK_CAPABILITY_TOKEN" not in env
    assert "TEAMWORK_CONTROLPLANE_TOKEN" in config.KNOWN_ENV
    assert "TEAMWORK_TRUSTED_PROXIES" in config.KNOWN_ENV
