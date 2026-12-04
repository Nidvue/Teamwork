"""Unit: enterprise CLI subcommands `metrics`, `policy` and the M47 operations."""

from __future__ import annotations

import argparse
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from teamwork import engine, store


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


def test_config_show_redacts_credential_dsns_and_urls(
    tmp_path: Path, capsys: object, monkeypatch: object
) -> None:
    monkeypatch.setenv(  # type: ignore[attr-defined]
        "TEAMWORK_POSTGRES_DSN",
        "postgresql://" + "audit:" + "supersecret" + "@db.internal/app",
    )
    monkeypatch.setenv(  # type: ignore[attr-defined]
        "TEAMWORK_REDIS_URL",
        "redis://:" + "redispw" + "@cache.internal:6379/0",
    )
    assert engine.main(["--project", str(tmp_path), "config", "show"]) == 0
    out = capsys.readouterr().out  # type: ignore[attr-defined]
    assert "supersecret" not in out
    assert "redispw" not in out
    assert "TEAMWORK_POSTGRES_DSN=<set>" in out
    assert "TEAMWORK_REDIS_URL=<set>" in out


def test_config_show_reads_the_project_config_not_the_package(
    tmp_path: Path, capsys: object
) -> None:
    project = tmp_path / "adopter"
    project.mkdir()
    (project / "teamwork.config.json").write_text(
        '{"identity_domain": "corp.example"}\n', encoding="utf-8"
    )
    assert engine.main(["--project", str(project), "config", "show"]) == 0
    out = capsys.readouterr().out  # type: ignore[attr-defined]
    assert "repo.identity_domain=corp.example" in out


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


def test_serve_builds_state_prints_url_and_handles_sigint(
    tmp_path: Path, capsys: object, monkeypatch: object
) -> None:
    from teamwork import controlplane

    class _Server:
        def __init__(self, interrupt: bool) -> None:
            self.server_address = ("127.0.0.1", 8765)
            self.interrupt = interrupt
            self.closed = False
            self.timeout = 0.1

        def handle_request(self) -> None:
            if self.interrupt:
                raise KeyboardInterrupt

        def server_close(self) -> None:
            self.closed = True

    captured: list = []
    server = _Server(True)
    monkeypatch.setattr(  # type: ignore[attr-defined]
        controlplane,
        "create_server",
        lambda state, host, port: captured.append((state, host, port)) or server,
    )
    monkeypatch.setenv("TEAMWORK_WEBHOOK_KEY", "unit-key")  # type: ignore[attr-defined]
    rc = engine.main(
        [
            "serve",
            "--project",
            str(tmp_path / "proj"),
            "--signing-key-env",
            "TEAMWORK_WEBHOOK_KEY",
            "--host",
            "127.0.0.1",
            "--port",
            "8765",
        ]
    )
    assert rc == 0
    assert "http://127.0.0.1:8765" in capsys.readouterr().out  # type: ignore[attr-defined]
    assert server.closed
    assert captured[0][1:] == ("127.0.0.1", 8765)
    assert captured[0][0].signing_key == b"unit-key"

    monkeypatch.delenv("TEAMWORK_WEBHOOK_KEY", raising=False)  # type: ignore[attr-defined]
    assert (
        engine.main(
            [
                "serve",
                "--project",
                str(tmp_path / "proj"),
                "--signing-key-env",
                "TEAMWORK_WEBHOOK_KEY",
            ]
        )
        == 2
    )
    assert "TEAMWORK_WEBHOOK_KEY" in capsys.readouterr().err  # type: ignore[attr-defined]


def test_db_backup_verify_migrate_restore_and_refusal(tmp_path: Path, capsys: object) -> None:
    source = tmp_path / "live.db"
    backend = store.SQLiteStore(source)
    backend.put_record("task", "T-1", {"title": "one"})
    dest = tmp_path / "backups" / "live.db"

    assert engine.main(["db", "--path", str(source), "backup", "--dest", str(dest)]) == 0
    out = capsys.readouterr().out  # type: ignore[attr-defined]
    assert "ok=true" in out
    assert "bytes=" in out
    assert dest.is_file()

    assert engine.main(["db", "--path", str(source), "verify"]) == 0
    assert "integrity=ok" in capsys.readouterr().out  # type: ignore[attr-defined]

    assert engine.main(["db", "--path", str(source), "migrate"]) == 0
    migrated = capsys.readouterr().out  # type: ignore[attr-defined]
    assert "ok=true" in migrated
    assert f"to={store.SCHEMA_VERSION}" in migrated

    restored = tmp_path / "restored.db"
    assert (
        engine.main(["db", "--path", str(restored), "restore", "--src", str(dest), "--force"]) == 0
    )
    assert "rows=1" in capsys.readouterr().out  # type: ignore[attr-defined]

    assert engine.main(["db", "--path", str(restored), "restore", "--src", str(dest)]) == 2
    assert "ok=false" in capsys.readouterr().out  # type: ignore[attr-defined]


def test_sarif_import_table_json_and_unreadable_file(tmp_path: Path, capsys: object) -> None:
    document = {
        "version": "2.1.0",
        "runs": [
            {
                "tool": {
                    "driver": {
                        "name": "probe",
                        "rules": [
                            {
                                "id": "R1",
                                "defaultConfiguration": {"level": "warning"},
                            }
                        ],
                    }
                },
                "results": [
                    {
                        "ruleId": "R1",
                        "level": "error",
                        "message": {"text": "bad src"},
                        "locations": [
                            {
                                "physicalLocation": {
                                    "artifactLocation": {"uri": "src/a.py"},
                                    "region": {"startLine": 7},
                                }
                            }
                        ],
                    },
                    {
                        "ruleIndex": 0,
                        "message": {"text": "doc note"},
                        "locations": [
                            {
                                "physicalLocation": {
                                    "artifactLocation": {"uri": "docs/guide/a.md"},
                                    "region": {"startLine": 2},
                                }
                            }
                        ],
                    },
                ],
            }
        ],
    }
    path = tmp_path / "report.sarif"
    path.write_text(json.dumps(document), encoding="utf-8")

    assert engine.main(["sarif", "import", "--file", str(path), "--json"]) == 0
    payload = json.loads(capsys.readouterr().out)  # type: ignore[attr-defined]
    assert payload["total"] == 2
    assert payload["routed"]["developer"][0]["level"] == "error"
    assert payload["routed"]["technical-writer"][0]["level"] == "medium"

    assert engine.main(["sarif", "import", "--file", str(path)]) == 0
    table = capsys.readouterr().out  # type: ignore[attr-defined]
    assert "total=2" in table
    assert "developer\terror\tsrc/a.py:7\tR1\tbad src" in table

    assert engine.main(["sarif", "import", "--file", str(tmp_path / "missing.sarif")]) == 2
    assert "cannot read" in capsys.readouterr().err  # type: ignore[attr-defined]


def test_config_show_masks_secrets_and_rejects_bad_integers(
    tmp_path: Path, capsys: object, monkeypatch: object
) -> None:
    monkeypatch.setenv("TEAMWORK_DEMO_TOKEN", "maskme")  # type: ignore[attr-defined]
    monkeypatch.setenv("TEAMWORK_WEBHOOK_KEY", "maskme-too")  # type: ignore[attr-defined]

    assert engine.main(["config", "show", "--effective"]) == 0
    out = capsys.readouterr().out  # type: ignore[attr-defined]
    assert "env.TEAMWORK_DEMO_TOKEN=<set>" in out
    assert "env.TEAMWORK_WEBHOOK_KEY=<set>" in out
    assert "maskme" not in out
    assert "policy.policy_version=" in out
    assert "effective.SLOT_TTL_MINUTES=" in out

    assert engine.main(["config", "show", "--json"]) == 0
    payload = json.loads(capsys.readouterr().out)  # type: ignore[attr-defined]
    assert payload["env"]["TEAMWORK_DEMO_TOKEN"] == "<set>"
    assert "maskme-too" not in json.dumps(payload)

    monkeypatch.setenv("TEAMWORK_SHORT_CAP", "not-an-int")  # type: ignore[attr-defined]
    assert engine.main(["config", "show"]) == 2


def test_slo_evaluate_reports_open_tasks_and_high_violation(tmp_path: Path, capsys: object) -> None:
    proj = tmp_path / "slo"
    proj.mkdir()
    assert (
        engine.main(["init", "--project", str(proj), "--agents", "ceo,developer", "--no-git"]) == 0
    )
    _ = capsys.readouterr()  # type: ignore[attr-defined]

    assert engine.main(["slo", "--project", str(proj), "evaluate", "--json"]) == 0
    payload = json.loads(capsys.readouterr().out)  # type: ignore[attr-defined]
    assert payload["violations"] == []

    root = engine.project_root(argparse.Namespace(project=str(proj)))
    task_file = engine.task_file(root, "developer")
    task_file.parent.mkdir(parents=True, exist_ok=True)
    task_file.write_text(
        "\n".join(f"## T-{number:04d} · open" for number in range(1, 52)) + "\n",
        encoding="utf-8",
    )
    assert engine.main(["slo", "--project", str(proj), "evaluate"]) == 2
    out = capsys.readouterr().out  # type: ignore[attr-defined]
    assert "high:open_tasks" in out
    assert "action=circuit_break" in out


def test_capability_issue_verify_and_bad_token(
    tmp_path: Path, capsys: object, monkeypatch: object
) -> None:
    monkeypatch.setenv("CAP_TEST_KEY", "cap-key")  # type: ignore[attr-defined]
    assert (
        engine.main(
            [
                "capability",
                "issue",
                "--secret-env",
                "CAP_TEST_KEY",
                "--subject",
                "developer-6",
                "--scope",
                "code:write",
                "--scope",
                "tests:run",
            ]
        )
        == 0
    )
    issued = capsys.readouterr().out  # type: ignore[attr-defined]
    assert "subject=developer-6" in issued
    assert "scopes=code:write,tests:run" in issued
    token = next(line.split("=", 1)[1] for line in issued.splitlines() if line.startswith("token="))
    assert "cap-key" not in issued

    monkeypatch.setenv("TEAMWORK_CAPABILITY_SECRET", "cap-key")  # type: ignore[attr-defined]
    assert engine.main(["capability", "verify", "--token", token, "--scope", "code:write"]) == 0
    verified = capsys.readouterr().out  # type: ignore[attr-defined]
    assert "ok=true" in verified
    assert "subject=developer-6" in verified

    assert (
        engine.main(["capability", "verify", "--token", "bad.token", "--scope", "code:write"]) == 2
    )
    failed = capsys.readouterr().out  # type: ignore[attr-defined]
    assert "ok=false" in failed
    assert "reason=malformed" in failed


class _OTLPHandler(BaseHTTPRequestHandler):
    def do_POST(self) -> None:
        length = int(self.headers.get("Content-Length") or "0")
        self.rfile.read(length)
        self.send_response(200 if self.path.startswith("/ok") else 500)
        self.end_headers()

    def log_message(self, *args: object) -> None:
        return None


def test_metrics_without_export_keeps_existing_stdout(
    tmp_path: Path, capsys: object, monkeypatch: object
) -> None:
    from teamwork import telemetry

    proj = tmp_path / "metrics"
    proj.mkdir()
    assert (
        engine.main(["init", "--project", str(proj), "--agents", "ceo,reviewer", "--no-git"]) == 0
    )
    _ = capsys.readouterr()  # type: ignore[attr-defined]

    prometheus = "# HELP probe probe\nprobe 1\n"
    otel = '{"resourceMetrics":[]}'

    class _FixedCollector:
        def __init__(self, service_name: str) -> None:
            self.service_name = service_name

        def record_gauge(self, *args: object, **kwargs: object) -> None:
            return None

        def record_counter(self, *args: object, **kwargs: object) -> None:
            return None

        def render_prometheus(self) -> str:
            return prometheus

        def render_otel_json(self) -> str:
            return otel

    monkeypatch.setattr(telemetry, "TelemetryCollector", _FixedCollector)  # type: ignore[attr-defined]
    assert engine.main(["metrics", "--project", str(proj), "--format", "prometheus"]) == 0
    assert capsys.readouterr().out == prometheus  # type: ignore[attr-defined]
    assert engine.main(["metrics", "--project", str(proj), "--format", "otel"]) == 0
    assert capsys.readouterr().out == otel + "\n"  # type: ignore[attr-defined]
    assert engine.main(["metrics", "--project", str(proj), "--format", "otlp"]) == 0
    assert capsys.readouterr().out == otel + "\n"  # type: ignore[attr-defined]


def test_metrics_export_posts_document_and_returns_verdict(tmp_path: Path, capsys: object) -> None:
    proj = tmp_path / "export"
    proj.mkdir()
    assert engine.main(["init", "--project", str(proj), "--agents", "ceo", "--no-git"]) == 0
    _ = capsys.readouterr()  # type: ignore[attr-defined]

    server = ThreadingHTTPServer(("127.0.0.1", 0), _OTLPHandler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        base = f"http://127.0.0.1:{server.server_port}"
        assert (
            engine.main(
                [
                    "metrics",
                    "--project",
                    str(proj),
                    "--format",
                    "otlp",
                    "--export",
                    "--endpoint",
                    f"{base}/ok",
                ]
            )
            == 0
        )
        good = capsys.readouterr().out  # type: ignore[attr-defined]
        assert "ok=true" in good
        assert "status=200" in good

        assert (
            engine.main(
                [
                    "metrics",
                    "--project",
                    str(proj),
                    "--format",
                    "otlp",
                    "--export",
                    "--endpoint",
                    f"{base}/fail",
                ]
            )
            == 2
        )
        bad = capsys.readouterr().out  # type: ignore[attr-defined]
        assert "ok=false" in bad
        assert "status=500" in bad
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)
