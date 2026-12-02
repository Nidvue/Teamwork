"""A privacy scanner that fails to load must fail closed (T-0007, P19-W2).

``engine._privacy_scan`` loads the shipped ``scripts/privacy_scan.py`` by path.
It used to catch ``Exception`` and fall through to ``None``, and
``mask_secret_shapes`` returns the text byte-identical when the scanner is
``None`` - so a scanner that raised on import switched credential masking off in
every record the team wrote. P19-W2 closes that gate: when the scanner file is
present but cannot load, the caller gets a RuntimeError naming the path and the
exception instead of an unmasked record. An installation that does not ship the
scanner at all keeps the documented reduced-function warning path.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from teamwork import engine

BLOB = "A1b2C3d4" + "E5f6G7h8" + "I9j0K1l2" + "M3n4O5p6"
JSON_SECRET_LINE = '{"apiKey": "' + BLOB + '"}'
JSON_SECRET_MASKED = '{"apiKey": "<redacted-json-secret>"}'

BROKEN_SCANNER = 'raise RuntimeError("synthetic loader failure")\n'


@pytest.fixture()
def scanner_state():
    """Restore the module-level cache, so a broken-load probe cannot leak."""

    saved = (engine._PRIVACY_SCAN, engine._PRIVACY_WARNED)
    yield
    engine._PRIVACY_SCAN, engine._PRIVACY_WARNED = saved


@pytest.fixture()
def broken_scanner(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Point the loader at a ``scripts/`` bundle whose scanner raises on import."""

    scripts = tmp_path / "scripts"
    scripts.mkdir()
    path = scripts / "privacy_scan.py"
    path.write_text(BROKEN_SCANNER, encoding="utf-8")
    monkeypatch.setattr(
        engine._resources,
        "asset",
        lambda name, *args, **kwargs: scripts if name == "scripts" else tmp_path / name,
    )
    return path


def _reset(scanner_state) -> None:  # noqa: ANN001
    engine._PRIVACY_SCAN = engine._UNLOADED
    engine._PRIVACY_WARNED = False


def test_a_broken_scanner_fails_closed_naming_path_and_exception(
    broken_scanner: Path, scanner_state, capsys: pytest.CaptureFixture[str]
) -> None:
    """(a) A load failure is an error, never an unmasked record."""
    _reset(scanner_state)
    capsys.readouterr()
    with pytest.raises(RuntimeError) as exc:
        engine.mask_secret_shapes(JSON_SECRET_LINE)
    message = str(exc.value)
    assert str(broken_scanner) in message, f"the scanner path is not named: {message!r}"
    assert "RuntimeError" in message and "synthetic loader failure" in message
    assert "masking DISABLED" in message
    assert capsys.readouterr().err == ""


def test_failure_stays_fail_closed_on_every_call(broken_scanner: Path, scanner_state) -> None:
    """(c) The gate stays closed on every call; no record is written unmasked."""
    _reset(scanner_state)
    for _ in range(3):
        with pytest.raises(RuntimeError):
            engine.mask_secret_shapes(JSON_SECRET_LINE)


def test_the_working_scanner_still_masks_and_stays_quiet(
    scanner_state, capsys: pytest.CaptureFixture[str]
) -> None:
    """(b) The normal path is unchanged: the same mask, and no warning."""
    _reset(scanner_state)
    capsys.readouterr()

    assert engine._privacy_scan() is not None
    assert engine.mask_secret_shapes(JSON_SECRET_LINE) == JSON_SECRET_MASKED
    for line in ('{"api_key": "${API_KEY}"}', "sk-learn-pipeline", "ordinary prose."):
        assert engine.mask_secret_shapes(line) == line
    assert engine.mask_secret_shapes("") == ""

    assert capsys.readouterr().err == "", "the working scanner must not warn"
