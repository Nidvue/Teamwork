"""Zero-install native deployment bootstrap plus Kubernetes and Helm generators.

The native path uses only the host Python interpreter and each host's own
service manager, writing files under a user-writable root without starting a
service or contacting a network. The Kubernetes and Helm generators emit
hardened, non-root, read-only-root-filesystem manifests with placeholder secrets.
"""

from __future__ import annotations

import json
import os
import platform
import re
import secrets
import shlex
from collections.abc import Sequence
from pathlib import Path
from typing import Any
from xml.sax.saxutils import escape as xml_escape

from . import io as io_util
from . import resources
from .names import safe_component
from .version import __version__

KEY_NAME = "webhook.key"
ENV_NAME = "teamwork.env"
RUN_POSIX = "run.sh"
RUN_WINDOWS = "run.ps1"

DEFAULT_K8S_NAMESPACE = "teamwork"
DEFAULT_K8S_NAME = "teamwork"
DEFAULT_K8S_IMAGE = f"ghcr.io/nidvue/teamwork:v{__version__}"
DEFAULT_K8S_PORT = 8765
DEFAULT_K8S_REPLICAS = 1
DEFAULT_STORAGE_SIZE = "1Gi"
DEFAULT_STORAGE_ACCESS_MODE = "ReadWriteOnce"
_ALLOWED_ACCESS_MODES = ("ReadWriteOnce", "ReadOnlyMany", "ReadWriteMany", "ReadWriteOncePod")

_DNS_LABEL_RE = re.compile(r"^[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?$")
_HOST_RE = re.compile(r"^[A-Za-z0-9]([A-Za-z0-9.-]*[A-Za-z0-9])?$")
_STORAGE_RE = re.compile(r"^[0-9]+(Ki|Mi|Gi|Ti|K|M|G|T)?$")
_IMAGE_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._/:@-]*$")
_DIGEST_RE = re.compile(r"^[a-z0-9]+(?:[+._-][a-z0-9]+)*:[0-9a-fA-F]{16,}$")


def _resolve_system(system: str | None) -> str:
    cleaned = (system or "").strip()
    if not cleaned or cleaned.lower() == "auto":
        return platform.system()
    return cleaned


def _validate_team(team: str) -> str:
    cleaned = str(team or "").strip()
    if (
        not cleaned
        or "/" in cleaned
        or "\\" in cleaned
        or ".." in cleaned
        or safe_component(cleaned) != cleaned
    ):
        raise ValueError(f"invalid team name: {team!r}")
    return cleaned


def _validate_port(port: int) -> int:
    if isinstance(port, bool) or not isinstance(port, int) or not (1 <= port <= 65535):
        raise ValueError(f"port must be between 1 and 65535, got {port!r}")
    return port


def _validate_extra_egress_ports(ports: Sequence[int] | None) -> tuple[int, ...]:
    if not ports:
        return ()
    return tuple(_validate_port(p) for p in ports)


def _validate_dns_label(value: str, field: str) -> str:
    cleaned = str(value or "").strip()
    if not _DNS_LABEL_RE.fullmatch(cleaned):
        raise ValueError(f"{field} must be a lowercase DNS label, got {value!r}")
    return cleaned


def _validate_replicas(replicas: int) -> int:
    if isinstance(replicas, bool) or not isinstance(replicas, int) or replicas < 1:
        raise ValueError(f"replicas must be an integer >= 1, got {replicas!r}")
    return replicas


def _validate_image(image: str) -> str:
    cleaned = str(image or "").strip()
    if (
        not cleaned
        or len(cleaned) > 512
        or any(ch.isspace() or ord(ch) < 32 for ch in cleaned)
        or ".." in cleaned
        or "//" in cleaned
        or cleaned.endswith((":", "@", "/"))
        or not _IMAGE_RE.fullmatch(cleaned)
    ):
        raise ValueError(f"invalid container image: {image!r}")
    if "@" in cleaned:
        repo_part, digest_part = cleaned.split("@", 1)
        if not repo_part or "@" in digest_part or not _DIGEST_RE.fullmatch(digest_part):
            raise ValueError(f"invalid container image: {image!r}")
    else:
        last_slash = cleaned.rfind("/")
        last_colon = cleaned.rfind(":")
        if last_colon > last_slash and not cleaned[last_colon + 1 :]:
            raise ValueError(f"invalid container image: {image!r}")
    return cleaned


def _validate_ingress_host(ingress_host: str | None) -> str | None:
    if ingress_host is None:
        return None
    cleaned = str(ingress_host).strip()
    if not cleaned:
        return None
    if len(cleaned) > 253 or ".." in cleaned or not _HOST_RE.fullmatch(cleaned):
        raise ValueError(f"invalid ingress host: {ingress_host!r}")
    return cleaned


def _validate_storage_size(storage_size: str) -> str:
    cleaned = str(storage_size or "").strip()
    if not _STORAGE_RE.fullmatch(cleaned):
        raise ValueError(f"invalid storage size: {storage_size!r}")
    return cleaned


def _validate_access_mode(access_mode: str) -> str:
    cleaned = str(access_mode or "").strip()
    if cleaned not in _ALLOWED_ACCESS_MODES:
        raise ValueError(
            f"access_mode must be one of {', '.join(_ALLOWED_ACCESS_MODES)}, got {access_mode!r}"
        )
    return cleaned


def data_root(home: Path | None = None, system: str | None = None) -> Path:
    """Return the per-user configuration root for ``system``.

    ``home`` is the injection seam: when it is given the root is derived from it
    on every OS, so a test cannot read or write the real host's key. Windows
    reads ``LOCALAPPDATA`` only when no home is injected, which keeps the real
    data root unchanged for the product.
    """
    system = _resolve_system(system)
    if system == "Windows":
        if home is not None:
            return Path(home) / "AppData" / "Local" / "Teamwork"
        local = os.environ.get("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local")
        return Path(local) / "Teamwork"
    base = Path(home) if home is not None else Path.home()
    if system == "Darwin":
        return base / "Library" / "Application Support" / "Teamwork"
    return base / ".local" / "share" / "teamwork"


def _service_name(team: str) -> str:
    clean = "".join(char if char.isalnum() or char in "-_" else "-" for char in team)
    return f"teamwork-{clean or 'team'}"


def _command(root: Path, team: str, port: int) -> list[str]:
    prefix = resources.self_invocation_argv()
    return [
        *prefix,
        "--project",
        str(root),
        "--team",
        team,
        "serve",
        "--host",
        "127.0.0.1",
        "--port",
        str(port),
        "--signing-key-env",
        "TEAMWORK_WEBHOOK_KEY",
    ]


def _quoted(command: list[str]) -> str:
    return " ".join(shlex.quote(part) for part in command)


def _ps_quote(value: str) -> str:
    return "'" + value.replace("'", "''") + "'"


def _windows_command(command: list[str]) -> str:
    return " ".join(_ps_quote(part) for part in command)


def _systemd_quote(value: str) -> str:
    escaped = value.replace("\\", "\\\\").replace('"', '\\"')
    return f'"{escaped}"'


def _write_private_file(path: Path, text: str, mode: int = 0o600) -> None:
    binary = getattr(os, "O_BINARY", 0)
    flags = os.O_CREAT | os.O_WRONLY | os.O_TRUNC | binary
    fd = os.open(str(path), flags, mode)
    try:
        os.write(fd, text.encode("utf-8"))
    finally:
        os.close(fd)
    os.chmod(path, mode)


def _write_key_once(key_path: Path) -> None:
    if not key_path.is_file():
        binary = getattr(os, "O_BINARY", 0)
        flags = os.O_CREAT | os.O_EXCL | os.O_WRONLY | binary
        try:
            fd = os.open(str(key_path), flags, 0o600)
        except FileExistsError:
            pass
        else:
            try:
                os.write(fd, (secrets.token_hex(32) + "\n").encode("utf-8"))
            finally:
                os.close(fd)
    key_path.chmod(0o600)


def plan(
    root: Path,
    team: str,
    *,
    home: Path | None = None,
    system: str | None = None,
    port: int = 8765,
) -> dict[str, Any]:
    """Build a deployment plan without writing anything."""
    system = _resolve_system(system)
    safe_team = _validate_team(team)
    valid_port = _validate_port(port)
    root = Path(root).resolve()
    base = data_root(home, system) / safe_team
    key_path = base / KEY_NAME
    env_path = base / ENV_NAME
    command = _command(root, safe_team, valid_port)
    service = _service_name(safe_team)
    log_dir = base / "logs"

    if system == "Linux":
        home_dir = Path(home) if home is not None else Path.home()
        service_path = home_dir / ".config" / "systemd" / "user" / f"{service}.service"
        service_text = "\n".join(
            [
                "[Unit]",
                f"Description={service} control plane",
                "After=network.target",
                "",
                "[Service]",
                f"EnvironmentFile={_systemd_quote(str(env_path))}",
                f"ExecStart={_quoted(command)}",
                "NoNewPrivileges=yes",
                "PrivateTmp=yes",
                "UMask=0077",
                "Restart=on-failure",
                "RestartSec=5",
                "",
                "[Install]",
                "WantedBy=default.target",
                "",
            ]
        )
        launcher_path = None
        launcher_text = None
        apply_hint = f"systemctl --user enable --now {service}"
    elif system == "Darwin":
        launcher_path = base / RUN_POSIX
        launcher_text = "\n".join(
            [
                "#!/bin/sh",
                "set -eu",
                f"TEAMWORK_WEBHOOK_KEY=$(cat {shlex.quote(str(key_path))})",
                "export TEAMWORK_WEBHOOK_KEY",
                f"exec {_quoted(command)}",
                "",
            ]
        )
        service_path = (
            Path(home or Path.home()) / "Library" / "LaunchAgents" / f"com.nidvue.{service}.plist"
        )
        service_text = "\n".join(
            [
                '<?xml version="1.0" encoding="UTF-8"?>',
                '<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">',
                '<plist version="1.0"><dict>',
                f"<key>Label</key><string>{xml_escape(f'com.nidvue.{service}')}</string>",
                (
                    "<key>ProgramArguments</key><array><string>/bin/sh</string>"
                    f"<string>{xml_escape(str(launcher_path))}</string></array>"
                ),
                "<key>RunAtLoad</key><true/>",
                "<key>KeepAlive</key><true/>",
                f"<key>StandardOutPath</key><string>{xml_escape(str(log_dir / 'stdout.log'))}</string>",
                f"<key>StandardErrorPath</key><string>{xml_escape(str(log_dir / 'stderr.log'))}</string>",
                "</dict></plist>",
                "",
            ]
        )
        apply_hint = f"launchctl load {shlex.quote(str(service_path))}"
    elif system == "Windows":
        launcher_path = base / RUN_WINDOWS
        launcher_text = "\n".join(
            [
                f"$env:TEAMWORK_WEBHOOK_KEY = (Get-Content -Raw {_ps_quote(str(key_path))}).Trim()",
                f"& {_windows_command(command)}",
                "",
            ]
        )
        service_path = base / "install.ps1"
        escaped_launcher = str(launcher_path).replace('"', '\\"')
        action_command = f'powershell -NoProfile -ExecutionPolicy Bypass -File "{escaped_launcher}"'
        service_text = "\n".join(
            [
                f"$task = {_ps_quote(service)}",
                f"$action = {_ps_quote(action_command)}",
                "schtasks /Create /TN $task /TR $action /SC ONLOGON /F",
                "",
            ]
        )
        escaped_service = str(service_path).replace('"', '\\"')
        apply_hint = f'powershell -NoProfile -ExecutionPolicy Bypass -File "{escaped_service}"'
    else:
        raise ValueError(f"unsupported platform: {system!r}")

    return {
        "system": system,
        "team": safe_team,
        "root": str(root),
        "port": valid_port,
        "service": service,
        "service_kind": {"Linux": "systemd-user", "Darwin": "launchd", "Windows": "schtasks"}[
            system
        ],
        "data_dir": str(base),
        "key_path": str(key_path),
        "env_path": str(env_path),
        "service_path": str(service_path),
        "service_text": service_text,
        "launcher_path": str(launcher_path) if launcher_path else None,
        "launcher_text": launcher_text,
        "command": command,
        "apply_hint": apply_hint,
    }


def apply(plan: dict[str, Any]) -> dict[str, Any]:
    """Write the planned files. A missing key is generated once with mode 0600."""
    base = Path(plan["data_dir"])
    base.mkdir(parents=True, exist_ok=True, mode=0o700)
    (base / "logs").mkdir(parents=True, exist_ok=True, mode=0o700)
    key_path = Path(plan["key_path"])
    _write_key_once(key_path)
    env_path = Path(plan["env_path"])
    _write_private_file(
        env_path,
        f"TEAMWORK_WEBHOOK_KEY={key_path.read_text(encoding='utf-8').strip()}\n",
        0o600,
    )
    if plan["launcher_text"] is not None:
        launcher = Path(plan["launcher_path"])
        _write_private_file(launcher, str(plan["launcher_text"]), 0o700)
    service = Path(plan["service_path"])
    service.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    service_mode = 0o600 if "TEAMWORK_WEBHOOK_KEY=" in plan["service_text"] else 0o644
    _write_private_file(service, str(plan["service_text"]), service_mode)
    return {
        "ok": True,
        "service_kind": plan["service_kind"],
        "key_path": str(key_path),
        "env_path": str(env_path),
        "service_path": str(service),
        "apply_hint": plan["apply_hint"],
    }


def status(plan: dict[str, Any]) -> dict[str, Any]:
    """Report which generated files exist, without starting or stopping anything."""
    checks = {
        "key": Path(plan["key_path"]).is_file(),
        "env": Path(plan["env_path"]).is_file(),
        "service": Path(plan["service_path"]).is_file(),
    }
    return {"ok": all(checks.values()), **checks}


def _yaml_scalar(value: str) -> str:
    return json.dumps(value, ensure_ascii=False)


def render_k8s(
    namespace: str = DEFAULT_K8S_NAMESPACE,
    image: str = DEFAULT_K8S_IMAGE,
    replicas: int = DEFAULT_K8S_REPLICAS,
    port: int = DEFAULT_K8S_PORT,
    ingress_host: str | None = None,
    name: str = DEFAULT_K8S_NAME,
    storage_size: str = DEFAULT_STORAGE_SIZE,
    extra_egress_ports: Sequence[int] = (),
    access_mode: str = DEFAULT_STORAGE_ACCESS_MODE,
) -> dict[str, str]:
    """Render hardened Kubernetes YAML manifests as ``{filename: content}``."""
    ns = _validate_dns_label(namespace, "namespace")
    app = _validate_dns_label(name, "name")
    img = _validate_image(image)
    reps = _validate_replicas(replicas)
    svc_port = _validate_port(port)
    host = _validate_ingress_host(ingress_host)
    size = _validate_storage_size(storage_size)
    mode = _validate_access_mode(access_mode)
    egress_ports = _validate_extra_egress_ports(extra_egress_ports)
    secret_name = f"{app}-secrets"
    pvc_name = f"{app}-pi"
    strategy_type = "Recreate" if reps == 1 else "RollingUpdate"

    manifests: dict[str, str] = {}

    manifests["namespace.yaml"] = "\n".join(
        [
            "apiVersion: v1",
            "kind: Namespace",
            "metadata:",
            f"  name: {_yaml_scalar(ns)}",
            "  labels:",
            f"    app.kubernetes.io/name: {_yaml_scalar(app)}",
            '    app.kubernetes.io/part-of: "nidvue-teamwork"',
            '    pod-security.kubernetes.io/enforce: "restricted"',
            '    pod-security.kubernetes.io/audit: "restricted"',
            '    pod-security.kubernetes.io/warn: "restricted"',
            "",
        ]
    )

    manifests["secret.yaml"] = "\n".join(
        [
            "apiVersion: v1",
            "kind: Secret",
            "metadata:",
            f"  name: {_yaml_scalar(secret_name)}",
            f"  namespace: {_yaml_scalar(ns)}",
            "  labels:",
            f"    app.kubernetes.io/name: {_yaml_scalar(app)}",
            "type: Opaque",
            "stringData:",
            '  TEAMWORK_WEBHOOK_KEY: "<REPLACE_WITH_WEBHOOK_KEY>"',
            '  TEAMWORK_CONTROLPLANE_TOKEN: "<REPLACE_WITH_CONTROLPLANE_TOKEN>"',
            "",
        ]
    )

    manifests["pvc.yaml"] = "\n".join(
        [
            "apiVersion: v1",
            "kind: PersistentVolumeClaim",
            "metadata:",
            f"  name: {_yaml_scalar(pvc_name)}",
            f"  namespace: {_yaml_scalar(ns)}",
            "  labels:",
            f"    app.kubernetes.io/name: {_yaml_scalar(app)}",
            "spec:",
            "  accessModes:",
            f"    - {mode}",
            "  resources:",
            "    requests:",
            f"      storage: {_yaml_scalar(size)}",
            "",
        ]
    )

    manifests["deployment.yaml"] = "\n".join(
        [
            "apiVersion: apps/v1",
            "kind: Deployment",
            "metadata:",
            f"  name: {_yaml_scalar(app)}",
            f"  namespace: {_yaml_scalar(ns)}",
            "  labels:",
            f"    app.kubernetes.io/name: {_yaml_scalar(app)}",
            f"    app.kubernetes.io/version: {_yaml_scalar(__version__)}",
            "spec:",
            f"  replicas: {reps}",
            "  strategy:",
            f"    type: {strategy_type}",
            "  selector:",
            "    matchLabels:",
            f"      app.kubernetes.io/name: {_yaml_scalar(app)}",
            "  template:",
            "    metadata:",
            "      labels:",
            f"        app.kubernetes.io/name: {_yaml_scalar(app)}",
            f"        app.kubernetes.io/version: {_yaml_scalar(__version__)}",
            "    spec:",
            "      automountServiceAccountToken: false",
            "      terminationGracePeriodSeconds: 30",
            "      securityContext:",
            "        runAsNonRoot: true",
            "        runAsUser: 10001",
            "        runAsGroup: 10001",
            "        fsGroup: 10001",
            "        seccompProfile:",
            "          type: RuntimeDefault",
            "      containers:",
            f"        - name: {_yaml_scalar(app)}",
            f"          image: {_yaml_scalar(img)}",
            "          imagePullPolicy: IfNotPresent",
            "          command:",
            '            - "teamwork"',
            "          args:",
            '            - "serve"',
            '            - "--host"',
            '            - "0.0.0.0"',
            '            - "--port"',
            f"            - {_yaml_scalar(str(svc_port))}",
            '            - "--signing-key-env"',
            '            - "TEAMWORK_WEBHOOK_KEY"',
            "          ports:",
            "            - name: http",
            f"              containerPort: {svc_port}",
            "              protocol: TCP",
            "          env:",
            "            - name: TEAMWORK_SKIP_GIT_CHECK",
            '              value: "1"',
            "            - name: TEAMWORK_READYZ_UNAUTHENTICATED",
            '              value: "1"',
            "            - name: TEAMWORK_REQUIRE_WEBHOOK_TIMESTAMP",
            '              value: "1"',
            "            - name: TEAMWORK_WEBHOOK_KEY",
            "              valueFrom:",
            "                secretKeyRef:",
            f"                  name: {_yaml_scalar(secret_name)}",
            "                  key: TEAMWORK_WEBHOOK_KEY",
            "            - name: TEAMWORK_CONTROLPLANE_TOKEN",
            "              valueFrom:",
            "                secretKeyRef:",
            f"                  name: {_yaml_scalar(secret_name)}",
            "                  key: TEAMWORK_CONTROLPLANE_TOKEN",
            "                  optional: true",
            "          securityContext:",
            "            readOnlyRootFilesystem: true",
            "            allowPrivilegeEscalation: false",
            "            capabilities:",
            "              drop:",
            '                - "ALL"',
            "          lifecycle:",
            "            preStop:",
            "              exec:",
            "                command:",
            '                  - "/bin/sh"',
            '                  - "-c"',
            '                  - "sleep 5"',
            "          livenessProbe:",
            "            httpGet:",
            "              path: /healthz",
            "              port: http",
            "            initialDelaySeconds: 10",
            "            periodSeconds: 15",
            "            timeoutSeconds: 3",
            "            failureThreshold: 3",
            "          readinessProbe:",
            "            httpGet:",
            "              path: /readyz",
            "              port: http",
            "            initialDelaySeconds: 5",
            "            periodSeconds: 10",
            "            timeoutSeconds: 3",
            "            failureThreshold: 3",
            "          resources:",
            "            requests:",
            '              cpu: "100m"',
            '              memory: "128Mi"',
            "            limits:",
            '              cpu: "500m"',
            '              memory: "512Mi"',
            "          volumeMounts:",
            "            - name: tmp",
            "              mountPath: /tmp",
            "            - name: home",
            "              mountPath: /home/tw",
            "            - name: pi-state",
            "              mountPath: /srv/teamwork/.pi",
            "      volumes:",
            "        - name: tmp",
            "          emptyDir:",
            '            sizeLimit: "64Mi"',
            "        - name: home",
            "          emptyDir:",
            '            sizeLimit: "16Mi"',
            "        - name: pi-state",
            "          persistentVolumeClaim:",
            f"            claimName: {_yaml_scalar(pvc_name)}",
            "",
        ]
    )

    manifests["service.yaml"] = "\n".join(
        [
            "apiVersion: v1",
            "kind: Service",
            "metadata:",
            f"  name: {_yaml_scalar(app)}",
            f"  namespace: {_yaml_scalar(ns)}",
            "  labels:",
            f"    app.kubernetes.io/name: {_yaml_scalar(app)}",
            "spec:",
            "  type: ClusterIP",
            "  selector:",
            f"    app.kubernetes.io/name: {_yaml_scalar(app)}",
            "  ports:",
            "    - name: http",
            f"      port: {svc_port}",
            "      targetPort: http",
            "      protocol: TCP",
            "",
        ]
    )

    pdb_budget = "  minAvailable: 1" if reps > 1 else "  maxUnavailable: 1"
    manifests["pdb.yaml"] = "\n".join(
        [
            "apiVersion: policy/v1",
            "kind: PodDisruptionBudget",
            "metadata:",
            f"  name: {_yaml_scalar(app)}",
            f"  namespace: {_yaml_scalar(ns)}",
            "  labels:",
            f"    app.kubernetes.io/name: {_yaml_scalar(app)}",
            "spec:",
            pdb_budget,
            "  selector:",
            "    matchLabels:",
            f"      app.kubernetes.io/name: {_yaml_scalar(app)}",
            "",
        ]
    )

    egress_lines = [
        "    - ports:",
        "        - protocol: UDP",
        "          port: 53",
        "        - protocol: TCP",
        "          port: 53",
        "        - protocol: TCP",
        "          port: 443",
    ]
    for extra_port in egress_ports:
        egress_lines.extend(
            [
                "        - protocol: TCP",
                f"          port: {extra_port}",
            ]
        )

    manifests["networkpolicy.yaml"] = "\n".join(
        [
            "apiVersion: networking.k8s.io/v1",
            "kind: NetworkPolicy",
            "metadata:",
            f"  name: {_yaml_scalar(app)}",
            f"  namespace: {_yaml_scalar(ns)}",
            "  labels:",
            f"    app.kubernetes.io/name: {_yaml_scalar(app)}",
            "spec:",
            "  podSelector:",
            "    matchLabels:",
            f"      app.kubernetes.io/name: {_yaml_scalar(app)}",
            "  policyTypes:",
            "    - Ingress",
            "    - Egress",
            "  ingress:",
            "    - ports:",
            "        - protocol: TCP",
            f"          port: {svc_port}",
            "  egress:",
            *egress_lines,
            "",
        ]
    )

    if host is not None:
        manifests["ingress.yaml"] = "\n".join(
            [
                "apiVersion: networking.k8s.io/v1",
                "kind: Ingress",
                "metadata:",
                f"  name: {_yaml_scalar(app)}",
                f"  namespace: {_yaml_scalar(ns)}",
                "  labels:",
                f"    app.kubernetes.io/name: {_yaml_scalar(app)}",
                "spec:",
                "  tls:",
                "    - hosts:",
                f"        - {_yaml_scalar(host)}",
                f"      secretName: {_yaml_scalar(f'{app}-tls')}",
                "  rules:",
                f"    - host: {_yaml_scalar(host)}",
                "      http:",
                "        paths:",
                "          - path: /webhook",
                "            pathType: Exact",
                "            backend:",
                "              service:",
                f"                name: {_yaml_scalar(app)}",
                "                port:",
                f"                  number: {svc_port}",
                "",
            ]
        )

    return manifests


def _split_image(image: str) -> tuple[str, str]:
    if "@" in image:
        repo, tag = image.split("@", 1)
        return repo, f"@{tag}"
    last_slash = image.rfind("/")
    last_colon = image.rfind(":")
    if last_colon > last_slash:
        return image[:last_colon], image[last_colon + 1 :]
    return image, f"v{__version__}"


def render_helm(
    namespace: str = DEFAULT_K8S_NAMESPACE,
    image: str = DEFAULT_K8S_IMAGE,
    replicas: int = DEFAULT_K8S_REPLICAS,
    port: int = DEFAULT_K8S_PORT,
    ingress_host: str | None = None,
    name: str = DEFAULT_K8S_NAME,
    storage_size: str = DEFAULT_STORAGE_SIZE,
    extra_egress_ports: Sequence[int] = (),
    access_mode: str = DEFAULT_STORAGE_ACCESS_MODE,
) -> dict[str, str]:
    """Render a Helm v2 chart as ``{relative_path: content}``."""
    ns = _validate_dns_label(namespace, "namespace")
    app = _validate_dns_label(name, "name")
    img = _validate_image(image)
    reps = _validate_replicas(replicas)
    svc_port = _validate_port(port)
    host = _validate_ingress_host(ingress_host)
    size = _validate_storage_size(storage_size)
    mode = _validate_access_mode(access_mode)
    egress_ports = _validate_extra_egress_ports(extra_egress_ports)
    image_repo, image_tag = _split_image(img)

    files: dict[str, str] = {}

    files["Chart.yaml"] = "\n".join(
        [
            "apiVersion: v2",
            f"name: {_yaml_scalar(app)}",
            'description: "Hardened Helm chart for the Nidvue Teamwork enterprise control plane"',
            "type: application",
            f"version: {_yaml_scalar(__version__)}",
            f"appVersion: {_yaml_scalar(__version__)}",
            "",
        ]
    )

    extra_egress_yaml = (
        ["  extraEgressPorts: []"]
        if not egress_ports
        else ["  extraEgressPorts:", *(f"    - {p}" for p in egress_ports)]
    )

    ingress_enabled = "true" if host is not None else "false"
    ingress_host_value = host or "teamwork.example.invalid"
    files["values.yaml"] = "\n".join(
        [
            f"namespace: {_yaml_scalar(ns)}",
            f"replicaCount: {reps}",
            "image:",
            f"  repository: {_yaml_scalar(image_repo)}",
            f"  tag: {_yaml_scalar(image_tag)}",
            "  pullPolicy: IfNotPresent",
            "service:",
            "  type: ClusterIP",
            f"  port: {svc_port}",
            "secret:",
            "  create: false",
            f"  existingSecret: {_yaml_scalar(f'{app}-secrets')}",
            '  webhookKey: ""',
            '  controlplaneToken: ""',
            "persistence:",
            "  enabled: true",
            f"  size: {_yaml_scalar(size)}",
            "  accessModes:",
            f"    - {mode}",
            '  storageClassName: ""',
            "  mountPath: /srv/teamwork/.pi",
            "terminationGracePeriodSeconds: 30",
            "podSecurityContext:",
            "  runAsNonRoot: true",
            "  runAsUser: 10001",
            "  runAsGroup: 10001",
            "  fsGroup: 10001",
            "  seccompProfile:",
            "    type: RuntimeDefault",
            "securityContext:",
            "  readOnlyRootFilesystem: true",
            "  allowPrivilegeEscalation: false",
            "  capabilities:",
            "    drop:",
            "      - ALL",
            "resources:",
            "  requests:",
            '    cpu: "100m"',
            '    memory: "128Mi"',
            "  limits:",
            '    cpu: "500m"',
            '    memory: "512Mi"',
            "pdb:",
            "  enabled: true",
            "  minAvailable: 1",
            "networkPolicy:",
            "  enabled: true",
            *extra_egress_yaml,
            "serviceMonitor:",
            "  enabled: false",
            "  interval: 30s",
            "  path: /metrics",
            "ingress:",
            f"  enabled: {ingress_enabled}",
            '  className: ""',
            f"  host: {_yaml_scalar(ingress_host_value)}",
            f"  tlsSecretName: {_yaml_scalar(f'{app}-tls')}",
            "",
        ]
    )

    files["templates/_helpers.tpl"] = "\n".join(
        [
            '{{- define "teamwork.name" -}}',
            '{{- default .Chart.Name .Values.nameOverride | trunc 63 | trimSuffix "-" -}}',
            "{{- end -}}",
            "",
            '{{- define "teamwork.fullname" -}}',
            "{{- if .Values.fullnameOverride -}}",
            '{{- .Values.fullnameOverride | trunc 63 | trimSuffix "-" -}}',
            "{{- else -}}",
            "{{- $name := default .Chart.Name .Values.nameOverride -}}",
            "{{- if contains $name .Release.Name -}}",
            '{{- .Release.Name | trunc 63 | trimSuffix "-" -}}',
            "{{- else -}}",
            '{{- printf "%s-%s" .Release.Name $name | trunc 63 | trimSuffix "-" -}}',
            "{{- end -}}",
            "{{- end -}}",
            "{{- end -}}",
            "",
            '{{- define "teamwork.chart" -}}',
            '{{- printf "%s-%s" .Chart.Name .Chart.Version | replace "+" "_" | trunc 63 | trimSuffix "-" -}}',
            "{{- end -}}",
            "",
            '{{- define "teamwork.selectorLabels" -}}',
            'app.kubernetes.io/name: {{ include "teamwork.name" . }}',
            "app.kubernetes.io/instance: {{ .Release.Name }}",
            "{{- end -}}",
            "",
            '{{- define "teamwork.labels" -}}',
            'helm.sh/chart: {{ include "teamwork.chart" . }}',
            '{{ include "teamwork.selectorLabels" . }}',
            "{{- if .Chart.AppVersion }}",
            "app.kubernetes.io/version: {{ .Chart.AppVersion | quote }}",
            "{{- end }}",
            "app.kubernetes.io/managed-by: {{ .Release.Service }}",
            "{{- end -}}",
            "",
        ]
    )

    files["templates/secret.yaml"] = "\n".join(
        [
            "{{- if .Values.secret.create }}",
            "apiVersion: v1",
            "kind: Secret",
            "metadata:",
            "  name: {{ .Values.secret.existingSecret | quote }}",
            "  namespace: {{ .Values.namespace | default .Release.Namespace | quote }}",
            "  labels:",
            '    {{- include "teamwork.labels" . | nindent 4 }}',
            "type: Opaque",
            "stringData:",
            '  TEAMWORK_WEBHOOK_KEY: {{ required "secret.webhookKey is required when secret.create is true" .Values.secret.webhookKey | quote }}',
            "  TEAMWORK_CONTROLPLANE_TOKEN: {{ .Values.secret.controlplaneToken | quote }}",
            "{{- end }}",
            "",
        ]
    )

    files["templates/deployment.yaml"] = "\n".join(
        [
            "apiVersion: apps/v1",
            "kind: Deployment",
            "metadata:",
            '  name: {{ include "teamwork.fullname" . }}',
            "  namespace: {{ .Values.namespace | default .Release.Namespace | quote }}",
            "  labels:",
            '    {{- include "teamwork.labels" . | nindent 4 }}',
            "spec:",
            "  replicas: {{ .Values.replicaCount }}",
            "  strategy:",
            "    {{- if gt (int .Values.replicaCount) 1 }}",
            "    type: RollingUpdate",
            "    {{- else }}",
            "    type: Recreate",
            "    {{- end }}",
            "  selector:",
            "    matchLabels:",
            '      {{- include "teamwork.selectorLabels" . | nindent 6 }}',
            "  template:",
            "    metadata:",
            "      labels:",
            '        {{- include "teamwork.labels" . | nindent 8 }}',
            "    spec:",
            "      automountServiceAccountToken: false",
            "      terminationGracePeriodSeconds: {{ .Values.terminationGracePeriodSeconds }}",
            "      securityContext:",
            "        {{- toYaml .Values.podSecurityContext | nindent 8 }}",
            "      containers:",
            "        - name: {{ .Chart.Name }}",
            '          image: "{{- if hasPrefix "@" .Values.image.tag }}{{ .Values.image.repository }}{{ .Values.image.tag }}{{- else }}{{ .Values.image.repository }}:{{ .Values.image.tag }}{{- end }}"',
            "          imagePullPolicy: {{ .Values.image.pullPolicy | quote }}",
            "          command:",
            '            - "teamwork"',
            "          args:",
            '            - "serve"',
            '            - "--host"',
            '            - "0.0.0.0"',
            '            - "--port"',
            "            - {{ .Values.service.port | quote }}",
            '            - "--signing-key-env"',
            '            - "TEAMWORK_WEBHOOK_KEY"',
            "          ports:",
            "            - name: http",
            "              containerPort: {{ .Values.service.port }}",
            "              protocol: TCP",
            "          env:",
            "            - name: TEAMWORK_SKIP_GIT_CHECK",
            '              value: "1"',
            "            - name: TEAMWORK_READYZ_UNAUTHENTICATED",
            '              value: "1"',
            "            - name: TEAMWORK_REQUIRE_WEBHOOK_TIMESTAMP",
            '              value: "1"',
            "            - name: TEAMWORK_WEBHOOK_KEY",
            "              valueFrom:",
            "                secretKeyRef:",
            "                  name: {{ .Values.secret.existingSecret | quote }}",
            "                  key: TEAMWORK_WEBHOOK_KEY",
            "            - name: TEAMWORK_CONTROLPLANE_TOKEN",
            "              valueFrom:",
            "                secretKeyRef:",
            "                  name: {{ .Values.secret.existingSecret | quote }}",
            "                  key: TEAMWORK_CONTROLPLANE_TOKEN",
            "                  optional: true",
            "          securityContext:",
            "            {{- toYaml .Values.securityContext | nindent 12 }}",
            "          lifecycle:",
            "            preStop:",
            "              exec:",
            "                command:",
            '                  - "/bin/sh"',
            '                  - "-c"',
            '                  - "sleep 5"',
            "          livenessProbe:",
            "            httpGet:",
            "              path: /healthz",
            "              port: http",
            "            initialDelaySeconds: 10",
            "            periodSeconds: 15",
            "            timeoutSeconds: 3",
            "            failureThreshold: 3",
            "          readinessProbe:",
            "            httpGet:",
            "              path: /readyz",
            "              port: http",
            "            initialDelaySeconds: 5",
            "            periodSeconds: 10",
            "            timeoutSeconds: 3",
            "            failureThreshold: 3",
            "          resources:",
            "            {{- toYaml .Values.resources | nindent 12 }}",
            "          volumeMounts:",
            "            - name: tmp",
            "              mountPath: /tmp",
            "            - name: home",
            "              mountPath: /home/tw",
            "            {{- if .Values.persistence.enabled }}",
            "            - name: pi-state",
            "              mountPath: {{ .Values.persistence.mountPath | quote }}",
            "            {{- end }}",
            "      volumes:",
            "        - name: tmp",
            "          emptyDir:",
            '            sizeLimit: "64Mi"',
            "        - name: home",
            "          emptyDir:",
            '            sizeLimit: "16Mi"',
            "        {{- if .Values.persistence.enabled }}",
            "        - name: pi-state",
            "          persistentVolumeClaim:",
            '            claimName: {{ include "teamwork.fullname" . }}-pi',
            "        {{- end }}",
            "",
        ]
    )

    files["templates/service.yaml"] = "\n".join(
        [
            "apiVersion: v1",
            "kind: Service",
            "metadata:",
            '  name: {{ include "teamwork.fullname" . }}',
            "  namespace: {{ .Values.namespace | default .Release.Namespace | quote }}",
            "  labels:",
            '    {{- include "teamwork.labels" . | nindent 4 }}',
            "spec:",
            "  type: {{ .Values.service.type | quote }}",
            "  selector:",
            '    {{- include "teamwork.selectorLabels" . | nindent 4 }}',
            "  ports:",
            "    - name: http",
            "      port: {{ .Values.service.port }}",
            "      targetPort: http",
            "      protocol: TCP",
            "",
        ]
    )

    files["templates/pvc.yaml"] = "\n".join(
        [
            "{{- if .Values.persistence.enabled }}",
            "apiVersion: v1",
            "kind: PersistentVolumeClaim",
            "metadata:",
            '  name: {{ include "teamwork.fullname" . }}-pi',
            "  namespace: {{ .Values.namespace | default .Release.Namespace | quote }}",
            "  labels:",
            '    {{- include "teamwork.labels" . | nindent 4 }}',
            "spec:",
            "  accessModes:",
            "    {{- range .Values.persistence.accessModes }}",
            "    - {{ . | quote }}",
            "    {{- end }}",
            "  {{- if .Values.persistence.storageClassName }}",
            "  storageClassName: {{ .Values.persistence.storageClassName | quote }}",
            "  {{- end }}",
            "  resources:",
            "    requests:",
            "      storage: {{ .Values.persistence.size | quote }}",
            "{{- end }}",
            "",
        ]
    )

    files["templates/pdb.yaml"] = "\n".join(
        [
            "{{- if .Values.pdb.enabled }}",
            "apiVersion: policy/v1",
            "kind: PodDisruptionBudget",
            "metadata:",
            '  name: {{ include "teamwork.fullname" . }}',
            "  namespace: {{ .Values.namespace | default .Release.Namespace | quote }}",
            "  labels:",
            '    {{- include "teamwork.labels" . | nindent 4 }}',
            "spec:",
            "  {{- if gt (int .Values.replicaCount) 1 }}",
            "  minAvailable: {{ .Values.pdb.minAvailable }}",
            "  {{- else }}",
            "  maxUnavailable: 1",
            "  {{- end }}",
            "  selector:",
            "    matchLabels:",
            '      {{- include "teamwork.selectorLabels" . | nindent 6 }}',
            "{{- end }}",
            "",
        ]
    )

    files["templates/networkpolicy.yaml"] = "\n".join(
        [
            "{{- if .Values.networkPolicy.enabled }}",
            "apiVersion: networking.k8s.io/v1",
            "kind: NetworkPolicy",
            "metadata:",
            '  name: {{ include "teamwork.fullname" . }}',
            "  namespace: {{ .Values.namespace | default .Release.Namespace | quote }}",
            "  labels:",
            '    {{- include "teamwork.labels" . | nindent 4 }}',
            "spec:",
            "  podSelector:",
            "    matchLabels:",
            '      {{- include "teamwork.selectorLabels" . | nindent 6 }}',
            "  policyTypes:",
            "    - Ingress",
            "    - Egress",
            "  ingress:",
            "    - ports:",
            "        - protocol: TCP",
            "          port: {{ .Values.service.port }}",
            "  egress:",
            "    - ports:",
            "        - protocol: UDP",
            "          port: 53",
            "        - protocol: TCP",
            "          port: 53",
            "        - protocol: TCP",
            "          port: 443",
            "        {{- range .Values.networkPolicy.extraEgressPorts }}",
            "        - protocol: TCP",
            "          port: {{ . }}",
            "        {{- end }}",
            "{{- end }}",
            "",
        ]
    )

    files["templates/servicemonitor.yaml"] = "\n".join(
        [
            "{{- if .Values.serviceMonitor.enabled }}",
            "apiVersion: monitoring.coreos.com/v1",
            "kind: ServiceMonitor",
            "metadata:",
            '  name: {{ include "teamwork.fullname" . }}',
            "  namespace: {{ .Values.namespace | default .Release.Namespace | quote }}",
            "  labels:",
            '    {{- include "teamwork.labels" . | nindent 4 }}',
            "spec:",
            "  selector:",
            "    matchLabels:",
            '      {{- include "teamwork.selectorLabels" . | nindent 6 }}',
            "  endpoints:",
            "    - port: http",
            "      path: {{ .Values.serviceMonitor.path | quote }}",
            "      interval: {{ .Values.serviceMonitor.interval | quote }}",
            "      authorization:",
            "        type: Bearer",
            "        credentials:",
            "          name: {{ .Values.secret.existingSecret | quote }}",
            "          key: TEAMWORK_CONTROLPLANE_TOKEN",
            "          optional: true",
            "{{- end }}",
            "",
        ]
    )

    files["templates/ingress.yaml"] = "\n".join(
        [
            "{{- if .Values.ingress.enabled }}",
            "apiVersion: networking.k8s.io/v1",
            "kind: Ingress",
            "metadata:",
            '  name: {{ include "teamwork.fullname" . }}',
            "  namespace: {{ .Values.namespace | default .Release.Namespace | quote }}",
            "  labels:",
            '    {{- include "teamwork.labels" . | nindent 4 }}',
            "spec:",
            "  {{- if .Values.ingress.className }}",
            "  ingressClassName: {{ .Values.ingress.className | quote }}",
            "  {{- end }}",
            "  tls:",
            "    - hosts:",
            "        - {{ .Values.ingress.host | quote }}",
            "      secretName: {{ .Values.ingress.tlsSecretName | quote }}",
            "  rules:",
            "    - host: {{ .Values.ingress.host | quote }}",
            "      http:",
            "        paths:",
            "          - path: /webhook",
            "            pathType: Exact",
            "            backend:",
            "              service:",
            '                name: {{ include "teamwork.fullname" . }}',
            "                port:",
            "                  number: {{ .Values.service.port }}",
            "{{- end }}",
            "",
        ]
    )

    return files


def _write_tree(output_dir: Path, files: dict[str, str]) -> list[str]:
    base = Path(output_dir).resolve()
    base.mkdir(parents=True, exist_ok=True)
    written: list[str] = []
    for rel, content in sorted(files.items()):
        target = (base / rel).resolve()
        target.relative_to(base)
        io_util.write_lf(target, content)
        written.append(rel)
    return written


def write_k8s(
    output_dir: Path,
    *,
    namespace: str = DEFAULT_K8S_NAMESPACE,
    image: str = DEFAULT_K8S_IMAGE,
    replicas: int = DEFAULT_K8S_REPLICAS,
    port: int = DEFAULT_K8S_PORT,
    ingress_host: str | None = None,
    name: str = DEFAULT_K8S_NAME,
    storage_size: str = DEFAULT_STORAGE_SIZE,
    extra_egress_ports: Sequence[int] = (),
    access_mode: str = DEFAULT_STORAGE_ACCESS_MODE,
) -> dict[str, Any]:
    """Write hardened Kubernetes manifests under ``output_dir``."""
    manifests = render_k8s(
        namespace=namespace,
        image=image,
        replicas=replicas,
        port=port,
        ingress_host=ingress_host,
        name=name,
        storage_size=storage_size,
        extra_egress_ports=extra_egress_ports,
        access_mode=access_mode,
    )
    written = _write_tree(output_dir, manifests)
    return {
        "ok": True,
        "kind": "k8s",
        "output": str(Path(output_dir).resolve()),
        "namespace": namespace,
        "files": written,
    }


def write_helm(
    output_dir: Path,
    *,
    namespace: str = DEFAULT_K8S_NAMESPACE,
    image: str = DEFAULT_K8S_IMAGE,
    replicas: int = DEFAULT_K8S_REPLICAS,
    port: int = DEFAULT_K8S_PORT,
    ingress_host: str | None = None,
    name: str = DEFAULT_K8S_NAME,
    storage_size: str = DEFAULT_STORAGE_SIZE,
    extra_egress_ports: Sequence[int] = (),
    access_mode: str = DEFAULT_STORAGE_ACCESS_MODE,
) -> dict[str, Any]:
    """Write a complete Helm v2 chart under ``output_dir``."""
    chart = render_helm(
        namespace=namespace,
        image=image,
        replicas=replicas,
        port=port,
        ingress_host=ingress_host,
        name=name,
        storage_size=storage_size,
        extra_egress_ports=extra_egress_ports,
        access_mode=access_mode,
    )
    written = _write_tree(output_dir, chart)
    return {
        "ok": True,
        "kind": "helm",
        "output": str(Path(output_dir).resolve()),
        "namespace": namespace,
        "files": written,
    }


def harness_sync(
    project_root: Path,
    *,
    targets: Sequence[str] = ("auto",),
    scope: str = "project",
    home: Path | None = None,
    dest: Path | None = None,
    bridge_rules: bool = False,
    apply: bool = False,
    check: bool = False,
) -> dict[str, Any]:
    """Plan, apply, or verify skill bundles and instruction bridges across harnesses."""
    from . import host_adapters

    return host_adapters.sync_harnesses(
        project_root,
        targets=targets,
        scope=scope,
        home=home,
        dest=dest,
        bridge_rules=bridge_rules,
        apply=apply,
        check=check,
    )


def to_json(value: dict[str, Any]) -> str:
    return json.dumps(value, sort_keys=True, ensure_ascii=False)
