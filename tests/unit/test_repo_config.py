"""Unit: identity domain and scan route come from the repo-root JSON, not the engine.

The generic engine ships its own defaults; a repository overrides them with
``teamwork.config.json``. ``TEAMWORK_IDENTITY_DOMAIN`` still wins over the file.

Owner: developer. Layer: unit. Area: repo config.
"""

from __future__ import annotations

import ast
import json
import os
import subprocess
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
SRC = REPO_ROOT / "src"
CONFIG_PATH = REPO_ROOT / "teamwork.config.json"


def _declared() -> dict[str, object]:
    value = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
    assert isinstance(value, dict)
    return value


def _load(pythonpath: Path, cwd: Path, env: dict[str, str] | None = None) -> tuple[object, object]:
    child_env = dict(os.environ)
    child_env.pop("TEAMWORK_IDENTITY_DOMAIN", None)
    child_env.pop("TEAMWORK_SKILL_DIR", None)
    child_env["PYTHONPATH"] = str(pythonpath)
    if env:
        child_env.update(env)
    child_env.pop("TEAMWORK_ROOT", None)
    child = subprocess.run(
        [
            sys.executable,
            "-c",
            "import json; from teamwork import config; "
            "print(json.dumps([config.IDENTITY_DOMAIN, config.SCAN_ROUTE]))",
        ],
        capture_output=True,
        text=True,
        env=child_env,
        cwd=cwd,
        timeout=60,
    )
    assert child.returncode == 0, child.stderr
    value = json.loads(child.stdout)
    assert isinstance(value, list) and len(value) == 2
    return value[0], value[1]


def test_repo_file_values_are_loaded() -> None:
    declared = _declared()
    domain, route = _load(SRC, REPO_ROOT)
    assert domain == declared["identity_domain"]
    assert route == [list(pair) for pair in declared["scan_route"]]


def test_environment_override_wins() -> None:
    domain, route = _load(SRC, REPO_ROOT, {"TEAMWORK_IDENTITY_DOMAIN": "agents.example.org"})
    assert domain == "agents.example.org"
    assert route == [list(pair) for pair in _declared()["scan_route"]]


def test_absent_file_falls_back_to_shipped_defaults(tmp_path: Path) -> None:
    package = tmp_path / "src" / "teamwork"
    package.mkdir(parents=True)
    (package / "__init__.py").write_text("", encoding="utf-8")
    for name in ("config.py", "resources.py"):
        (package / name).write_bytes((SRC / "teamwork" / name).read_bytes())

    domain, route = _load(tmp_path / "src", tmp_path)

    assert domain == "agents.example.com"
    assert route == [
        [".github/**", "release-engineer"],
        ["scripts/**", "developer"],
        ["src/**", "developer"],
        ["tests/**", "developer"],
        ["docs/**", "technical-writer"],
        ["templates/**", "ceo"],
        ["roles/**", "ceo"],
        ["references/**", "ceo"],
        ["README.md", "designer"],
        ["assets/**", "designer"],
    ]
    for pattern in ("scripts/privacy_scan.py", "docs/guide/**", "docs/Team/"):
        assert pattern not in " ".join(pair[0] for pair in route)


def test_a_project_outside_the_checkout_reads_its_own_config(tmp_path: Path) -> None:
    """The package directory is not the adopter's project (T-0067)."""
    project = tmp_path / "adopter"
    project.mkdir()
    (project / "teamwork.config.json").write_text(
        json.dumps(
            {
                "identity_domain": "corp.example",
                "scan_route": [[".agents/**", "ceo"]],
            }
        )
        + "\n",
        encoding="utf-8",
    )
    domain, route = _load(SRC, project)
    assert domain == "corp.example"
    assert route == [[".agents/**", "ceo"]]


def test_generic_sources_have_no_nidvue_domain_literal() -> None:
    offenders = []
    for path in sorted((SRC / "teamwork").glob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.Constant) and node.value == "agents.nidvue.com":
                offenders.append(f"{path.name}:{node.lineno}")
    assert offenders == []
    assert _declared()["identity_domain"] == "agents.nidvue.com"
