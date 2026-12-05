"""Unit: pure helpers of the agent-text ablation harness."""

from __future__ import annotations

import importlib.util
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SPEC = importlib.util.spec_from_file_location("ablation", ROOT / "scripts" / "ablation.py")
assert SPEC is not None and SPEC.loader is not None
ABLATION = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(ABLATION)


def test_redact_removes_home_and_secret_shapes() -> None:
    home = "/home/" + "alice"
    token = "ghp_" + "abcdefgh1234"
    key = "sk-live-" + "abcdefgh"
    text = f"path={home}/work token={token} key={key}"
    redacted = ABLATION._redact(text)
    assert home not in redacted
    assert token not in redacted
    assert key not in redacted
    assert "<home>" in redacted
    assert "<redacted>" in redacted


def test_median_and_repeat_keys_are_stable() -> None:
    assert ABLATION._median([9.0, 8.0, 10.0]) == 9.0
    assert ABLATION._median([8.0, 10.0]) == 9.0
    assert [f"code-A-{repeat}" for repeat in ABLATION.REPEATS] == [
        "code-A-1",
        "code-A-2",
        "code-A-3",
    ]
