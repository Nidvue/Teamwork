"""Unit: named TOML presets load by stem and resolve roles and review profiles."""

from __future__ import annotations

import ast
from pathlib import Path

import pytest

from teamwork.presets import (
    PRESET_DIR_NAME,
    load_presets,
    resolve_preset,
    review_profile_for,
    roles_for,
)

PRESETS_SOURCE = Path(__file__).resolve().parents[2] / "src" / "teamwork" / "presets.py"


def _write(root: Path, name: str, text: str) -> Path:
    directory = root / PRESET_DIR_NAME
    directory.mkdir(exist_ok=True)
    path = directory / name
    path.write_text(text, encoding="utf-8")
    return path


def test_missing_preset_dir_returns_empty(tmp_path: Path) -> None:
    assert not (tmp_path / PRESET_DIR_NAME).exists()
    assert load_presets(tmp_path) == {}


def test_non_directory_preset_path_returns_empty(tmp_path: Path) -> None:
    (tmp_path / PRESET_DIR_NAME).write_text("not a directory", encoding="utf-8")
    assert load_presets(tmp_path) == {}


def test_two_files_load_by_stem(tmp_path: Path) -> None:
    _write(tmp_path, "alpha.toml", 'roles = ["ceo", "developer"]\n')
    _write(tmp_path, "beta.toml", 'roles = ["tester"]\n')
    (tmp_path / PRESET_DIR_NAME / "notes.md").write_text("ignored", encoding="utf-8")
    loaded = load_presets(tmp_path)
    assert set(loaded) == {"alpha", "beta"}
    assert loaded["alpha"]["roles"] == ["ceo", "developer"]
    assert loaded["beta"]["roles"] == ["tester"]


def test_malformed_toml_raises_value_error_naming_the_file(tmp_path: Path) -> None:
    _write(tmp_path, "broken.toml", "roles = [unterminated\n")
    with pytest.raises(ValueError, match="broken.toml"):
        load_presets(tmp_path)


def test_unreadable_file_is_skipped(tmp_path: Path) -> None:
    _write(tmp_path, "good.toml", 'roles = ["ceo"]\n')
    (tmp_path / PRESET_DIR_NAME / "bad.toml").mkdir()
    assert load_presets(tmp_path) == {"good": {"roles": ["ceo"]}}


def test_resolve_preset_present_and_missing() -> None:
    presets = {"slim": {"roles": ["ceo"]}}
    assert resolve_preset(presets, "slim") == {"roles": ["ceo"]}
    assert resolve_preset(presets, "absent") == {}


def test_roles_for_valid_list_and_invalid_values() -> None:
    assert roles_for({"roles": ["ceo", "tester"]}) == ["ceo", "tester"]
    for bad in ({}, {"roles": "ceo"}, {"roles": ["ceo", 7]}, {"roles": None}, {"roles": ("ceo",)}):
        assert roles_for(bad) == []


def test_review_profile_for_first_match_wins() -> None:
    preset = {
        "review_profiles": [
            {"glob": "docs/**", "profile": "fast"},
            {"glob": "src/**", "profile": "deep"},
            {"glob": "docs/**", "profile": "deep"},
        ]
    }
    assert review_profile_for(preset, "docs/guide/cli.md") == "fast"
    assert review_profile_for(preset, "src/teamwork/engine.py") == "deep"


def test_review_profile_for_defaults_to_standard() -> None:
    assert review_profile_for({}, "src/teamwork/engine.py") == "standard"
    assert review_profile_for({"review_profiles": {}}, "x.py") == "standard"
    no_match = {"review_profiles": [{"glob": "src/**", "profile": "fast"}]}
    assert review_profile_for(no_match, "docs/a.md") == "standard"


def test_review_profile_for_invalid_profile_falls_back_to_standard() -> None:
    preset = {
        "review_profiles": [
            {"glob": "src/**", "profile": "instant"},
            {"glob": "src/**", "profile": "deep"},
        ]
    }
    assert review_profile_for(preset, "src/teamwork/presets.py") == "standard"


def test_review_profile_for_skips_malformed_entries() -> None:
    preset = {
        "review_profiles": [
            "not a mapping",
            {"glob": 7, "profile": "fast"},
            {"glob": "src/**", "profile": "deep"},
        ]
    }
    assert review_profile_for(preset, "src/a.py") == "deep"


def _import_targets(source: str) -> set[str]:
    targets: set[str] = set()
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Import):
            targets.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            base = f"{'.' * node.level}{node.module or ''}"
            separator = "" if base.endswith(".") else "."
            targets.add(base)
            targets.update(f"{base}{separator}{alias.name}" for alias in node.names)
    return targets


def test_the_ast_rule_detects_an_engine_import() -> None:
    assert ".engine" in _import_targets("from . import engine\n")
    assert "teamwork.engine" in _import_targets("from teamwork.engine import die\n")
    assert "teamwork.engine" in _import_targets("import teamwork.engine\n")


def test_presets_module_imports_only_the_standard_library() -> None:
    targets = _import_targets(PRESETS_SOURCE.read_text(encoding="utf-8"))
    assert not any("engine" in name for name in targets)
    assert not any(name.startswith("teamwork") for name in targets)
    assert targets <= {
        "__future__",
        "__future__.annotations",
        "fnmatch",
        "tomllib",
        "pathlib",
        "pathlib.Path",
    }
