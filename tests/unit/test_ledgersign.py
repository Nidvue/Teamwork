"""Unit: optional HMAC-SHA256 signing of ledger lines."""

from __future__ import annotations

import ast
from pathlib import Path

from teamwork import ledgersign
from teamwork.ledgersign import sign_chain, sign_line, verify_chain, verify_line

SECRET = b"ledger-signing-key"


def test_sign_and_verify_round_trip() -> None:
    line = '{"event":"commit","rev":"abc1234"}'
    entry = sign_line(line, SECRET)
    assert set(entry) == {"payload", "sig", "alg"}
    assert entry["payload"] == line
    assert entry["alg"] == "hmac-sha256"
    assert len(entry["sig"]) == 64
    assert verify_line(entry, SECRET) is True


def test_tampered_payload_fails() -> None:
    entry = sign_line("original line", SECRET)
    tampered = dict(entry, payload="tampered line")
    assert verify_line(tampered, SECRET) is False


def test_wrong_secret_fails() -> None:
    entry = sign_line("line", SECRET)
    assert verify_line(entry, b"wrong-key") is False


def test_missing_empty_wrong_alg_and_malformed_entries_fail() -> None:
    signed = sign_line("line", SECRET)
    bad_entries: list[object] = [
        {"payload": "line", "alg": "hmac-sha256"},
        {"payload": "line", "sig": "", "alg": "hmac-sha256"},
        {"payload": "line", "sig": signed["sig"], "alg": "sha512"},
        {"payload": "line", "sig": signed["sig"]},
        {"payload": 123, "sig": signed["sig"], "alg": "hmac-sha256"},
        {"payload": "line", "sig": 123, "alg": "hmac-sha256"},
        {"payload": "line", "sig": "not-a-hex-sig-é", "alg": "hmac-sha256"},
        "line",
        None,
    ]
    for entry in bad_entries:
        assert verify_line(entry, SECRET) is False


def test_chain_all_signed_verifies() -> None:
    entries = sign_chain(["line-1", "line-2", "line-3"], SECRET)
    assert verify_chain(entries, SECRET) == {"ok": True, "count": 3, "first_bad": None}


def test_chain_tampered_entry_reports_first_bad() -> None:
    entries = sign_chain(["line-1", "line-2", "line-3"], SECRET)
    entries[1]["payload"] = "tampered"
    assert verify_chain(entries, SECRET) == {"ok": False, "count": 3, "first_bad": 1}


def test_legacy_unsigned_entries_are_accepted() -> None:
    entries: list[object] = ["legacy line", {"payload": "another legacy line"}]
    assert verify_chain(entries, SECRET) == {"ok": True, "count": 2, "first_bad": None}
    assert verify_line({"payload": "another legacy line"}, SECRET) is False


def test_mixed_chain_with_bad_entry_reports_first_bad() -> None:
    entries: list[object] = ["legacy line", sign_line("line", SECRET), {"payload": "x", "sig": ""}]
    assert verify_chain(entries, SECRET) == {"ok": False, "count": 3, "first_bad": 2}


def test_empty_chain_is_ok() -> None:
    assert verify_chain([], SECRET) == {"ok": True, "count": 0, "first_bad": None}


def test_no_engine_import_proved_by_ast() -> None:
    source = Path(ledgersign.__file__ or "").read_text(encoding="utf-8")
    tree = ast.parse(source)
    modules: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            modules.update(alias.name.split(".")[0] for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            modules.add(node.module.split(".")[0])
    assert "engine" not in modules
    assert modules <= {"__future__", "collections", "hashlib", "hmac"}
