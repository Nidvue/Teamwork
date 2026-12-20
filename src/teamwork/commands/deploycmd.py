"""CLI surface for zero-install cross-platform, Kubernetes, and Helm deployment."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path
from typing import Any

from .. import deploy, engine


def _deploy_k8s_or_helm(args: argparse.Namespace, verb: str, port: int) -> int:
    namespace = str(getattr(args, "namespace", None) or deploy.DEFAULT_K8S_NAMESPACE)
    name = str(getattr(args, "name", None) or deploy.DEFAULT_K8S_NAME)
    image = str(getattr(args, "image", None) or deploy.DEFAULT_K8S_IMAGE)
    storage_size = str(getattr(args, "storage_size", None) or deploy.DEFAULT_STORAGE_SIZE)
    raw_replicas = getattr(args, "replicas", None)
    replicas = deploy.DEFAULT_K8S_REPLICAS if raw_replicas is None else int(raw_replicas)
    ingress_host = getattr(args, "ingress_host", None)
    raw_output = getattr(args, "output", None)
    if raw_output:
        writer = deploy.write_k8s if verb == "k8s" else deploy.write_helm
        verdict: dict[str, Any] = writer(
            Path(raw_output),
            namespace=namespace,
            image=image,
            replicas=replicas,
            port=port,
            ingress_host=ingress_host,
            name=name,
            storage_size=storage_size,
        )
        sys.stdout.write(deploy.to_json(verdict) + "\n")
        return 0 if verdict["ok"] else 2
    renderer = deploy.render_k8s if verb == "k8s" else deploy.render_helm
    files = renderer(
        namespace=namespace,
        image=image,
        replicas=replicas,
        port=port,
        ingress_host=ingress_host,
        name=name,
        storage_size=storage_size,
    )
    sys.stdout.write(
        deploy.to_json(
            {
                "ok": True,
                "kind": verb,
                "namespace": namespace,
                "files": files,
            }
        )
        + "\n"
    )
    return 0


def _deploy_harness(args: argparse.Namespace) -> int:
    root = engine.project_path(args)
    raw_targets = getattr(args, "target", None)
    targets = tuple(raw_targets) if raw_targets else ("auto",)
    scope = str(getattr(args, "scope", "project") or "project")
    raw_dest = getattr(args, "dest", None)
    dest = Path(raw_dest) if raw_dest else None
    bridge_rules = bool(getattr(args, "bridge_rules", False))
    apply_changes = bool(getattr(args, "apply", False))
    check_only = bool(getattr(args, "check", False))
    verdict = deploy.harness_sync(
        root,
        targets=targets,
        scope=scope,
        home=argparse_home(args),
        dest=dest,
        bridge_rules=bridge_rules,
        apply=apply_changes,
        check=check_only,
    )
    sys.stdout.write(deploy.to_json(verdict) + "\n")
    return 0 if verdict["ok"] else 2


def cmd_deploy(args: argparse.Namespace) -> int:
    verb = str(getattr(args, "deploy_command", "") or "")
    raw_port = getattr(args, "port", None)
    port = 8765 if raw_port is None else int(raw_port)
    try:
        if verb == "harness":
            return _deploy_harness(args)
        if verb in ("k8s", "helm"):
            return _deploy_k8s_or_helm(args, verb, port)
        root = engine.project_path(args)
        requested_team = str(getattr(args, "team", None) or "")
        if requested_team and (
            "/" in requested_team or "\\" in requested_team or ".." in requested_team
        ):
            raise ValueError(f"invalid team name: {requested_team!r}")
        team = engine.team_slug(root, requested_team)
        plan = deploy.plan(
            root,
            team,
            home=argparse_home(args),
            system=str(getattr(args, "deploy_system", "auto") or "auto"),
            port=port,
        )
    except ValueError as exc:
        print(f"teamwork: {exc}", file=sys.stderr)
        return 2
    if verb == "plan":
        sys.stdout.write(deploy.to_json(plan) + "\n")
        return 0
    if verb == "apply":
        verdict = deploy.apply(plan)
        sys.stdout.write(deploy.to_json(verdict) + "\n")
        return 0 if verdict["ok"] else 2
    verdict = deploy.status(plan)
    sys.stdout.write(deploy.to_json(verdict) + "\n")
    return 0 if verdict["ok"] else 2


def argparse_home(args: argparse.Namespace) -> Path | None:
    raw = getattr(args, "home", None)
    return None if raw is None else Path(raw)


def _add_native_flags(leaf: argparse.ArgumentParser) -> None:
    leaf.add_argument(
        "--deploy-system",
        choices=("auto", "Linux", "Darwin", "Windows"),
        default=argparse.SUPPRESS,
        help="target host OS (default: auto-detect)",
    )
    leaf.add_argument(
        "--home",
        default=argparse.SUPPRESS,
        help="override the user home for generated paths",
    )
    leaf.add_argument(
        "--port",
        type=int,
        default=argparse.SUPPRESS,
        help="bind port (default: 8765)",
    )
    leaf.add_argument(
        "--json",
        dest="as_json",
        action="store_true",
        default=argparse.SUPPRESS,
        help="emit JSON output (always enabled for deploy)",
    )


def _add_container_flags(leaf: argparse.ArgumentParser) -> None:
    leaf.add_argument(
        "--output",
        default=None,
        help="directory to write generated manifests (omit to print JSON)",
    )
    leaf.add_argument(
        "--namespace",
        default=deploy.DEFAULT_K8S_NAMESPACE,
        help=f"target Kubernetes namespace (default: {deploy.DEFAULT_K8S_NAMESPACE})",
    )
    leaf.add_argument(
        "--name",
        default=deploy.DEFAULT_K8S_NAME,
        help=f"workload resource name (default: {deploy.DEFAULT_K8S_NAME})",
    )
    leaf.add_argument(
        "--image",
        default=deploy.DEFAULT_K8S_IMAGE,
        help=f"container image reference (default: {deploy.DEFAULT_K8S_IMAGE})",
    )
    leaf.add_argument(
        "--replicas",
        type=int,
        default=deploy.DEFAULT_K8S_REPLICAS,
        help=f"replica count (default: {deploy.DEFAULT_K8S_REPLICAS})",
    )
    leaf.add_argument(
        "--storage-size",
        default=deploy.DEFAULT_STORAGE_SIZE,
        help=f"persistent volume claim size (default: {deploy.DEFAULT_STORAGE_SIZE})",
    )
    leaf.add_argument(
        "--ingress-host",
        default=None,
        help="optional TLS Ingress hostname",
    )
    leaf.add_argument(
        "--port",
        type=int,
        default=argparse.SUPPRESS,
        help="service and container HTTP port (default: 8765)",
    )
    leaf.add_argument(
        "--json",
        dest="as_json",
        action="store_true",
        default=argparse.SUPPRESS,
        help="emit JSON output (always enabled for deploy)",
    )


def _add_harness_flags(leaf: argparse.ArgumentParser) -> None:
    leaf.add_argument(
        "--target",
        action="append",
        default=None,
        help="target harness id, comma list, auto, or all (default: auto)",
    )
    leaf.add_argument(
        "--scope",
        choices=("project", "user"),
        default="project",
        help="install into project or user skill directory (default: project)",
    )
    leaf.add_argument(
        "--home",
        default=argparse.SUPPRESS,
        help="override the user home for user-scope skill directories",
    )
    leaf.add_argument(
        "--dest",
        default=None,
        help="explicit skill parent directory for custom harnesses",
    )
    leaf.add_argument(
        "--bridge-rules",
        action="store_true",
        default=False,
        help="sync managed AGENTS.md pointer blocks into host rule files",
    )
    leaf.add_argument(
        "--apply",
        action="store_true",
        default=False,
        help="write synced skill files, remove stale bytecode, and update rule bridges",
    )
    leaf.add_argument(
        "--check",
        action="store_true",
        default=False,
        help="exit non-zero when drift, stale bytecode, or manifest errors are found",
    )
    leaf.add_argument(
        "--json",
        dest="as_json",
        action="store_true",
        default=argparse.SUPPRESS,
        help="emit JSON output (always enabled for deploy)",
    )


def add_parsers(sub: argparse._SubParsersAction, common: argparse.ArgumentParser) -> None:
    d = sub.add_parser(
        "deploy",
        parents=[common],
        help="generate and apply a native service definition without extra software",
    )
    d.add_argument(
        "--deploy-system",
        choices=("auto", "Linux", "Darwin", "Windows"),
        default="auto",
        help="target host OS (default: auto-detect)",
    )
    d.add_argument("--home", default=None, help="override the user home for generated paths")
    d.add_argument("--port", type=int, default=8765, help="bind port (default: 8765)")
    d.add_argument(
        "--json",
        dest="as_json",
        action="store_true",
        help="emit JSON output (always enabled for deploy)",
    )
    leaves = d.add_subparsers(dest="deploy_command", required=True)
    for verb, help_text in (
        ("plan", "print the generated plan as JSON (writes nothing)"),
        ("apply", "write the key, env file and native service definition"),
        ("status", "report which generated files exist"),
    ):
        leaf = leaves.add_parser(verb, parents=[common], help=help_text)
        _add_native_flags(leaf)
    k8s_leaf = leaves.add_parser(
        "k8s",
        parents=[common],
        help="generate hardened Kubernetes YAML manifests",
    )
    _add_container_flags(k8s_leaf)
    helm_leaf = leaves.add_parser(
        "helm",
        parents=[common],
        help="generate a Helm v2 chart",
    )
    _add_container_flags(helm_leaf)
    harness_leaf = leaves.add_parser(
        "harness",
        parents=[common],
        help="plan, sync, or verify skill bundles and rule bridges across agent harnesses",
    )
    _add_harness_flags(harness_leaf)
    for leaf in leaves.choices.values():
        leaf.set_defaults(func=cmd_deploy)
