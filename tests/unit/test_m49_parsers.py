"""Unit: the extracted ``model`` parser family is byte-identical to the inline body.

Owner: developer. Layer: unit. Area: parsers.

The reference strings below were captured from ``engine.build_parser()`` before
``_parsers_model`` moved to ``teamwork.parsers.model`` (T-0069). Both the engine
parser and a standalone parser built from the extracted module are compared to
them byte-for-byte, so a changed flag, default or help string fails here first.
"""

from __future__ import annotations

import argparse
import ast
import os
import subprocess
import sys
from pathlib import Path

from teamwork.parsers import model as model_parsers

ROOT = Path(__file__).resolve().parents[2]
MODEL_SOURCE = ROOT / "src" / "teamwork" / "parsers" / "model.py"

REFERENCE_HELP = {
    "model": (
        "usage: teamwork.py model [-h] [--project PROJECT] [--team TEAM]\n"
        "                         {set,get,list,auto} ...\n"
        "\n"
        "positional arguments:\n"
        "  {set,get,list,auto}\n"
        "    set                set a role or instance model\n"
        "    get                show the effective model\n"
        "    list               every agent and its model\n"
        "    auto               plan lane models; switching needs an explicit demand\n"
        "\n"
        "options:\n"
        "  -h, --help           show this help message and exit\n"
        "  --project PROJECT    project directory (default: cwd)\n"
        "  --team TEAM          team name (default: the project directory name)\n"
    ),
    "set": (
        "usage: teamwork.py model set [-h] [--project PROJECT] [--team TEAM]\n"
        "                             [--provider PROVIDER] [--model MODEL]\n"
        "                             agent\n"
        "\n"
        "positional arguments:\n"
        "  agent\n"
        "\n"
        "options:\n"
        "  -h, --help           show this help message and exit\n"
        "  --project PROJECT    project directory (default: cwd)\n"
        "  --team TEAM          team name (default: the project directory name)\n"
        "  --provider PROVIDER\n"
        "  --model MODEL\n"
    ),
    "get": (
        "usage: teamwork.py model get [-h] [--project PROJECT] [--team TEAM] agent\n"
        "\n"
        "positional arguments:\n"
        "  agent\n"
        "\n"
        "options:\n"
        "  -h, --help         show this help message and exit\n"
        "  --project PROJECT  project directory (default: cwd)\n"
        "  --team TEAM        team name (default: the project directory name)\n"
    ),
    "list": (
        "usage: teamwork.py model list [-h] [--project PROJECT] [--team TEAM]\n"
        "\n"
        "options:\n"
        "  -h, --help         show this help message and exit\n"
        "  --project PROJECT  project directory (default: cwd)\n"
        "  --team TEAM        team name (default: the project directory name)\n"
    ),
    "auto": (
        "usage: teamwork.py model auto [-h] [--project PROJECT] [--team TEAM] [--apply]\n"
        "                              [--allow-switch] [--reason REASON] [--json]\n"
        "\n"
        "options:\n"
        "  -h, --help         show this help message and exit\n"
        "  --project PROJECT  project directory (default: cwd)\n"
        "  --team TEAM        team name (default: the project directory name)\n"
        "  --apply            write the plan into Settings.json (default: dry run)\n"
        "  --allow-switch     explicitly authorize a model change (requires --reason)\n"
        "  --reason REASON    who demanded the switch (required with --allow-switch;\n"
        "                     recorded in the ledger)\n"
        "  --json             machine-readable output\n"
    ),
}

REFERENCE_FAMILY = {
    "set": {
        "positionals": ["agent"],
        "optionals": {
            "--provider": ("provider", "", None, None),
            "--model": ("model", "", None, None),
        },
    },
    "get": {"positionals": ["agent"], "optionals": {}},
    "list": {"positionals": [], "optionals": {}},
    "auto": {
        "positionals": [],
        "optionals": {
            "--apply": (
                "apply",
                False,
                True,
                "write the plan into Settings.json (default: dry run)",
            ),
            "--allow-switch": (
                "allow_switch",
                False,
                True,
                "explicitly authorize a model change (requires --reason)",
            ),
            "--reason": (
                "reason",
                "",
                None,
                "who demanded the switch (required with --allow-switch; recorded in the ledger)",
            ),
            "--json": ("json", False, True, "machine-readable output"),
        },
    },
}


def common_parser() -> argparse.ArgumentParser:
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument(
        "--project", default=argparse.SUPPRESS, help="project directory (default: cwd)"
    )
    common.add_argument(
        "--team", default=argparse.SUPPRESS, help="team name (default: the project directory name)"
    )
    return common


def extracted_model_parser() -> argparse.ArgumentParser:
    common = common_parser()
    root = argparse.ArgumentParser(prog="teamwork.py", parents=[common])
    sub = root.add_subparsers(dest="cmd", required=True)
    model_parsers.add_parsers(sub, common)
    return sub.choices["model"]


def engine_model_parser() -> argparse.ArgumentParser:
    from teamwork.engine import build_parser

    root = build_parser()
    sub = next(a for a in root._actions if isinstance(a, argparse._SubParsersAction))
    return sub.choices["model"]


def leaf_parsers(model: argparse.ArgumentParser) -> dict:
    subs = [a for a in model._actions if isinstance(a, argparse._SubParsersAction)]
    assert len(subs) == 1
    return subs[0].choices


def family_surface(model: argparse.ArgumentParser) -> dict:
    surface = {}
    for verb, leaf in leaf_parsers(model).items():
        optionals, positionals = {}, []
        for action in leaf._actions:
            if action.dest in ("help", "project", "team"):
                continue
            if action.option_strings:
                optionals[action.option_strings[0]] = (
                    action.dest,
                    action.default,
                    getattr(action, "const", None),
                    action.help,
                )
            else:
                positionals.append(action.dest)
        surface[verb] = {"positionals": positionals, "optionals": optionals}
    return surface


def family_funcs(model: argparse.ArgumentParser) -> list:
    return [leaf._defaults["func"] for leaf in leaf_parsers(model).values()]


def test_importing_the_module_alone_has_no_side_effect() -> None:
    env = dict(os.environ)
    env["PYTHONPATH"] = str(ROOT / "src")
    code = "from teamwork.parsers import model\nassert callable(model.add_parsers)\n"
    result = subprocess.run(
        [sys.executable, "-c", code], env=env, capture_output=True, text=True, check=False
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout == ""
    assert result.stderr == ""


def test_engine_is_not_imported_at_module_scope() -> None:
    tree = ast.parse(MODEL_SOURCE.read_text(encoding="utf-8"))
    for node in tree.body:
        if isinstance(node, ast.ImportFrom):
            assert "engine" not in (node.module or "")
        if isinstance(node, ast.Import):
            assert all("engine" not in alias.name for alias in node.names)
    add = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == "add_parsers")
    assert any(
        isinstance(n, ast.ImportFrom) and (n.module or "").endswith("engine") for n in ast.walk(add)
    )


def test_extracted_help_is_byte_identical_to_the_frozen_reference() -> None:
    model = extracted_model_parser()
    assert model.format_help() == REFERENCE_HELP["model"]
    for verb, leaf in leaf_parsers(model).items():
        assert leaf.format_help() == REFERENCE_HELP[verb], verb


def test_engine_help_is_byte_identical_to_the_frozen_reference() -> None:
    model = engine_model_parser()
    assert model.format_help() == REFERENCE_HELP["model"]
    for verb, leaf in leaf_parsers(model).items():
        assert leaf.format_help() == REFERENCE_HELP[verb], verb


def test_engine_and_extracted_parsers_are_byte_identical() -> None:
    engine, extracted = engine_model_parser(), extracted_model_parser()
    assert engine.format_help().encode() == extracted.format_help().encode()
    for verb in leaf_parsers(engine):
        assert (
            leaf_parsers(engine)[verb].format_help().encode()
            == leaf_parsers(extracted)[verb].format_help().encode()
        ), verb


def test_registered_names_flags_defaults_and_help_match() -> None:
    for model in (engine_model_parser(), extracted_model_parser()):
        assert list(leaf_parsers(model)) == list(REFERENCE_FAMILY)
        assert family_surface(model) == REFERENCE_FAMILY


def test_dispatch_target_is_the_engine_command_not_a_reexport() -> None:
    from teamwork import engine

    for model in (engine_model_parser(), extracted_model_parser()):
        funcs = family_funcs(model)
        assert len(funcs) == 4
        assert all(func is engine.cmd_model for func in funcs)
