"""Unit: HMAC-SHA256 provenance chain and EventBus pub/sub persistence."""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path
from typing import Any

import pytest

from teamwork.events import (
    EventBus,
    sign_record,
    ssh_sign_payload,
    ssh_verify_payload,
    verify_chain,
    verify_record,
)


def test_signed_chain_verifies_and_detects_tampering() -> None:
    secret = b"enterprise-audit-key"
    r1 = sign_record({"action": "commit", "rev": "abc1234"}, secret)
    r2 = sign_record({"action": "review.pass", "rev": "abc1234"}, secret, prev_hash=r1["sig"])

    assert verify_record(r1, secret) is True
    assert verify_record(r2, secret) is True
    assert verify_chain([r1, r2], secret) == (True, "ok")

    tampered = dict(r2)
    tampered["action"] = "review.fail"
    assert verify_record(tampered, secret) is False
    ok, reason = verify_chain([r1, tampered], secret)
    assert ok is False
    assert "invalid signature" in reason

    assert verify_record(r1, b"wrong-key") is False


def test_event_bus_delivers_immediately_and_persists_signed_log(tmp_path: Path) -> None:
    secret = b"bus-signing-key"
    log_path = tmp_path / "events.jsonl"
    bus = EventBus(log_path=log_path, secret=secret)

    seen_merge: list[dict[str, Any]] = []
    seen_all: list[str] = []
    bus.subscribe("pr.merge", lambda ev: seen_merge.append(ev))
    bus.subscribe("*", lambda ev: seen_all.append(str(ev["event_type"])))

    bus.emit("review.pass", {"task": "T-0001"})
    bus.emit("pr.merge", {"pr": "P-0001"})

    assert len(seen_merge) == 1
    assert seen_merge[0]["payload"] == {"pr": "P-0001"}
    assert seen_all == ["review.pass", "pr.merge"]

    replayed = bus.replay()
    assert len(replayed) == 2
    assert verify_chain(replayed, secret) == (True, "ok")


def test_ssh_asymmetric_sign_and_verify_detects_tampering(tmp_path: Path) -> None:
    if shutil.which("ssh-keygen") is None:
        pytest.skip("ssh-keygen not available")
    key_path = tmp_path / "id_ed25519"
    res = subprocess.run(
        ["ssh-keygen", "-t", "ed25519", "-N", "", "-f", str(key_path), "-q"],
        check=False,
        capture_output=True,
    )
    assert res.returncode == 0, res.stderr
    pub = Path(str(key_path) + ".pub").read_text(encoding="utf-8").strip()
    allowed = tmp_path / "allowed_signers"
    allowed.write_text(f"reviewer@agents.nidvue.com {pub}\n", encoding="utf-8")

    payload = {"action": "review.pass", "pr": "P-0082", "rev": "715ac68c"}
    sig = ssh_sign_payload(payload, key_path)
    assert ssh_verify_payload(payload, sig, allowed, "reviewer@agents.nidvue.com") is True

    tampered = dict(payload)
    tampered["action"] = "review.fail"
    assert ssh_verify_payload(tampered, sig, allowed, "reviewer@agents.nidvue.com") is False
