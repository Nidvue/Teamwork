"""The CEO authorization must be signed, not merely chained (T-0048).

`authorized_reason` used to accept any `task.authorize` ledger record. The chain is
unkeyed, so a role could append one with a recomputed `prev`/`hash` and
`ledger verify` called it intact - a forged authorization. The sidecar HMAC the
ledger already writes for `ledger append` is now required for this one action:
a missing key, a missing or stale sidecar entry, a bad signature or a reason
edited after signing all mean unauthorized. The key is named by
`TEAMWORK_LEDGER_KEY_ENV`; the value lives only in the shell and is never stored.
"""

from __future__ import annotations

import json
from pathlib import Path

from support import team_root
from teamwork import engine

AGENTS = "ceo,developer-1,reviewer-1"
KEY_NAME = "T0048_TEST_LEDGER_KEY"
TEST_KEY = "test-ledger-key"
WHY = "the user authorized this irreversible change"


def keyed(monkeypatch) -> None:
    monkeypatch.setenv("TEAMWORK_LEDGER_KEY_ENV", KEY_NAME)
    monkeypatch.setenv(KEY_NAME, TEST_KEY)


def workspace(cli, project: Path) -> Path:
    assert cli("--project", project, "init", "--agents", AGENTS, "--no-git") == 0
    assert cli("--project", project, "task", "add", "developer", "ship it", "--priority", "P0") == 0
    return team_root(project)


def authorize(cli, project: Path) -> int:
    return cli(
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


def rewrite_last_detail(root: Path, detail: str) -> None:
    """Change the last record's detail and recompute its hash: a chain-intact forgery."""
    path = engine.ledger_path(root)
    lines = path.read_text(encoding="utf-8").splitlines()
    record = json.loads(lines[-1])
    record["detail"] = detail
    record["hash"] = engine._digest(
        record.get("prev", ""), {key: value for key, value in record.items() if key != "hash"}
    )
    lines[-1] = json.dumps(record, ensure_ascii=False, sort_keys=True)
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    engine.ledger_head_path(root).write_text(
        json.dumps({"n": record["n"], "hash": record["hash"]}) + "\n", encoding="utf-8"
    )


def test_a_signed_authorization_is_accepted(cli, project: Path, monkeypatch) -> None:
    keyed(monkeypatch)
    root = workspace(cli, project)

    assert authorize(cli, project) == 0

    assert engine.authorized_reason(root, {"id": "T-0001"}) == WHY
    assert engine.ledger_signatures_path(root).is_file()


def test_a_recomputed_digest_with_no_signature_is_refused(cli, project: Path, monkeypatch) -> None:
    keyed(monkeypatch)
    root = workspace(cli, project)
    assert authorize(cli, project) == 0

    monkeypatch.delenv(KEY_NAME)
    engine.ledger_append(
        root,
        "task.authorize",
        "CEO",
        "T-0001",
        "closed lane authorized: forged without a signature",
        "",
        "developer",
    )
    monkeypatch.setenv(KEY_NAME, TEST_KEY)

    assert engine.authorized_reason(root, {"id": "T-0001"}) == ""
    assert engine.ledger_verify(root, _locked=True) == [], "the chain alone still looks intact"


def test_a_reason_edited_after_signing_is_refused(cli, project: Path, monkeypatch) -> None:
    keyed(monkeypatch)
    root = workspace(cli, project)
    assert authorize(cli, project) == 0

    rewrite_last_detail(root, "closed lane authorized: edited after signing")

    assert engine.authorized_reason(root, {"id": "T-0001"}) == ""


def test_no_key_refuses_authorize_and_an_unsigned_record_opens_nothing(
    cli, project: Path, monkeypatch, capsys
) -> None:
    monkeypatch.delenv("TEAMWORK_LEDGER_KEY_ENV", raising=False)
    root = workspace(cli, project)
    before = engine.ledger_path(root).read_text(encoding="utf-8")

    code = authorize(cli, project)

    assert code != 0
    assert "TEAMWORK_LEDGER_KEY_ENV" in capsys.readouterr().err
    assert engine.ledger_path(root).read_text(encoding="utf-8") == before
    assert not engine.ledger_signatures_path(root).exists()

    engine.ledger_append(
        root,
        "task.authorize",
        "CEO",
        "T-0001",
        "closed lane authorized: legacy unsigned record",
        "",
        "developer",
    )
    assert engine.authorized_reason(root, {"id": "T-0001"}) == ""


def test_ledger_verify_with_the_key_catches_the_forged_line(
    cli, project: Path, monkeypatch
) -> None:
    keyed(monkeypatch)
    root = workspace(cli, project)
    assert authorize(cli, project) == 0
    rewrite_last_detail(root, "closed lane authorized: forged and re-digested")

    monkeypatch.delenv(KEY_NAME)
    without_key = engine.ledger_verify(root, _locked=True)
    assert without_key == [], "the unkeyed chain accepts the recomputed digest"

    monkeypatch.setenv(KEY_NAME, TEST_KEY)
    with_key = engine.ledger_verify(root, _locked=True)
    assert with_key, "the signature sidecar must catch the edited line"
    assert any("sign" in problem or "payload" in problem for problem in with_key), with_key


def test_the_missing_key_is_named_instead_of_reported_as_unsigned(monkeypatch) -> None:
    monkeypatch.delenv("TEAMWORK_LEDGER_KEY_ENV", raising=False)
    assert "TEAMWORK_LEDGER_KEY_ENV is not set" in engine.ledger_key_hint()

    monkeypatch.setenv("TEAMWORK_LEDGER_KEY_ENV", KEY_NAME)
    monkeypatch.delenv(KEY_NAME, raising=False)
    hint = engine.ledger_key_hint()
    assert KEY_NAME in hint and "empty" in hint

    keyed(monkeypatch)
    assert engine.ledger_key_hint() == ""
