"""SARIF 2.1.0 import: parse findings, normalize levels and route by file ownership."""

from __future__ import annotations

import json
import urllib.parse
from collections.abc import Sequence
from dataclasses import dataclass
from fnmatch import fnmatch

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


def _normalize_uri(raw: str) -> str:
    text = raw.strip()
    if text.startswith("file://localhost/"):
        text = text[len("file://localhost/") :]
    elif text.startswith("file:///"):
        text = text[len("file:///") :]
    elif text.startswith("file://"):
        text = text[len("file://") :]
    text = urllib.parse.unquote(text).replace("\\", "/")
    while text.startswith("./"):
        text = text[2:]
    return text


def _rules(run: dict[str, object]) -> list[dict[str, object]]:
    driver = _object(_object(run.get("tool")).get("driver"))
    rules = driver.get("rules")
    if not isinstance(rules, list):
        return []
    return [rule for rule in rules if isinstance(rule, dict)]


def _level(result: dict[str, object], rule: dict[str, object]) -> str:
    return _string(result.get("level")) or _string(
        _object(rule.get("defaultConfiguration")).get("level")
    )


def _location(result: dict[str, object]) -> tuple[str, int]:
    locations = result.get("locations")
    if not isinstance(locations, list) or not locations:
        return "", 0
    physical = _object(_object(locations[0]).get("physicalLocation"))
    artifact = _object(physical.get("artifactLocation"))
    region = _object(physical.get("region"))
    return _normalize_uri(_string(artifact.get("uri"))), max(0, _integer(region.get("startLine")))


def parse_sarif(text: str) -> list[Finding]:
    """Read results in document order; invalid JSON yields no findings."""
    try:
        document: object = json.loads(text)
    except ValueError:
        return []
    runs = _object(document).get("runs")
    if not isinstance(runs, list):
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
            path, line = _location(item)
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
