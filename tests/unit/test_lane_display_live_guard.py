"""The live lane probe is opt-in and never signs live ledger rows.

The probe in ``tests/integration/test_lane_display_live.py`` starts real lanes
against the live team root. Two guards keep a full-suite run from touching the
operator's records: the module skips unless ``TEAMWORK_LIVE=1``, and every
subprocess it starts drops the fixture signing key.

Owner: developer. Layer: unit. Area: gates.
"""

from __future__ import annotations

import importlib.util
from pathlib import Path

MODULE = Path(__file__).resolve().parents[1] / "integration" / "test_lane_display_live.py"
SPEC = importlib.util.spec_from_file_location("test_lane_display_live", MODULE)
assert SPEC is not None and SPEC.loader is not None
live = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(live)


def test_the_live_probe_is_skipped_without_the_opt_in() -> None:
    assert live.live_enabled({}) is False
    assert live.live_enabled({"TEAMWORK_LIVE": "0"}) is False
    assert live.live_enabled({"TEAMWORK_LIVE": "1"}) is True
    marks = live.pytestmark if isinstance(live.pytestmark, list) else [live.pytestmark]
    mark = next(mark for mark in marks if mark.name == "skipif")
    assert mark.kwargs["reason"] == live.LIVE_SKIP_REASON


def test_the_live_probe_strips_both_ledger_key_variables() -> None:
    env = live.live_env(TEAMWORK_LANE_CMD="stub")
    assert "TEAMWORK_LEDGER_KEY_ENV" not in env
    assert "TEAMWORK_TEST_LEDGER_KEY" not in env
    assert env["TEAMWORK_LANE_CMD"] == "stub"
