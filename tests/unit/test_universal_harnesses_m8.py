"""Unit tests for M8 universal agent harness compatibility."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from teamwork import ctxepoch, engine, host_adapters, lanes, orchestrator, sandbox
from teamwork.commands import deploycmd

REPO_ROOT = Path(__file__).resolve().parents[2]


def test_registry_covers_named_harnesses_and_aliases() -> None:
    expected = {
        "pi",
        "claude",
        "opencode",
        "codex",
        "cursor",
        "gemini",
        "antigravity",
        "aider",
        "grok",
        "dsh",
        "goose",
        "qwen",
        "amp",
        "droid",
        "kiro",
        "copilot",
        "windsurf",
        "cline",
        "roo",
        "generic",
    }
    assert expected <= set(host_adapters.HARNESS_BY_NAME)
    aliases = {
        "grok build": "grok",
        "grok-build": "grok",
        "grok_build": "grok",
        "grokbuild": "grok",
        "xai": "grok",
        "dsh": "dsh",
        "deepseek-harness": "dsh",
        "deepseek harness": "dsh",
        "agy": "antigravity",
        "google-antigravity": "antigravity",
        "opencode": "opencode",
        "open-code": "opencode",
        "codex": "codex",
        "cursor-agent": "cursor",
        "goose": "goose",
        "qwen-code": "qwen",
        "ampcode": "amp",
        "factory": "droid",
        "kiro-cli": "kiro",
        "github-copilot": "copilot",
        "codeium": "windsurf",
        "roo-code": "roo",
        "acme-agent": "acme-agent",
    }
    for raw, canonical in aliases.items():
        assert host_adapters.normalize_host(raw) == canonical
        assert engine.detect_agent_host({"TEAMWORK_AGENT_HOST": raw}) == canonical
    assert engine.detect_agent_host({"GROK_BUILD": "1"}) == "grok"
    assert engine.detect_agent_host({"DSH_HOME": "/custom/dsh"}) == "dsh"
    assert engine.detect_agent_host({"GOOSE_MODEL": "m"}) == "goose"
    assert engine.detect_agent_host({"QWEN_CODE": "1"}) == "qwen"
    assert engine.detect_agent_host({"AMP_THREAD_ID": "t-1"}) == "amp"
    assert engine.detect_agent_host({"DROID_MODEL": "m"}) == "droid"
    assert engine.detect_agent_host({"KIRO_SESSION_ID": "k-1"}) == "kiro"
    assert engine.detect_agent_host({"COPILOT_MODEL": "m"}) == "copilot"
    assert engine.detect_agent_host({"CODEIUM_ENV": "1"}) == "windsurf"
    assert engine.detect_agent_host({"CLINE_VERSION": "1.0"}) == "cline"
    assert engine.detect_agent_host({"ROO_CODE": "1"}) == "roo"


def test_builtin_argv_per_harness() -> None:
    assert lanes._builtin_argv("grok", "grok", "hi", "grok-4", "xai", "s-1") == [
        "grok",
        "-p",
        "--model",
        "grok-4",
        "-s",
        "s-1",
        "hi",
    ]
    assert lanes._builtin_argv("grok build", "grok", "hi", "", "", "") == [
        "grok",
        "-p",
        "hi",
    ]
    assert lanes._builtin_argv("dsh", "dsh", "hi", "ignored-model", "deepseek", "") == [
        "dsh",
        "--profile",
        "headless",
        "hi",
    ]
    assert lanes._builtin_argv("deepseek-harness", "dsh", "hi", "ignored", "deepseek", "s-9") == [
        "dsh",
        "--profile",
        "headless",
        "--session-id",
        "s-9",
        "hi",
    ]
    assert lanes._builtin_argv("goose", "goose", "hi", "", "", "") == [
        "goose",
        "run",
        "--no-session",
        "-t",
        "hi",
    ]
    assert lanes._builtin_argv("goose", "goose", "hi", "m", "openai", "s-2") == [
        "goose",
        "run",
        "--session-id",
        "s-2",
        "--provider",
        "openai",
        "--model",
        "m",
        "-t",
        "hi",
    ]
    assert lanes._builtin_argv("qwen", "qwen", "hi", "qwen3-coder-flash", "qwen", "") == [
        "qwen",
        "-p",
        "--model",
        "qwen3-coder-flash",
        "hi",
    ]
    assert lanes._builtin_argv("amp", "amp", "hi", "ignored", "", "") == ["amp", "-x", "hi"]
    assert lanes._builtin_argv("droid", "droid", "hi", "m", "", "") == [
        "droid",
        "exec",
        "--model",
        "m",
        "hi",
    ]
    assert lanes._builtin_argv("kiro", "kiro-cli", "hi", "ignored", "", "") == [
        "kiro-cli",
        "chat",
        "--no-interactive",
        "hi",
    ]
    assert lanes._builtin_argv("copilot", "copilot", "hi", "m", "", "") == [
        "copilot",
        "-p",
        "--model",
        "m",
        "hi",
    ]
    assert lanes._builtin_argv("cursor", "cursor-agent", "hi", "some-model", "p", "") == [
        "cursor-agent",
        "-p",
        "hi",
    ]
    assert lanes._builtin_argv("opencode", "opencode", "hi", "p/m", "p", "") == [
        "opencode",
        "run",
        "--model",
        "p/m",
        "hi",
    ]
    assert lanes._builtin_argv("codex", "codex", "hi", "gpt-4.1", "openai", "") == [
        "codex",
        "exec",
        "--model",
        "gpt-4.1",
        "hi",
    ]
    assert lanes._builtin_argv("antigravity", "agy", "hi", "gemini-carbon", "google", "") == [
        "agy",
        "-p",
        "--model",
        "gemini-carbon",
        "hi",
    ]
    assert lanes._builtin_argv("claude", "claude", "hi", "claude-sonnet-4-6", "", "") == [
        "claude",
        "-p",
        "--model",
        "claude-sonnet-4-6",
        "hi",
    ]
    assert lanes._builtin_argv("pi", "pi", "hi", "m", "p", "s-3") == [
        "pi",
        "-p",
        "--session-id",
        "s-3",
        "--provider",
        "p",
        "--model",
        "m",
        "hi",
    ]
    assert lanes._builtin_argv("aider", "aider", "hi", "m", "", "") == [
        "aider",
        "--message",
        "hi",
        "--yes-always",
        "--no-auto-commits",
        "--model",
        "m",
    ]


def test_fallback_binaries_and_ide_degradation(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def fake_which(name: str) -> str | None:
        return {
            "agent": "/opt/bin/agent",
            "grok-build": "/opt/bin/grok-build",
            "kiro": "/opt/bin/kiro",
        }.get(name)

    monkeypatch.setattr(lanes.shutil, "which", fake_which)
    monkeypatch.delenv("TEAMWORK_LANE_CMD", raising=False)
    assert lanes.launcher_ready(tmp_path, override="cursor") == (True, "")
    assert lanes.launcher_argv(
        tmp_path,
        "Developer",
        "hello",
        tmp_path / "p.md",
        tmp_path / "l.log",
        "L-1",
        "ignored",
        "",
        "",
        "cursor",
    ) == ["/opt/bin/agent", "-p", "hello"]
    assert lanes.launcher_ready(tmp_path, override="grok build") == (True, "")
    assert lanes.launcher_argv(
        tmp_path,
        "Developer",
        "hello",
        tmp_path / "p.md",
        tmp_path / "l.log",
        "L-2",
        "grok-4",
        "xai",
        "s-1",
        "grok-build",
    ) == ["/opt/bin/grok-build", "-p", "--model", "grok-4", "-s", "s-1", "hello"]
    assert lanes.launcher_ready(tmp_path, override="kiro") == (True, "")
    for ide_host in ("windsurf", "cline", "roo"):
        ok, reason = lanes.launcher_ready(tmp_path, override=ide_host)
        assert ok is False
        assert "TEAMWORK_LANE_CMD" in reason


def test_template_argv_elides_empty_optional_flags(tmp_path: Path) -> None:
    packet = tmp_path / "packet.md"
    log = tmp_path / "lane.log"
    dropped = lanes._template_argv(
        "my-agent --model {model} -m {model} --provider {provider} --session-id {session} "
        "--model={model} --provider={provider} --session-id={session} -p {prompt}",
        prompt="run task",
        packet=packet,
        log=log,
        agent="Developer",
        model="",
        provider="",
        run_id="L-1",
        cwd=tmp_path,
        session="",
    )
    assert dropped == ["my-agent", "-p", "run task"]

    expanded = lanes._template_argv(
        "my-agent --model {model} --provider={provider} --session-id {session} {prompt}",
        prompt="run task",
        packet=packet,
        log=log,
        agent="Developer",
        model="grok-4",
        provider="xai",
        run_id="L-1",
        cwd=tmp_path,
        session="sess-42",
    )
    assert expanded == [
        "my-agent",
        "--model",
        "grok-4",
        "--provider=xai",
        "--session-id",
        "sess-42",
        "run task",
    ]


def test_jsonc_toml_offline_discovery_and_model_blind_guards(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    oc_dir = tmp_path / ".config" / "opencode"
    oc_dir.mkdir(parents=True)
    (oc_dir / "opencode.jsonc").write_text(
        '{\n  // primary config\n  "model": "xai/grok-4", /* inline */\n'
        '  "small_model": "xai/grok-code-fast-1",\n'
        '  "endpoint": "https://example.com/v1",\n'
        '  "note": "keep /* literal */ and \\"quotes\\"",\n}\n',
        encoding="utf-8",
    )
    parsed = host_adapters.read_jsonc_dict(oc_dir / "opencode.jsonc")
    assert parsed["model"] == "xai/grok-4"
    assert parsed["small_model"] == "xai/grok-code-fast-1"
    assert parsed["endpoint"] == "https://example.com/v1"
    assert "/* literal */" in parsed["note"]

    codex_dir = tmp_path / "codex_home"
    codex_dir.mkdir()
    (codex_dir / "config.toml").write_text('model = "openai/gpt-4.1"\n', encoding="utf-8")
    grok_dir = tmp_path / "grok_home"
    grok_dir.mkdir()
    (grok_dir / "config.toml").write_text('model = "xai/grok-4-heavy"\n', encoding="utf-8")

    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    monkeypatch.setattr(
        orchestrator.shutil,
        "which",
        lambda name: (
            f"/opt/bin/{name}"
            if name in {"opencode", "codex", "grok-build", "dsh", "cursor-agent", "amp", "kiro"}
            else None
        ),
    )

    assert orchestrator.classify_model_cost("xai/grok-4") == "balanced"
    assert orchestrator.classify_model_cost("xai/grok-code-fast-1") == "economy"
    assert orchestrator.classify_model_cost("xai/grok-4-heavy") == "expensive"
    assert orchestrator.classify_model_cost("qwen/qwen3-coder-plus") == "balanced"
    assert orchestrator.classify_model_cost("qwen/qwen3-coder-flash") == "economy"

    oc_disc = orchestrator.discover_available_models(tmp_path, host="opencode", env={})
    assert oc_disc["planner"] == "xai/grok-4"
    assert oc_disc["executor"] == "xai/grok-code-fast-1"
    assert "config:opencode.jsonc:model" in oc_disc["sources"]

    codex_disc = orchestrator.discover_available_models(
        tmp_path, host="codex", env={"CODEX_HOME": str(codex_dir)}
    )
    assert "config:codex:config.toml:model" in codex_disc["sources"]
    assert codex_disc["planner"] == "openai/gpt-4.1"

    grok_safe = orchestrator.discover_available_models(
        tmp_path,
        host="grok build",
        env={"GROK_HOME": str(grok_dir), "XAI_API_KEY": "placeholder-not-real"},
        allow_expensive=False,
    )
    assert grok_safe["planner"] == "xai/grok-4"
    assert grok_safe["executor"] == "xai/grok-code-fast-1"
    assert "grok-4-heavy" not in grok_safe["planner"]

    grok_exp = orchestrator.discover_available_models(
        tmp_path,
        host="grok build",
        env={"GROK_HOME": str(grok_dir)},
        allow_expensive=True,
    )
    assert grok_exp["planner"] == "xai/grok-4-heavy"

    qwen_disc = orchestrator.discover_available_models(
        tmp_path,
        host="opencode",
        env={"DASHSCOPE_API_KEY": "placeholder-not-real"},
    )
    assert "qwen/qwen3-coder-plus" in qwen_disc["candidates"]
    assert "qwen/qwen3-coder-flash" in qwen_disc["candidates"]

    cfg = {"enabled": True, "mode": "two-phase", "allow_expensive": False}
    for blind_host in ("dsh", "cursor", "amp", "kiro", "windsurf", "cline", "roo"):
        assert orchestrator.can_route_two_tier(tmp_path, cfg, blind_host, env={}) is False
    assert (
        orchestrator.can_route_two_tier(
            tmp_path,
            cfg,
            "dsh",
            env={"TEAMWORK_LANE_CMD": "wrapper --model {model} {prompt}"},
        )
        is True
    )
    assert orchestrator.can_route_two_tier(tmp_path, cfg, "grok", env={}) is True


def test_all_repo_skill_manifests_pass_frontmatter_check(tmp_path: Path) -> None:
    manifests = [REPO_ROOT / "SKILL.md"]
    manifests.extend(sorted((REPO_ROOT / "skills").glob("*/SKILL.md")))
    manifests.extend(sorted((REPO_ROOT / ".agents" / "skills").glob("*/SKILL.md")))
    assert len(manifests) >= 10
    for manifest in manifests:
        expected = "tw" if manifest == REPO_ROOT / "SKILL.md" else None
        assert host_adapters.validate_skill_frontmatter(manifest, expected_name=expected) == [], (
            str(manifest)
        )

    bad_dir = tmp_path / "Bad_Name"
    bad_dir.mkdir()
    bad_manifest = bad_dir / "SKILL.md"
    bad_manifest.write_text("---\nname: Bad_Name\n---\nbody\n", encoding="utf-8")
    errors = host_adapters.validate_skill_frontmatter(bad_manifest)
    assert any("invalid skill name" in err for err in errors)
    assert any("missing 'description'" in err for err in errors)
    mismatch_dir = tmp_path / "valid-dir"
    mismatch_dir.mkdir()
    mismatch_manifest = mismatch_dir / "SKILL.md"
    mismatch_manifest.write_text("---\nname: other\ndescription: ok\n---\nbody\n", encoding="utf-8")
    assert any(
        "does not match directory" in err
        for err in host_adapters.validate_skill_frontmatter(mismatch_manifest)
    )


def test_deploy_harness_sync_bridges_and_bytecode_cleanup(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    project = tmp_path / "proj"
    project.mkdir()
    user_home = tmp_path / "home"
    user_home.mkdir()
    custom_dest = tmp_path / "custom-skills"

    plan = host_adapters.sync_harnesses(
        project,
        targets=("grok,dsh,claude,cursor,copilot,windsurf,cline,roo",),
        scope="project",
        bridge_rules=True,
        apply=False,
        check=True,
        source_root=REPO_ROOT,
    )
    assert plan["ok"] is False
    assert plan["drift"] is True
    assert len(plan["bridges"]) == 6

    applied = host_adapters.sync_harnesses(
        project,
        targets=("grok,dsh,claude,cursor,copilot,windsurf,cline,roo",),
        scope="project",
        bridge_rules=True,
        apply=True,
        check=True,
        source_root=REPO_ROOT,
    )
    assert applied["ok"] is True
    assert (project / ".grok" / "skills" / "tw" / "SKILL.md").is_file()
    assert (project / ".agents" / "skills" / "tw" / "SKILL.md").is_file()
    assert (project / ".claude" / "skills" / "tw-learn" / "SKILL.md").is_file()
    assert (project / "CLAUDE.md").is_file()
    assert "alwaysApply: true" in (project / ".cursor" / "rules" / "teamwork.mdc").read_text(
        encoding="utf-8"
    )
    assert (project / ".github" / "copilot-instructions.md").is_file()
    assert (project / ".windsurfrules").is_file()
    assert (project / ".clinerules").is_file()
    assert (project / ".roo" / "rules" / "teamwork.md").is_file()

    claude_md = project / "CLAUDE.md"
    claude_md.write_text("# User Rules\n\n" + claude_md.read_text(encoding="utf-8"), "utf-8")
    second = host_adapters.sync_harnesses(
        project,
        targets=("claude",),
        scope="project",
        bridge_rules=True,
        apply=True,
        check=True,
        source_root=REPO_ROOT,
    )
    assert second["ok"] is True
    merged_text = claude_md.read_text(encoding="utf-8")
    assert merged_text.startswith("# User Rules\n\n")
    assert merged_text.count(host_adapters.BRIDGE_BEGIN) == 1

    stale_dir = project / ".grok" / "skills" / "tw" / "scripts" / "__pycache__"
    stale_dir.mkdir(parents=True)
    (stale_dir / "old.cpython-312.pyc").write_bytes(b"pyc")
    drift = host_adapters.sync_harnesses(
        project,
        targets=("grok",),
        scope="project",
        check=True,
        source_root=REPO_ROOT,
    )
    assert drift["ok"] is False
    cleaned = host_adapters.sync_harnesses(
        project,
        targets=("grok",),
        scope="project",
        apply=True,
        check=True,
        source_root=REPO_ROOT,
    )
    assert cleaned["ok"] is True
    assert not stale_dir.exists()

    dsh_home = tmp_path / "dsh_custom"
    grok_home = tmp_path / "grok_custom"
    user_sync = host_adapters.sync_harnesses(
        project,
        targets=("dsh", "grok"),
        scope="user",
        home=user_home,
        apply=True,
        check=True,
        env={"DSH_HOME": str(dsh_home), "GROK_HOME": str(grok_home)},
        source_root=REPO_ROOT,
    )
    assert user_sync["ok"] is True
    assert (dsh_home / "skills" / "tw" / "SKILL.md").is_file()
    assert (grok_home / "skills" / "tw" / "SKILL.md").is_file()

    parser = engine.build_parser()
    args = parser.parse_args(
        [
            "--project",
            str(project),
            "deploy",
            "harness",
            "--target",
            "custom-future-harness",
            "--dest",
            str(custom_dest),
            "--apply",
            "--check",
        ]
    )
    assert deploycmd.cmd_deploy(args) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["ok"] is True
    assert (custom_dest / "tw" / "SKILL.md").is_file()


def test_scripts_teamwork_shim_writes_no_pycache_in_installed_bundle(tmp_path: Path) -> None:
    bundle = tmp_path / "tw"
    bundle.mkdir()
    for entry in ("scripts", "src"):
        shutil.copytree(
            REPO_ROOT / entry, bundle / entry, ignore=shutil.ignore_patterns("__pycache__", "*.pyc")
        )
    for entry in ("SKILL.md", "AGENTS.md"):
        shutil.copyfile(REPO_ROOT / entry, bundle / entry)
    env = dict(os.environ)
    env.pop("PYTHONDONTWRITEBYTECODE", None)
    env.pop("PYTHONPYCACHEPREFIX", None)
    done = subprocess.run(
        [sys.executable, str(bundle / "scripts" / "teamwork.py"), "--version"],
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert done.returncode == 0, done.stderr
    assert done.stdout.strip().startswith("teamwork ")
    assert list(bundle.rglob("__pycache__")) == []
    assert list(bundle.rglob("*.pyc")) == []


def test_ctxepoch_and_sandbox_scrub_cover_all_harnesses(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    for var in ctxepoch.SESSION_ID_VARS:
        monkeypatch.delenv(var, raising=False)
    monkeypatch.delenv("PI_SESSION_FILE", raising=False)
    monkeypatch.delenv("TEAMWORK_SESSION_FILE", raising=False)

    transcript = tmp_path / "session.jsonl"
    transcript.write_text('{"type": "compaction"}\n{"type": "compaction"}\n', encoding="utf-8")
    monkeypatch.setenv("GROK_SESSION_ID", "grok-99")
    monkeypatch.setenv("TEAMWORK_SESSION_FILE", str(transcript))
    assert ctxepoch.epoch() == "grok-99@2"

    monkeypatch.delenv("GROK_SESSION_ID")
    monkeypatch.setenv("DSH_SESSION_ID", "dsh-7")
    monkeypatch.delenv("TEAMWORK_SESSION_FILE")
    assert ctxepoch.epoch() == "dsh-7@?"

    monkeypatch.setenv("PI_SESSION_ID", "pi-primary")
    assert ctxepoch.epoch() == "pi-primary@?"

    raw_env = {
        "PATH": "/usr/bin",
        "GROK_KEY": "v",
        "DSH_KEY": "v",
        "DASHSCOPE_KEY": "v",
        "OPENROUTER_KEY": "v",
        "CURSOR_KEY": "v",
        "CODEIUM_KEY": "v",
        "FACTORY_KEY": "v",
        "AMP_KEY": "v",
        "KIRO_KEY": "v",
    }
    scrubbed = sandbox.scrub_env(raw_env)
    for key in (
        "GROK_KEY",
        "DSH_KEY",
        "DASHSCOPE_KEY",
        "OPENROUTER_KEY",
        "CURSOR_KEY",
        "CODEIUM_KEY",
        "FACTORY_KEY",
        "AMP_KEY",
        "KIRO_KEY",
    ):
        assert key not in scrubbed
    assert scrubbed["PATH"] == "/usr/bin"
