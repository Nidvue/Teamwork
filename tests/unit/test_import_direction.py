"""Unit: the module-scope import graph stays acyclic.

Layer ``integration``, area ``imports``. ``docs/Team/Architecture.md`` 3 states the
dependency direction ``config <- io/names <- layout <- records`` with ``engine``
on top. The direction is only real if the *import-time* graph is acyclic: a
module-scope import of a module that already imports you back is an
``ImportError`` for whoever imports first, which is the failure an agent copying
the neighbouring module reproduces.

The check reads the AST, not the source text, and it is proved on a synthetic
cycle before it is trusted on the tree - a rule that cannot fail proves nothing.

The command families are part of the graph now. ADR D-20261102-Architect-ADR and
``docs/Team/Architecture.md`` 22 freeze one pre-existing cycle family: engine
defines its helpers first and re-exports each command family at the bottom of
the file, while each family imports its helpers back from engine at module
scope. That family is documented here as an exact set; any other cycle fails
the gate. No module outside the engine re-export site may import the command
layer at import time.

Owner: tester. Layer: integration. Area: imports.
"""

from __future__ import annotations

import ast
from pathlib import Path

import pytest

PACKAGE = Path(__file__).resolve().parents[2] / "src" / "teamwork"
COMMAND_FAMILIES = ("audit", "dispute", "memory", "merge", "review", "skill", "task")
DOCUMENTED_CYCLES = frozenset(
    (f"commands.{family}", "engine", f"commands.{family}") for family in COMMAND_FAMILIES
)


def module_scope_imports(tree: ast.Module, own: str) -> set:
    """The package-local modules this file imports at import time, not in a function."""
    found = set()
    for node in tree.body:
        if isinstance(node, ast.ImportFrom):
            base = node.module or ""
            if node.level:
                parts = own.split(".")[: -node.level] if own else []
                base = ".".join([*parts, base]) if base else ".".join(parts)
            for alias in node.names:
                found.add(f"{base}.{alias.name}" if base else alias.name)
            if base:
                found.add(base)
        elif isinstance(node, ast.Import):
            for alias in node.names:
                found.add(alias.name)
    return {name for name in found if name.startswith("teamwork.") or "." not in name}


def module_graph(files: dict) -> dict:
    known = set(files)
    graph = {}
    for name, source in files.items():
        edges = module_scope_imports(ast.parse(source), f"teamwork.{name}")
        graph[name] = set()
        for edge in edges:
            if not edge.startswith("teamwork."):
                continue
            parts = edge.split(".")[1:]
            while len(parts) > 1 and ".".join(parts) not in known:
                parts.pop()
            if ".".join(parts) in known:
                graph[name].add(".".join(parts))
        graph[name].discard(name)
    return graph


def cycles(graph: dict) -> list:
    """Every cycle reachable in the import graph, as sorted module paths."""
    found, state, stack = [], {}, []

    def walk(node: str) -> None:
        state[node] = "open"
        stack.append(node)
        for peer in sorted(graph.get(node, ())):
            if state.get(peer) == "open":
                found.append(tuple(stack[stack.index(peer) :] + [peer]))
            elif peer not in state:
                walk(peer)
        stack.pop()
        state[node] = "done"

    for node in sorted(graph):
        if node not in state:
            walk(node)
    return found


def cycle_key(cycle: tuple) -> tuple:
    nodes = cycle[:-1]
    offset = nodes.index(min(nodes))
    return nodes[offset:] + nodes[:offset] + (nodes[offset],)


def command_importers(graph: dict) -> set:
    return {
        name for name, edges in graph.items() if any(edge.startswith("commands.") for edge in edges)
    }


def assert_only_documented_cycles(graph: dict) -> None:
    found = frozenset(cycle_key(cycle) for cycle in cycles(graph))
    extra = found - DOCUMENTED_CYCLES
    assert not extra, f"unexpected cycles: {sorted(extra)}"


def assert_only_engine_imports_commands(graph: dict) -> None:
    importers = command_importers(graph)
    assert importers == {"engine"}, f"command-layer importers: {sorted(importers)}"


def package_sources() -> dict:
    files = {path.stem: path.read_text(encoding="utf-8") for path in sorted(PACKAGE.glob("*.py"))}
    for path in sorted((PACKAGE / "commands").glob("*.py")):
        files[f"commands.{path.stem}"] = path.read_text(encoding="utf-8")
    return files


def test_the_rule_catches_a_cycle_it_was_given() -> None:
    graph = module_graph(
        {
            "engine": "from . import lanes\n",
            "lanes": "from . import engine\n",
            "records": "from . import io\n",
            "io": "import os\n",
        }
    )
    assert graph["engine"] == {"lanes"}
    assert cycles(graph) == [("engine", "lanes", "engine")]


def test_the_rule_ignores_a_lazy_import() -> None:
    graph = module_graph({"engine": "def run():\n    from . import lanes\n    return lanes\n"})
    assert graph["engine"] == set()


def test_the_rule_reads_a_qualified_command_import() -> None:
    graph = module_graph(
        {
            "engine": "from .commands.task import cmd_task_add\n",
            "commands.task": "from ..engine import die\n",
        }
    )
    assert graph["engine"] == {"commands.task"}
    assert graph["commands.task"] == {"engine"}
    assert cycle_key(("engine", "commands.task", "engine")) in DOCUMENTED_CYCLES


def test_the_package_import_graph_has_only_the_documented_cycle_family() -> None:
    assert_only_documented_cycles(module_graph(package_sources()))


def test_a_new_cycle_fails_the_gate() -> None:
    sources = package_sources()
    sources["records"] += "\nfrom .commands import task\n"
    sources["commands.task"] += "\nfrom .. import records\n"
    graph = module_graph(sources)
    found = frozenset(cycle_key(cycle) for cycle in cycles(graph))
    assert ("commands.task", "records", "commands.task") in found
    with pytest.raises(AssertionError, match="unexpected cycles"):
        assert_only_documented_cycles(graph)


def test_the_command_layer_imports_the_lane_runtime_lazily() -> None:
    """Architecture.md 3: ``lanes`` sits above ``engine``, so ``engine`` is the lazy side."""
    graph = module_graph(package_sources())
    assert "lanes" not in graph["engine"]
    assert "engine" in graph["lanes"]


def test_only_the_entry_points_import_the_command_layer_at_import_time() -> None:
    graph = module_graph(package_sources())
    top_level_importers = {
        name for name, edges in graph.items() if "." not in name and "engine" in edges
    }
    assert top_level_importers == {"cli", "lanes"}
    assert command_importers(graph) == {"engine"}


def test_a_new_command_importer_fails_the_gate() -> None:
    sources = package_sources()
    sources["records"] += "\nfrom .commands import task\n"
    graph = module_graph(sources)
    with pytest.raises(AssertionError, match="command-layer importers"):
        assert_only_engine_imports_commands(graph)
