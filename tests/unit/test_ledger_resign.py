"""Rotating the signing key re-signs the sidecar instead of a hand rewrite (T-0052).

Every sidecar entry carries an HMAC over its payload under the key named by
``TEAMWORK_LEDGER_KEY_ENV``. A new key makes every old signature stale, so
``ledger verify`` refuses the trail and an operator used to rewrite
``Ledger.signatures.jsonl`` by hand, leaving no ledger row. ``ledger resign``
rewrites only ``sig``/``alg`` over the existing payloads, appends ``ledger.resign``
and verifies, so the rotation is itself in the audit trail.
"""

from __future__ import annotations

from pathlib import Path

from support import team_root
from teamwork import engine

AGENTS = "ceo,developer-1,reviewer-1"
KEY_NAME = "T0052_TEST_LEDGER_KEY"
KEY_A = "ledger-key-a"
KEY_B = "ledger-key-b"
WHY = "the user authorized this irreversible change"


def use_key(monkeypatch, value: str) -> None:
    monkeypatch.setenv("TEAMWORK_LEDGER_KEY_ENV", KEY_NAME)
    monkeypatch.setenv(KEY_NAME, value)


def workspace(cli, project: Path, monkeypatch) -> Path:
    use_key(monkeypatch, KEY_A)
    assert cli("--project", project, "init", "--agents", AGENTS, "--no-git") == 0
    assert cli("--project", project, "task", "add", "developer", "ship it", "--priority", "P0") == 0
    return team_root(project)


def sidecar(root: Path) -> Path:
    return engine.ledger_signatures_path(root)


def resign(cli, project: Path) -> int:
    return cli("--project", project, "ledger", "resign")


def last_action(root: Path) -> str:
    records = engine.ledger_read(root)
    return str(records[-1].get("action")) if records else ""


def test_resign_rekeys_a_mixed_sidecar_and_verifies(cli, project: Path, monkeypatch) -> None:
    root = workspace(cli, project, monkeypatch)
    use_key(monkeypatch, KEY_B)
    assert (
        cli(
            "--project",
            project,
            "authorize",
            "developer",
            "T-0001",
            "--reason",
            WHY,
            "--by",
            "ceo",
        )
        == 0
    )
    assert engine.ledger_verify(root, _locked=True), "the A-signed records must fail under B"
    before = len(sidecar(root).read_text(encoding="utf-8").splitlines())

    assert resign(cli, project) == 0

    assert engine.ledger_verify(root, _locked=True) == []
    assert len(sidecar(root).read_text(encoding="utf-8").splitlines()) == before + 1
    assert last_action(root) == "ledger.resign"
    assert f"re-signed {before} signature(s)" in str(engine.ledger_read(root)[-1]["detail"])


def test_no_key_refuses_and_leaves_the_sidecar_byte_identical(
    cli, project: Path, monkeypatch, capsys
) -> None:
    root = workspace(cli, project, monkeypatch)
    before = sidecar(root).read_bytes()
    monkeypatch.delenv("TEAMWORK_LEDGER_KEY_ENV", raising=False)

    assert resign(cli, project) == 2

    assert "TEAMWORK_LEDGER_KEY_ENV" in capsys.readouterr().err
    assert sidecar(root).read_bytes() == before
    assert last_action(root) != "ledger.resign"


def test_a_corrupt_line_refuses_and_leaves_the_sidecar_byte_identical(
    cli, project: Path, monkeypatch, capsys
) -> None:
    root = workspace(cli, project, monkeypatch)
    path = sidecar(root)
    with path.open("a", encoding="utf-8") as fh:
        fh.write("{not json\n")
    before = path.read_bytes()

    assert resign(cli, project) == 2

    assert "unreadable" in capsys.readouterr().err
    assert path.read_bytes() == before
    assert last_action(root) != "ledger.resign"


def test_resign_keeps_a_signed_authorization_reason(cli, project: Path, monkeypatch) -> None:
    root = workspace(cli, project, monkeypatch)
    use_key(monkeypatch, KEY_B)
    assert (
        cli(
            "--project",
            project,
            "authorize",
            "developer",
            "T-0001",
            "--reason",
            WHY,
            "--by",
            "ceo",
        )
        == 0
    )
    assert engine.authorized_reason(root, {"id": "T-0001"}) == WHY

    assert resign(cli, project) == 0

    assert engine.authorized_reason(root, {"id": "T-0001"}) == WHY
