"""CLI surface for zero-install cross-platform, Kubernetes, and Helm deployment."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path
from typing import Any

from .. import deploy, engine


def _deploy_k8s_or_helm(args: argparse.Namespace, verb: str, port: int) -> int:
    namespace = str(getattr(args, "namespace", None) or deploy.DEFAULT_K8S_NAMESPACE)
    image = str(getattr(args, "image", None) or deploy.DEFAULT_K8S_IMAGE)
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


def cmd_deploy(args: argparse.Namespace) -> int:
    verb = str(getattr(args, "deploy_command", "") or "")
    raw_port = getattr(args, "port", None)
    port = 8765 if raw_port is None else int(raw_port)
    try:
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
    leaves = d.add_subparsers(dest="deploy_command", required=True)
    leaves.add_parser("plan", help="print the generated plan as JSON (writes nothing)")
    leaves.add_parser("apply", help="write the key, env file and native service definition")
    leaves.add_parser("status", help="report which generated files exist")
    k8s_leaf = leaves.add_parser(
        "k8s",
        help="generate hardened Kubernetes YAML manifests",
    )
    _add_container_flags(k8s_leaf)
    helm_leaf = leaves.add_parser(
        "helm",
        help="generate a Helm v2 chart",
    )
    _add_container_flags(helm_leaf)
    for leaf in leaves.choices.values():
        leaf.set_defaults(func=cmd_deploy)
