"""SARIF 2.1.0 import: parse findings, normalize levels and route by file ownership."""

from __future__ import annotations

import json
import posixpath
import urllib.parse
from collections.abc import Sequence
from dataclasses import dataclass
from fnmatch import fnmatch
from pathlib import Path

_LEVELS = {
    "error": "error",
    "critical": "critical",
    "high": "high",
    "medium": "medium",
    "low": "low",
    "warning": "medium",
    "note": "low",
    "none": "low",
}


@dataclass(frozen=True)
class Finding:
    rule_id: str
    level: str
    path: str
    line: int
    message: str


def _object(value: object) -> dict[str, object]:
    return value if isinstance(value, dict) else {}


def _string(value: object) -> str:
    return value if isinstance(value, str) else ""


def _integer(value: object) -> int:
    if isinstance(value, bool):
        return 0
    if isinstance(value, int):
        return value
    if isinstance(value, str):
        try:
            return int(value)
        except ValueError:
            return 0
    return 0


def _is_windows_drive_path(text: str) -> bool:
    return (
        len(text) >= 3
        and text[0].isascii()
        and text[0].isalpha()
        and text[1] == ":"
        and text[2] == "/"
    )


def _normalize_uri(raw: str, repo_root: Path | None = None) -> str:
    text = raw.strip()
    if not text:
        return ""
    has_file_scheme = False
    if text.startswith("file://localhost/"):
        text = text[len("file://localhost/") :]
        has_file_scheme = True
    elif text.startswith("file:///"):
        text = text[len("file:///") :]
        has_file_scheme = True
    elif text.startswith("file://"):
        text = text[len("file://") :]
        has_file_scheme = True
    text = urllib.parse.unquote(text).replace("\\", "/")
    if len(text) >= 4 and text[0] == "/" and _is_windows_drive_path(text[1:]):
        text = text[1:]
    if _is_windows_drive_path(text):
        text = posixpath.normpath(text)
    if repo_root is not None:
        root_posix = repo_root.resolve().as_posix().rstrip("/")
        if len(root_posix) >= 4 and root_posix[0] == "/" and _is_windows_drive_path(root_posix[1:]):
            root_posix = root_posix[1:]
        if has_file_scheme and not text.startswith("./") and not _is_windows_drive_path(text):
            candidate = "/" + text.lstrip("/")
        else:
            candidate = text
        candidate = posixpath.normpath(candidate)
        if _is_windows_drive_path(candidate) and _is_windows_drive_path(root_posix):
            cand_cmp = candidate[0].lower() + candidate[1:]
            root_cmp = root_posix[0].lower() + root_posix[1:]
            if cand_cmp.startswith(root_cmp + "/"):
                text = candidate[len(root_posix) + 1 :]
            elif cand_cmp == root_cmp:
                return ""
        elif candidate.startswith(root_posix + "/"):
            text = candidate[len(root_posix) + 1 :]
        elif candidate == root_posix:
            return ""
    normalized = posixpath.normpath(text)
    if normalized == ".":
        return ""
    while normalized.startswith("./"):
        normalized = normalized[2:]
    return normalized


def _rules(run: dict[str, object]) -> list[dict[str, object]]:
    driver = _object(_object(run.get("tool")).get("driver"))
    rules = driver.get("rules")
    if not isinstance(rules, list):
        return []
    return [rule for rule in rules if isinstance(rule, dict)]


def _level(result: dict[str, object], rule: dict[str, object]) -> str:
    explicit = _string(result.get("level")) or _string(
        _object(rule.get("defaultConfiguration")).get("level")
    )
    if explicit:
        return explicit
    if _string(result.get("kind")).strip().lower() == "fail":
        return "warning"
    return ""


def _location(result: dict[str, object], repo_root: Path | None = None) -> tuple[str, int]:
    locations = result.get("locations")
    if not isinstance(locations, list) or not locations:
        return "", 0
    physical = _object(_object(locations[0]).get("physicalLocation"))
    artifact = _object(physical.get("artifactLocation"))
    region = _object(physical.get("region"))
    return _normalize_uri(_string(artifact.get("uri")), repo_root=repo_root), max(
        0, _integer(region.get("startLine"))
    )


def parse_sarif(
    text: str,
    *,
    strict: bool = False,
    repo_root: Path | None = None,
) -> list[Finding]:
    """Read results in document order; invalid JSON yields no findings unless strict=True."""
    try:
        document: object = json.loads(text)
    except ValueError:
        if strict:
            raise
        return []
    if not isinstance(document, dict):
        if strict:
            raise ValueError("SARIF document must be a JSON object")
        return []
    runs = document.get("runs")
    if not isinstance(runs, list):
        if strict:
            raise ValueError("SARIF document missing 'runs' list")
        return []
    findings: list[Finding] = []
    for run in runs:
        if not isinstance(run, dict):
            continue
        rules = _rules(run)
        by_id = {_string(rule.get("id")): rule for rule in rules if _string(rule.get("id"))}
        results = run.get("results")
        if not isinstance(results, list):
            continue
        for item in results:
            if not isinstance(item, dict):
                continue
            rule_id = _string(item.get("ruleId"))
            raw_index = item.get("ruleIndex")
            rule = by_id.get(rule_id, {})
            if (
                not rule
                and isinstance(raw_index, int)
                and not isinstance(raw_index, bool)
                and 0 <= raw_index < len(rules)
            ):
                rule = rules[raw_index]
            if not rule_id:
                rule_id = _string(rule.get("id")) or _string(_object(item.get("rule")).get("id"))
            path, line = _location(item, repo_root=repo_root)
            findings.append(
                Finding(
                    rule_id=rule_id,
                    level=_level(item, rule),
                    path=path,
                    line=line,
                    message=_string(_object(item.get("message")).get("text")),
                )
            )
    return findings


def map_level(level: str) -> str:
    """Normalize a SARIF or code-scanning level to the repo's severity set."""
    if not isinstance(level, str):
        return "low"
    return _LEVELS.get(level.strip().lower(), "low")


def route_findings(
    findings: list[Finding], scan_route: Sequence[Sequence[str]]
) -> dict[str, list[Finding]]:
    """Route each finding to the first matching role, preserving document order."""
    routed: dict[str, list[Finding]] = {}
    for finding in findings:
        for entry in scan_route:
            if len(entry) < 2:
                continue
            if fnmatch(finding.path, entry[0]):
                routed.setdefault(entry[1], []).append(finding)
                break
        else:
            routed.setdefault("unmatched", []).append(finding)
    return routed
