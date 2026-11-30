"""Unit: scoped capability tokens against the frozen contract (Architecture 23.3)."""

from __future__ import annotations

import base64
import hashlib
import hmac
import json

import pytest

from teamwork.capabilities import ROLE_SCOPES, issue_token, verify_token

SECRET = "unit-test-secret"
NOW = 1_700_000_000


def _b64url(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")


def _signed_body(body: str) -> str:
    signature = hmac.new(SECRET.encode("utf-8"), body.encode("ascii"), hashlib.sha256).digest()
    return f"{body}.{_b64url(signature)}"


def test_issue_then_verify_ok() -> None:
    token = issue_token(SECRET, ["code:write", "tests:run"], "dev-4", now=NOW)
    verdict = verify_token(SECRET, token, "code:write", now=NOW)
    assert verdict == {
        "ok": True,
        "subject": "dev-4",
        "scopes": ["code:write", "tests:run"],
        "reason": "ok",
    }


def test_payload_carries_the_frozen_fields() -> None:
    token = issue_token(SECRET, ["code:write"], "dev-4", ttl_seconds=90, now=NOW)
    body = token.split(".")[0]
    payload = json.loads(base64.urlsafe_b64decode(body + "=" * (-len(body) % 4)))
    assert set(payload) == {"sub", "scopes", "iat", "exp", "nonce"}
    assert payload["sub"] == "dev-4"
    assert payload["iat"] == NOW
    assert payload["exp"] - payload["iat"] == 90
    assert payload["scopes"] == ["code:write"]
    assert payload["nonce"]


@pytest.mark.parametrize("segment", ["payload", "signature"])
def test_tampered_token_fails(segment: str) -> None:
    token = issue_token(SECRET, ["code:write"], "dev-4", now=NOW)
    body, signature = token.split(".")
    if segment == "payload":
        forged_body = _b64url(b'{"sub":"attacker"}')
        tampered = f"{forged_body}.{signature}"
    else:
        raw = bytearray(base64.urlsafe_b64decode(signature + "=" * (-len(signature) % 4)))
        raw[0] ^= 0xFF
        tampered = f"{body}.{_b64url(bytes(raw))}"
    verdict = verify_token(SECRET, tampered, "code:write", now=NOW)
    assert verdict["ok"] is False
    assert verdict["reason"] == "bad_signature"


def test_expired_at_now_above_exp_but_valid_at_exp() -> None:
    token = issue_token(SECRET, ["code:write"], "dev-4", ttl_seconds=60, now=NOW)
    assert verify_token(SECRET, token, "code:write", now=NOW + 60)["ok"] is True
    expired = verify_token(SECRET, token, "code:write", now=NOW + 61)
    assert expired["ok"] is False
    assert expired["reason"] == "expired"


def test_missing_scope_fails() -> None:
    token = issue_token(SECRET, ["code:write"], "dev-4", now=NOW)
    verdict = verify_token(SECRET, token, "review:verdict", now=NOW)
    assert verdict["ok"] is False
    assert verdict["reason"] == "missing_scope"


@pytest.mark.parametrize("required", ["code:write", "review:verdict", "tests:certify"])
def test_wildcard_scope_satisfies_any_required_scope(required: str) -> None:
    token = issue_token(SECRET, ROLE_SCOPES["ceo"], "ceo", now=NOW)
    verdict = verify_token(SECRET, token, required, now=NOW)
    assert verdict["ok"] is True
    assert verdict["subject"] == "ceo"


@pytest.mark.parametrize(
    "token",
    [
        "no-dot-here",
        _signed_body("%%%"),
        _signed_body(_b64url(b"not json")),
    ],
)
def test_malformed_token_fails_without_raising(token: str) -> None:
    verdict = verify_token(SECRET, token, "code:write", now=NOW)
    assert verdict == {"ok": False, "subject": "", "scopes": [], "reason": "malformed"}


@pytest.mark.parametrize("ttl", [0, -1])
def test_bad_ttl_returns_empty_string(ttl: int) -> None:
    assert issue_token(SECRET, ["code:write"], "dev-4", ttl_seconds=ttl, now=NOW) == ""


def test_role_scopes_have_the_frozen_keys_and_scopes() -> None:
    assert set(ROLE_SCOPES) == {"reviewer", "developer", "tester", "ceo"}
    assert ROLE_SCOPES["reviewer"] == ("review:read", "review:verdict", "review:credit")
    assert ROLE_SCOPES["developer"] == ("code:write", "tests:run")
    assert ROLE_SCOPES["tester"] == ("tests:run", "tests:certify")
    assert ROLE_SCOPES["ceo"] == ("*",)


def test_explicit_now_is_deterministic() -> None:
    first = issue_token(SECRET, ["code:write"], "dev-4", now=NOW)
    second = issue_token(SECRET, ["code:write"], "dev-4", now=NOW)
    later = issue_token(SECRET, ["code:write"], "dev-4", now=NOW + 1)
    assert first == second
    assert first != later
