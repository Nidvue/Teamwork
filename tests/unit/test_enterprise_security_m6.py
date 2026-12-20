"""Unit: Milestone M6 Wave 1B security hardening tests."""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import stat
import subprocess
import tempfile
import threading
from collections.abc import Iterator
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from teamwork import (
    contribute,
    contribute_consent,
    contribute_export,
    contribute_intake,
    daemon,
    engine,
    events,
    otlp,
)

REPO_ROOT = Path(__file__).resolve().parents[2]
ROLE = ("Developer", "developer@agents.nidvue.com")
CLEAN_DRAFT = {
    "invariant": "A missing check lets a defect pass silently.",
    "trigger": "a guard is absent",
    "check": "the guard is asserted",
    "preconditions": ["a python runtime"],
    "boundary": {
        "empty": "an empty input returns no rows",
        "duplicate": "a repeated call returns the same rows",
        "concurrent": "two writers keep one owner",
        "failure": "a failed call writes nothing",
    },
    "price": "one assertion and no latency",
    "security": "the boundary fails closed",
    "falsifier": "the guard passes a planted defect",
    "observed_in": {"deployments": 3, "domains": ["web"], "stacks": ["python"]},
    "replaces": "none",
    "synthetic_repro": "a synthetic defect is refused",
    "consent": {
        "deployment": "key-abc123",
        "granted_at": "2026-12-03",
        "policy_version": 1,
    },
}
CLEAN_RECORD = contribute.validate(CLEAN_DRAFT)
MECHANISM = CLEAN_RECORD["mechanism_id"]

requires_ssh = pytest.mark.skipif(
    shutil.which("ssh-keygen") is None, reason="ssh-keygen is not installed"
)


@contextmanager
def _capture_server(state: dict[str, Any]) -> Iterator[str]:
    class CaptureHandler(BaseHTTPRequestHandler):
        def do_POST(self) -> None:
            length = int(self.headers.get("Content-Length", "0"))
            state["body"] = self.rfile.read(length)
            state["headers"] = {k.lower(): v for k, v in self.headers.items()}
            state["raw_headers"] = list(self.headers.items())
            self.send_response(200)
            self.end_headers()

        def log_message(self, fmt: str, *args: Any) -> None:
            return

    server = HTTPServer(("127.0.0.1", 0), CaptureHandler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{server.server_address[1]}"
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)


@pytest.mark.parametrize(
    "bad_headers",
    [
        {"X-Bad\r\nInjected": "1"},
        {"X-Bad\nInjected": "1"},
        {"X-Trace": "ok\r\nX-Evil: 1"},
        {"X-Trace": "ok\nX-Evil: 1"},
        {"Host": "evil.example\r\nX-Evil: 1"},
    ],
)
def test_otlp_rejects_crlf_headers(
    bad_headers: dict[str, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("no_proxy", "127.0.0.1,localhost")
    state: dict[str, Any] = {}
    with _capture_server(state) as base:
        verdict = otlp.OTLPExporter(base, headers=bad_headers, retries=0).export({"x": 1})
    assert verdict["ok"] is False
    assert verdict["status"] == 0
    assert verdict["reason"] == "invalid_header"
    assert verdict["attempts"] == 0
    assert state == {}


@pytest.mark.parametrize("host_key", ["Host", "host", "HOST", "HoSt"])
def test_otlp_strips_host_override_and_pins_host_last(
    host_key: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("no_proxy", "127.0.0.1,localhost")
    state: dict[str, Any] = {}
    with _capture_server(state) as base:
        expected_host = base.removeprefix("http://")
        verdict = otlp.OTLPExporter(
            base,
            headers={host_key: "spoof.invalid", "X-Custom": "ok"},
            retries=0,
        ).export({"ok": True})
    assert verdict["ok"] is True
    assert state["headers"]["host"] == expected_host
    assert state["headers"]["x-custom"] == "ok"


def _git_env() -> dict[str, str]:
    env = dict(os.environ)
    for key in (
        "GIT_AUTHOR_NAME",
        "GIT_AUTHOR_EMAIL",
        "GIT_COMMITTER_NAME",
        "GIT_COMMITTER_EMAIL",
        "GIT_CONFIG_GLOBAL",
        "GIT_CONFIG_SYSTEM",
    ):
        env.pop(key, None)
    env["GIT_CONFIG_NOSYSTEM"] = "1"
    env["GIT_CONFIG_GLOBAL"] = os.devnull
    return env


def _make_patch(work: Path, steps: list[dict[str, str | None]]) -> str:
    repo = work / "repo"
    repo.mkdir(parents=True, exist_ok=True)
    subprocess.run(["git", "-C", str(repo), "init", "-q"], check=True, env=_git_env())
    for idx, step in enumerate(steps):
        for rel, content in step.items():
            target = repo / rel
            target.parent.mkdir(parents=True, exist_ok=True)
            if content is None:
                target.unlink()
            else:
                target.write_text(content, encoding="utf-8", newline="\n")
        subprocess.run(
            ["git", "-C", str(repo), "add", "-A"], check=True, env=_git_env(), capture_output=True
        )
        subprocess.run(
            [
                "git",
                "-C",
                str(repo),
                "-c",
                f"user.name={ROLE[0]}",
                "-c",
                f"user.email={ROLE[1]}",
                "-c",
                "commit.gpgsign=false",
                "commit",
                "--quiet",
                "--no-gpg-sign",
                "-m",
                f"step {idx}",
            ],
            check=True,
            env=_git_env(),
            capture_output=True,
        )
    done = subprocess.run(
        ["git", "-C", str(repo), "format-patch", "--root", "--stdout"],
        check=True,
        capture_output=True,
        env=_git_env(),
    )
    return done.stdout.decode("utf-8").replace("\r\n", "\n")


def _build_signed_bundle(
    base_dir: Path,
    patch_text: str,
    *,
    mechanism_id: str = MECHANISM,
    mechanism_text: str | None = None,
    consent_obj: dict[str, Any] | None = None,
    manifest_version: int = 2,
    sign_manifest_flag: bool = True,
) -> tuple[Path, Path, str]:
    bundle = base_dir / "bundle"
    bundle.mkdir(parents=True)
    yaml_text = (
        mechanism_text if mechanism_text is not None else contribute.render(CLEAN_RECORD, True)
    )
    (bundle / "mechanism.yaml").write_text(yaml_text, encoding="utf-8", newline="\n")
    key_dir = base_dir / "keys"
    key_dir.mkdir()
    key_path = key_dir / "contribution"
    subprocess.run(
        ["ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-C", "tw-test", "-f", str(key_path)],
        check=True,
        capture_output=True,
    )
    pub_path = Path(str(key_path) + ".pub")
    (bundle / "public_key.pub").write_bytes(pub_path.read_bytes())
    patch_bytes = re.sub(rb"\r+\n", b"\n", patch_text.encode("utf-8"))
    (bundle / "contribution.patch").write_bytes(patch_bytes)
    sig_path = contribute_consent.sign_file(key_path, bundle / "contribution.patch")
    assert sig_path.name == "contribution.patch.sig"
    key_hash = hashlib.sha256((bundle / "public_key.pub").read_bytes()).hexdigest()
    consent = (
        consent_obj
        if consent_obj is not None
        else {"mechanism_id": mechanism_id, "deployment_public_key": key_hash}
    )
    (bundle / "consent.json").write_text(json.dumps(consent), encoding="utf-8", newline="\n")
    manifest: dict[str, Any] = {
        "manifest_version": manifest_version,
        "mechanism_id": mechanism_id,
        "network": "none",
        "files": {
            name: hashlib.sha256((bundle / name).read_bytes()).hexdigest()
            for name in contribute_intake.REQUIRED_BUNDLE_FILES
        },
    }
    if sign_manifest_flag:
        manifest["manifest_sig"] = contribute_consent.sign_manifest(key_path, manifest)
    (bundle / "manifest.json").write_text(
        json.dumps(manifest, indent=2, sort_keys=True) + "\n", encoding="utf-8", newline="\n"
    )
    return bundle, key_path, key_hash


def test_exported_verdict_requires_single_true(tmp_path: Path) -> None:
    record = tmp_path / "m.yaml"
    cases = [
        ("exportable: true\n", True),
        ("exportable: false\n", False),
        ("exportable: true\nexportable: false\n", False),
        ("exportable: true\nexportable: true\n", False),
        ("exportable: false\nexportable: true\n", False),
        ('mechanism_id: "tw-m-000000000001"\n', False),
    ]
    for content, expected in cases:
        record.write_text(content, encoding="utf-8", newline="\n")
        assert contribute_export.exported_verdict(record) is expected


def test_parse_mechanism_yaml_rejects_duplicate_exportable() -> None:
    rendered = contribute.render(CLEAN_RECORD, True)
    with pytest.raises(contribute_consent.Refused, match="duplicates field 'exportable'"):
        contribute_intake._parse_mechanism_yaml(rendered + "exportable: false\n")
    with pytest.raises(contribute_consent.Refused, match="duplicates field 'exportable'"):
        contribute_intake._parse_mechanism_yaml(rendered + "exportable: true\n")


@requires_ssh
def test_verify_manifest_requires_consent_mechanism_id(tmp_path: Path) -> None:
    patch = _make_patch(tmp_path / "w", [{"src/g.py": "x = 1\n"}])
    with tempfile.TemporaryDirectory() as key_tmp:
        key_path = Path(key_tmp) / "k"
        subprocess.run(
            ["ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-f", str(key_path)],
            check=True,
            capture_output=True,
        )
        key_hash = hashlib.sha256(Path(str(key_path) + ".pub").read_bytes()).hexdigest()
    bundle, _k, actual_hash = _build_signed_bundle(
        tmp_path / "b",
        patch,
        consent_obj={"deployment_public_key": key_hash},
    )
    consent = {"deployment_public_key": actual_hash}
    (bundle / "consent.json").write_text(json.dumps(consent), encoding="utf-8", newline="\n")
    manifest = json.loads((bundle / "manifest.json").read_text(encoding="utf-8"))
    manifest["files"]["consent.json"] = contribute_consent.sha256_file(bundle / "consent.json")
    manifest["manifest_sig"] = contribute_consent.sign_manifest(_k, manifest)
    (bundle / "manifest.json").write_text(
        json.dumps(manifest, indent=2, sort_keys=True) + "\n", encoding="utf-8", newline="\n"
    )
    with pytest.raises(contribute_consent.Refused, match="consent.json names another mechanism"):
        contribute_intake.verify_manifest(bundle)


@requires_ssh
def test_manifest_signature_round_trip_and_tamper_detection(
    cli, project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    assert cli("--project", project, "init", "--agents", "ceo,developer-1") == 0
    root = project / engine.TEAM_ROOT_DIR / engine.TEAMS_SUBDIR / engine.team_slug(project)
    (root / "Knowledge.md").write_text("# Knowledge\n\nlocal\n", encoding="utf-8", newline="\n")
    draft = project / "draft.json"
    vocab = project / "vocab.txt"
    corpus = project / "corpus.txt"
    draft.write_text(json.dumps(CLEAN_DRAFT), encoding="utf-8", newline="\n")
    vocab.write_text("zzz-absent-token\n", encoding="utf-8", newline="\n")
    corpus.write_text("zzz-absent-token\n", encoding="utf-8", newline="\n")
    assert (
        cli(
            "--project",
            project,
            "contribute",
            "propose",
            "--draft",
            draft,
            "--vocab",
            vocab,
            "--upstream-corpus",
            corpus,
        )
        == 0
    )
    mechanism = next((root / "Runtime" / "Contributions").glob("tw-m-*.yaml")).stem
    policy = {
        "mode": "mechanisms",
        "k": 3,
        "approver": "owner",
        "upstream": "",
        "role": "developer",
    }
    (root / "ContributionPolicy.json").write_text(
        json.dumps(policy), encoding="utf-8", newline="\n"
    )
    assert cli("--project", project, "contribute", "keygen") == 0
    assert (
        cli(
            "--project",
            project,
            "contribute",
            "approve",
            mechanism,
            "--by",
            "Owner",
            "--reason",
            "verified",
        )
        == 0
    )
    monkeypatch.setattr(
        contribute_export,
        "probe_isolation",
        lambda: contribute_export.Isolation(True, "network: none", ()),
    )
    assert cli("--project", project, "contribute", "export", "--mechanism", mechanism) == 0

    bundle = root / "Runtime" / "Contributions" / mechanism
    assert sorted(p.name for p in bundle.iterdir()) == [
        "consent.json",
        "contribution.patch",
        "contribution.patch.sig",
        "manifest.json",
        "mechanism.yaml",
        "public_key.pub",
    ]
    manifest, _files = contribute_intake.verify_manifest(bundle)
    assert manifest["manifest_version"] == 2
    assert isinstance(manifest["manifest_sig"], str) and manifest["manifest_sig"].strip()

    tampered = dict(manifest)
    tampered["network"] = "host"
    (bundle / "manifest.json").write_text(
        json.dumps(tampered, indent=2, sort_keys=True) + "\n", encoding="utf-8", newline="\n"
    )
    with pytest.raises(
        contribute_consent.Refused, match="manifest.json signature verification failed"
    ):
        contribute_intake.verify_manifest(bundle)

    stripped = {k: v for k, v in manifest.items() if k != "manifest_sig"}
    (bundle / "manifest.json").write_text(
        json.dumps(stripped, indent=2, sort_keys=True) + "\n", encoding="utf-8", newline="\n"
    )
    with pytest.raises(contribute_consent.Refused, match="missing required manifest_sig"):
        contribute_intake.verify_manifest(bundle)


@requires_ssh
def test_verify_manifest_enforces_mechanism_yaml_patch_parity(tmp_path: Path) -> None:
    draft_v2 = dict(CLEAN_DRAFT)
    draft_v2["price"] = "two assertions and no latency"
    record_v2 = contribute.validate(draft_v2)
    yaml_v1 = contribute.render(CLEAN_RECORD, True)
    yaml_v2 = contribute.render(record_v2, True)
    assert yaml_v1 != yaml_v2

    patch_add_mismatch = _make_patch(tmp_path / "w1", [{"mechanism.yaml": yaml_v2}])
    bundle_mismatch, _, _ = _build_signed_bundle(
        tmp_path / "b1", patch_add_mismatch, mechanism_text=yaml_v1
    )
    with pytest.raises(
        contribute_consent.Refused, match="mechanism.yaml does not match contribution.patch"
    ):
        contribute_intake.verify_manifest(bundle_mismatch)

    patch_multi = _make_patch(
        tmp_path / "w2",
        [{"mechanism.yaml": yaml_v1}, {"mechanism.yaml": yaml_v2}],
    )
    bundle_ok, _, _ = _build_signed_bundle(
        tmp_path / "b2",
        patch_multi,
        mechanism_id=record_v2["mechanism_id"],
        mechanism_text=yaml_v2,
    )
    contribute_intake.verify_manifest(bundle_ok)

    bundle_stale, _, _ = _build_signed_bundle(tmp_path / "b3", patch_multi, mechanism_text=yaml_v1)
    with pytest.raises(
        contribute_consent.Refused, match="mechanism.yaml does not match contribution.patch"
    ):
        contribute_intake.verify_manifest(bundle_stale)

    partial_patch = (
        "From 0123456789abcdef0123456789abcdef01234567 Mon Sep 17 00:00:00 2001\n"
        "From: Developer <developer@agents.nidvue.com>\n"
        "Date: Wed, 3 Dec 2026 12:00:00 +0000\n"
        "Subject: [PATCH] partial\n\n---\n"
        "diff --git a/mechanism.yaml b/mechanism.yaml\n"
        "index 1111111..2222222 100644\n"
        "--- a/mechanism.yaml\n"
        "+++ b/mechanism.yaml\n"
        "@@ -1,1 +1,1 @@\n"
        "-exportable: false\n"
        "+exportable: true\n"
    )
    bundle_partial, _, _ = _build_signed_bundle(
        tmp_path / "b4", partial_patch, mechanism_text=yaml_v1
    )
    with pytest.raises(contribute_consent.Refused, match="without a verifiable base"):
        contribute_intake.verify_manifest(bundle_partial)


@requires_ssh
def test_verify_manifest_allows_v1_without_sig_and_patch_without_mechanism(tmp_path: Path) -> None:
    patch = _make_patch(tmp_path / "w", [{"src/only_code.py": "def ok():\n    return True\n"}])
    bundle, _, _ = _build_signed_bundle(
        tmp_path / "b", patch, manifest_version=1, sign_manifest_flag=False
    )
    manifest, _files = contribute_intake.verify_manifest(bundle)
    assert manifest["manifest_version"] == 1


def test_reconstruct_mechanism_yaml_rejects_binary_and_rename() -> None:
    binary_patch = "diff --git a/mechanism.yaml b/mechanism.yaml\nGIT binary patch\nliteral 0\n"
    with pytest.raises(contribute_consent.Refused, match="binary form"):
        contribute_intake._reconstruct_mechanism_yaml(binary_patch)

    rename_patch = (
        "diff --git a/other.yaml b/mechanism.yaml\n"
        "similarity index 100%\n"
        "rename from other.yaml\n"
        "rename to mechanism.yaml\n"
    )
    with pytest.raises(contribute_consent.Refused, match="renames or copies"):
        contribute_intake._reconstruct_mechanism_yaml(rename_patch)


@pytest.mark.skipif(os.name == "nt", reason="Windows chmod only toggles read-only bit")
def test_daemon_write_meta_chmod_before_replace(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    d = daemon.Daemon(tmp_path, "SecTeam")
    observed_modes: list[int] = []
    real_replace = os.replace

    def spy_replace(src: str | os.PathLike[str], dst: str | os.PathLike[str]) -> None:
        observed_modes.append(stat.S_IMODE(os.stat(src).st_mode))
        real_replace(src, dst)

    monkeypatch.setattr(os, "replace", spy_replace)
    fake_token = "tok-" + "a" * 24
    d._write_meta(pid=1234, host="127.0.0.1", port=9000, token=fake_token)
    assert observed_modes == [0o600]
    assert stat.S_IMODE(d.meta_path.stat().st_mode) == 0o600


def test_daemon_honors_controlplane_token_env(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    expected = "cp-" + "z" * 24
    monkeypatch.setenv("TEAMWORK_CONTROLPLANE_TOKEN", expected)
    d = daemon.Daemon(tmp_path, "TokenTeam")
    monkeypatch.setattr(daemon, "_spawn", lambda *_args, **_kwargs: SimpleNamespace(pid=99999))
    monkeypatch.setattr(daemon, "_alive", lambda _pid: False)
    result = d.start(host="127.0.0.1", port=8899)
    assert result["ok"] is True
    meta = d._read_meta()
    assert meta is not None
    assert meta["token"] == expected

    captured: dict[str, Any] = {}

    class FakeState(SimpleNamespace):
        def __init__(self, **kwargs: Any) -> None:
            super().__init__(**kwargs)
            captured["auth_token"] = kwargs.get("auth_token")
            self.stopped = threading.Event()

        def request_stop(self) -> None:
            self.stopped.set()

        def drain(self, timeout: float = 5.0) -> bool:
            return True

    fake_server = SimpleNamespace(
        server_address=("127.0.0.1", 55556),
        serve_forever=lambda poll_interval=0.1: (_ for _ in ()).throw(KeyboardInterrupt),
        server_close=lambda: None,
    )
    fake_cp = SimpleNamespace(
        ControlPlaneState=FakeState,
        create_server=lambda _state, host, port: fake_server,
        begin_shutdown=lambda _server, state: state.request_stop(),
        finish_shutdown=lambda _server, _state, timeout=5.0: True,
        SERVE_POLL_INTERVAL=0.1,
    )
    import sys

    import teamwork

    monkeypatch.setattr(teamwork, "controlplane", fake_cp, raising=False)
    monkeypatch.setitem(sys.modules, "teamwork.controlplane", fake_cp)
    d._serve(host="127.0.0.1", port=0)
    assert captured["auth_token"] == expected


def test_event_bus_replay_detects_tampering_and_stripped_sig(tmp_path: Path) -> None:
    secret = b"m6-audit-secret"
    log_path = tmp_path / "Events.jsonl"
    bus = events.EventBus(log_path=log_path, secret=secret)
    bus.emit("a", {"n": 1})
    bus.emit("b", {"n": 2})

    lines = log_path.read_text(encoding="utf-8").splitlines()
    tampered = json.loads(lines[0])
    tampered["payload"]["n"] = 999
    tampered_path = tmp_path / "Tampered.jsonl"
    tampered_path.write_text(
        json.dumps(tampered, sort_keys=True) + "\n" + lines[1] + "\n",
        encoding="utf-8",
        newline="\n",
    )
    with pytest.raises(ValueError, match="event chain verification failed"):
        events.EventBus(log_path=tampered_path, secret=secret).replay()

    stripped = json.loads(lines[0])
    stripped.pop("sig", None)
    stripped_path = tmp_path / "Stripped.jsonl"
    stripped_path.write_text(
        json.dumps(stripped, sort_keys=True) + "\n" + lines[1] + "\n",
        encoding="utf-8",
        newline="\n",
    )
    with pytest.raises(ValueError, match="event chain verification failed"):
        events.EventBus(log_path=stripped_path, secret=secret).replay()


def test_repo_config_and_env_example_document_m6_entries() -> None:
    cfg = json.loads((REPO_ROOT / "teamwork.config.json").read_text(encoding="utf-8"))
    route = {tuple(pair) for pair in cfg["scan_route"]}
    assert ("docs/Team/AuditManifest.md", "security-auditor") in route
    env_example = (REPO_ROOT / ".env.example").read_text(encoding="utf-8")
    assert "TEAMWORK_REQUIRE_WEBHOOK_TIMESTAMP=0" in env_example
    assert "TEAMWORK_READYZ_UNAUTHENTICATED=0" in env_example
