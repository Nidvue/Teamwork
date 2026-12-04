"""Consent, signature, revocation and the signed bundle.

The gate's preconditions are exercised through the CLI; E8 is exercised by
injecting a personal identity into the orphan builder, because the ambient git
config is not what decides whether a contribution is authored by a role. The
signature case runs the real ``ssh-keygen -Y sign/verify`` and skips only when
the host has no ssh-keygen.

Owner: developer. Layer: unit. Area: gates.
"""

from __future__ import annotations

import json
import os
import shutil
import stat
from pathlib import Path

import pytest

from teamwork import contribute_consent, contribute_export, engine

requires_ssh = pytest.mark.skipif(
    shutil.which("ssh-keygen") is None, reason="ssh-keygen is not installed"
)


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


def propose(cli, project: Path) -> str:
    draft = project / "draft.json"
    vocab = project / "vocab.txt"
    corpus = project / "corpus.txt"
    draft.write_text(json.dumps(clean_draft()), encoding="utf-8")
    vocab.write_text("zzz-absent-token\n", encoding="utf-8")
    corpus.write_text("zzz-absent-token\n", encoding="utf-8")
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


def write_policy(root: Path, mode: str = "mechanisms") -> None:
    policy = {"mode": mode, "k": 3, "approver": "owner", "upstream": "", "role": "developer"}
    (root / "ContributionPolicy.json").write_text(json.dumps(policy), encoding="utf-8")


def fake_probe():
    return lambda: contribute_export.Isolation(True, "network: none", ())


def export(cli, project: Path, mechanism: str, monkeypatch) -> int:
    monkeypatch.setattr(contribute_export, "probe_isolation", fake_probe())
    return cli("--project", project, "contribute", "export", "--mechanism", mechanism)


def bundle(root: Path, mechanism: str) -> Path:
    return root / "Runtime" / "Contributions" / mechanism


def test_export_without_policy_or_approval_is_refused(cli, project, capsys, monkeypatch):
    root = prepare(cli, project)
    mechanism = propose(cli, project)
    assert cli("--project", project, "contribute", "keygen") == 0

    assert export(cli, project, mechanism, monkeypatch) == 1
    assert "policy mode is off" in capsys.readouterr().err
    assert not bundle(root, mechanism).exists()

    write_policy(root)
    assert export(cli, project, mechanism, monkeypatch) == 1
    assert f"no approved consent record for {mechanism}" in capsys.readouterr().err
    assert not bundle(root, mechanism).exists()


@requires_ssh
def test_a_personal_author_is_refused_by_e8(cli, project, capsys):
    root = prepare(cli, project)
    mechanism = propose(cli, project)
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

    code = contribute_consent.export_bundle(
        root, mechanism, identity=("Operator", "operator@example.com")
    )

    assert code == 1
    assert "E8: the orphan commit is not authored and committed by a role mailbox" in (
        capsys.readouterr().err
    )
    assert not bundle(root, mechanism).exists()


@requires_ssh
def test_revoke_blocks_a_second_export(cli, project, monkeypatch):
    root = prepare(cli, project)
    mechanism = propose(cli, project)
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
    assert export(cli, project, mechanism, monkeypatch) == 0
    manifest = bundle(root, mechanism) / "manifest.json"
    before = manifest.read_bytes()

    assert (
        cli(
            "--project",
            project,
            "contribute",
            "revoke",
            mechanism,
            "--reason",
            "the upstream rejected the mechanism",
        )
        == 0
    )
    assert export(cli, project, mechanism, monkeypatch) == 1
    assert manifest.read_bytes() == before


@requires_ssh
def test_keygen_signs_and_ssh_keygen_verifies(cli, project):
    root = prepare(cli, project)
    assert cli("--project", project, "contribute", "keygen") == 0
    key, public = contribute_consent.key_paths(root)
    assert key.is_file()
    if os.name != "nt":
        assert stat.S_IMODE(key.stat().st_mode) == 0o600

    sample = project / "sample.txt"
    sample.write_text("a mechanism for the upstream\n", encoding="utf-8")
    signature = contribute_consent.sign_file(key, sample)
    principal = contribute_consent.role_identity("developer")[1]

    assert contribute_consent.verify_file(public, sample, signature, principal) is True


@requires_ssh
def test_keygen_signs_a_crlf_payload(cli, project):
    root = prepare(cli, project)
    assert cli("--project", project, "contribute", "keygen") == 0
    key, public = contribute_consent.key_paths(root)
    sample = project / "sample-crlf.txt"
    sample.write_bytes(b"a mechanism\r\nfor the upstream\r\n")

    signature = contribute_consent.sign_file(key, sample)

    assert b"\r\n" not in sample.read_bytes()
    principal = contribute_consent.role_identity("developer")[1]
    assert contribute_consent.verify_file(public, sample, signature, principal) is True


@requires_ssh
def test_audit_lists_an_export_with_its_hash(cli, project, monkeypatch, capsys):
    root = prepare(cli, project)
    mechanism = propose(cli, project)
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
    assert export(cli, project, mechanism, monkeypatch) == 0
    digest = contribute_consent.sha256_file(bundle(root, mechanism) / "manifest.json")

    assert cli("--project", project, "contribute", "audit") == 0

    out = capsys.readouterr().out
    assert f"- export {mechanism} sha256={digest}" in out
