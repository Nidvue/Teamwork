"""The offline contribution gate: schema, vocabulary, rarity, containment, privacy.

Every case plants one defect in an otherwise clean draft and asserts the exact
refusal on stderr and exit code 1, so the gate fails for that reason and not by
accident. The clean control proves the same draft reaches the writer.

Owner: developer. Layer: unit. Area: gates.
"""

from __future__ import annotations

import json
from pathlib import Path

from teamwork import engine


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
        "observed_in": {
            "deployments": 3,
            "domains": ["web"],
            "stacks": ["python"],
        },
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


def write_files(project: Path, draft: dict, vocab: list, corpus: list) -> tuple:
    draft_path = project / "draft.json"
    vocab_path = project / "vocab.txt"
    corpus_path = project / "corpus.txt"
    draft_path.write_text(json.dumps(draft), encoding="utf-8")
    vocab_path.write_text("\n".join(vocab) + "\n", encoding="utf-8")
    corpus_path.write_text("\n".join(corpus) + ("\n" if corpus else ""), encoding="utf-8")
    return draft_path, vocab_path, corpus_path


def propose(project: Path, draft: dict, vocab: list, corpus: list, cli) -> int:
    draft_path, vocab_path, corpus_path = write_files(project, draft, vocab, corpus)
    return cli(
        "--project",
        project,
        "contribute",
        "propose",
        "--draft",
        draft_path,
        "--vocab",
        vocab_path,
        "--upstream-corpus",
        corpus_path,
    )


def test_a_planted_private_token_is_refused_by_the_vocabulary(cli, project, capsys):
    prepare(cli, project)
    draft = clean_draft()
    draft["check"] = "the acme guard is asserted"

    code = propose(project, draft, ["acme"], ["acme"], cli)

    err = capsys.readouterr().err
    assert code == 1
    assert "E2 vocabulary failed: token 'acme' appears in the private vocabulary" in err


def test_a_rare_token_with_an_empty_corpus_is_written_unverified(cli, project, capsys):
    root = prepare(cli, project)
    draft = clean_draft()
    draft["invariant"] = "A missing widget-9f3a check lets a defect pass silently."

    code = propose(project, draft, ["zzz-absent-token"], [], cli)

    out = capsys.readouterr().out
    assert code == 0
    assert "E3 rarity: unverified (upstream corpus is empty)" in out
    written = list((root / "Runtime" / "Contributions").glob("tw-m-*.yaml"))
    assert len(written) == 1
    assert "exportable: false" in written[0].read_text(encoding="utf-8")


def test_a_rare_token_in_the_upstream_corpus_is_exportable(cli, project):
    root = prepare(cli, project)
    draft = clean_draft()
    draft["invariant"] = "A missing widget-9f3a check lets a defect pass silently."

    code = propose(project, draft, ["zzz-absent-token"], ["widget-9f3a"], cli)

    assert code == 0
    written = list((root / "Runtime" / "Contributions").glob("tw-m-*.yaml"))
    assert len(written) == 1
    assert "exportable: true" in written[0].read_text(encoding="utf-8")


def test_a_verbatim_private_sentence_is_refused_by_containment(cli, project, capsys):
    root = prepare(cli, project)
    private = "the ledger records every operator action twice under the lock"
    (root / "Knowledge.md").write_text(f"# Knowledge\n\n{private}\n", encoding="utf-8")
    draft = clean_draft()
    draft["invariant"] = "The ledger records every operator action twice under the lock."

    code = propose(project, draft, ["zzz-absent-token"], ["zzz-absent-token"], cli)

    err = capsys.readouterr().err
    assert code == 1
    assert "E4 containment failed: 8-word shingle appears in" in err


def test_an_unknown_field_is_refused_by_the_schema(cli, project, capsys):
    prepare(cli, project)
    draft = clean_draft()
    draft["novel_field"] = "not in the schema"

    code = propose(project, draft, ["zzz-absent-token"], ["zzz-absent-token"], cli)

    err = capsys.readouterr().err
    assert code == 1
    assert "E1 schema failed: unknown field 'novel_field'" in err


def test_a_code_block_is_refused_by_the_schema(cli, project, capsys):
    prepare(cli, project)
    draft = clean_draft()
    draft["invariant"] = "A check is asserted ```python``` in the patch."

    code = propose(project, draft, ["zzz-absent-token"], ["zzz-absent-token"], cli)

    err = capsys.readouterr().err
    assert code == 1
    assert "E1 schema failed: field 'invariant' contains a code block" in err


def test_a_credential_is_refused_by_the_privacy_scan(cli, project, capsys):
    prepare(cli, project)
    draft = clean_draft()
    token = "ghp_" + "0123456789" + "abcdefghij" + "ABCDEFGHIJ" + "012345"
    draft["price"] = f"one token {token}"

    code = propose(project, draft, ["zzz-absent-token"], ["zzz-absent-token"], cli)

    err = capsys.readouterr().err
    assert code == 1
    assert "E5 privacy failed: rule '" in err


def test_a_clean_draft_passes_every_check_and_is_written(cli, project, capsys):
    root = prepare(cli, project)

    code = propose(project, clean_draft(), ["zzz-absent-token"], ["zzz-absent-token"], cli)

    out = capsys.readouterr().out
    assert code == 0
    for check in (
        "E1 schema: pass",
        "E2 vocabulary: pass",
        "E3 rarity: pass",
        "E4 containment: pass",
        "E5 privacy: pass",
    ):
        assert check in out
    written = list((root / "Runtime" / "Contributions").glob("tw-m-*.yaml"))
    assert len(written) == 1
    body = written[0].read_text(encoding="utf-8")
    assert "exportable: true" in body
    assert body.startswith('mechanism_id: "tw-m-')
