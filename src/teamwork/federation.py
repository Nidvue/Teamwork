"""Multi-repo and cross-team dependency orchestrator with cycle detection and parallel waves."""

from __future__ import annotations

import re
import tomllib
from collections.abc import Iterable
from dataclasses import dataclass, field
from pathlib import Path

from .config import STATUSES

_ID_RE = re.compile(r"^[A-Za-z0-9._-]+$")


def _validate_identifier(raw: object, kind: str) -> str:
    if not isinstance(raw, str):
        raise ValueError(f"federation {kind} must be a string, got {raw!r}")
    value = raw.strip()
    if (
        not value
        or value in (".", "..")
        or ".." in value
        or "/" in value
        or "\\" in value
        or not _ID_RE.fullmatch(value)
    ):
        raise ValueError(f"invalid federation {kind}: {raw!r}")
    return value


@dataclass(frozen=True)
class FederatedNode:
    """One task node in a multi-repo federation graph."""

    repo: str
    task_id: str
    status: str = "todo"
    deps: tuple[str, ...] = field(default_factory=tuple)

    def __post_init__(self) -> None:
        object.__setattr__(self, "repo", _validate_identifier(self.repo, "repo"))
        object.__setattr__(self, "task_id", _validate_identifier(self.task_id, "task_id"))
        if self.status not in STATUSES:
            raise ValueError(f"invalid status for {self.key}: {self.status!r}")

    @property
    def key(self) -> str:
        return f"{self.repo}:{self.task_id}"


def parse_dep(raw: str) -> tuple[str, str]:
    """Parse ``repo:T-0001`` into ``(repo, task_id)``."""
    if not isinstance(raw, str):
        raise ValueError(f"federated dependency must be a string, got {raw!r}")
    text = raw.strip()
    if ":" not in text:
        raise ValueError(f"federated dependency must be 'repo:task_id', got {raw!r}")
    repo_raw, task_raw = text.split(":", 1)
    repo = _validate_identifier(repo_raw, "repo")
    task_id = _validate_identifier(task_raw, "task_id")
    return repo, task_id


class FederationGraph:
    """Cross-repo DAG resolving ready work, deadlocks, and parallel execution waves."""

    def __init__(self, nodes: Iterable[FederatedNode] = ()) -> None:
        self._nodes: dict[str, FederatedNode] = {}
        for node in nodes:
            self.add_node(node)

    def add_node(self, node: FederatedNode) -> None:
        if node.key in self._nodes:
            raise ValueError(f"duplicate federation node: {node.key}")
        self._nodes[node.key] = node

    def nodes(self) -> list[FederatedNode]:
        return [self._nodes[k] for k in sorted(self._nodes)]

    def missing_deps(self) -> list[tuple[str, str]]:
        missing: list[tuple[str, str]] = []
        for key in sorted(self._nodes):
            for dep in self._nodes[key].deps:
                if dep not in self._nodes:
                    missing.append((key, dep))
        return missing

    def detect_cycles(self) -> list[list[str]]:
        state: dict[str, int] = {}
        cycles: list[list[str]] = []
        for root in sorted(self._nodes):
            if state.get(root, 0) != 0:
                continue
            state[root] = 1
            path: list[str] = [root]
            in_path: dict[str, int] = {root: 0}
            root_node = self._nodes.get(root)
            root_deps = list(root_node.deps) if root_node is not None else []
            frames: list[tuple[str, list[str], int]] = [(root, root_deps, 0)]
            while frames:
                curr, curr_deps, idx = frames[-1]
                if idx >= len(curr_deps):
                    frames.pop()
                    path.pop()
                    in_path.pop(curr, None)
                    state[curr] = 2
                    continue
                frames[-1] = (curr, curr_deps, idx + 1)
                dep = curr_deps[idx]
                if dep not in self._nodes:
                    continue
                dep_state = state.get(dep, 0)
                if dep_state == 1:
                    start = in_path[dep]
                    cycles.append(path[start:] + [dep])
                elif dep_state == 0:
                    state[dep] = 1
                    in_path[dep] = len(path)
                    path.append(dep)
                    dep_node = self._nodes.get(dep)
                    dep_deps = list(dep_node.deps) if dep_node is not None else []
                    frames.append((dep, dep_deps, 0))
        return cycles

    def ready_nodes(self) -> list[FederatedNode]:
        ready: list[FederatedNode] = []
        for key in sorted(self._nodes):
            node = self._nodes[key]
            if node.status != "todo":
                continue
            if all(dep in self._nodes and self._nodes[dep].status == "done" for dep in node.deps):
                ready.append(node)
        return ready

    def topological_waves(self) -> list[list[str]]:
        """Partition non-done nodes into deterministic parallel waves; raises on missing deps or cycles."""
        missing = self.missing_deps()
        if missing:
            details = ", ".join(f"{src}->{dep}" for src, dep in missing)
            raise ValueError(f"missing federation dependencies: {details}")
        cycles = self.detect_cycles()
        if cycles:
            raise ValueError(f"federation dependency cycle detected: {' -> '.join(cycles[0])}")
        done: set[str] = {k for k, n in self._nodes.items() if n.status == "done"}
        remaining: set[str] = {k for k in self._nodes if k not in done}
        waves: list[list[str]] = []
        while remaining:
            wave = sorted(k for k in remaining if all(dep in done for dep in self._nodes[k].deps))
            if not wave:
                unresolved = ", ".join(sorted(remaining))
                raise ValueError(f"unresolved federation dependencies for: {unresolved}")
            waves.append(wave)
            done.update(wave)
            remaining.difference_update(wave)
        return waves


def load_manifest(path: Path) -> FederationGraph:
    """Load a TOML federation manifest (`[[tasks]]` with repo, id, status, deps)."""
    try:
        raw_text = Path(path).read_text(encoding="utf-8")
    except (OSError, UnicodeError) as exc:
        raise ValueError(f"cannot read federation manifest {path}: {exc}") from exc
    try:
        data = tomllib.loads(raw_text)
    except tomllib.TOMLDecodeError as exc:
        raise ValueError(f"invalid TOML in federation manifest {path}: {exc}") from exc
    tasks = data.get("tasks")
    if tasks is None:
        tasks = []
    if not isinstance(tasks, list):
        raise ValueError("federation manifest 'tasks' must be an array of tables")
    graph = FederationGraph()
    for index, entry in enumerate(tasks):
        if not isinstance(entry, dict):
            raise ValueError(f"federation manifest task at index {index} must be a table")
        if "repo" not in entry or "id" not in entry:
            raise ValueError(f"federation manifest task at index {index} requires 'repo' and 'id'")
        repo = _validate_identifier(entry["repo"], "repo")
        task_id = _validate_identifier(entry["id"], "task_id")
        status_raw = entry.get("status", "todo")
        if not isinstance(status_raw, str) or not status_raw.strip():
            raise ValueError(f"invalid status for {repo}:{task_id}: {status_raw!r}")
        status = status_raw.strip()
        if status not in STATUSES:
            raise ValueError(f"invalid status for {repo}:{task_id}: {status!r}")
        raw_deps = entry.get("deps", [])
        if raw_deps is None:
            raw_deps = []
        if not isinstance(raw_deps, list):
            raise ValueError(f"deps for {repo}:{task_id} must be a list")
        deps = tuple(f"{r}:{t}" for r, t in (parse_dep(d) for d in raw_deps))
        graph.add_node(FederatedNode(repo=repo, task_id=task_id, status=status, deps=deps))
    return graph
