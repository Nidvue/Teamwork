"""Named presets: opt-in TOML overlays for roster roles and review profiles."""

from __future__ import annotations

import fnmatch
import tomllib
from pathlib import Path

PRESET_DIR_NAME = "presets"

_VALID_PROFILES = frozenset({"fast", "standard", "deep"})


def load_presets(root: Path) -> dict[str, dict]:
    preset_dir = root / PRESET_DIR_NAME
    if not preset_dir.is_dir():
        return {}
    presets: dict[str, dict] = {}
    for path in sorted(preset_dir.glob("*.toml")):
        try:
            text = path.read_text(encoding="utf-8")
        except (OSError, UnicodeError):
            continue
        try:
            presets[path.stem] = tomllib.loads(text)
        except tomllib.TOMLDecodeError as exc:
            raise ValueError(f"malformed TOML in preset {path.name}: {exc}") from exc
    return presets


def resolve_preset(presets: dict[str, dict], name: str) -> dict:
    return presets.get(name, {})


def roles_for(preset: dict) -> list[str]:
    roles = preset.get("roles")
    if isinstance(roles, list) and all(isinstance(role, str) for role in roles):
        return list(roles)
    return []


def review_profile_for(preset: dict, path: str) -> str:
    profiles = preset.get("review_profiles")
    if not isinstance(profiles, list):
        return "standard"
    for entry in profiles:
        if not isinstance(entry, dict):
            continue
        glob = entry.get("glob")
        profile = entry.get("profile")
        if not isinstance(glob, str) or not isinstance(profile, str):
            continue
        if fnmatch.fnmatch(path, glob):
            return profile if profile in _VALID_PROFILES else "standard"
    return "standard"
