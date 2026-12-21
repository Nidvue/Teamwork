"""Unit: M50 B4 container artefacts, skip-git-check health and operator diagnostics."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from teamwork import engine, health

REPO_ROOT = Path(__file__).resolve().parents[2]


def _report(
    status: str, names: tuple[str, ...] = ("git", "policy", "store", "ledger")
) -> health.HealthReport:
    return health.HealthReport(
        status=status,
        checks=tuple(health.CheckResult(name, status, f"{name} detail") for name in names),
    )


def test_skip_git_check_omits_only_git(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    called: list[str] = []
    git_result = health.CheckResult("git", "ok", "clean")
    policy_result = health.CheckResult("policy", health.STATUS_DEGRADED, "policy detail")
    store_result = health.CheckResult("store", "ok", "store detail")
    ledger_result = health.CheckResult("ledger", "ok", "ledger detail")
    monkeypatch.setattr(health, "_check_git", lambda repo: called.append("git") or git_result)
    monkeypatch.setattr(
        health, "_check_policy", lambda *a: called.append("policy") or policy_result
    )
    monkeypatch.setattr(health, "_check_store", lambda *a: called.append("store") or store_result)
    monkeypatch.setattr(
        health, "_check_ledger", lambda *a: called.append("ledger") or ledger_result
    )

    skipped = health.run_health_check(tmp_path, skip_git_check=True)
    assert called == ["policy", "store", "ledger"]
    assert [c.name for c in skipped.checks] == ["policy", "store", "ledger"]
    assert skipped.status == health.STATUS_DEGRADED

    called.clear()
    default = health.run_health_check(tmp_path)
    assert called == ["git", "policy", "store", "ledger"]
    assert [c.name for c in default.checks] == ["git", "policy", "store", "ledger"]
    assert default.status == skipped.status


def test_health_default_output_and_exit_unchanged(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(health, "run_health_check", lambda **kwargs: _report("ok"))
    assert engine.main(["health", "--project", str(tmp_path)]) == 0
    assert capsys.readouterr().out == (
        "status=ok\n"
        "- git: ok (git detail)\n"
        "- policy: ok (policy detail)\n"
        "- store: ok (store detail)\n"
        "- ledger: ok (ledger detail)\n"
    )

    monkeypatch.setattr(health, "run_health_check", lambda **kwargs: _report("fail"))
    assert engine.main(["health", "--project", str(tmp_path)]) == 2
    assert "status=fail" in capsys.readouterr().out

    seen: dict = {}

    def capture(**kwargs: object) -> health.HealthReport:
        seen.update(kwargs)
        return _report("ok", ("policy", "store", "ledger"))

    monkeypatch.setattr(health, "run_health_check", capture)
    assert engine.main(["health", "--project", str(tmp_path), "--skip-git-check", "--json"]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert seen["skip_git_check"] is True
    assert [item["name"] for item in payload["checks"]] == ["policy", "store", "ledger"]


def test_container_files_publish_only_loopback_and_use_the_skip_flag() -> None:
    """The host mapping stays loopback; the server binds all interfaces inside the container.

    A published port forwards to the container's eth0 address, so a loopback-only
    bind inside the container is unreachable from the host and the smoke probe
    never sees /healthz.
    """
    compose = (REPO_ROOT / "docker-compose.yml").read_text(encoding="utf-8")
    dockerfile = (REPO_ROOT / "Dockerfile").read_text(encoding="utf-8")
    ignored = (REPO_ROOT / ".dockerignore").read_text(encoding="utf-8")
    assert "127.0.0.1:8765:8765" in compose
    assert "http://127.0.0.1:8765/healthz" in compose
    assert "--skip-git-check" in dockerfile
    assert "TEAMWORK_WEBHOOK_KEY" in compose
    assert "TEAMWORK_SKIP_GIT_CHECK=1" in compose
    assert "change_me" not in compose
    assert "USER tw" in dockerfile
    assert "EXPOSE 8765" in dockerfile
    assert "python:3.11-slim" in dockerfile
    assert "0.0.0.0:8765" not in compose
    assert '"--host", "0.0.0.0"' in dockerfile
    assert "0.0.0.0" not in ignored
    for token in (".git/", ".venv/", ".tw/", ".pi/", "dist/", "site/"):
        assert token in ignored


def test_doctor_exit_codes_and_masked_secret(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(health, "run_health_check", lambda **kwargs: _report("ok"))
    monkeypatch.setattr(engine, "ledger_verify", lambda root: [])
    monkeypatch.setenv("TEAMWORK_CAPABILITY_SECRET", "unit-key")

    assert engine.main(["doctor", "--project", str(tmp_path)]) == 0
    out = capsys.readouterr().out
    assert out == ("capability_secret=<set>\nconfig=valid\nhealth=ok\nledger=ok\n")
    assert "unit-key" not in out

    assert engine.main(["doctor", "--project", str(tmp_path), "--json"]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload == {
        "capability_secret": "<set>",
        "config": "valid",
        "health": "ok",
        "ledger": "ok",
    }

    monkeypatch.setattr(health, "run_health_check", lambda **kwargs: _report("degraded"))
    monkeypatch.setattr(engine, "ledger_verify", lambda root: ["chain broken"])
    monkeypatch.delenv("TEAMWORK_CAPABILITY_SECRET", raising=False)
    assert engine.main(["doctor", "--project", str(tmp_path)]) == 2
    degraded = capsys.readouterr().out
    assert "health=degraded" in degraded
    assert "ledger=fail" in degraded
    assert "capability_secret=<missing>" in degraded


def test_config_check_masks_a_key_and_rejects_a_malformed_integer(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("TEAMWORK_DEMO_KEY", "maskme")
    monkeypatch.setenv("TEAMWORK_CAPABILITY_KEY", "legacy-name")
    assert engine.main(["config", "check", "--json"]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["status"] == "valid"
    assert payload["values"]["TEAMWORK_DEMO_KEY"] == "<set>"
    assert "maskme" not in json.dumps(payload)
    assert "TEAMWORK_CAPABILITY_KEY->TEAMWORK_CAPABILITY_SECRET" in payload["renamed"]
    assert "TEAMWORK_DEMO_KEY" in payload["unknown"]

    monkeypatch.setenv("TEAMWORK_SHORT_CAP", "not-an-int")
    assert engine.main(["config", "check"]) == 2
    out = capsys.readouterr().out
    assert "status=invalid" in out
    assert "invalid=TEAMWORK_SHORT_CAP" in out


def test_controlplane_readyz_honours_the_env_flag(monkeypatch: pytest.MonkeyPatch) -> None:
    from teamwork import controlplane

    class FakeHandler:
        path = "/readyz"

        def _send(self, code: int, content_type: str, body: bytes) -> None:
            self.result = (code, content_type, body)

    seen: dict = {}
    monkeypatch.setenv("TEAMWORK_SKIP_GIT_CHECK", "1")
    monkeypatch.setattr(
        health, "run_health_check", lambda **kwargs: seen.update(kwargs) or _report("ok")
    )
    handler = controlplane.make_handler(
        controlplane.ControlPlaneState(repo=Path("/tmp/no-git-here"))
    )
    fake = FakeHandler()
    handler.do_GET(fake)
    assert seen["skip_git_check"] is True
    assert fake.result[0] == 200

    seen.clear()
    fake.path = "/healthz"
    handler.do_GET(fake)
    assert seen == {}
    assert fake.result[2] == b'{"status":"ok"}'
