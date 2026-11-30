"""Unit: enterprise CLI subcommands `metrics` and `policy`."""

from __future__ import annotations

import json
from pathlib import Path

from teamwork import engine


def test_metrics_cli_exports_prometheus_and_otel(
    tmp_path: Path, capsys: object, monkeypatch: object
) -> None:
    proj = tmp_path / "demo"
    proj.mkdir()
    assert (
        engine.main(
            ["init", "--project", str(proj), "--agents", "ceo,developer,reviewer", "--no-git"]
        )
        == 0
    )
    _ = capsys.readouterr()  # type: ignore[attr-defined]

    assert engine.main(["metrics", "--project", str(proj), "--format", "prometheus"]) == 0
    prom = capsys.readouterr().out  # type: ignore[attr-defined]
    assert "teamwork_open_tasks" in prom
    assert "teamwork_reviewer_lanes" in prom

    assert engine.main(["metrics", "--project", str(proj), "--format", "otel"]) == 0
    otel = json.loads(capsys.readouterr().out)  # type: ignore[attr-defined]
    assert "resourceMetrics" in otel


def test_policy_cli_evaluates_paths_and_budget(tmp_path: Path, capsys: object) -> None:
    assert engine.main(["policy", "--check-path", "docs/guide/cli.md"]) == 0
    out = capsys.readouterr().out  # type: ignore[attr-defined]
    assert "profile=fast" in out
    assert "protected=none" in out

    assert engine.main(["policy", "--check-path", ".github/workflows/ci.yml"]) == 2
    out_prot = capsys.readouterr().out  # type: ignore[attr-defined]
    assert "profile=deep" in out_prot
    assert ".github/workflows/ci.yml" in out_prot

    assert engine.main(["policy", "--tokens", "999999", "--usd", "50.0"]) == 2
    out_budget = capsys.readouterr().out  # type: ignore[attr-defined]
    assert "budget_allowed=false" in out_budget


def test_health_and_federate_cli_commands(tmp_path: Path, capsys: object) -> None:
    proj = tmp_path / "svc"
    proj.mkdir()
    assert engine.main(["health", "--project", str(proj), "--json"]) == 0
    payload = json.loads(capsys.readouterr().out)  # type: ignore[attr-defined]
    assert payload["status"] in ("ok", "degraded")
    assert len(payload["checks"]) == 4

    manifest = tmp_path / "federation.toml"
    manifest.write_text(
        '[[tasks]]\nrepo = "api"\nid = "T-1"\nstatus = "done"\n\n'
        '[[tasks]]\nrepo = "web"\nid = "T-2"\nstatus = "todo"\ndeps = ["api:T-1"]\n',
        encoding="utf-8",
    )
    assert engine.main(["federate", "--manifest", str(manifest), "--json"]) == 0
    fed = json.loads(capsys.readouterr().out)  # type: ignore[attr-defined]
    assert fed == {"ready": ["web:T-2"], "waves": [["web:T-2"]]}
