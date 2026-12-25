"""Enterprise CLI commands: live Prometheus/OTel metrics and Policy-as-Code evaluation."""

from __future__ import annotations

import argparse
import json
import math
import os
import re
import signal
import sys
from pathlib import Path
from typing import Any

from .. import config as configlib
from .. import federation, health, policy, telemetry

_INT_SETTINGS = (
    ("TEAMWORK_SLOT_TTL_MINUTES", "SLOT_TTL_MINUTES"),
    ("TEAMWORK_REVIEW_FAIL_LIMIT", "REVIEW_FAIL_LIMIT"),
    ("TEAMWORK_REVIEW_LEASE_MINUTES", "REVIEW_LEASE_MINUTES"),
    ("TEAMWORK_MEMORY_LEASE_MINUTES", "MEMORY_LEASE_MINUTES"),
    ("TEAMWORK_MEMORY_STALL_MINUTES", "MEMORY_STALL_MINUTES"),
    ("TEAMWORK_SHORT_CAP", "SHORT_CAP"),
    ("TEAMWORK_LONG_CAP", "LONG_CAP"),
    ("TEAMWORK_ARCHIVE_CAP", "ARCHIVE_CAP"),
    ("TEAMWORK_STALE_DAYS", "STALE_DAYS"),
    ("TEAMWORK_PROMOTE_USES", "PROMOTE_USES"),
    ("TEAMWORK_PROMOTE_MIN_IMPORTANCE", "PROMOTE_MIN_IMPORTANCE"),
    ("TEAMWORK_STALE_AFTER_DAYS", "STALE_AFTER_DAYS"),
    ("TEAMWORK_DREAM_BUDGET_SECONDS", "DREAM_BUDGET_SECONDS"),
    ("TEAMWORK_WIKI_BUDGET_BYTES", "WIKI_BUDGET_BYTES"),
    ("TEAMWORK_WIKI_MAX_PAGES", "WIKI_MAX_PAGES"),
    ("TEAMWORK_MAX_DISPUTE_ROUNDS", "MAX_ROUNDS"),
    ("TEAMWORK_SLO_REVIEW_P90_MINUTES", "TEAMWORK_SLO_REVIEW_P90_MINUTES"),
    ("TEAMWORK_SLO_MERGE_STALL_HOURS", "TEAMWORK_SLO_MERGE_STALL_HOURS"),
)

_SECRET_MARKERS = ("KEY", "TOKEN", "SECRET", "PASSWORD", "DSN", "URL", "URI")

_KNOWN_CONFIG_KEYS = configlib.KNOWN_ENV

_RENAMED_CONFIG_KEYS = {"TEAMWORK_CAPABILITY_KEY": "TEAMWORK_CAPABILITY_SECRET"}

_TSV_CTRL_RE = re.compile(r"[\x00-\x1f\x7f]+")


def _sanitize_tsv(value: str) -> str:
    return _TSV_CTRL_RE.sub(" ", str(value))


def _config_report_with_errors() -> tuple[dict[str, Any], list[str]]:
    from .. import config

    unknown: list[str] = []
    renamed: list[str] = []
    invalid: list[str] = []
    errors: list[str] = []
    seen_invalid: set[str] = set()
    values: dict[str, str] = {}
    effective: dict[str, str] = {}

    def _add_invalid(env_name: str, message: str) -> None:
        if env_name not in seen_invalid:
            seen_invalid.add(env_name)
            invalid.append(env_name)
        errors.append(message)

    for entry in getattr(config, "ENV_ERRORS", []):
        name = str(entry.get("name") or "")
        err = str(entry.get("error") or "")
        if name:
            _add_invalid(name, err or f"{name} is invalid")

    for key in sorted(os.environ):
        if not key.startswith("TEAMWORK_"):
            continue
        values[key] = _masked(key, os.environ[key])
        new_name = _RENAMED_CONFIG_KEYS.get(key)
        if new_name:
            renamed.append(f"{key}->{new_name}")
        elif key not in _KNOWN_CONFIG_KEYS:
            unknown.append(key)

    for env_name, attr in _INT_SETTINGS:
        raw = os.environ.get(env_name, "").strip()
        if not raw:
            effective[attr] = str(getattr(config, attr))
            continue
        try:
            parsed = int(raw)
        except ValueError:
            if env_name not in seen_invalid:
                _add_invalid(env_name, f"{env_name} must be an integer, got {raw!r}")
            continue
        if parsed < 1:
            if env_name not in seen_invalid:
                _add_invalid(env_name, f"{env_name} must be at least 1, got {parsed}")
            continue
        effective[attr] = str(parsed)

    rework_raw = os.environ.get("TEAMWORK_SLO_REWORK_RATE", "").strip()
    if rework_raw:
        try:
            rework_val = float(rework_raw)
        except ValueError:
            if "TEAMWORK_SLO_REWORK_RATE" not in seen_invalid:
                _add_invalid(
                    "TEAMWORK_SLO_REWORK_RATE",
                    f"TEAMWORK_SLO_REWORK_RATE must be a number, got {rework_raw!r}",
                )
        else:
            if not math.isfinite(rework_val):
                if "TEAMWORK_SLO_REWORK_RATE" not in seen_invalid:
                    _add_invalid(
                        "TEAMWORK_SLO_REWORK_RATE",
                        f"TEAMWORK_SLO_REWORK_RATE must be a finite number, got {rework_raw!r}",
                    )
            elif rework_val <= 0.0:
                if "TEAMWORK_SLO_REWORK_RATE" not in seen_invalid:
                    _add_invalid(
                        "TEAMWORK_SLO_REWORK_RATE",
                        f"TEAMWORK_SLO_REWORK_RATE must be greater than 0.0, got {rework_val}",
                    )
            elif rework_val > 1.0:
                if "TEAMWORK_SLO_REWORK_RATE" not in seen_invalid:
                    _add_invalid(
                        "TEAMWORK_SLO_REWORK_RATE",
                        f"TEAMWORK_SLO_REWORK_RATE must be at most 1.0, got {rework_val}",
                    )

    arbiter_raw = os.environ.get("TEAMWORK_MEMORY_ARBITER", "").strip().lower()
    if arbiter_raw and arbiter_raw not in config.TRIBUNAL:
        if "TEAMWORK_MEMORY_ARBITER" not in seen_invalid:
            _add_invalid(
                "TEAMWORK_MEMORY_ARBITER",
                f"TEAMWORK_MEMORY_ARBITER must be one of {', '.join(config.TRIBUNAL)}, got {arbiter_raw!r}",
            )

    status = "invalid" if invalid else "valid"
    return (
        {
            "status": status,
            "unknown": unknown,
            "renamed": renamed,
            "invalid": invalid,
            "values": values,
            "effective": effective,
        },
        errors,
    )


def _config_report() -> dict:
    report, _errors = _config_report_with_errors()
    return report


def _masked(name: str, value: str) -> str:
    if not value.strip():
        return "<empty>"
    upper = name.upper()
    if any(marker in upper for marker in _SECRET_MARKERS):
        return "<set>"
    if "://" in value and "@" in value:
        return "<set>"
    return value


def _verdict_lines(verdict: dict) -> None:
    for key in sorted(verdict):
        value = verdict[key]
        if isinstance(value, bool):
            value = "true" if value else "false"
        print(f"{key}={value}")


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
        with ledger_path.open("r", encoding="utf-8") as handle:
            ledger_count = sum(1 for line in handle if line.strip())
    sink.record_counter("teamwork_ledger_records_total", float(ledger_count), labels)

    from .. import orchestrator as _orchestrator

    spend = _orchestrator.aggregate_lane_spend(root)
    sink.record_gauge("teamwork_lane_packet_bytes", float(spend["packet_bytes"]), labels)
    sink.record_counter("teamwork_lane_tokens_total", float(spend["total_tokens"]), labels)

    if getattr(args, "export", False):
        from .. import otlp

        document = json.loads(sink.render_otel_json())
        verdict = otlp.OTLPExporter(str(getattr(args, "endpoint", "") or "")).export(document)
        if not verdict["ok"]:
            sink.record_counter("teamwork_otlp_dropped_total", 1.0, {"team": root.name})
        print(f"ok={'true' if verdict['ok'] else 'false'}")
        print(f"status={verdict['status']}")
        print(f"reason={verdict['reason']}")
        return 0 if verdict["ok"] else 2

    fmt = str(getattr(args, "format", "prometheus") or "prometheus").strip().lower()
    if fmt in ("otel", "otlp"):
        sys.stdout.write(sink.render_otel_json() + "\n")
    else:
        sys.stdout.write(sink.render_prometheus())
    return 0


def cmd_policy(args: argparse.Namespace) -> int:
    org_path = Path(args.org) if getattr(args, "org", None) else None
    repo_path = Path(args.repo) if getattr(args, "repo", None) else None
    project = Path(getattr(args, "project", None) or ".").resolve()
    try:
        pol = policy.load_for(project, org=org_path, repo=repo_path)
    except (OSError, UnicodeError, ValueError) as exc:
        print(f"teamwork: repository policy is unreadable: {exc}", file=sys.stderr)
        return 2

    tokens = getattr(args, "tokens", None)
    usd = getattr(args, "usd", None)
    if tokens is not None and (isinstance(tokens, bool) or tokens < 0):
        print(f"teamwork: --tokens must be a non-negative integer, got {tokens!r}", file=sys.stderr)
        return 2
    if usd is not None and (isinstance(usd, bool) or not math.isfinite(usd) or usd < 0.0):
        print(f"teamwork: --usd must be a non-negative finite number, got {usd!r}", file=sys.stderr)
        return 2

    exit_code = 0
    payload: dict[str, Any] = {}
    check_paths = list(getattr(args, "check_paths", None) or [])
    as_json = bool(getattr(args, "as_json", False))
    if check_paths:
        profile = policy.review_profile_for_paths(pol, check_paths)
        protected = [p for p in check_paths if policy.is_protected_path(pol, p)]
        payload["profile"] = profile
        payload["protected"] = protected
        if not as_json:
            print(f"profile={profile}")
            print(f"protected={','.join(protected) if protected else 'none'}")
        if protected:
            exit_code = 2

    if tokens is not None or usd is not None:
        verdict = policy.evaluate_budget(pol, tokens=int(tokens or 0), usd=float(usd or 0.0))
        payload["budget_allowed"] = bool(verdict.allowed)
        payload["budget_reasons"] = list(verdict.reasons)
        if not as_json:
            print(f"budget_allowed={'true' if verdict.allowed else 'false'}")
            for reason in verdict.reasons:
                print(f"budget_reason={reason}")
        if not verdict.allowed:
            exit_code = 2

    if not check_paths and tokens is None and usd is None:
        payload = {
            "policy_version": pol.policy_version,
            "sandbox_mode": pol.sandbox_mode,
            "require_signed_ledger": bool(pol.require_signed_ledger),
            "max_tokens_per_task": pol.max_tokens_per_task,
            "max_usd_per_milestone": pol.max_usd_per_milestone,
        }
        if not as_json:
            print(f"policy_version={pol.policy_version}")
            print(f"sandbox_mode={pol.sandbox_mode}")
            print(f"require_signed_ledger={'true' if pol.require_signed_ledger else 'false'}")
            print(f"max_tokens_per_task={pol.max_tokens_per_task}")
            print(f"max_usd_per_milestone={pol.max_usd_per_milestone:.2f}")

    if as_json:
        sys.stdout.write(json.dumps(payload, sort_keys=True) + "\n")
    return exit_code


def add_parsers(sub: argparse._SubParsersAction, common: argparse.ArgumentParser) -> None:
    m = sub.add_parser(
        "metrics",
        parents=[common],
        help="export live team metrics as Prometheus text or OpenTelemetry JSON",
    )
    m.add_argument(
        "--format",
        choices=("prometheus", "otel", "otlp"),
        default="prometheus",
        help="exposition format (default: prometheus)",
    )
    m.add_argument("--export", action="store_true", help="POST the rendered document via OTLP/HTTP")
    m.add_argument("--endpoint", default=None, help="OTLP/HTTP collector URL for --export")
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
    pol.add_argument("--json", dest="as_json", action="store_true", help="emit JSON report")
    pol.set_defaults(func=cmd_policy)

    h = sub.add_parser(
        "health",
        parents=[common],
        help="run enterprise health and readiness checks across git, policy, store, and ledger",
    )
    h.add_argument("--json", dest="as_json", action="store_true", help="emit JSON report")
    h.add_argument(
        "--skip-git-check",
        action="store_true",
        help="omit the git repository and cleanliness check",
    )
    h.add_argument("--db", default=None, help="optional SQLiteStore database path")
    h.add_argument("--org", default=None, help="optional org baseline policy.toml path")
    h.add_argument("--repo-policy", default=None, help="optional repo override policy.toml path")
    h.set_defaults(func=cmd_health)

    doc = sub.add_parser(
        "doctor",
        parents=[common],
        help="run one-shot operability diagnostics: health, config, ledger and secrets",
    )
    doc.add_argument("--db", default=None, help="optional SQLiteStore database path")
    doc.add_argument("--json", dest="as_json", action="store_true", help="emit JSON verdicts")
    doc.set_defaults(func=cmd_doctor)

    fed = sub.add_parser(
        "federate",
        parents=[common],
        help="resolve cross-repo dependencies and parallel topological waves from a TOML manifest",
    )
    fed.add_argument("--manifest", required=True, help="path to federation.toml manifest")
    fed.add_argument("--json", dest="as_json", action="store_true", help="emit JSON waves")
    fed.set_defaults(func=cmd_federate)

    srv = sub.add_parser(
        "serve",
        parents=[common],
        help="run the foreground HTTP control plane (healthz, readyz, metrics, signed webhook)",
    )
    srv.add_argument("--host", default="127.0.0.1", help="bind address (default: 127.0.0.1)")
    srv.add_argument("--port", type=int, default=8765, help="bind port (default: 8765)")
    srv.add_argument(
        "--signing-key-env",
        required=True,
        help="environment variable holding the webhook HMAC signing key",
    )
    srv.add_argument("--db", default=None, help="optional SQLiteStore database path")
    srv.set_defaults(func=cmd_serve)

    dbp = sub.add_parser("db", parents=[common], help="backup, restore, verify or migrate SQLite")
    dbp.add_argument("--path", default=None, help="database file to operate on")
    dbp.add_argument("--json", dest="as_json", action="store_true", help="emit JSON verdict")
    dbsub = dbp.add_subparsers(dest="db_command", required=True)
    bk = dbsub.add_parser(
        "backup", parents=[common], help="checkpoint WAL and copy the live database"
    )
    bk.add_argument("--path", default=argparse.SUPPRESS, help="database file to operate on")
    bk.add_argument(
        "--json", dest="as_json", action="store_true", default=argparse.SUPPRESS, help="emit JSON"
    )
    bk.add_argument("--dest", required=True, help="destination database path")
    bk.set_defaults(func=cmd_db)
    rs = dbsub.add_parser(
        "restore", parents=[common], help="replace the database from a verified image"
    )
    rs.add_argument("--path", default=argparse.SUPPRESS, help="database file to operate on")
    rs.add_argument(
        "--json", dest="as_json", action="store_true", default=argparse.SUPPRESS, help="emit JSON"
    )
    rs.add_argument("--src", required=True, help="source database image")
    rs.add_argument("--force", action="store_true", help="replace an existing destination")
    rs.set_defaults(func=cmd_db)
    vf = dbsub.add_parser(
        "verify", parents=[common], help="report integrity, schema version and journal mode"
    )
    vf.add_argument("--path", default=argparse.SUPPRESS, help="database file to operate on")
    vf.add_argument(
        "--json", dest="as_json", action="store_true", default=argparse.SUPPRESS, help="emit JSON"
    )
    vf.set_defaults(func=cmd_db)
    mg = dbsub.add_parser(
        "migrate", parents=[common], help="apply store migrations and report the version change"
    )
    mg.add_argument("--path", default=argparse.SUPPRESS, help="database file to operate on")
    mg.add_argument(
        "--json", dest="as_json", action="store_true", default=argparse.SUPPRESS, help="emit JSON"
    )
    mg.set_defaults(func=cmd_db)

    sarif_p = sub.add_parser("sarif", parents=[common], help="import third-party scan findings")
    sarif_sub = sarif_p.add_subparsers(dest="sarif_command", required=True)
    imp = sarif_sub.add_parser(
        "import", parents=[common], help="parse SARIF 2.1.0 and route findings by owner"
    )
    imp.add_argument("--file", required=True, help="path to the SARIF document")
    imp.add_argument("--json", dest="as_json", action="store_true", help="emit JSON findings")
    imp.set_defaults(func=cmd_sarif_import)

    cfg = sub.add_parser("config", parents=[common], help="inspect effective configuration")
    cfg_sub = cfg.add_subparsers(dest="config_command", required=True)
    show = cfg_sub.add_parser(
        "show", parents=[common], help="print env, repo config and policy values"
    )
    show.add_argument("--effective", action="store_true", help="include resolved integer settings")
    show.add_argument("--json", dest="as_json", action="store_true", help="emit JSON values")
    show.set_defaults(func=cmd_config_show)
    check = cfg_sub.add_parser(
        "check",
        parents=[common],
        help="report unknown or renamed config keys and effective values",
    )
    check.add_argument("--json", dest="as_json", action="store_true", help="emit JSON values")
    check.set_defaults(func=cmd_config_check)

    slo_p = sub.add_parser("slo", parents=[common], help="evaluate enterprise SLOs")
    slo_sub = slo_p.add_subparsers(dest="slo_command", required=True)
    ev = slo_sub.add_parser(
        "evaluate", parents=[common], help="evaluate live metrics against the SLO defaults"
    )
    ev.add_argument("--json", dest="as_json", action="store_true", help="emit JSON violations")
    ev.set_defaults(func=cmd_slo)

    cap = sub.add_parser("capability", parents=[common], help="issue and verify scoped tokens")
    cap.add_argument("--json", dest="as_json", action="store_true", help="emit JSON verdict")
    cap_sub = cap.add_subparsers(dest="capability_command", required=True)
    issue = cap_sub.add_parser(
        "issue", parents=[common], help="issue an HMAC-signed capability token"
    )
    issue.add_argument("--secret-env", required=True, help="environment variable holding the key")
    issue.add_argument("--subject", required=True, help="token subject")
    issue.add_argument(
        "--scope", dest="scopes", action="append", required=True, help="scope to grant (repeatable)"
    )
    issue.add_argument(
        "--json", dest="as_json", action="store_true", default=argparse.SUPPRESS, help="emit JSON"
    )
    issue.set_defaults(func=cmd_capability)
    verify = cap_sub.add_parser(
        "verify", parents=[common], help="verify a token against a required scope"
    )
    verify.add_argument("--token", default=None, help="token to verify")
    verify.add_argument(
        "--token-env",
        default=None,
        help="environment variable holding the token to verify",
    )
    verify.add_argument(
        "--secret-env",
        default="TEAMWORK_CAPABILITY_SECRET",
        help="environment variable holding the signing secret",
    )
    verify.add_argument("--scope", required=True, help="required scope")
    verify.add_argument(
        "--json", dest="as_json", action="store_true", default=argparse.SUPPRESS, help="emit JSON"
    )
    verify.set_defaults(func=cmd_capability)


def cmd_health(args: argparse.Namespace) -> int:
    from .. import engine

    repo = Path(getattr(args, "project", None) or ".").resolve()
    team_root: Path | None = None
    try:
        team_root = engine.project_root(args)
    except SystemExit:
        team_root = None
    repo_policy = Path(args.repo_policy) if getattr(args, "repo_policy", None) else None
    if repo_policy is None:
        repo_policy = policy.repo_policy_path(repo)
    report = health.run_health_check(
        repo=repo,
        team_root=team_root,
        db_path=Path(args.db) if getattr(args, "db", None) else None,
        org_policy=Path(args.org) if getattr(args, "org", None) else None,
        repo_policy=repo_policy,
        skip_git_check=bool(getattr(args, "skip_git_check", False)),
    )
    if getattr(args, "as_json", False):
        sys.stdout.write(report.to_json() + "\n")
    else:
        print(f"status={report.status}")
        for chk in report.checks:
            print(f"- {chk.name}: {chk.status} ({chk.detail})")
    return 2 if report.status == health.STATUS_FAIL else 0


def cmd_federate(args: argparse.Namespace) -> int:
    try:
        graph = federation.load_manifest(Path(args.manifest))
        waves = graph.topological_waves()
    except (OSError, UnicodeError, ValueError) as exc:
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


def cmd_serve(args: argparse.Namespace) -> int:
    from .. import controlplane, engine

    name = str(getattr(args, "signing_key_env", "") or "")
    secret = os.environ.get(name, "")
    if not secret.strip():
        print(
            f"teamwork: signing key environment variable {name!r} is missing or empty",
            file=sys.stderr,
        )
        return 2
    if controlplane._is_placeholder_secret(secret):
        print(
            f"teamwork: signing key environment variable {name!r} must not be a placeholder value",
            file=sys.stderr,
        )
        return 2
    if controlplane._is_placeholder_secret(os.environ.get("TEAMWORK_CONTROLPLANE_TOKEN", "")):
        print(
            "teamwork: TEAMWORK_CONTROLPLANE_TOKEN must not be a placeholder value",
            file=sys.stderr,
        )
        return 2
    host = str(getattr(args, "host", "127.0.0.1") or "127.0.0.1")
    raw_port = getattr(args, "port", None)
    port = 8765 if raw_port is None else int(raw_port)
    if isinstance(raw_port, bool) or not (0 <= port <= 65535):
        print(f"teamwork: port must be between 0 and 65535, got {raw_port!r}", file=sys.stderr)
        return 2
    repo = engine.project_path(args)
    env_root = os.environ.get("TEAMWORK_ROOT", "").strip()
    root = Path(env_root).expanduser().resolve() if env_root else engine.project_root(args)
    ledger = root / configlib.F_LEDGER
    if not ledger.exists():
        root.mkdir(parents=True, exist_ok=True)
        try:
            with ledger.open("x", encoding="utf-8", newline="\n"):
                pass
        except FileExistsError:
            pass
    state = controlplane.ControlPlaneState(
        repo=repo,
        team_root=root,
        db_path=Path(args.db) if getattr(args, "db", None) else None,
        signing_key=secret.encode("utf-8"),
    )

    def on_sigterm(_signum: int, _frame: object) -> None:
        state.request_stop()

    previous = signal.signal(signal.SIGTERM, on_sigterm)
    server: Any = None
    try:
        server = controlplane.create_server(state, host, port)
        server.timeout = controlplane.SERVE_POLL_INTERVAL
        bound_host, bound_port = server.server_address[:2]
        print(f"serving=http://{str(bound_host)}:{bound_port}", flush=True)
        while not state.stopped.is_set():
            server.handle_request()
    except KeyboardInterrupt:
        state.request_stop()
    finally:
        if server is not None:
            controlplane.finish_shutdown(server, state)
        signal.signal(signal.SIGTERM, previous)
    return 0


def cmd_db(args: argparse.Namespace) -> int:
    from .. import database

    raw_path = getattr(args, "path", None)
    if not raw_path:
        print("teamwork: --path is required", file=sys.stderr)
        return 2
    path = Path(raw_path)
    verb = str(getattr(args, "db_command", "") or "")
    if verb == "backup":
        verdict = database.backup(path, Path(args.dest))
    elif verb == "restore":
        verdict = database.restore(path, Path(args.src), force=bool(getattr(args, "force", False)))
    elif verb == "verify":
        verdict = database.verify(path)
    else:
        verdict = database.migrate(path)
    if getattr(args, "as_json", False):
        sys.stdout.write(json.dumps(verdict, sort_keys=True) + "\n")
    else:
        _verdict_lines(verdict)
    return 0 if verdict.get("ok") else 2


def cmd_sarif_import(args: argparse.Namespace) -> int:
    from .. import config, sarif

    path = Path(args.file)
    try:
        text = path.read_text(encoding="utf-8")
    except (OSError, UnicodeError):
        print(f"teamwork: cannot read SARIF file: {path}", file=sys.stderr)
        return 2
    repo_root = Path(getattr(args, "project", None) or ".").resolve()
    try:
        parsed = sarif.parse_sarif(text, strict=True, repo_root=repo_root)
    except (ValueError, TypeError) as exc:
        print(f"teamwork: invalid SARIF file {path}: {exc}", file=sys.stderr)
        return 2
    findings = [
        sarif.Finding(
            rule_id=item.rule_id,
            level=sarif.map_level(item.level),
            path=item.path,
            line=item.line,
            message=item.message,
        )
        for item in parsed
    ]
    raw_repo_route = config.repo_config(repo_root).get("scan_route")
    if (
        isinstance(raw_repo_route, list)
        and raw_repo_route
        and all(
            isinstance(pair, list)
            and len(pair) == 2
            and isinstance(pair[0], str)
            and isinstance(pair[1], str)
            for pair in raw_repo_route
        )
    ):
        repo_route = tuple((pair[0], pair[1]) for pair in raw_repo_route)
        route = tuple(dict.fromkeys((*repo_route, *config.SCAN_ROUTE)))
    else:
        route = config.SCAN_ROUTE
    routed = sarif.route_findings(findings, route)
    if getattr(args, "as_json", False):
        payload = {
            "total": len(findings),
            "routed": {
                owner: [
                    {
                        "rule_id": item.rule_id,
                        "level": item.level,
                        "path": item.path,
                        "line": item.line,
                        "message": item.message,
                    }
                    for item in items
                ]
                for owner, items in routed.items()
            },
        }
        sys.stdout.write(json.dumps(payload, sort_keys=True) + "\n")
    else:
        print(f"total={len(findings)}")
        for owner in sorted(routed):
            for item in routed[owner]:
                print(
                    f"{_sanitize_tsv(owner)}\t{_sanitize_tsv(item.level)}\t"
                    f"{_sanitize_tsv(item.path)}:{item.line}\t"
                    f"{_sanitize_tsv(item.rule_id)}\t{_sanitize_tsv(item.message)}"
                )
    return 0


def cmd_config_show(args: argparse.Namespace) -> int:
    from .. import config, policy

    report, errors = _config_report_with_errors()
    if report["invalid"]:
        for message in errors:
            sys.stderr.write(f"teamwork.py: error: {message}\n")
        if getattr(args, "as_json", False):
            sys.stdout.write(json.dumps(report, sort_keys=True) + "\n")
        return 2

    env_values = {
        key: _masked(key, value) for key, value in os.environ.items() if key.startswith("TEAMWORK_")
    }
    project = Path(getattr(args, "project", None) or ".").resolve()
    repo_values = {str(key): str(value) for key, value in config.repo_config(project).items()}
    try:
        loaded = policy.load_for(project)
    except (OSError, UnicodeError, ValueError) as exc:
        print(f"teamwork: repository policy is unreadable: {exc}", file=sys.stderr)
        return 2
    policy_values = {
        "policy_version": str(loaded.policy_version),
        "sandbox_mode": loaded.sandbox_mode,
        "require_signed_ledger": "true" if loaded.require_signed_ledger else "false",
        "max_tokens_per_task": str(loaded.max_tokens_per_task),
        "max_usd_per_milestone": f"{loaded.max_usd_per_milestone:.2f}",
    }
    payload = {"env": env_values, "repo": repo_values, "policy": policy_values}
    if getattr(args, "effective", False):
        payload["effective"] = {attr: str(getattr(config, attr)) for _env, attr in _INT_SETTINGS}
    if getattr(args, "as_json", False):
        sys.stdout.write(json.dumps(payload, sort_keys=True) + "\n")
    else:
        for section, values in payload.items():
            for key in sorted(values):
                print(f"{section}.{key}={values[key]}")
    return 0


def cmd_config_check(args: argparse.Namespace) -> int:
    report, errors = _config_report_with_errors()
    for message in errors:
        sys.stderr.write(f"teamwork.py: error: {message}\n")
    if getattr(args, "as_json", False):
        sys.stdout.write(json.dumps(report, sort_keys=True) + "\n")
    else:
        print(f"status={report['status']}")
        print(f"unknown={','.join(report['unknown']) if report['unknown'] else 'none'}")
        print(f"renamed={','.join(report['renamed']) if report['renamed'] else 'none'}")
        print(f"invalid={','.join(report['invalid']) if report['invalid'] else 'none'}")
        for key in sorted(report["values"]):
            print(f"env.{key}={report['values'][key]}")
        for key in sorted(report["effective"]):
            print(f"effective.{key}={report['effective'][key]}")
    return 2 if report["invalid"] else 0


def cmd_doctor(args: argparse.Namespace) -> int:
    from .. import engine

    repo = Path(getattr(args, "project", None) or ".").resolve()
    team_root: Path | None = None
    try:
        team_root = engine.project_root(args)
    except SystemExit:
        team_root = None
    db_path = Path(args.db) if getattr(args, "db", None) else None
    report = health.run_health_check(
        repo=repo,
        team_root=team_root,
        db_path=db_path,
        skip_git_check=os.environ.get("TEAMWORK_SKIP_GIT_CHECK") == "1",
    )
    ledger_check = next((chk for chk in report.checks if chk.name == "ledger"), None)
    ledger_status = ledger_check.status if ledger_check is not None else health.STATUS_OK
    try:
        problems = engine.ledger_verify(team_root) if team_root is not None else []
    except SystemExit:
        problems = []
    if problems:
        ledger_status = health.STATUS_FAIL
    config_report, config_errors = _config_report_with_errors()
    for message in config_errors:
        sys.stderr.write(f"teamwork.py: error: {message}\n")
    capability = os.environ.get("TEAMWORK_CAPABILITY_SECRET", "").strip()
    if not capability:
        legacy = os.environ.get("TEAMWORK_CAPABILITY_KEY", "").strip()
        if legacy:
            print(
                "teamwork: warning: TEAMWORK_CAPABILITY_KEY is deprecated; use TEAMWORK_CAPABILITY_SECRET",
                file=sys.stderr,
            )
            capability = legacy
    health_status = report.status
    config_status = config_report["status"]
    capability_value = "<set>" if capability else "<missing>"
    payload = {
        "health": health_status,
        "config": config_status,
        "ledger": ledger_status,
        "capability_secret": capability_value,
    }
    if getattr(args, "as_json", False):
        sys.stdout.write(json.dumps(payload, sort_keys=True) + "\n")
    else:
        for key in sorted(payload):
            print(f"{key}={payload[key]}")
    enforce_caps = os.environ.get("TEAMWORK_ENFORCE_CAPABILITIES", "").strip() == "1"
    bad = (
        health_status in (health.STATUS_FAIL, health.STATUS_DEGRADED)
        or config_status == "invalid"
        or ledger_status != health.STATUS_OK
        or (enforce_caps and not capability)
    )
    return 2 if bad else 0


def cmd_slo(args: argparse.Namespace) -> int:
    from .. import engine, slo

    root = engine.project_root(args)
    open_tasks = 0
    for role in engine.list_roles(root):
        for task in engine.parse_tasks(engine.task_file(root, role)):
            if task.get("status") != "done":
                open_tasks += 1
    try:
        metrics = slo.measure_from_ledger(
            engine.ledger_path(root), open_tasks=open_tasks, strict=True
        )
    except (OSError, UnicodeError, ValueError) as exc:
        print(f"teamwork: {exc}", file=sys.stderr)
        return 2
    violations = slo.evaluate_slos(slo.SLOConfig(), metrics)
    if getattr(args, "as_json", False):
        payload = {
            "open_tasks": open_tasks,
            "violations": [
                {
                    "metric": item.metric,
                    "observed": item.observed,
                    "threshold": item.threshold,
                    "action": item.action,
                    "severity": item.severity,
                }
                for item in violations
            ],
        }
        sys.stdout.write(json.dumps(payload, sort_keys=True) + "\n")
    else:
        print(f"open_tasks={open_tasks}")
        for item in violations:
            print(
                f"{item.severity}:{item.metric} observed={item.observed} "
                f"threshold={item.threshold} action={item.action}"
            )
    return 2 if any(item.severity == "high" for item in violations) else 0


def cmd_capability(args: argparse.Namespace) -> int:
    from .. import capabilities

    as_json = bool(getattr(args, "as_json", False))
    verb = str(getattr(args, "capability_command", "") or "")
    if verb == "issue":
        name = str(getattr(args, "secret_env", "") or "")
        secret = os.environ.get(name, "")
        if not secret:
            print(
                "teamwork: capability signing key environment variable is missing or empty",
                file=sys.stderr,
            )
            return 2
        scopes = list(getattr(args, "scopes", None) or [])
        token = capabilities.issue_token(secret, scopes, str(args.subject))
        if not token:
            print("teamwork: could not issue capability token", file=sys.stderr)
            return 2
        if as_json:
            sys.stdout.write(
                json.dumps(
                    {"subject": str(args.subject), "scopes": scopes, "token": token},
                    sort_keys=True,
                )
                + "\n"
            )
        else:
            print(f"subject={args.subject}")
            print(f"scopes={','.join(scopes) if scopes else 'none'}")
            print(f"token={token}")
        return 0

    raw_token = getattr(args, "token", None)
    tok_var = getattr(args, "token_env", None)
    if (raw_token is None and not tok_var) or (raw_token is not None and tok_var):
        print("teamwork: pass exactly one of --token or --token-env", file=sys.stderr)
        return 2
    if tok_var:
        token = os.environ.get(str(tok_var), "")
        if not token:
            print(
                "teamwork: capability token environment variable is missing or empty",
                file=sys.stderr,
            )
            return 2
    else:
        token = str(raw_token)

    env_var = str(getattr(args, "secret_env", None) or "TEAMWORK_CAPABILITY_SECRET")
    secret = os.environ.get(env_var, "")
    if not secret and env_var == "TEAMWORK_CAPABILITY_SECRET":
        legacy = os.environ.get("TEAMWORK_CAPABILITY_KEY", "")
        if legacy:
            print(
                "teamwork: warning: TEAMWORK_CAPABILITY_KEY is deprecated; use TEAMWORK_CAPABILITY_SECRET",
                file=sys.stderr,
            )
            secret = legacy
    if not secret:
        print(
            "teamwork: capability signing key environment variable is missing or empty",
            file=sys.stderr,
        )
        return 2
    verdict = capabilities.verify_token(secret, token, str(args.scope))
    if as_json:
        sys.stdout.write(json.dumps(verdict, sort_keys=True) + "\n")
    else:
        print(f"ok={'true' if verdict['ok'] else 'false'}")
        print(f"subject={verdict['subject']}")
        print(f"scopes={','.join(verdict['scopes']) if verdict['scopes'] else 'none'}")
        print(f"reason={verdict['reason']}")
    return 0 if verdict["ok"] else 2
