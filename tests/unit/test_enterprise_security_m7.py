"""Unit: Milestone M7 Wave 1B security hardening tests."""

from __future__ import annotations

import argparse
import hashlib
import hmac
import http.client
import io
import json
import secrets
import sys
import threading
import types
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

import pytest

from teamwork import (
    backends,
    contribute_gate,
    contribute_intake,
    controlplane,
    events,
    grades,
    mcp,
    policy,
)
from teamwork import logging as event_log
from teamwork.commands import enterprise
from teamwork.contribute_consent import Refused


@contextmanager
def _serve(state: controlplane.ControlPlaneState) -> Iterator[int]:
    server = controlplane.create_server(state, host="127.0.0.1", port=0)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield int(server.server_address[1])
    finally:
        controlplane.begin_shutdown(server, state)
        thread.join(timeout=3.0)
        controlplane.finish_shutdown(server, state, timeout=3.0)


def test_patch_sections_parses_c_quoted_headers_and_fails_closed() -> None:
    patch = (
        'diff --git "a/dir name/old \\"file\\".py" "b/dir name/new \\303\\251.py"\n'
        "similarity index 100%\n"
        'rename from "dir name/old \\"file\\".py"\n'
        'rename to "dir name/new \\303\\251.py"\n'
    )
    sections = contribute_intake.patch_sections(patch)
    assert len(sections) == 1
    assert sections[0]["src_path"] == 'dir name/old "file".py'
    assert sections[0]["path"] == "dir name/new \u00e9.py"
    assert sections[0]["rename_from"] == 'dir name/old "file".py'
    assert contribute_intake.deleted_files(patch) == ['dir name/old "file".py']

    with pytest.raises(Refused):
        contribute_intake.check_patch_text(patch, "")

    bad_patches = [
        'diff --git "a/unterminated b/ok.py\n@@ -1 +1 @@\n+x\n',
        'diff --git "a/bad\\x20.py" "b/ok.py"\n@@ -1 +1 @@\n+x\n',
        "diff --git foo.py b/foo.py\n@@ -1 +1 @@\n+x\n",
        'diff --git "a/ok.py" "b/ok.py" trailing\n@@ -1 +1 @@\n+x\n',
        "diff --git a/ok.py b/ok.py\nrename from \n",
        'diff --git a/ok.py b/ok.py\nrename from "unterminated\n',
    ]
    for bad in bad_patches:
        with pytest.raises(Refused):
            contribute_intake.patch_sections(bad)


def test_move_without_delete_mode_is_refused_and_src_path_reaches_undo_class() -> None:
    move_patch = (
        "diff --git a/policy.toml b/docs/notes.txt\n"
        "index 1111111..2222222 100644\n"
        "--- a/policy.toml\n"
        "+++ b/docs/notes.txt\n"
        "@@ -1 +1 @@\n"
        "-old = 1\n"
        "+new = 1\n"
    )
    assert contribute_intake.deleted_files(move_patch) == ["policy.toml"]
    with pytest.raises(Refused, match="deletes a file: policy.toml"):
        contribute_intake.check_patch_text(move_patch, "")

    rows = contribute_intake.changed_rows(move_patch, [])
    assert ("policy.toml", 0, 1, False) in rows
    undo_cls, reason = grades.undo_class(rows)
    assert undo_cls == "closed"
    assert "policy.toml" in reason

    new_file_patch = (
        "diff --git /dev/null b/added.txt\n"
        "new file mode 100644\n"
        "--- /dev/null\n"
        "+++ b/added.txt\n"
        "@@ -0,0 +1 @@\n"
        "+hello\n"
    )
    assert contribute_intake.deleted_files(new_file_patch) == []

    mismatch_rename = (
        "diff --git a/benign.txt b/benign.txt\n"
        "rename from src/teamwork/hooks.py\n"
        "--- a/benign.txt\n"
        "+++ b/benign.txt\n"
        "@@ -1 +1 @@\n"
        "-a\n"
        "+b\n"
    )
    assert contribute_intake.deleted_files(mismatch_rename) == ["src/teamwork/hooks.py"]
    rows_rename = contribute_intake.changed_rows(mismatch_rename, [])
    assert ("src/teamwork/hooks.py", 0, 0, False) in rows_rename
    assert grades.undo_class(rows_rename)[0] == "closed"


def test_consent_records_filters_revoked_and_requires_non_empty_deployment(tmp_path: Path) -> None:
    consent_dir = tmp_path / "consent"
    consent_dir.mkdir()
    (consent_dir / "active.json").write_text(
        json.dumps({"deployment": "  dep-alpha  ", "sample": "rare-word"}), encoding="utf-8"
    )
    (consent_dir / "pubkey.json").write_text(
        json.dumps({"deployment_public_key": "pub-beta", "sample": "rare-word"}), encoding="utf-8"
    )
    (consent_dir / "revoked.json").write_text(
        json.dumps({"deployment": "dep-revoked", "sample": "rare-word"}), encoding="utf-8"
    )
    (consent_dir / "revoked.revoked.json").write_text(
        json.dumps({"deployment": "dep-revoked"}), encoding="utf-8"
    )
    (consent_dir / "orphan.revoked.json").write_text(
        json.dumps({"deployment": "dep-orphan"}), encoding="utf-8"
    )
    (consent_dir / "empty.json").write_text(
        json.dumps({"deployment": "   ", "deployment_public_key": ""}), encoding="utf-8"
    )
    (consent_dir / "numeric.json").write_text(json.dumps({"deployment": 12345}), encoding="utf-8")
    (consent_dir / "list.json").write_text(json.dumps(["dep-list"]), encoding="utf-8")

    records = contribute_gate.consent_records(consent_dir)
    ids = [dep for dep, _body in records]
    assert ids == ["dep-alpha", "pub-beta"]


def test_events_truncates_torn_and_corrupt_tails_and_rejects_non_ascii_sig(tmp_path: Path) -> None:
    secret = secrets.token_bytes(32)
    log_path = tmp_path / "Events.jsonl"
    bus = events.EventBus(log_path=log_path, secret=secret)

    first = bus.emit("a.one", {"n": 1})
    assert events.verify_record(first, secret) is True
    forged = dict(first)
    forged["sig"] = "é" * 64
    assert events.verify_record(forged, secret) is False

    valid_prefix = log_path.read_bytes()
    log_path.write_bytes(valid_prefix + b'{"event_type":"torn"')
    second = bus.emit("a.two", {"n": 2})
    assert second["prev_hash"] == first["sig"]
    assert [row["event_type"] for row in bus.replay()] == ["a.one", "a.two"]

    log_path.write_bytes(log_path.read_bytes() + b'{"event_type":"unsigned"}\n')
    third = bus.emit("a.three", {"n": 3})
    assert third["prev_hash"] == second["sig"]
    assert [row["event_type"] for row in bus.replay()] == ["a.one", "a.two", "a.three"]

    no_nl_valid = json.dumps(third, sort_keys=True).encode("utf-8")
    prefix_two = b"\n".join(log_path.read_bytes().splitlines()[:2]) + b"\n"
    log_path.write_bytes(prefix_two + no_nl_valid)
    fourth = bus.emit("a.four", {"n": 4})
    assert fourth["prev_hash"] == second["sig"]
    assert [row["event_type"] for row in bus.replay()] == ["a.one", "a.two", "a.four"]

    log_path.write_bytes(b"corrupt\n{still-bad")
    fresh = bus.emit("a.reset", {"n": 0})
    assert fresh["prev_hash"] == events.GENESIS_HASH
    assert [row["event_type"] for row in bus.replay()] == ["a.reset"]

    big_log = tmp_path / "BigEvents.jsonl"
    big_bus = events.EventBus(log_path=big_log, secret=secret)
    big_first = big_bus.emit("a.big", {"blob": "x" * 70000})
    big_log.write_bytes(big_log.read_bytes() + b'{"broken"')
    big_second = big_bus.emit("a.after", {"ok": True})
    assert big_second["prev_hash"] == big_first["sig"]
    assert len(big_bus.replay()) == 2


def test_controlplane_ascii_sig_recursion_placeholder_and_window(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    secret = secrets.token_bytes(16)
    assert controlplane.IDEMPOTENCY_WINDOW_SECONDS == 660.0
    assert controlplane.verify_webhook_signature(b"{}", "sha256=" + "é" * 64, secret) is False

    placeholder_key = "<REPLACE_WITH_WEBHOOK_KEY>"
    placeholder_tok = "<REPLACE_WITH_CONTROLPLANE_TOKEN>"
    with pytest.raises(ValueError, match="placeholder"):
        controlplane.ControlPlaneState(repo=tmp_path, signing_key=placeholder_key.encode("utf-8"))
    with pytest.raises(ValueError, match="placeholder"):
        controlplane.ControlPlaneState(repo=tmp_path, auth_token=placeholder_tok)
    monkeypatch.setenv("TEAMWORK_CONTROLPLANE_TOKEN", placeholder_tok)
    with pytest.raises(ValueError, match="placeholder"):
        controlplane.ControlPlaneState(repo=tmp_path)
    monkeypatch.delenv("TEAMWORK_CONTROLPLANE_TOKEN", raising=False)

    state = controlplane.ControlPlaneState(repo=tmp_path, signing_key=secret)
    monkeypatch.setenv("TEAMWORK_CONTROLPLANE_TOKEN", placeholder_tok)
    with pytest.raises(ValueError, match="placeholder"):
        state.auth_token()
    monkeypatch.delenv("TEAMWORK_CONTROLPLANE_TOKEN", raising=False)

    deep_json = ("[" * 2000 + "]" * 2000).encode("utf-8")
    sig = "sha256=" + hmac.new(secret, deep_json, hashlib.sha256).hexdigest()
    with _serve(state) as port:
        conn = http.client.HTTPConnection("127.0.0.1", port, timeout=3.0)
        try:
            conn.request(
                "POST",
                "/webhook",
                body=deep_json,
                headers={"Content-Type": "application/json", "X-Teamwork-Signature": sig},
            )
            resp = conn.getresponse()
            body = json.loads(resp.read().decode("utf-8"))
            assert resp.status == 400
            assert body == {"error": "invalid_json"}
        finally:
            conn.close()


def test_cmd_serve_rejects_placeholders(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("TW_TEST_HOOK_ENV", "<REPLACE_WITH_WEBHOOK_KEY>")
    args = argparse.Namespace(
        project=str(tmp_path),
        team="ops",
        host="127.0.0.1",
        port=0,
        signing_key_env="TW_TEST_HOOK_ENV",
        db=None,
    )
    assert enterprise.cmd_serve(args) == 2
    assert "placeholder" in capsys.readouterr().err

    monkeypatch.setenv("TW_TEST_HOOK_ENV", secrets.token_hex(16))
    monkeypatch.setenv("TEAMWORK_CONTROLPLANE_TOKEN", "<REPLACE_WITH_CONTROLPLANE_TOKEN>")
    assert enterprise.cmd_serve(args) == 2
    assert "placeholder" in capsys.readouterr().err


def test_policy_case_insensitive_policy_toml_and_zero_budget_uncapped() -> None:
    pol = policy.load_policy()
    for candidate in (
        "policy.toml",
        "Policy.toml",
        "POLICY.TOML",
        "sub/policy.toml",
        "sub/PoLiCy.ToMl",
    ):
        assert policy.is_protected_path(pol, candidate) is True

    unprotected = policy.Policy(
        policy_version=1,
        protected_paths=("secrets/**",),
        fast_paths=(),
        deep_paths=(),
        max_tokens_per_task=0,
        max_usd_per_milestone=0.0,
        hard_stop=True,
        require_signed_ledger=False,
        sandbox_mode="local",
    )
    assert policy.is_protected_path(unprotected, "policy.toml") is False
    verdict = policy.evaluate_budget(unprotected, tokens=9999999, usd=9999.0)
    assert verdict.allowed is True
    assert verdict.reasons == ()

    tokens_only = policy.Policy(
        policy_version=1,
        protected_paths=(),
        fast_paths=(),
        deep_paths=(),
        max_tokens_per_task=100,
        max_usd_per_milestone=0.0,
        hard_stop=True,
        require_signed_ledger=False,
        sandbox_mode="local",
    )
    res_tok = policy.evaluate_budget(tokens_only, tokens=150, usd=500.0)
    assert res_tok.allowed is False
    assert len(res_tok.reasons) == 1
    assert "tokens" in res_tok.reasons[0]


def test_mcp_enforces_max_header_lines_for_text_and_bytes() -> None:
    assert mcp.MAX_HEADER_LINES == 64
    payload = '{"jsonrpc":"2.0","id":1,"method":"ping"}'
    payload_bytes = payload.encode("utf-8")

    ok_headers = [f"X-Pad-{idx}: v" for idx in range(mcp.MAX_HEADER_LINES - 1)]
    ok_headers.append(f"Content-Length: {len(payload_bytes)}")
    ok_frame = ("\r\n".join(ok_headers) + "\r\n\r\n" + payload).encode("utf-8")

    bad_headers = [f"X-Pad-{idx}: v" for idx in range(mcp.MAX_HEADER_LINES)]
    bad_headers.append(f"Content-Length: {len(payload_bytes)}")
    bad_frame = ("\r\n".join(bad_headers) + "\r\n\r\n" + '{"ignored":1}\n').encode("utf-8")
    combined_bad = bad_frame + ok_frame

    text_ok = list(mcp._iter_framed_text(io.StringIO(ok_frame.decode("utf-8"))))
    assert text_ok == [("content-length", payload, None)]

    text_bad = list(mcp._iter_framed_text(io.StringIO(combined_bad.decode("utf-8"))))
    assert text_bad[0] == ("content-length", None, mcp.INVALID_REQUEST)
    assert text_bad[-1] == ("content-length", payload, None)

    byte_ok = list(mcp._iter_framed_bytes(io.TextIOWrapper(io.BytesIO(ok_frame), encoding="utf-8")))
    assert byte_ok == [("content-length", payload, None)]

    byte_bad = list(
        mcp._iter_framed_bytes(io.TextIOWrapper(io.BytesIO(combined_bad), encoding="utf-8"))
    )
    assert byte_bad[0] == ("content-length", None, mcp.INVALID_REQUEST)
    assert byte_bad[-1] == ("content-length", payload, None)

    eof_headers = (
        "\r\n".join(f"X-Eof-{i}: 1" for i in range(mcp.MAX_HEADER_LINES + 5)) + "\r\n"
    ).encode("utf-8")
    assert list(mcp._iter_framed_text(io.StringIO(eof_headers.decode("utf-8")))) == [
        ("content-length", None, mcp.INVALID_REQUEST)
    ]
    assert list(
        mcp._iter_framed_bytes(io.TextIOWrapper(io.BytesIO(eof_headers), encoding="utf-8"))
    ) == [("content-length", None, mcp.INVALID_REQUEST)]


def test_postgres_put_record_epoch_none_requires_epoch_zero(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    seen_sql: list[str] = []
    insert_results: list[Any] = [
        types.SimpleNamespace(rowcount=1),
        types.SimpleNamespace(rowcount=0),
        types.SimpleNamespace(fetchone=lambda: (1,)),
    ]

    class StubConn:
        closed = False

        def execute(self, sql: str, _params: Any = None) -> Any:
            seen_sql.append(sql)
            if "INSERT INTO teamwork_records" in sql:
                return insert_results.pop(0)
            return types.SimpleNamespace(fetchone=lambda: (1,), rowcount=1)

        def commit(self) -> None:
            pass

        def rollback(self) -> None:
            pass

        def close(self) -> None:
            pass

    monkeypatch.setitem(
        sys.modules, "psycopg", types.SimpleNamespace(connect=lambda *_a, **_k: StubConn())
    )
    monkeypatch.setenv("TEAMWORK_POSTGRES_DSN", "postgresql://example/db")
    store = backends.PostgresStore()
    store.put_record("task", "T-1", {"ok": True})
    assert any("WHERE teamwork_records.epoch = 0" in sql for sql in seen_sql)
    with pytest.raises(ValueError, match="cannot be overwritten without epoch"):
        store.put_record("task", "T-1", {"ok": False})
    store.put_record("task", "T-1", {"ok": True})


def test_logging_redacts_non_primitive_values() -> None:
    class ObjWithCreds:
        def __str__(self) -> str:
            return "failed https://alice:password123@example.invalid/api"

    buf = io.StringIO()
    event_log.configure("INFO", sink=buf)
    try:
        record = event_log.emit(
            "probe", err=ObjWithCreds(), count=3, flag=True, empty=None, ratio=1.5
        )
    finally:
        event_log.configure("INFO", sink=None)

    fields = record["fields"]
    assert fields["count"] == 3
    assert fields["flag"] is True
    assert fields["empty"] is None
    assert fields["ratio"] == 1.5
    assert fields["err"] == "failed https://<redacted>@example.invalid/api"
    parsed = json.loads(buf.getvalue().strip())
    assert "password123" not in buf.getvalue()
    assert parsed["fields"]["err"] == "failed https://<redacted>@example.invalid/api"
