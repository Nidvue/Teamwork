"""Why these tests exist: M22 shipped a memory index on every `load` and a built
pi package, and the layer matrix had no black-box acceptance check for either -
the unit layer pins the renderer internals and the manifest, which cannot show
that the shipped command output and the built tarball obey the contract. These
are the acceptance checks: they run the real CLI and the real build, and they
assert only what a user of the merged tree observes.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
from cli_harness import cli as fixture_cli


def main_checkout() -> Path:
    """The team store lives only in the main checkout (`.tw/` is gitignored), so a
    worktree run must measure the merged tree, not its own empty `.tw/`."""
    here = Path(__file__).resolve().parents[2]
    common = subprocess.run(
        ["git", "rev-parse", "--git-common-dir"], cwd=here, capture_output=True, text=True
    ).stdout.strip()
    return (here / common).resolve().parent if common else here


ROOT = main_checkout()
BUILD = ROOT / "scripts" / "build_pi_package.py"
INDEX_CAP = 800
INDEX_LINES = 8
PACK_CAP = 4000
KEY_ENV = "TEAMWORK_LEDGER_KEY_ENV"
FIXTURE_KEY_ENV = "TEAMWORK_TEST_LEDGER_KEY"
FIXTURE_KEY = "test-ledger-key"


def live_env() -> dict[str, str]:
    """The live ledger is signed with the operator's key on a developer checkout.

    The suite's session fixture swaps ``TEAMWORK_LEDGER_KEY_ENV`` for the fixture
    key, which cannot verify the operator's signatures, so ``load`` refuses to
    render. Keep the fixture key only when it verifies the live ledger; when it
    differs, check the unsigned chain here and prove the signed path on a temp
    ledger in ``test_a_signed_ledger_refuses_a_corrupted_line``.
    """
    env = dict(os.environ)
    done = subprocess.run(
        [sys.executable, str(ROOT / "scripts" / "teamwork.py"), "ledger", "verify"],
        cwd=ROOT,
        capture_output=True,
        text=True,
        env=env,
    )
    if done.returncode != 0:
        env.pop(KEY_ENV, None)
        env.pop(FIXTURE_KEY_ENV, None)
    return env


def cli(*args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, str(ROOT / "scripts" / "teamwork.py"), *args],
        cwd=ROOT,
        capture_output=True,
        text=True,
        env=live_env(),
    )


def index_block(out: str) -> list[str]:
    block: list[str] = []
    for line in out.splitlines():
        block.append(line)
        if line.startswith("# index:"):
            return block
    raise AssertionError(f"load did not open with a memory index header:\n{out}")


def index_bytes(block: list[str]) -> int:
    return len("\n".join(block)) + 1


def has_team_tree() -> bool:
    for rel in (".tw/Teams", ".pi/Teamwork/Teams"):
        teams = ROOT / rel
        if teams.is_dir() and any(teams.glob("*/Roles")):
            return True
    return False


@pytest.mark.skipif(
    not has_team_tree(),
    reason="no team tree in this checkout: `load` reads the live stores, and CI has none",
)
def test_load_opens_with_the_index_inside_its_cap() -> None:
    out = cli("load", "CEO").stdout
    block = index_block(out)
    assert block[0].startswith("# memory index:")
    assert len([line for line in block if line.startswith("- ")]) <= INDEX_LINES
    assert index_bytes(block) <= INDEX_CAP


@pytest.mark.skipif(
    not has_team_tree(),
    reason="no team tree in this checkout: `load` reads the live stores, and CI has none",
)
def test_index_and_pack_share_one_injected_budget() -> None:
    out = cli("load", "CEO", "--task", "T-0006").stdout
    index = index_bytes(index_block(out))
    packed = re.search(r"^# pack: .*?, (\d+) bytes", out, re.MULTILINE)
    assert packed, out
    assert index + int(packed.group(1)) <= PACK_CAP
    assert index <= INDEX_CAP


ROSTER = "ceo,developer-1,tester-1,reviewer-1"


def test_load_is_deterministic(project: Path) -> None:
    """Two ``load`` runs over one unchanging store must agree byte for byte.

    The live tree cannot prove this: ``load`` renders whatever the stores hold at
    that instant, and a concurrent lane's ``remember`` or ``load --task`` (which
    bumps ``uses``/``last_used``) lands between the two subprocesses - measured at
    a0290b2 as one red in three full-suite runs, this test alone (A-0019). So the
    store is a fixture project nothing else writes to.
    """
    assert fixture_cli(project, ["init", "--agents", ROSTER, "--no-git"]).returncode == 0
    seeded = fixture_cli(
        project,
        [
            "knowledge",
            "add",
            "--by",
            "CEO",
            "--topic",
            "Determinism fixture",
            "--statement",
            "Two loads over one static store render the same bytes.",
            "--evidence",
            "pytest @fixture -> 1 passed",
        ],
    )
    assert seeded.returncode == 0, seeded.output

    first = fixture_cli(project, ["load", "CEO"])
    second = fixture_cli(project, ["load", "CEO"])
    assert first.returncode == 0, first.output
    assert first.stdout == second.stdout
    assert "Determinism fixture" in first.stdout, first.stdout


def test_a_signed_ledger_refuses_a_corrupted_line(project: Path) -> None:
    """The live loads fall back to the unsigned chain, so prove the signed path here.

    This ledger is signed with the fixture key: ``ledger verify`` accepts it, a
    signature edited after signing is refused even though the chain is intact, and
    a corrupted line is still refused under the matching key.
    """
    keyed = {KEY_ENV: FIXTURE_KEY_ENV, FIXTURE_KEY_ENV: FIXTURE_KEY}
    unsigned = {KEY_ENV: "", FIXTURE_KEY_ENV: ""}
    assert fixture_cli(project, ["init", "--agents", ROSTER, "--no-git"], env=keyed).returncode == 0
    root = project / ".tw" / "Teams" / "Acceptance"
    sidecar = root / "Ledger.signatures.jsonl"
    ledger = root / "Ledger.jsonl"
    assert sidecar.is_file()
    assert fixture_cli(project, ["ledger", "verify"], env=keyed).returncode == 0

    original = sidecar.read_text(encoding="utf-8")
    entries = original.splitlines()
    entry = json.loads(entries[-1])
    entry["sig"] = ("0" if entry["sig"][0] != "0" else "1") + entry["sig"][1:]
    entries[-1] = json.dumps(entry, ensure_ascii=False, sort_keys=True)
    sidecar.write_text("\n".join(entries) + "\n", encoding="utf-8")
    assert fixture_cli(project, ["ledger", "verify"], env=keyed).returncode != 0
    assert fixture_cli(project, ["ledger", "verify"], env=unsigned).returncode == 0

    sidecar.write_text(original, encoding="utf-8")
    lines = ledger.read_text(encoding="utf-8").splitlines()
    record = json.loads(lines[-1])
    record["detail"] = record.get("detail", "") + " (corrupted after signing)"
    lines[-1] = json.dumps(record, ensure_ascii=False, sort_keys=True)
    ledger.write_text("\n".join(lines) + "\n", encoding="utf-8")
    assert fixture_cli(project, ["ledger", "verify"], env=keyed).returncode != 0


def build(tmp_path: Path) -> Path:
    out = tmp_path / "dist"
    done = subprocess.run(
        [sys.executable, str(BUILD), "--out", str(out)],
        cwd=ROOT,
        capture_output=True,
        text=True,
    )
    assert done.returncode == 0, done.stderr
    return out / "@nidvue" / "teamwork"


def test_the_package_ships_every_declared_path(tmp_path: Path) -> None:
    pkg = build(tmp_path)
    manifest = json.loads((pkg / "package.json").read_text(encoding="utf-8"))
    assert manifest["name"] == "@nidvue/teamwork"
    assert manifest["license"] == "AGPL-3.0-or-later"
    assert "pi-package" in manifest["keywords"]
    for pattern in manifest["files"]:
        assert (pkg / pattern).exists(), pattern
    for paths in manifest["pi"].values():
        for pattern in paths if isinstance(paths, list) else []:
            assert (pkg / pattern.lstrip("./")).exists(), pattern
    assert not (pkg / "src" / "teamwork").exists(), "the engine ships once, not twice"


def run_npm(argv: list[str], cwd: Path) -> subprocess.CompletedProcess:
    """Run npm, resolving ``npm.cmd`` the way Windows needs it started.

    ``subprocess`` cannot start a ``.cmd`` shim without a shell, so
    ``["npm", ...]`` on Windows raised WinError 2 (T-0094). The resolved path is
    run as one shell line there, quotes intact; POSIX keeps the plain argv.
    """
    npm = shutil.which("npm")
    assert npm is not None, "npm absent on this host"
    if os.name == "nt":
        line = " ".join([f'"{npm}"', *argv])
        return subprocess.run(line, cwd=cwd, capture_output=True, text=True, shell=True)
    return subprocess.run([npm, *argv], cwd=cwd, capture_output=True, text=True)


def test_the_tarball_has_no_engine_duplicate(tmp_path: Path) -> None:
    if shutil.which("npm") is None:
        pytest.skip("npm absent on this host")
    pkg = build(tmp_path)
    done = run_npm(["pack", "--dry-run", "--json"], pkg)
    assert done.returncode == 0, done.stderr
    payload = json.loads(done.stdout)
    if isinstance(payload, list):
        pack = payload[0]
    elif isinstance(payload, dict) and "files" in payload:
        pack = payload
    elif isinstance(payload, dict) and payload:
        pack = payload.get("@nidvue/teamwork") or next(iter(payload.values()))
    else:
        raise AssertionError(f"unexpected npm pack --json payload: {payload!r}")
    files = [entry["path"] for entry in pack["files"]]
    assert "package.json" in files
    assert not [path for path in files if path.startswith("src/")], "engine shipped twice"
