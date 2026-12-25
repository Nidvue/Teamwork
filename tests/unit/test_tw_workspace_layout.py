"""Unit: .tw workspace layout default and .pi/Teamwork auto-fallback."""

from __future__ import annotations

import importlib.util
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

from teamwork import daemon, layout, mcp, messages

REPO_ROOT = Path(__file__).resolve().parents[2]
BUS_TS = REPO_ROOT / "extensions" / "teamwork-bus.ts"
STATUS_EXT_TS = REPO_ROOT / "extensions" / "tw-status.ts"
STATUS_PLUGIN_TS = REPO_ROOT / "plugins" / "tw-status" / "index.ts"

requires_node = pytest.mark.skipif(shutil.which("node") is None, reason="node is not installed")


def _load_privacy_scan() -> Any:
    path = REPO_ROOT / "scripts" / "privacy_scan.py"
    spec = importlib.util.spec_from_file_location("tw_layout_privacy_scan", path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _run_node(script: str, env_overrides: dict[str, str] | None = None) -> dict[str, Any]:
    env = os.environ.copy()
    env.pop("NODE_OPTIONS", None)
    if env_overrides:
        env.update(env_overrides)
    proc = subprocess.run(
        ["node", "--input-type=module", "-e", script],
        capture_output=True,
        text=True,
        env=env,
        timeout=30,
        check=False,
    )
    assert proc.returncode == 0, proc.stdout + proc.stderr
    return json.loads(proc.stdout.strip().splitlines()[-1])


def test_fresh_init_creates_dot_tw_and_ignores_both_roots(cli, tmp_path: Path) -> None:
    project = tmp_path / "FreshProj"
    assert cli("--project", project, "init", "--agents", "ceo,developer-1") == 0
    assert (project / ".tw" / "Teams" / "FreshProj" / "Settings.json").is_file()
    assert not (project / ".pi").exists()
    gitignore = (project / ".gitignore").read_text(encoding="utf-8").splitlines()
    assert ".tw/" in gitignore
    assert ".pi/" in gitignore


def test_project_of_resolves_both_tw_and_legacy_depths(tmp_path: Path) -> None:
    project = (tmp_path / "Proj").resolve()
    tw_root = project / ".tw" / "Teams" / "Alpha"
    legacy_root = project / ".pi" / "Teamwork" / "Teams" / "Alpha"
    tw_root.mkdir(parents=True)
    legacy_root.mkdir(parents=True)
    assert layout.project_of(tw_root) == project
    assert layout.project_of(legacy_root) == project


def test_python_resolvers_fallback_to_legacy_and_prefer_tw(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("TEAMWORK_BUS", raising=False)
    ps = _load_privacy_scan()

    legacy_proj = (tmp_path / "LegacyOnly").resolve()
    legacy_team = legacy_proj / ".pi" / "Teamwork" / "Teams" / "Demo"
    (legacy_team / "Roles" / "Developer").mkdir(parents=True)
    (legacy_team / "Global").mkdir(parents=True)
    (legacy_team / "Global" / "GlobalMemory.md").write_text("# mem\n", encoding="utf-8")

    assert messages.bus_root(legacy_proj) == legacy_proj / ".pi" / "Teamwork" / "Bus"
    assert mcp.MCPServer(legacy_proj, "Demo")._team_root() == legacy_team
    assert daemon.Daemon(legacy_proj, "Demo").team_root == legacy_team
    assert ps.store_paths(legacy_proj) == [".pi/Teamwork/Teams/Demo/Global/GlobalMemory.md"]

    both_proj = (tmp_path / "BothRoots").resolve()
    both_legacy = both_proj / ".pi" / "Teamwork" / "Teams" / "Demo"
    both_tw = both_proj / ".tw" / "Teams" / "Demo"
    (both_legacy / "Roles" / "Developer").mkdir(parents=True)
    (both_legacy / "Global").mkdir(parents=True)
    (both_legacy / "Global" / "GlobalMemory.md").write_text("# legacy\n", encoding="utf-8")
    (both_tw / "Roles" / "Developer").mkdir(parents=True)
    (both_tw / "Global").mkdir(parents=True)
    (both_tw / "Global" / "GlobalMemory.md").write_text("# tw\n", encoding="utf-8")

    assert messages.bus_root(both_proj) == both_proj / ".tw" / "Bus"
    assert mcp.MCPServer(both_proj, "Demo")._team_root() == both_tw
    assert daemon.Daemon(both_proj, "Demo").team_root == both_tw
    assert set(ps.store_paths(both_proj)) == {
        ".tw/Teams/Demo/Global/GlobalMemory.md",
        ".pi/Teamwork/Teams/Demo/Global/GlobalMemory.md",
    }

    override = tmp_path / "CustomBus"
    monkeypatch.setenv("TEAMWORK_BUS", str(override))
    assert messages.bus_root(both_proj) == override


@requires_node
def test_ts_bus_adapter_resolves_tw_and_legacy_with_tw_precedence(tmp_path: Path) -> None:
    tw_proj = (tmp_path / "TwProj").resolve()
    tw_team = tw_proj / ".tw" / "Teams" / "Alpha"
    tw_sub = tw_proj / "sub"
    tw_bus = tw_proj / ".tw" / "Bus"
    (tw_bus / "claims").mkdir(parents=True)
    tw_team.mkdir(parents=True)
    tw_sub.mkdir(parents=True)
    (tw_bus / "claims" / "C-1.json").write_text(
        json.dumps({"id": "C-1", "kind": "path", "value": "src", "by": "Dev", "expires_ts": 4e9}),
        encoding="utf-8",
    )

    legacy_proj = (tmp_path / "LegacyProj").resolve()
    legacy_team = legacy_proj / ".pi" / "Teamwork" / "Teams" / "Alpha"
    legacy_sub = legacy_proj / "sub"
    legacy_bus = legacy_proj / ".pi" / "Teamwork" / "Bus"
    (legacy_bus / "claims").mkdir(parents=True)
    legacy_team.mkdir(parents=True)
    legacy_sub.mkdir(parents=True)
    (legacy_bus / "claims" / "C-2.json").write_text(
        json.dumps({"id": "C-2", "kind": "path", "value": "src", "by": "Dev", "expires_ts": 4e9}),
        encoding="utf-8",
    )

    both_proj = (tmp_path / "BothProj").resolve()
    (both_proj / ".tw" / "Teams" / "Alpha").mkdir(parents=True)
    (both_proj / ".pi" / "Teamwork" / "Teams" / "Alpha").mkdir(parents=True)

    bus_override = (tmp_path / "OverrideBus").resolve()

    script = f"""
import assert from "node:assert/strict";
const mod = await import({json.dumps(BUS_TS.as_uri())});

assert.equal(mod.projectRoot({json.dumps(str(tw_sub))}, {{}}), {json.dumps(str(tw_proj))});
assert.equal(
  mod.projectRoot({json.dumps(str(tmp_path))}, {{ TEAMWORK_ROOT: {json.dumps(str(tw_team))} }}),
  {json.dumps(str(tw_proj))},
);
assert.equal(mod.busRoot({json.dumps(str(tw_proj))}, {{}}), {json.dumps(str(tw_bus))});

assert.equal(mod.projectRoot({json.dumps(str(legacy_sub))}, {{}}), {json.dumps(str(legacy_proj))});
assert.equal(
  mod.projectRoot({json.dumps(str(tmp_path))}, {{ TEAMWORK_ROOT: {json.dumps(str(legacy_team))} }}),
  {json.dumps(str(legacy_proj))},
);
assert.equal(mod.busRoot({json.dumps(str(legacy_proj))}, {{}}), {json.dumps(str(legacy_bus))});

assert.equal(
  mod.busRoot({json.dumps(str(both_proj))}, {{}}),
  {json.dumps(str(both_proj / ".tw" / "Bus"))},
);
assert.equal(
  mod.busRoot({json.dumps(str(both_proj))}, {{ TEAMWORK_BUS: {json.dumps(str(bus_override))} }}),
  {json.dumps(str(bus_override))},
);

const hitTw = mod.holder(
  {json.dumps(str(tw_bus))},
  {json.dumps(str(tw_proj / "src" / "a.py"))},
  "",
  1000,
  {{ TEAMWORK_AGENT: "Other" }},
);
assert.equal(hitTw?.id, "C-1");

const hitLegacy = mod.holder(
  {json.dumps(str(legacy_bus))},
  {json.dumps(str(legacy_proj / "src" / "a.py"))},
  "",
  1000,
  {{ TEAMWORK_AGENT: "Other" }},
);
assert.equal(hitLegacy?.id, "C-2");

console.log(JSON.stringify({{ ok: true }}));
"""
    assert _run_node(script) == {"ok": True}


@requires_node
def test_ts_status_plugin_resolves_tw_and_legacy_teams(tmp_path: Path) -> None:
    tw_proj = (tmp_path / "TwPlugin").resolve()
    (tw_proj / "scripts").mkdir(parents=True)
    (tw_proj / "scripts" / "teamwork.py").write_text("", encoding="utf-8")
    tw_team = tw_proj / ".tw" / "Teams" / "Alpha"
    tw_team.mkdir(parents=True)
    tw_sub = tw_proj / "sub"
    tw_sub.mkdir(parents=True)

    legacy_proj = (tmp_path / "LegacyPlugin").resolve()
    (legacy_proj / "scripts").mkdir(parents=True)
    (legacy_proj / "scripts" / "teamwork.py").write_text("", encoding="utf-8")
    legacy_team = legacy_proj / ".pi" / "Teamwork" / "Teams" / "Alpha"
    legacy_team.mkdir(parents=True)
    legacy_sub = legacy_proj / "sub"
    legacy_sub.mkdir(parents=True)

    script = f"""
import assert from "node:assert/strict";
import {{ discoverEngine }} from {json.dumps(STATUS_PLUGIN_TS.as_uri())};

const origCwd = process.cwd();
try {{
  process.chdir({json.dumps(str(tw_sub))});
  const twFound = discoverEngine({{ TEAMWORK_ROOT: {json.dumps(str(tw_team))} }});
  assert.equal(twFound?.engine, {json.dumps(str(tw_proj / "scripts" / "teamwork.py"))});
  assert.equal(twFound?.project, {json.dumps(str(tw_proj))});

  process.chdir({json.dumps(str(legacy_sub))});
  const legacyFound = discoverEngine({{ TEAMWORK_ROOT: {json.dumps(str(legacy_team))} }});
  assert.equal(legacyFound?.engine, {json.dumps(str(legacy_proj / "scripts" / "teamwork.py"))});
  assert.equal(legacyFound?.project, {json.dumps(str(legacy_proj))});
}} finally {{
  process.chdir(origCwd);
}}
console.log(JSON.stringify({{ ok: true }}));
"""
    assert _run_node(script) == {"ok": True}


@requires_node
@pytest.mark.skipif(os.name == "nt", reason="uses POSIX shebang wrapper for TEAMWORK_PYTHON")
def test_ts_status_extension_resolves_tw_and_legacy_teams(tmp_path: Path) -> None:
    stub = tmp_path / "stub_py.py"
    log_path = tmp_path / "argv.jsonl"
    stub.write_text(
        f"#!{sys.executable}\n"
        "import json, sys\n"
        "from pathlib import Path\n"
        f"Path({str(log_path)!r}).open('a', encoding='utf-8').write(json.dumps(sys.argv[1:]) + '\\n')\n"
        "print(json.dumps({'instances': []}))\n",
        encoding="utf-8",
    )
    stub.chmod(0o755)

    for label, rel in (
        ("TwExt", Path(".tw") / "Teams" / "Alpha"),
        ("LegacyExt", Path(".pi") / "Teamwork" / "Teams" / "Alpha"),
    ):
        proj = (tmp_path / label).resolve()
        (proj / "scripts").mkdir(parents=True)
        (proj / "scripts" / "teamwork.py").write_text("", encoding="utf-8")
        team_dir = proj / rel
        team_dir.mkdir(parents=True)
        neutral = (tmp_path / f"{label}-neutral").resolve()
        neutral.mkdir(parents=True)
        log_path.write_text("", encoding="utf-8")

        script = f"""
import assert from "node:assert/strict";
import {{ readFileSync }} from "node:fs";
const mod = await import({json.dumps(STATUS_EXT_TS.as_uri())});
const handlers = new Map();
mod.default({{
  on: (name, fn) => handlers.set(name, fn),
  registerCommand: () => {{}},
}});
const ctx = {{
  cwd: {json.dumps(str(neutral))},
  ui: {{ setWidget: () => {{}}, setStatus: () => {{}}, notify: () => {{}} }},
}};
await handlers.get("session_start")({{}}, ctx);
await new Promise((r) => setTimeout(r, 400));
await handlers.get("session_shutdown")({{}}, ctx);
const lines = readFileSync({json.dumps(str(log_path))}, "utf-8").trim().split("\\n").filter(Boolean);
assert.ok(lines.length >= 1, "stub python was never invoked");
const argv = JSON.parse(lines[0]);
assert.equal(argv[0], {json.dumps(str(proj / "scripts" / "teamwork.py"))});
assert.equal(argv[4], {json.dumps(str(proj))});
console.log(JSON.stringify({{ ok: true }}));
"""
        res = _run_node(
            script,
            {
                "TEAMWORK_AGENT_HOST": "pi",
                "PI_SESSION_ID": f"s-{label}",
                "TEAMWORK_ROOT": str(team_dir),
                "TEAMWORK_PYTHON": str(stub),
            },
        )
        assert res == {"ok": True}


def test_container_and_ci_files_use_dot_tw_mounts() -> None:
    dockerignore = (REPO_ROOT / ".dockerignore").read_text(encoding="utf-8").splitlines()
    assert ".tw/" in dockerignore
    assert ".pi/" in dockerignore
    assert dockerignore.index(".tw/") < dockerignore.index(".pi/")

    dockerfile = (REPO_ROOT / "Dockerfile").read_text(encoding="utf-8")
    assert "mkdir -p /srv/teamwork/.tw && chown -R tw:tw /srv/teamwork" in dockerfile
    assert "/srv/teamwork/.pi" not in dockerfile

    compose = (REPO_ROOT / "docker-compose.yml").read_text(encoding="utf-8")
    assert "TEAMWORK_ROOT=/srv/teamwork/.tw/Teams/Teamwork" in compose
    assert "teamwork-tw:/srv/teamwork/.tw" in compose
    assert "teamwork-tw:" in compose
    assert "teamwork-pi" not in compose
    assert "/srv/teamwork/.pi" not in compose

    ci = (REPO_ROOT / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")
    assert "docker volume create teamwork_teamwork-tw" in ci
    assert "--volume teamwork_teamwork-tw:/srv/teamwork/.tw" in ci
    assert "mkdir -p /srv/teamwork/.tw/Teams/Teamwork" in ci
    assert "chown -R tw:tw /srv/teamwork/.tw" in ci
    assert "teamwork-pi" not in ci
    assert "/srv/teamwork/.pi" not in ci
