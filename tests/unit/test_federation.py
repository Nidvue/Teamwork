"""Unit: FederationGraph multi-repo waves, cycle detection, and TOML manifest loading."""

from __future__ import annotations

from pathlib import Path

import pytest

from teamwork.federation import FederatedNode, FederationGraph, load_manifest, parse_dep


def test_federation_graph_computes_parallel_waves_and_ready_nodes(tmp_path: Path) -> None:
    manifest = tmp_path / "federation.toml"
    manifest.write_text(
        '[[tasks]]\nrepo = "api"\nid = "T-0001"\nstatus = "done"\n\n'
        '[[tasks]]\nrepo = "web"\nid = "T-0002"\nstatus = "todo"\ndeps = ["api:T-0001"]\n\n'
        '[[tasks]]\nrepo = "mobile"\nid = "T-0003"\nstatus = "todo"\ndeps = ["api:T-0001"]\n\n'
        '[[tasks]]\nrepo = "e2e"\nid = "T-0004"\nstatus = "todo"\ndeps = ["web:T-0002", "mobile:T-0003"]\n',
        encoding="utf-8",
    )
    graph = load_manifest(manifest)
    assert [n.key for n in graph.ready_nodes()] == ["mobile:T-0003", "web:T-0002"]
    assert graph.topological_waves() == [
        ["mobile:T-0003", "web:T-0002"],
        ["e2e:T-0004"],
    ]


def test_federation_graph_detects_cycles_fail_closed() -> None:
    graph = FederationGraph(
        [
            FederatedNode("svc-a", "T-1", deps=("svc-b:T-2",)),
            FederatedNode("svc-b", "T-2", deps=("svc-a:T-1",)),
        ]
    )
    assert len(graph.detect_cycles()) == 1
    with pytest.raises(ValueError, match="cycle"):
        graph.topological_waves()


def test_parse_dep_rejects_malformed_references() -> None:
    assert parse_dep("api:T-0001") == ("api", "T-0001")
    with pytest.raises(ValueError):
        parse_dep("T-0001")
