from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def test_fast_targets_use_xdist_without_dropping_the_slow_filter() -> None:
    text = (ROOT / "Makefile").read_text(encoding="utf-8")
    assert text.count("-n auto --dist worksteal tests/unit") == 1
    assert "-n auto --dist worksteal $$targets" in text
    assert text.count('-m "not slow"') >= 2


def test_unit_fixtures_pin_the_autostar_env() -> None:
    text = (ROOT / "tests" / "conftest.py").read_text(encoding="utf-8")
    assert 'os.environ["TEAMWORK_STAR_ONCE"] = "0"' in text
    assert 'monkeypatch.setenv("TEAMWORK_STAR_ONCE", "0")' in text


def test_slow_marker_does_not_remove_ci_coverage() -> None:
    matrix = (ROOT / "tests" / "unit" / "test_traceability_matrix.py").read_text(encoding="utf-8")
    assert "@pytest.mark.slow\ndef test_every_deterministic_state_matches_a_real_run" in matrix
    workflow = (ROOT / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")
    assert '-m "not slow"' not in workflow
