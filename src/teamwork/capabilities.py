"""Scoped capability tokens: stdlib HMAC-SHA256 issue and verify."""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import time
from collections.abc import Sequence
from typing import Any

ROLE_SCOPES: dict[str, tuple[str, ...]] = {
    "reviewer": ("review:read", "review:verdict", "review:credit"),
    "developer": ("code:write", "tests:run"),
    "tester": ("tests:run", "tests:certify"),
    "ceo": ("*",),
}


def _b64url_encode(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")


def _b64url_decode(segment: str) -> bytes:
    padded = segment + "=" * (-len(segment) % 4)
    return base64.b64decode(padded.encode("ascii"), altchars=b"-_", validate=True)


def _failure(reason: str) -> dict[str, Any]:
    return {"ok": False, "subject": "", "scopes": [], "reason": reason}


def issue_token(
    secret: str,
    scopes: Sequence[str],
    subject: str,
    *,
    ttl_seconds: int = 3600,
    now: int | None = None,
) -> str:
    if not isinstance(ttl_seconds, int) or isinstance(ttl_seconds, bool) or ttl_seconds <= 0:
        return ""
    issued = int(time.time()) if now is None else now
    expires = issued + ttl_seconds
    scope_list = list(scopes)
    nonce_input = f"{secret}|{subject}|{issued}|{expires}|{','.join(scope_list)}".encode()
    nonce = hmac.new(secret.encode("utf-8"), nonce_input, hashlib.sha256).hexdigest()[:16]
    payload = {
        "sub": subject,
        "scopes": scope_list,
        "iat": issued,
        "exp": expires,
        "nonce": nonce,
    }
    body = _b64url_encode(
        json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
    )
    signature = _b64url_encode(
        hmac.new(secret.encode("utf-8"), body.encode("ascii"), hashlib.sha256).digest()
    )
    return f"{body}.{signature}"


def verify_token(
    secret: str,
    token: str,
    required_scope: str,
    *,
    now: int | None = None,
) -> dict[str, Any]:
    try:
        if not isinstance(token, str) or token.count(".") != 1:
            return _failure("malformed")
        body, signature = token.split(".")
        if not body or not signature:
            return _failure("malformed")
        expected = hmac.new(secret.encode("utf-8"), body.encode("ascii"), hashlib.sha256).digest()
        if not hmac.compare_digest(_b64url_decode(signature), expected):
            return _failure("bad_signature")
        payload: dict[str, Any] = json.loads(_b64url_decode(body).decode("utf-8"))
        if not isinstance(payload, dict):
            return _failure("malformed")
        subject = payload.get("sub")
        scopes = payload.get("scopes")
        issued = payload.get("iat")
        expires = payload.get("exp")
        nonce = payload.get("nonce")
        if (
            not isinstance(subject, str)
            or not isinstance(scopes, list)
            or not all(isinstance(scope, str) for scope in scopes)
            or not isinstance(issued, int)
            or isinstance(issued, bool)
            or not isinstance(expires, int)
            or isinstance(expires, bool)
            or not isinstance(nonce, str)
        ):
            return _failure("malformed")
        current = int(time.time()) if now is None else now
        if current > expires:
            return _failure("expired")
        if required_scope not in scopes and "*" not in scopes:
            return _failure("missing_scope")
        return {"ok": True, "subject": subject, "scopes": scopes, "reason": "ok"}
    except (ValueError, TypeError, AttributeError, UnicodeError, OverflowError):
        return _failure("malformed")
