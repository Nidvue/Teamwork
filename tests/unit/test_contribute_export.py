"""Sandboxed export: fail closed without proven isolation, package nothing when unproven.

The probe is injected in three cases so they run on a host without user
namespaces; the real ``unshare -Urn`` case runs when the capability exists and
skips naming it otherwise. The child writes only to ``Runtime/Contributions`` and
the test compares the tree outside that directory byte-for-byte by path.

Owner: developer. Layer: unit. Area: gates.
"""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

from teamwork import contribute_export, engine


def team_root(project: Path) -> Path:
    return project / engine.TEAM_ROOT_DIR / engine.TEAMS_SUBDIR / engine.team_slug(project)


def clean_draft() -> dict:
    return {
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


def prepare(cli, project: Path) -> Path:
    assert cli("--project", project, "init", "--agents", "ceo,developer-1") == 0
    root = team_root(project)
    (root / "Knowledge.md").write_text("# Knowledge\n\nlocal facts only\n", encoding="utf-8")
    return root


def propose(cli, project: Path, exportable: bool) -> str:
    draft = project / "draft.json"
    vocab = project / "vocab.txt"
    corpus = project / "corpus.txt"
    draft.write_text(json.dumps(clean_draft()), encoding="utf-8")
    vocab.write_text("zzz-absent-token\n", encoding="utf-8")
    corpus.write_text("zzz-absent-token\n" if exportable else "", encoding="utf-8")
    code = cli(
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
    assert code == 0
    root = team_root(project)
    return next((root / "Runtime" / "Contributions").glob("tw-m-*.yaml")).stem


def fake_probe(ok: bool, detail: str):
    return lambda: contribute_export.Isolation(ok, detail, ())


def write_policy(root: Path) -> None:
    policy = {
        "mode": "mechanisms",
        "k": 3,
        "approver": "owner",
        "upstream": "",
        "role": "developer",
    }
    (root / "ContributionPolicy.json").write_text(json.dumps(policy), encoding="utf-8")


def make_ready(cli, project: Path, root: Path, mechanism: str) -> None:
    write_policy(root)
    assert cli("--project", project, "contribute", "keygen") == 0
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
            "shipped it twice",
        )
        == 0
    )


def export(cli, project: Path, mechanism: str) -> int:
    return cli("--project", project, "contribute", "export", "--mechanism", mechanism)


def test_an_unproven_isolation_is_refused_and_writes_no_bundle(cli, project, capsys, monkeypatch):
    root = prepare(cli, project)
    mechanism = propose(cli, project, exportable=True)
    make_ready(cli, project, root, mechanism)
    monkeypatch.setattr(
        contribute_export, "probe_isolation", fake_probe(False, "unshare -Urn is not installed")
    )

    code = export(cli, project, mechanism)

    err = capsys.readouterr().err
    assert code == 1
    assert "isolation unavailable: unshare -Urn is not installed" in err
    assert not (root / "Runtime" / "Contributions" / mechanism).exists()


def test_the_namespace_blocks_a_connect_and_the_run_reports_network_none(cli, project, capsys):
    root = prepare(cli, project)
    mechanism = propose(cli, project, exportable=True)
    make_ready(cli, project, root, mechanism)
    probe = contribute_export.probe_isolation()
    if not probe.ok:
        pytest.skip(probe.detail)

    inside = subprocess.run(
        [
            *probe.prefix,
            sys.executable,
            "-c",
            "import socket; s = socket.socket(); s.settimeout(1); s.connect(('1.1.1.1', 80))",
        ],
        capture_output=True,
        text=True,
        timeout=60,
        env=contribute_export.child_env(),
    )
    assert inside.returncode != 0, "a socket connect succeeded inside the namespace"

    code = export(cli, project, mechanism)

    out = capsys.readouterr().out
    assert code == 0
    assert "network: none" in out
    assert (root / "Runtime" / "Contributions" / mechanism / "manifest.json").is_file()


def test_a_report_that_is_not_exportable_is_refused(cli, project, capsys, monkeypatch):
    root = prepare(cli, project)
    mechanism = propose(cli, project, exportable=False)
    write_policy(root)
    monkeypatch.setattr(contribute_export, "probe_isolation", fake_probe(True, "network: none"))

    code = export(cli, project, mechanism)

    err = capsys.readouterr().err
    assert code == 1
    assert f"gate report for {mechanism} is not exportable" in err
    assert not (root / "Runtime" / "Contributions" / mechanism).exists()


def tree_outside_contributions(root: Path) -> set:
    base = root / "Runtime" / "Contributions"
    return {
        str(path.relative_to(root))
        for path in root.rglob("*")
        if path.is_file() and base not in path.parents
    }


def test_a_passing_report_writes_a_bundle_under_contributions_only(
    cli, project, capsys, monkeypatch
):
    root = prepare(cli, project)
    mechanism = propose(cli, project, exportable=True)
    make_ready(cli, project, root, mechanism)
    monkeypatch.setattr(contribute_export, "probe_isolation", fake_probe(True, "network: none"))
    before = tree_outside_contributions(root)

    code = export(cli, project, mechanism)

    assert code == 0
    bundle = root / "Runtime" / "Contributions" / mechanism
    assert sorted(path.name for path in bundle.iterdir()) == [
        "consent.json",
        "contribution.patch",
        "contribution.patch.sig",
        "manifest.json",
        "mechanism.yaml",
        "public_key.pub",
    ]
    manifest = json.loads((bundle / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["network"] == "none"
    assert manifest["mechanism_id"] == mechanism
    record = root / "Runtime" / "Contributions" / f"{mechanism}.yaml"
    assert (bundle / "mechanism.yaml").read_text(encoding="utf-8") == record.read_text(
        encoding="utf-8"
    )
    assert tree_outside_contributions(root) == before
