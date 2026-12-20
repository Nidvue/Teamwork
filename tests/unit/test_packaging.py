"""Unit: the published extras match the install strings the backend module advertises."""

from __future__ import annotations

import ast
import re
import tomllib
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
_PIP_EXTRA = re.compile(r"pip install teamwork-agents\[([^\]]+)\]")


def _project() -> dict[str, Any]:
    with (ROOT / "pyproject.toml").open("rb") as stream:
        data = tomllib.load(stream)
    return data["project"]


def _backend_install_extras() -> dict[str, set[str]]:
    source = (ROOT / "src" / "teamwork" / "backends.py").read_text(encoding="utf-8")
    tree = ast.parse(source)
    found: dict[str, set[str]] = {}
    for node in tree.body:
        if not isinstance(node, ast.Assign) or len(node.targets) != 1:
            continue
        target = node.targets[0]
        if not isinstance(target, ast.Name) or not target.id.endswith("_EXTRA"):
            continue
        match = _PIP_EXTRA.search(ast.literal_eval(node.value))
        if match:
            found[target.id] = {name.strip() for name in match.group(1).split(",")}
    return found


def test_optional_extras_declare_exact_requirements() -> None:
    extras = _project()["optional-dependencies"]
    assert extras["postgres"] == ["psycopg[binary]>=3,<4"]
    assert extras["redis"] == ["redis>=5,<7"]
    assert extras["enterprise"] == ["teamwork-agents[postgres,redis]"]


def test_core_and_existing_extras_are_unchanged() -> None:
    project = _project()
    assert project["dependencies"] == []
    extras = project["optional-dependencies"]
    assert "pytest>=8,<10" in extras["dev"]
    assert extras["imaging"] == ["cairosvg>=2.7,<3", "Pillow>=10,<14"]


def test_console_script_line_is_unchanged() -> None:
    text = (ROOT / "pyproject.toml").read_text(encoding="utf-8")
    assert 'teamwork = "teamwork.cli:main"' in text
    assert _project()["scripts"] == {"teamwork": "teamwork.cli:main"}


def test_backend_install_strings_are_declared_extras() -> None:
    extras = _project()["optional-dependencies"]
    advertised = _backend_install_extras()
    assert set(advertised) == {"_PG_EXTRA", "_REDIS_EXTRA"}
    for source, names in advertised.items():
        assert names, source
        for name in names:
            assert name in extras, f"{source} advertises an undeclared extra: {name}"


def test_enterprise_extra_covers_both_backends() -> None:
    enterprise = _project()["optional-dependencies"]["enterprise"]
    match = re.fullmatch(r"teamwork-agents\[([^\]]+)\]", enterprise[0])
    assert match, enterprise
    assert {name.strip() for name in match.group(1).split(",")} == {"postgres", "redis"}
