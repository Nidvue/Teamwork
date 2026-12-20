"""HMAC-SHA256 signed provenance chain and event-driven EventBus for immediate scheduling."""

from __future__ import annotations

import datetime
import hashlib
import hmac
import json
import subprocess
import tempfile
import threading
from collections.abc import Callable, Mapping, Sequence
from contextlib import suppress
from pathlib import Path
from typing import Any

from . import io as io_util

GENESIS_HASH = "0" * 64


def _canonical_json(payload: Mapping[str, Any]) -> bytes:
    return json.dumps(
        dict(payload), sort_keys=True, separators=(",", ":"), ensure_ascii=False
    ).encode("utf-8")


def _utc_now() -> str:
    return datetime.datetime.now(datetime.UTC).replace(microsecond=0).isoformat()


def sign_record(
    record: Mapping[str, Any],
    secret: bytes,
    prev_hash: str = GENESIS_HASH,
) -> dict[str, Any]:
    """Return a copy of ``record`` chained to ``prev_hash`` with an HMAC-SHA256 signature."""
    body = {k: v for k, v in record.items() if k not in ("prev_hash", "sig")}
    body["prev_hash"] = prev_hash
    sig = hmac.new(secret, _canonical_json(body), hashlib.sha256).hexdigest()
    signed = dict(body)
    signed["sig"] = sig
    return signed


def verify_record(record: Mapping[str, Any], secret: bytes) -> bool:
    """True when ``record`` carries a valid HMAC-SHA256 signature for its canonical payload."""
    sig = str(record.get("sig") or "")
    if not sig or "prev_hash" not in record:
        return False
    body = {k: v for k, v in record.items() if k != "sig"}
    expected = hmac.new(secret, _canonical_json(body), hashlib.sha256).hexdigest()
    return hmac.compare_digest(sig, expected)


def verify_chain(records: Sequence[Mapping[str, Any]], secret: bytes) -> tuple[bool, str]:
    """Verify both the HMAC signature and prev_hash linkage across an ordered record sequence."""
    expected_prev = GENESIS_HASH
    for idx, record in enumerate(records):
        if str(record.get("prev_hash") or "") != expected_prev:
            return False, f"broken prev_hash at index {idx}"
        if not verify_record(record, secret):
            return False, f"invalid signature at index {idx}"
        expected_prev = str(record["sig"])
    return True, "ok"


EventHandler = Callable[[dict[str, Any]], None]


def _read_tail_sig(log_path: Path) -> str:
    if not log_path.is_file():
        return GENESIS_HASH
    last_sig = GENESIS_HASH
    lines = [line for line in log_path.read_text(encoding="utf-8").splitlines() if line.strip()]
    for idx, line in enumerate(lines):
        try:
            event = json.loads(line)
        except ValueError:
            if idx == len(lines) - 1:
                break
            raise
        if isinstance(event, dict) and event.get("sig"):
            last_sig = str(event["sig"])
    return last_sig


class EventBus:
    """Event-driven pub/sub bus with optional JSONL persistence for immediate lane wakeups."""

    def __init__(self, log_path: Path | None = None, secret: bytes | None = None) -> None:
        self.log_path = Path(log_path) if log_path is not None else None
        self._secret = secret
        self._subscribers: dict[str, list[EventHandler]] = {}
        self._last_sig = GENESIS_HASH
        self._lock = threading.Lock()

    def subscribe(self, event_type: str, handler: EventHandler) -> None:
        with self._lock:
            self._subscribers.setdefault(event_type, []).append(handler)

    def emit(self, event_type: str, payload: Mapping[str, Any]) -> dict[str, Any]:
        with self._lock:
            event: dict[str, Any] = {
                "event_type": event_type,
                "ts": _utc_now(),
                "payload": dict(payload),
            }
            if self.log_path is not None:
                self.log_path.parent.mkdir(parents=True, exist_ok=True)
                lock_path = self.log_path.with_name(self.log_path.name + ".lock")
                with io_util.lock(lock_path):
                    if self._secret is not None:
                        prev_sig = _read_tail_sig(self.log_path)
                        event = sign_record(event, self._secret, prev_hash=prev_sig)
                        self._last_sig = str(event["sig"])
                    with self.log_path.open("a", encoding="utf-8", newline="\n") as handle:
                        handle.write(json.dumps(event, sort_keys=True, ensure_ascii=False) + "\n")
                        handle.flush()
            elif self._secret is not None:
                event = sign_record(event, self._secret, prev_hash=self._last_sig)
                self._last_sig = str(event["sig"])
            handlers = list(self._subscribers.get(event_type, ())) + list(
                self._subscribers.get("*", ())
            )
        for handler in handlers:
            with suppress(Exception):
                handler(event)
        return event

    def replay(self) -> list[dict[str, Any]]:
        with self._lock:
            if self.log_path is None or not self.log_path.is_file():
                return []
            out: list[dict[str, Any]] = []
            lines = [
                line
                for line in self.log_path.read_text(encoding="utf-8").splitlines()
                if line.strip()
            ]
            for idx, line in enumerate(lines):
                try:
                    event = json.loads(line)
                except ValueError:
                    if idx == len(lines) - 1:
                        break
                    raise
                if not isinstance(event, dict):
                    if idx == len(lines) - 1:
                        break
                    raise ValueError(f"non-object event at line {idx + 1}")
                out.append(event)
            if self._secret is not None:
                signed = [event for event in out if event.get("sig")]
                self._last_sig = str(signed[-1]["sig"]) if signed else GENESIS_HASH
            return out


def ssh_sign_payload(
    payload: Mapping[str, Any],
    private_key: Path,
    namespace: str = "teamwork-ledger",
) -> str:
    """Sign canonical JSON payload with an OpenSSH private key (`ssh-keygen -Y sign`)."""
    raw = _canonical_json(payload)
    with tempfile.TemporaryDirectory() as tmp:
        data_file = Path(tmp) / "payload.json"
        data_file.write_bytes(raw)
        res = subprocess.run(
            ["ssh-keygen", "-Y", "sign", "-f", str(private_key), "-n", namespace, str(data_file)],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            check=False,
            timeout=15,
        )
        if res.returncode != 0:
            raise RuntimeError(f"ssh-keygen sign failed: {res.stderr.strip()}")
        sig_file = Path(str(data_file) + ".sig")
        return sig_file.read_text(encoding="utf-8")


def ssh_verify_payload(
    payload: Mapping[str, Any],
    signature: str,
    allowed_signers: Path,
    principal: str,
    namespace: str = "teamwork-ledger",
) -> bool:
    """Verify an OpenSSH signature against ``allowed_signers`` (`ssh-keygen -Y verify`)."""
    if not principal or not namespace or principal.startswith("-") or namespace.startswith("-"):
        return False
    raw = _canonical_json(payload)
    with tempfile.TemporaryDirectory() as tmp:
        sig_file = Path(tmp) / "payload.sig"
        sig_file.write_text(signature, encoding="utf-8")
        try:
            res = subprocess.run(
                [
                    "ssh-keygen",
                    "-Y",
                    "verify",
                    "-f",
                    str(allowed_signers),
                    "-I",
                    principal,
                    "-n",
                    namespace,
                    "-s",
                    str(sig_file),
                ],
                input=raw,
                capture_output=True,
                check=False,
                timeout=15,
            )
        except (OSError, subprocess.SubprocessError):
            return False
        return res.returncode == 0
