"""Enterprise CLI commands: live Prometheus/OTel metrics and Policy-as-Code evaluation."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from .. import federation, health, policy, telemetry


def cmd_metrics(args: argparse.Namespace) -> int:
    from .. import engine

    root = engine.project_root(args)
    sink = telemetry.TelemetryCollector(service_name=f"teamwork-{root.name.lower()}")
    labels = {"team": root.name}

    open_tasks = 0
    for role in engine.list_roles(root):
        for task in engine.parse_tasks(engine.task_file(root, role)):
            if task.get("status") != "done":
                open_tasks += 1
    sink.record_gauge("teamwork_open_tasks", float(open_tasks), labels)

    open_reviews = engine.open_review_items(root)
    sink.record_gauge("teamwork_review_queue_unclaimed", float(len(open_reviews)), labels)
    sink.record_gauge(
        "teamwork_reviewer_lanes",
        float(len(engine.instances_of(root, "reviewer"))),
        labels,
    )

    ledger_path = engine.ledger_path(root)
    ledger_count = 0
    if ledger_path.is_file():
        ledger_count = sum(
            1 for line in ledger_path.read_text(encoding="utf-8").splitlines() if line.strip()
        )
    sink.record_counter("teamwork_ledger_records_total", float(ledger_count), labels)

    fmt = str(getattr(args, "format", "prometheus") or "prometheus").strip().lower()
    if fmt == "otel":
        sys.stdout.write(sink.render_otel_json() + "\n")
    else:
        sys.stdout.write(sink.render_prometheus())
    return 0


def cmd_policy(args: argparse.Namespace) -> int:
    org_path = Path(args.org) if getattr(args, "org", None) else None
    repo_path = Path(args.repo) if getattr(args, "repo", None) else None
    pol = policy.load_policy(org_path, repo_path)

    exit_code = 0
    check_paths = list(getattr(args, "check_paths", None) or [])
    if check_paths:
        profile = policy.review_profile_for_paths(pol, check_paths)
        protected = [p for p in check_paths if policy.is_protected_path(pol, p)]
        print(f"profile={profile}")
        print(f"protected={','.join(protected) if protected else 'none'}")
        if protected:
            exit_code = 2

    tokens = getattr(args, "tokens", None)
    usd = getattr(args, "usd", None)
    if tokens is not None or usd is not None:
        verdict = policy.evaluate_budget(pol, tokens=int(tokens or 0), usd=float(usd or 0.0))
        print(f"budget_allowed={'true' if verdict.allowed else 'false'}")
        for reason in verdict.reasons:
            print(f"budget_reason={reason}")
        if not verdict.allowed:
            exit_code = 2

    if not check_paths and tokens is None and usd is None:
        print(f"policy_version={pol.policy_version}")
        print(f"sandbox_mode={pol.sandbox_mode}")
        print(f"require_signed_ledger={'true' if pol.require_signed_ledger else 'false'}")
        print(f"max_tokens_per_task={pol.max_tokens_per_task}")
        print(f"max_usd_per_milestone={pol.max_usd_per_milestone:.2f}")
    return exit_code


def add_parsers(sub: argparse._SubParsersAction, common: argparse.ArgumentParser) -> None:
    m = sub.add_parser(
        "metrics",
        parents=[common],
        help="export live team metrics as Prometheus text or OpenTelemetry JSON",
    )
    m.add_argument(
        "--format",
        choices=("prometheus", "otel"),
        default="prometheus",
        help="exposition format (default: prometheus)",
    )
    m.set_defaults(func=cmd_metrics)

    pol = sub.add_parser(
        "policy",
        parents=[common],
        help="inspect or evaluate org/repo Policy-as-Code rules and FinOps budgets",
    )
    pol.add_argument("--org", default=None, help="optional org baseline policy.toml path")
    pol.add_argument("--repo", default=None, help="optional repo override policy.toml path")
    pol.add_argument(
        "--check-path",
        dest="check_paths",
        action="append",
        help="evaluate path protection and review profile (repeatable)",
    )
    pol.add_argument("--tokens", type=int, default=None, help="evaluate token spend against cap")
    pol.add_argument("--usd", type=float, default=None, help="evaluate USD spend against cap")
    pol.set_defaults(func=cmd_policy)

    h = sub.add_parser(
        "health",
        parents=[common],
        help="run enterprise health and readiness checks across git, policy, store, and ledger",
    )
    h.add_argument("--json", dest="as_json", action="store_true", help="emit JSON report")
    h.add_argument("--db", default=None, help="optional SQLiteStore database path")
    h.add_argument("--org", default=None, help="optional org baseline policy.toml path")
    h.add_argument("--repo-policy", default=None, help="optional repo override policy.toml path")
    h.set_defaults(func=cmd_health)

    fed = sub.add_parser(
        "federate",
        parents=[common],
        help="resolve cross-repo dependencies and parallel topological waves from a TOML manifest",
    )
    fed.add_argument("--manifest", required=True, help="path to federation.toml manifest")
    fed.add_argument("--json", dest="as_json", action="store_true", help="emit JSON waves")
    fed.set_defaults(func=cmd_federate)


def cmd_health(args: argparse.Namespace) -> int:
    from .. import engine

    repo = Path(getattr(args, "project", None) or ".").resolve()
    team_root: Path | None = None
    try:
        team_root = engine.project_root(args)
    except SystemExit:
        team_root = None
    report = health.run_health_check(
        repo=repo,
        team_root=team_root,
        db_path=Path(args.db) if getattr(args, "db", None) else None,
        org_policy=Path(args.org) if getattr(args, "org", None) else None,
        repo_policy=Path(args.repo_policy) if getattr(args, "repo_policy", None) else None,
    )
    if getattr(args, "as_json", False):
        sys.stdout.write(report.to_json() + "\n")
    else:
        print(f"status={report.status}")
        for chk in report.checks:
            print(f"- {chk.name}: {chk.status} ({chk.detail})")
    return 2 if report.status == health.STATUS_FAIL else 0


def cmd_federate(args: argparse.Namespace) -> int:
    graph = federation.load_manifest(Path(args.manifest))
    try:
        waves = graph.topological_waves()
    except ValueError as exc:
        print(f"teamwork: {exc}", file=sys.stderr)
        return 2
    ready = [node.key for node in graph.ready_nodes()]
    if getattr(args, "as_json", False):
        sys.stdout.write(json.dumps({"ready": ready, "waves": waves}, sort_keys=True) + "\n")
    else:
        print(f"ready={','.join(ready) if ready else 'none'}")
        for idx, wave in enumerate(waves, start=1):
            print(f"wave-{idx}={','.join(wave)}")
    return 0
