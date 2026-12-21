"""Unit tests for hardened native deploy plus Kubernetes and Helm generators."""

from __future__ import annotations

import json
import os
import platform
import stat
from pathlib import Path
from typing import Any

import pytest

from teamwork import cli, deploy
from teamwork.version import __version__


def _parse_yaml_if_available(text: str) -> dict[str, Any] | None:
    try:
        import yaml
    except ImportError:
        return None
    loaded = yaml.safe_load(text)
    assert isinstance(loaded, dict)
    return loaded


def test_data_root_and_plan_resolve_auto_system(tmp_path: Path) -> None:
    """Default empty, None, and auto system values resolve to host platform."""
    expected_system = platform.system()
    expected_root = deploy.data_root(tmp_path, expected_system)
    for token in (None, "", "auto", "AUTO"):
        assert deploy.data_root(tmp_path, token) == expected_root
        generated = deploy.plan(tmp_path / "repo", "alpha", home=tmp_path, system=token)
        assert generated["system"] == expected_system
        assert generated["data_dir"] == str(expected_root / "alpha")


@pytest.mark.parametrize("bad_team", ["", "../escape", "a/b", "a\\b", "."])
def test_plan_rejects_unsafe_team_names(tmp_path: Path, bad_team: str) -> None:
    """Unsafe or traversal team names raise ValueError before writing paths."""
    with pytest.raises(ValueError, match="invalid team name"):
        deploy.plan(tmp_path, bad_team, home=tmp_path, system="Linux")


@pytest.mark.parametrize("bad_port", [0, -1, 65536, True])
def test_plan_rejects_out_of_range_ports(tmp_path: Path, bad_port: Any) -> None:
    """Ports outside 1..65535 or booleans raise ValueError."""
    with pytest.raises(ValueError, match="port must be"):
        deploy.plan(tmp_path, "alpha", home=tmp_path, system="Linux", port=bad_port)


def test_cli_deploy_plan_auto_and_explicit_bad_port_exit_2(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """CLI deploy plan accepts auto system and fails closed on invalid port or team."""
    repo = tmp_path / "proj"
    repo.mkdir()
    rc_ok = cli.main(
        [
            "deploy",
            "--project",
            str(repo),
            "--team",
            "ops",
            "--home",
            str(tmp_path / "home"),
            "plan",
        ]
    )
    assert rc_ok == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["system"] == platform.system()

    rc_bad_port = cli.main(
        [
            "deploy",
            "--project",
            str(repo),
            "--team",
            "ops",
            "--port",
            "0",
            "plan",
        ]
    )
    assert rc_bad_port == 2
    assert "port must be" in capsys.readouterr().err

    rc_bad_team = cli.main(
        [
            "deploy",
            "--project",
            str(repo),
            "--team",
            "../evil",
            "plan",
        ]
    )
    assert rc_bad_team == 2
    assert "invalid team name" in capsys.readouterr().err


def test_linux_systemd_hardening_and_private_permissions(tmp_path: Path) -> None:
    """Linux unit quotes EnvironmentFile, sets hardening flags, and uses 0600 secrets."""
    spaced_home = tmp_path / "user home"
    generated = deploy.plan(tmp_path / "repo", "alpha", home=spaced_home, system="Linux")
    unit = generated["service_text"]
    assert f"EnvironmentFile={deploy._systemd_quote(generated['env_path'])}" in unit
    assert deploy._systemd_quote('/srv/user home/a"b\\c.env') == '"/srv/user home/a\\"b\\\\c.env"'
    assert "NoNewPrivileges=yes" in unit
    assert "PrivateTmp=yes" in unit
    assert "UMask=0077" in unit

    verdict = deploy.apply(generated)
    assert verdict["ok"] is True
    if os.name == "posix":
        assert stat.S_IMODE(Path(generated["key_path"]).stat().st_mode) == 0o600
        assert stat.S_IMODE(Path(generated["env_path"]).stat().st_mode) == 0o600


def test_darwin_plist_escaping_quoted_runner_and_logs_dir(tmp_path: Path) -> None:
    """Darwin escapes XML paths, quotes shell runner args, and creates logs dir."""
    special_home = tmp_path / "A&B <home>"
    generated = deploy.plan(tmp_path / "repo", "alpha", home=special_home, system="Darwin")
    assert "A&amp;B &lt;home&gt;" in generated["service_text"]
    assert "A&B <home>" not in generated["service_text"]
    assert "'" in generated["launcher_text"]

    safe_home = tmp_path / "A&B (home)"
    safe_generated = deploy.plan(tmp_path / "repo", "alpha", home=safe_home, system="Darwin")
    deploy.apply(safe_generated)
    assert (Path(safe_generated["data_dir"]) / "logs").is_dir()
    if os.name == "posix":
        assert stat.S_IMODE(Path(safe_generated["launcher_path"]).stat().st_mode) == 0o700


def test_windows_powershell_single_quote_escaping(tmp_path: Path) -> None:
    """Windows launcher doubles single quotes inside PowerShell arguments."""
    quoted_home = tmp_path / "O'Brien"
    generated = deploy.plan(tmp_path / "repo", "alpha", home=quoted_home, system="Windows")
    assert "O''Brien" in generated["launcher_text"]


def test_render_k8s_hardened_manifests_and_optional_ingress() -> None:
    """render_k8s emits restricted PSS manifests without real secrets."""
    without_ingress = deploy.render_k8s()
    expected_keys = {
        "namespace.yaml",
        "secret.yaml",
        "pvc.yaml",
        "deployment.yaml",
        "service.yaml",
        "pdb.yaml",
        "networkpolicy.yaml",
    }
    assert set(without_ingress) == expected_keys

    ns_doc = _parse_yaml_if_available(without_ingress["namespace.yaml"])
    if ns_doc is not None:
        labels = ns_doc["metadata"]["labels"]
        assert labels["pod-security.kubernetes.io/enforce"] == "restricted"
        assert labels["pod-security.kubernetes.io/audit"] == "restricted"
        assert labels["pod-security.kubernetes.io/warn"] == "restricted"

    secret_text = without_ingress["secret.yaml"]
    assert '"<REPLACE_WITH_WEBHOOK_KEY>"' in secret_text
    assert '"<REPLACE_WITH_CONTROLPLANE_TOKEN>"' in secret_text
    assert "ghp_" not in secret_text

    dep_text = without_ingress["deployment.yaml"]
    dep_doc = _parse_yaml_if_available(dep_text)
    if dep_doc is not None:
        pod_spec = dep_doc["spec"]["template"]["spec"]
        assert pod_spec["automountServiceAccountToken"] is False
        assert pod_spec["terminationGracePeriodSeconds"] == 30
        pod_sec = pod_spec["securityContext"]
        assert pod_sec["runAsNonRoot"] is True
        assert pod_sec["runAsUser"] == 10001
        assert pod_sec["runAsGroup"] == 10001
        assert pod_sec["fsGroup"] == 10001
        assert pod_sec["seccompProfile"]["type"] == "RuntimeDefault"
        container = pod_spec["containers"][0]
        c_sec = container["securityContext"]
        assert c_sec["readOnlyRootFilesystem"] is True
        assert c_sec["allowPrivilegeEscalation"] is False
        assert c_sec["capabilities"]["drop"] == ["ALL"]
        assert container["livenessProbe"]["httpGet"]["path"] == "/healthz"
        assert container["readinessProbe"]["httpGet"]["path"] == "/readyz"
        assert "requests" in container["resources"]
        assert "limits" in container["resources"]
        mounts = {m["mountPath"]: m["name"] for m in container["volumeMounts"]}
        assert "/tmp" in mounts
        assert "/srv/teamwork/.tw" in mounts
        vols = {v["name"]: v for v in pod_spec["volumes"]}
        assert "emptyDir" in vols[mounts["/tmp"]]
        assert "persistentVolumeClaim" in vols[mounts["/srv/teamwork/.tw"]]
    else:
        assert "runAsNonRoot: true" in dep_text
        assert "readOnlyRootFilesystem: true" in dep_text
        assert "allowPrivilegeEscalation: false" in dep_text
        assert "terminationGracePeriodSeconds: 30" in dep_text

    pdb_single = deploy.render_k8s(replicas=1)
    pdb_multi = deploy.render_k8s(replicas=2)
    assert "maxUnavailable: 1" in without_ingress["pdb.yaml"]
    assert "maxUnavailable: 1" in pdb_single["pdb.yaml"]
    assert "minAvailable: 1" in pdb_multi["pdb.yaml"]
    assert "type: Recreate" in pdb_single["deployment.yaml"]
    assert "type: RollingUpdate" in pdb_multi["deployment.yaml"]

    with_ingress = deploy.render_k8s(ingress_host="teamwork.example.com", port=9000)
    assert "ingress.yaml" in with_ingress
    ing_doc = _parse_yaml_if_available(with_ingress["ingress.yaml"])
    if ing_doc is not None:
        assert ing_doc["spec"]["tls"][0]["hosts"] == ["teamwork.example.com"]
        path_entry = ing_doc["spec"]["rules"][0]["http"]["paths"][0]
        assert path_entry["path"] == "/webhook"
        assert path_entry["pathType"] == "Exact"
        assert path_entry["backend"]["service"]["port"]["number"] == 9000

    for manifest in with_ingress.values():
        _parse_yaml_if_available(manifest)


@pytest.mark.parametrize(
    "kwargs",
    [
        {"namespace": "Bad_NS"},
        {"name": "../evil"},
        {"replicas": 0},
        {"replicas": True},
        {"port": 0},
        {"ingress_host": "bad..host"},
        {"storage_size": "10XB"},
        {"image": "ghcr.io/bad image"},
        {"image": 'ghcr.io/nidvue/teamwork:v1"bad'},
        {"image": "ghcr.io/nidvue/teamwork@not-a-digest"},
    ],
)
def test_render_k8s_rejects_invalid_inputs(kwargs: dict[str, Any]) -> None:
    """K8s renderer rejects invalid DNS labels, ports, counts, hosts, and images."""
    with pytest.raises(ValueError):
        deploy.render_k8s(**kwargs)


def test_render_and_write_helm_chart_v2(tmp_path: Path) -> None:
    """render_helm builds a valid v2 chart and write_helm persists all templates."""
    chart = deploy.render_helm(
        namespace="prod-tw",
        image="ghcr.io/nidvue/teamwork@sha256:abcdef0123456789",
        replicas=3,
        port=9090,
        ingress_host="tw.example.com",
    )
    expected_paths = {
        "Chart.yaml",
        "values.yaml",
        "templates/_helpers.tpl",
        "templates/secret.yaml",
        "templates/deployment.yaml",
        "templates/service.yaml",
        "templates/pvc.yaml",
        "templates/pdb.yaml",
        "templates/networkpolicy.yaml",
        "templates/servicemonitor.yaml",
        "templates/ingress.yaml",
    }
    assert set(chart) == expected_paths

    chart_doc = _parse_yaml_if_available(chart["Chart.yaml"])
    if chart_doc is not None:
        assert chart_doc["apiVersion"] == "v2"
        assert chart_doc["version"] == __version__
        assert chart_doc["appVersion"] == __version__
    else:
        assert "apiVersion: v2" in chart["Chart.yaml"]

    values_doc = _parse_yaml_if_available(chart["values.yaml"])
    if values_doc is not None:
        assert values_doc["namespace"] == "prod-tw"
        assert values_doc["replicaCount"] == 3
        assert values_doc["service"]["port"] == 9090
        assert values_doc["image"]["repository"] == "ghcr.io/nidvue/teamwork"
        assert values_doc["image"]["tag"] == "@sha256:abcdef0123456789"
        assert values_doc["ingress"]["enabled"] is True
        assert values_doc["ingress"]["host"] == "tw.example.com"
        assert values_doc["podSecurityContext"]["runAsNonRoot"] is True
        assert values_doc["securityContext"]["readOnlyRootFilesystem"] is True

    out_dir = tmp_path / "helm-chart"
    verdict = deploy.write_helm(out_dir, namespace="prod-tw", replicas=3, port=9090)
    assert verdict["ok"] is True
    assert verdict["kind"] == "helm"
    assert (out_dir / "Chart.yaml").is_file()
    assert (out_dir / "templates" / "servicemonitor.yaml").is_file()


def test_cli_deploy_k8s_and_helm_subcommands(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """CLI deploy k8s and helm emit JSON or write manifests under --output."""
    rc_json = cli.main(
        [
            "deploy",
            "k8s",
            "--namespace",
            "ent-tw",
            "--replicas",
            "2",
            "--ingress-host",
            "cp.example.com",
        ]
    )
    assert rc_json == 0
    k8s_payload = json.loads(capsys.readouterr().out)
    assert k8s_payload["ok"] is True
    assert k8s_payload["kind"] == "k8s"
    assert "ingress.yaml" in k8s_payload["files"]

    k8s_out = tmp_path / "k8s-out"
    rc_k8s_write = cli.main(
        [
            "deploy",
            "k8s",
            "--output",
            str(k8s_out),
            "--namespace",
            "ent-tw",
            "--port",
            "8888",
        ]
    )
    assert rc_k8s_write == 0
    assert (k8s_out / "deployment.yaml").is_file()
    capsys.readouterr()

    helm_out = tmp_path / "helm-out"
    rc_helm = cli.main(
        [
            "deploy",
            "helm",
            "--output",
            str(helm_out),
            "--namespace",
            "ent-tw",
            "--image",
            "ghcr.io/nidvue/teamwork:v2.0.0",
            "--replicas",
            "2",
        ]
    )
    assert rc_helm == 0
    helm_payload = json.loads(capsys.readouterr().out)
    assert helm_payload["ok"] is True
    assert helm_payload["kind"] == "helm"
    assert (helm_out / "Chart.yaml").is_file()
    assert (helm_out / "templates" / "pdb.yaml").is_file()

    rc_bad_port = cli.main(["deploy", "k8s", "--port", "99999"])
    assert rc_bad_port == 2
    assert "port must be" in capsys.readouterr().err
