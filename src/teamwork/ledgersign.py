"""Optional HMAC-SHA256 signing for ledger lines."""

from __future__ import annotations

import hashlib
import hmac
from collections.abc import Sequence

ALGORITHM = "hmac-sha256"


def sign_line(line: str, secret: bytes) -> dict:
    sig = hmac.new(secret, line.encode("utf-8"), hashlib.sha256).hexdigest()
    return {"payload": line, "sig": sig, "alg": ALGORITHM}


def verify_line(entry: dict, secret: bytes) -> bool:
    if not isinstance(entry, dict):
        return False
    sig = entry.get("sig")
    if not isinstance(sig, str) or not sig:
        return False
    if entry.get("alg") != ALGORITHM:
        return False
    payload = entry.get("payload")
    if not isinstance(payload, str):
        return False
    expected = hmac.new(secret, payload.encode("utf-8"), hashlib.sha256).hexdigest()
    try:
        return hmac.compare_digest(sig, expected)
    except (TypeError, ValueError):
        return False


def sign_chain(lines: Sequence[str], secret: bytes) -> list[dict]:
    return [sign_line(line, secret) for line in lines]


def verify_chain(
    entries: Sequence[dict | str],
    secret: bytes,
    *,
    require_signed: bool = False,
) -> dict:
    count = len(entries)
    for index, entry in enumerate(entries):
        if isinstance(entry, str):
            if require_signed:
                return {"ok": False, "count": count, "first_bad": index}
            continue
        if isinstance(entry, dict) and "sig" not in entry:
            if set(entry) == {"payload"} and isinstance(entry["payload"], str):
                if require_signed:
                    return {"ok": False, "count": count, "first_bad": index}
                continue
        if not isinstance(entry, dict) or not verify_line(entry, secret):
            return {"ok": False, "count": count, "first_bad": index}
    return {"ok": True, "count": count, "first_bad": None}
