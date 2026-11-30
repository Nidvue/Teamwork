"""Unit: SARIF 2.1.0 parsing, level normalization and scan_route routing."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from teamwork.sarif import Finding, map_level, parse_sarif, route_findings

SARIF_2_1_0 = """{
  "$schema": "https://json.schemastore.org/sarif-2.1.0.json",
  "version": "2.1.0",
  "runs": [
    {
      "tool": {
        "driver": {
          "name": "Example SAST",
          "rules": [
            {"id": "py/clear-text-logging-sensitive-data", "name": "ClearTextLogging"},
            {"id": "RULE-DEFAULT", "defaultConfiguration": {"level": "warning"}}
          ]
        }
      },
      "results": [
        {
          "ruleId": "py/clear-text-logging-sensitive-data",
          "level": "error",
          "message": {"text": "clear-text logging of sensitive data"},
          "locations": [{
            "physicalLocation": {
              "artifactLocation": {"uri": "scripts/privacy_scan.py"},
              "region": {"startLine": 12}
            }
          }]
        },
        {
          "ruleId": "py/insecure-random",
          "level": "warning",
          "message": {"text": "insecure random number generator"},
          "locations": [{
            "physicalLocation": {
              "artifactLocation": {"uri": "src/teamwork/config.py"},
              "region": {"startLine": 45}
            }
          }]
        },
        {
          "ruleId": "MD013",
          "level": "note",
          "message": {"text": "line too long"},
          "locations": [{
            "physicalLocation": {
              "artifactLocation": {"uri": "docs/guide/cli.md"},
              "region": {"startLine": 7}
            }
          }]
        },
        {
          "ruleId": "RULE-DEFAULT",
          "message": {"text": "rule default level applies"},
          "locations": [{
            "physicalLocation": {
              "artifactLocation": {"uri": ".github/workflows/ci.yml"},
              "region": {"startLine": 3}
            }
          }]
        }
      ]
    }
  ]
}"""

SCAN_ROUTE = json.loads(
    (Path(__file__).resolve().parents[2] / "teamwork.config.json").read_text(encoding="utf-8")
)["scan_route"]


def test_parse_sarif_keeps_document_order_and_all_fields() -> None:
    assert parse_sarif(SARIF_2_1_0) == [
        Finding(
            rule_id="py/clear-text-logging-sensitive-data",
            level="error",
            path="scripts/privacy_scan.py",
            line=12,
            message="clear-text logging of sensitive data",
        ),
        Finding(
            rule_id="py/insecure-random",
            level="warning",
            path="src/teamwork/config.py",
            line=45,
            message="insecure random number generator",
        ),
        Finding(
            rule_id="MD013",
            level="note",
            path="docs/guide/cli.md",
            line=7,
            message="line too long",
        ),
        Finding(
            rule_id="RULE-DEFAULT",
            level="warning",
            path=".github/workflows/ci.yml",
            line=3,
            message="rule default level applies",
        ),
    ]


def test_parse_sarif_is_deterministic() -> None:
    assert parse_sarif(SARIF_2_1_0) == parse_sarif(SARIF_2_1_0)


def test_parsed_levels_normalize_to_the_repo_severity_set() -> None:
    assert [map_level(finding.level) for finding in parse_sarif(SARIF_2_1_0)] == [
        "error",
        "medium",
        "low",
        "medium",
    ]


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("error", "error"),
        ("critical", "critical"),
        ("high", "high"),
        ("medium", "medium"),
        ("low", "low"),
        ("warning", "medium"),
        ("note", "low"),
        ("none", "low"),
        ("ERROR", "error"),
        (" warning ", "medium"),
        ("bogus", "low"),
        ("", "low"),
    ],
)
def test_map_level(raw: str, expected: str) -> None:
    assert map_level(raw) == expected


def test_route_findings_uses_the_repo_scan_route_with_first_match_winning() -> None:
    findings = [
        Finding("r1", "error", "scripts/privacy_scan.py", 1, "a"),
        Finding("r2", "warning", "scripts/check_comments.py", 2, "b"),
        Finding("r3", "note", "src/teamwork/sarif.py", 3, "c"),
        Finding("r4", "error", "docs/guide/cli.md", 4, "d"),
        Finding("r5", "error", "docs/Team/Architecture.md", 5, "e"),
        Finding("r6", "note", "vendor/other.py", 6, "f"),
    ]
    assert route_findings(findings, SCAN_ROUTE) == {
        "security-auditor": [findings[0]],
        "developer": [findings[1], findings[2]],
        "technical-writer": [findings[3]],
        "architect": [findings[4]],
        "unmatched": [findings[5]],
    }


def test_route_findings_preserves_input_order_within_a_role() -> None:
    findings = [
        Finding("r2", "low", "src/teamwork/b.py", 2, "b"),
        Finding("r1", "high", "src/teamwork/a.py", 1, "a"),
        Finding("r3", "low", "vendor/x.py", 3, "x"),
    ]
    routed = route_findings(findings, SCAN_ROUTE)
    assert [finding.message for finding in routed["developer"]] == ["b", "a"]
    assert [finding.message for finding in routed["unmatched"]] == ["x"]


def test_route_findings_with_no_findings_has_no_keys() -> None:
    assert route_findings([], SCAN_ROUTE) == {}


def test_route_findings_skips_malformed_route_entries() -> None:
    finding = Finding("r1", "error", "src/teamwork/sarif.py", 1, "m")
    assert route_findings([finding], [["src/**"], ["src/teamwork/**", "developer"]]) == {
        "developer": [finding]
    }


@pytest.mark.parametrize(
    "text",
    ["", "{", "[]", "null", "42", '{"version": "2.1.0"}', '{"runs": "no"}'],
)
def test_parse_sarif_invalid_or_runless_document(text: str) -> None:
    assert parse_sarif(text) == []


def test_parse_sarif_sparse_result_uses_safe_defaults() -> None:
    assert parse_sarif('{"version": "2.1.0", "runs": [{"results": [{}]}]}') == [
        Finding("", "", "", 0, "")
    ]


def test_parse_sarif_tolerates_wrong_field_types() -> None:
    text = """{
      "version": "2.1.0",
      "runs": [{
        "tool": {"driver": {"rules": [{"id": 7}]}},
        "results": [{
          "ruleId": 7,
          "level": null,
          "locations": [{"physicalLocation": {
            "artifactLocation": {"uri": null},
            "region": {"startLine": "x"}
          }}],
          "message": {"text": null}
        }]
      }]
    }"""
    assert parse_sarif(text) == [Finding("", "", "", 0, "")]


def test_parse_sarif_falls_back_to_rule_index_and_nested_rule_id() -> None:
    text = """{
      "version": "2.1.0",
      "runs": [{
        "tool": {"driver": {"rules": [{
          "id": "RULE-FROM-INDEX",
          "defaultConfiguration": {"level": "note"}
        }]}},
        "results": [
          {"ruleIndex": 0, "message": {"text": "indexed"}},
          {"rule": {"id": "RULE-NESTED"}, "level": "error", "message": {"text": "nested"}}
        ]
      }]
    }"""
    assert parse_sarif(text) == [
        Finding("RULE-FROM-INDEX", "note", "", 0, "indexed"),
        Finding("RULE-NESTED", "error", "", 0, "nested"),
    ]
