"""Scoped capability tokens: stdlib HMAC-SHA256 issue and verify."""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import secrets
import time
from collections.abc import Sequence
from typing import Any

ROLE_SCOPES: dict[str, tuple[str, ...]] = {
    "reviewer": ("review:read", "review:verdict", "review:credit"),
    "developer": ("code:write", "tests:run"),
    "tester": ("tests:run", "tests:certify"),
    "ceo": ("*",),
}

ALL_ROLE_SCOPES: dict[str, tuple[str, ...]] = {
    "ceo": ROLE_SCOPES["ceo"],
    "cto": ("tech:review", "architecture:approve", "code:read", "tests:run", "release:policy"),
    "coo": ("plan:read", "plan:write", "process:manage", "risks:manage"),
    "cfo": ("cost:read", "cost:write", "budget:approve"),
    "product-manager": ("requirements:write", "product:own", "docs:approve", "plan:read"),
    "reviewer": ROLE_SCOPES["reviewer"],
    "security-auditor": ("security:audit", "security:advisory", "tests:run", "code:read"),
    "architect": ("architecture:write", "architecture:approve", "tests:run", "code:read"),
    "team-leader": ("feature:own", "task:assign", "tests:run", "code:read"),
    "developer": ROLE_SCOPES["developer"],
    "tester": ROLE_SCOPES["tester"],
    "release-engineer": ("release:push", "release:ci", "tests:run"),
    "data-engineer": ("data:write", "migrations:write", "tests:run"),
    "project-manager": ("plan:write", "board:manage", "task:assign", "plan:read"),
    "designer": ("ui:write", "design:write", "assets:write", "tests:run"),
    "technical-writer": ("docs:write", "tests:run"),
}


def scopes_for_role(role: str) -> tuple[str, ...]:
    """Return the capability scopes assigned to any team role."""
    key = (role or "").strip().lower()
    if key in ALL_ROLE_SCOPES:
        return ALL_ROLE_SCOPES[key]
    return ROLE_SCOPES.get(key, ())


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
    if not isinstance(secret, str) or not secret:
        return ""
    if not isinstance(ttl_seconds, int) or isinstance(ttl_seconds, bool) or ttl_seconds <= 0:
        return ""
    issued = int(time.time()) if now is None else now
    expires = issued + ttl_seconds
    scope_list = list(scopes)
    if now is None:
        nonce = secrets.token_urlsafe(12)
    else:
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
        if not isinstance(secret, str) or not secret:
            return _failure("invalid_secret")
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
        if issued > current + 60:
            return _failure("future_iat")
        if current > expires:
            return _failure("expired")
        if required_scope not in scopes and "*" not in scopes:
            return _failure("missing_scope")
        return {"ok": True, "subject": subject, "scopes": scopes, "reason": "ok"}
    except (ValueError, TypeError, AttributeError, UnicodeError, OverflowError):
        return _failure("malformed")
