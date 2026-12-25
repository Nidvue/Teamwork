"""CLI handlers and parser registration for ``teamwork orchestrator``."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from .. import orchestrator as orch


def _print_status(cfg: dict, root: Path, as_json: bool) -> int:
    from ..engine import detect_agent_host

    states_dir = orch.orchestrator_dir(root)
    tasks: list[dict] = []
    if states_dir.is_dir():
        for path in sorted(states_dir.glob("*.json")):
            try:
                data = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                continue
            if isinstance(data, dict):
                tasks.append(data)
    host = str(cfg.get("host") or "") or detect_agent_host()
    discovery = orch.discover_available_models(
        root, host=host, allow_expensive=bool(cfg.get("allow_expensive", False))
    )
    planner_spec = str(cfg.get("planner") or discovery.get("planner") or "")
    executor_spec = str(cfg.get("executor") or discovery.get("executor") or "")
    p_prov, p_model = orch.split_model_spec(planner_spec, host=host)
    e_prov, e_model = orch.split_model_spec(executor_spec, host=host)
    cost_tier = {
        "planner": orch.classify_model_cost(p_model or planner_spec, p_prov)
        if planner_spec
        else "",
        "executor": orch.classify_model_cost(e_model or executor_spec, e_prov)
        if executor_spec
        else "",
    }
    spend = orch.aggregate_lane_spend(root)
    if as_json:
        print(
            json.dumps(
                {
                    "config": cfg,
                    "cost_tier": cost_tier,
                    "discovery_source": discovery.get("source", ""),
                    "discovered": {
                        "planner": discovery.get("planner", ""),
                        "executor": discovery.get("executor", ""),
                    },
                    "allow_expensive": bool(cfg.get("allow_expensive", False)),
                    "max_expensive_runs": int(cfg.get("max_expensive_runs", 0)),
                    "max_planner_share": float(cfg.get("max_planner_share", 0.0)),
                    "spend": spend,
                    "tasks": tasks,
                },
                indent=2,
                sort_keys=True,
            )
        )
        return 0
    state = "enabled" if cfg["enabled"] else "off"
    print(f"# Orchestrator ({state}, mode={cfg['mode']}, source={cfg['source']})")
    print(
        f"- planner: {planner_spec or '(unset)'}"
        + (f" [{cost_tier['planner']}]" if cost_tier["planner"] else "")
    )
    print(
        f"- executor: {executor_spec or '(unset)'}"
        + (f" [{cost_tier['executor']}]" if cost_tier["executor"] else "")
    )
    print(f"- reviewer_alt: {cfg['reviewer_alt'] or '(unset)'}")
    print(f"- discovery_source: {discovery.get('source') or 'none'}")
    print(
        f"- budgets: plan_minutes={cfg['plan_minutes']} "
        f"plan_tool_budget={cfg['plan_tool_budget']} max_replans={cfg['max_replans']} "
        f"allow_expensive={bool(cfg.get('allow_expensive', False))} "
        f"max_expensive_runs={int(cfg.get('max_expensive_runs', 0))} "
        f"max_planner_share={float(cfg.get('max_planner_share', 0.0))}"
    )
    print(
        f"- spend: runs={spend['runs']} tokens={spend['total_tokens']} "
        f"planner_tokens={spend['planner_tokens']} expensive_runs={spend['expensive_runs']} "
        f"cost_usd={spend['cost_usd']} estimated_cost_usd={spend['estimated_cost_usd']}"
    )
    tpv = spend.get("tokens_per_verified_task")
    cpv = spend.get("estimated_cost_per_verified_task")
    print(
        f"- efficiency: verified_tasks={spend.get('verified_tasks', 0)} "
        f"tokens_per_verified={tpv if tpv is not None else 'n/a'} "
        f"estimated_cost_per_verified_usd={cpv if cpv is not None else 'n/a'} "
        f"executor_token_share={spend.get('executor_token_share', 0.0)}"
    )
    if cfg.get("allow_reason"):
        print(f"- allow_reason: {cfg['allow_reason']}")
    if cfg.get("disabled_reason") and not cfg["enabled"]:
        print(f"- disabled_reason: {cfg['disabled_reason']}")
    if tasks:
        print(f"## Active task states ({len(tasks)})")
        for item in tasks:
            print(
                f"- {item.get('role')}/{item.get('task_id')}: "
                f"phase={item.get('phase')} tier={item.get('tier')} "
                f"plan_v={item.get('plan_version', 0)}/{item.get('max_replans', cfg['max_replans'])}"
            )
    return 0


def _apply_orchestrator_models(
    root: Path,
    planner_spec: str,
    executor_spec: str,
    alt_spec: str,
    reason: str,
    host: str,
) -> int:
    from ..engine import (
        LANE_TIER,
        instances_of,
        list_roles,
        load_model_config,
        save_model_config,
    )

    p_prov, p_model = orch.split_model_spec(planner_spec, host=host)
    e_prov, e_model = orch.split_model_spec(executor_spec, host=host)
    a_prov, a_model = orch.split_model_spec(alt_spec, host=host) if alt_spec else ("", "")

    config = load_model_config(root)
    updated = 0
    roles = set(list_roles(root)) | {"developer", "reviewer", "architect", "ceo", "team-leader"}
    for role in sorted(roles):
        tier = LANE_TIER.get(role, "economy")
        if tier == "strong":
            entry: dict = {
                "provider": p_prov,
                "model": p_model,
                "allow_premium": True,
                "allow_reason": reason,
                "orchestrator_managed": True,
            }
        else:
            entry = {
                "provider": e_prov,
                "model": e_model,
                "orchestrator_managed": True,
            }
        config["roles"][role] = entry
        updated += 1
    reviewer_lanes = sorted(instances_of(root, "reviewer"))
    if a_model and len(reviewer_lanes) > 1:
        for index, lane in enumerate(reviewer_lanes):
            if index % 2:
                config["agents"][lane] = {
                    "provider": a_prov,
                    "model": a_model,
                    "allow_premium": True,
                    "allow_reason": reason,
                    "orchestrator_managed": True,
                }
            else:
                config["agents"][lane] = {
                    "provider": p_prov,
                    "model": p_model,
                    "allow_premium": True,
                    "allow_reason": reason,
                    "orchestrator_managed": True,
                }
            updated += 1
    elif a_model and "Reviewer-2" not in config["agents"]:
        config["agents"]["Reviewer-2"] = {
            "provider": a_prov,
            "model": a_model,
            "allow_premium": True,
            "allow_reason": reason,
            "orchestrator_managed": True,
        }
        updated += 1
    save_model_config(root, config)
    return updated


def _revert_orchestrator_models(root: Path) -> int:
    from ..engine import load_model_config, save_model_config

    config = load_model_config(root)
    removed = 0
    for scope in ("roles", "agents"):
        bucket = config.get(scope)
        if not isinstance(bucket, dict):
            continue
        to_delete = [
            key
            for key, entry in bucket.items()
            if isinstance(entry, dict) and entry.get("orchestrator_managed")
        ]
        for key in to_delete:
            del bucket[key]
            removed += 1
    if removed:
        save_model_config(root, config)
    return removed


def cmd_orchestrator(args: argparse.Namespace) -> int:
    from ..engine import (
        detect_agent_host,
        die,
        find_task,
        ledger_append,
        parse_tasks,
        pascal,
        project_root,
        resolve_role,
        task_file,
    )

    root = project_root(args)
    verb = args.orchestrator_cmd
    if verb == "status":
        return _print_status(orch.load_orchestrator_config(root), root, bool(args.json))

    if verb == "enable":
        reason = (args.reason or "").strip()
        if not args.allow_switch or not reason:
            die(
                "orchestrator enable requires --allow-switch --reason '<who asked>' "
                "so model routing authorization is recorded",
                2,
            )
        mode = (args.mode or "two-phase").strip().lower()
        if mode not in ("roles", "two-phase"):
            die(f"--mode must be roles or two-phase, got {mode!r}", 2)
        allow_expensive = bool(getattr(args, "allow_expensive", False))
        host = detect_agent_host()
        discovered = orch.discover_available_models(
            root, host=host, allow_expensive=allow_expensive
        )
        planner = (args.planner or "").strip() or str(discovered.get("planner") or "").strip()
        executor = (args.executor or "").strip() or str(discovered.get("executor") or "").strip()
        reviewer_alt = (args.reviewer_alt or "").strip()
        if not planner or not executor:
            die(
                "could not discover both planner and executor models offline; "
                "pass --planner and --executor explicitly or configure host model vars",
                2,
            )
        e_prov, e_model = orch.split_model_spec(executor, host=host)
        if (
            orch.classify_model_cost(e_model or executor, e_prov) == "expensive"
            and not allow_expensive
        ):
            die(
                f"refusing expensive-tier model {executor!r} on --executor without "
                "--allow-expensive",
                2,
            )
        cfg = orch.save_orchestrator_config(
            root,
            {
                "enabled": True,
                "mode": mode,
                "planner": planner,
                "executor": executor,
                "reviewer_alt": reviewer_alt,
                "allow_expensive": allow_expensive,
                "allow_reason": reason,
                "disabled_reason": "",
                "host": host if host != "unknown" else "",
            },
        )
        count = _apply_orchestrator_models(root, planner, executor, reviewer_alt, reason, host)
        ledger_append(
            root,
            "orchestrator.enable",
            "ceo",
            mode,
            f"planner={planner} executor={executor} reviewer_alt={reviewer_alt or '-'} "
            f"lanes={count} allow_expensive={allow_expensive} reason={reason}",
        )
        print(
            f"# orchestrator enabled (mode={cfg['mode']}, lanes={count}, "
            f"planner={planner}, executor={executor}, reviewer_alt={reviewer_alt or '-'}, "
            f"allow_expensive={allow_expensive})"
        )
        return 0

    if verb == "disable":
        reason = (args.reason or "").strip()
        if not reason:
            die("orchestrator disable requires --reason '<why>'", 2)
        actor = (args.by or "ceo").strip() or "ceo"
        current = orch.load_orchestrator_config(root)
        orch.save_orchestrator_config(
            root,
            {
                **current,
                "enabled": False,
                "mode": "off",
                "disabled_reason": reason,
            },
        )
        reverted = _revert_orchestrator_models(root)
        ledger_append(
            root,
            "orchestrator.disable",
            actor,
            "off",
            f"reverted={reverted} reason={reason}",
        )
        print(f"# orchestrator disabled by {actor} (reverted={reverted}): {reason}")
        return 0

    if verb == "plan":
        role = resolve_role(args.role)
        task_id = args.task.strip().upper()
        validate = bool(args.validate)
        plan_file = (args.file or "").strip()
        if not plan_file:
            existing = orch.load_state(root, role, task_id)
            existing_text = orch.read_plan_text(existing) if existing else ""
            if existing_text.strip() and (validate or sys.stdin.isatty()):
                ok, problems, owned = orch.validate_plan_packet(existing_text)
                if not ok:
                    for problem in problems:
                        print(f"- INVALID: {problem}")
                    return 2
                print(
                    f"# plan valid for {role}/{task_id}: {len(owned)} owned file(s) "
                    f"(v{existing.get('plan_version', 0)})"
                )
                return 0
            stdin_text = ""
            if not sys.stdin.isatty():
                stdin_text = sys.stdin.read()
            if stdin_text.strip():
                text = stdin_text
            else:
                text = existing_text
                if not text.strip():
                    die(
                        f"no plan provided for {role}/{task_id}: pass --file <plan.md> or stdin",
                        2,
                    )
                ok, problems, owned = orch.validate_plan_packet(text)
                if not ok:
                    for problem in problems:
                        print(f"- INVALID: {problem}")
                    return 2
                print(
                    f"# plan valid for {role}/{task_id}: {len(owned)} owned file(s) "
                    f"(v{existing.get('plan_version', 0)})"
                )
                return 0
        else:
            src = Path(plan_file)
            if not src.is_file():
                die(f"plan file not found: {src}", 2)
            text = src.read_text(encoding="utf-8")

        tasks = parse_tasks(task_file(root, role))
        idx = find_task(tasks, task_id)
        instance = (
            str(tasks[idx].get("claimed_by") or "").strip() if idx is not None else ""
        ) or pascal(role)
        ok, problems, state = orch.record_plan(
            root,
            role,
            task_id,
            instance,
            text,
            validate=True,
        )
        if not ok:
            for problem in problems:
                print(f"- INVALID: {problem}")
            return 2
        ledger_append(
            root,
            "orchestrator.plan",
            instance,
            task_id,
            f"v{state['plan_version']} frozen -> phase={state['phase']} "
            f"files={len(state.get('owned_files') or [])}",
            str(state.get("plan_base_rev") or ""),
            role,
        )
        print(
            f"# plan v{state['plan_version']} frozen for {role}/{task_id} -> "
            f"phase={state['phase']} tier={state['tier']} ({state['plan_path']})"
        )
        return 0

    if verb == "handoff":
        role = resolve_role(args.role)
        task_id = args.task.strip().upper()
        state = orch.transition_handoff(
            root,
            role,
            task_id,
            args.to,
            reason=(args.reason or "").strip(),
        )
        ledger_append(
            root,
            "orchestrator.handoff",
            "orchestrator",
            task_id,
            f"requested={args.to} phase={state['phase']} tier={state['tier']} "
            f"reason={state.get('last_reason') or '-'}",
            str(state.get("plan_base_rev") or ""),
            role,
        )
        print(
            f"# handoff {role}/{task_id}: phase={state['phase']} tier={state['tier']} "
            f"plan_v={state.get('plan_version', 0)}/{state.get('max_replans', 0)}"
        )
        return 0

    die(f"unknown orchestrator command: {verb}", 2)
    return 2


def add_parsers(sub: argparse._SubParsersAction, common: argparse.ArgumentParser) -> None:
    """Register ``teamwork orchestrator`` and its five frozen leaf verbs."""
    parser = sub.add_parser(
        "orchestrator",
        parents=[common],
        help="cost-aware two-phase planner/executor routing and handoff state",
    )
    osub = parser.add_subparsers(dest="orchestrator_cmd", required=True)

    s = osub.add_parser("status", parents=[common], help="show orchestrator mode and task states")
    s.add_argument("--json", action="store_true", help="emit machine-readable JSON")
    s.set_defaults(func=cmd_orchestrator)

    s = osub.add_parser(
        "enable", parents=[common], help="enable planner/executor routing with explicit demand"
    )
    s.add_argument("--planner", default="", help="planner model spec (<provider/model>)")
    s.add_argument("--executor", default="", help="executor model spec (<provider/model>)")
    s.add_argument("--reviewer-alt", default="", help="alternate reviewer model spec")
    s.add_argument(
        "--mode",
        default="two-phase",
        choices=("roles", "two-phase"),
        help="routing mode (default: two-phase)",
    )
    s.add_argument(
        "--allow-switch",
        action="store_true",
        help="acknowledge explicit user demand to switch models",
    )
    s.add_argument(
        "--allow-expensive",
        action="store_true",
        help="permit expensive-tier models on --executor and auto-discovery",
    )
    s.add_argument("--reason", default="", help="who asked to enable orchestrator routing")
    s.set_defaults(func=cmd_orchestrator)

    s = osub.add_parser("disable", parents=[common], help="turn orchestrator routing off")
    s.add_argument("--by", default="ceo", help="who disabled it")
    s.add_argument("--reason", default="", help="why orchestrator routing is disabled")
    s.set_defaults(func=cmd_orchestrator)

    s = osub.add_parser("plan", parents=[common], help="validate and freeze a plan handoff packet")
    s.add_argument("role", help="owning role")
    s.add_argument("task", help="task id (T-nnnn)")
    s.add_argument("--file", default="", help="path to plan markdown file")
    s.add_argument("--validate", action="store_true", help="validate the plan packet headings")
    s.set_defaults(func=cmd_orchestrator)

    s = osub.add_parser("handoff", parents=[common], help="transition task orchestrator phase")
    s.add_argument("role", help="owning role")
    s.add_argument("task", help="task id (T-nnnn)")
    s.add_argument(
        "--to",
        required=True,
        choices=("execute", "replan", "escalated"),
        help="target phase",
    )
    s.add_argument("--reason", default="", help="why the handoff happened")
    s.set_defaults(func=cmd_orchestrator)
